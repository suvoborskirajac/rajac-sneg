"""Аутоматска контрола рада лабораторије.

Открива: неуспешна преузимања, оштећене или нестале датотеке, прекид ажурирања,
непотпуну обраду, грешке у статистичким резултатима и неуспешан пренос на одредиште.
Резултат: api-dijagnostika.json. Ниво „kriticno“ обара GitHub извршење (црвено),
па GitHub власнику шаље обавештење.
"""
import json
from datetime import datetime, timezone, date

NIVOI = ('ok', 'upozorenje', 'kriticno')


def proveri_statistiku(s):
    """Унутрашња доследност једног резултата; враћа листу грешака."""
    e = []
    tol = 0.01  # ha; површина ћелија на ивици границе рачуна се у покретном зарезу
    area = s.get('area_ha') or 0
    if abs(area - 1768.23) > 0.05:  # потврђена GIS површина ПИО
        e.append('povrsina_PIO')
    if s.get('proizvod') == 'SP':
        return e + proveri_sp(s, area, tol)
    for x in s.get('statistika', []):
        v, sh, sp = x.get('valid_ha'), x.get('snow_ha'), x.get('snow_pct_valid')
        if v is None or v < -tol or v > area + tol:
            e.append(f"{x['pravilo']}:valid_ha")
        if v and v > 0:
            if sh is None or sh < -tol or sh > v + tol:
                e.append(f"{x['pravilo']}:snow_ha")
            if sp is None or not -1e-4 <= sp <= 100 + 1e-4:
                e.append(f"{x['pravilo']}:snow_pct")
        elif sp is not None:
            e.append(f"{x['pravilo']}:snow_pct_bez_osmatranja")
        st = x.get('starost_dana')
        if st and (st['medijana'] < 0 or st['max'] > 400):
            e.append(f"{x['pravilo']}:starost")
    return e


def proveri_sp(s, area, tol):
    """Годишњи SP: трајање у границама сезоне, збир класа, SCO/SCM само где је SCD ≥ 60, почетак пре краја, QA збир 100 %."""
    e = []
    dana = s.get('dana_u_sezoni') or 366
    for x in s.get('statistika', []):
        p = x['pravilo']
        v = x.get('valid_ha')
        if v is None or v < -tol or v > area + tol:
            e.append(f'{p}:valid_ha')
            continue
        if v <= 0:
            continue
        d = x.get('scd_dana') or {}
        if d.get('min') is None or d['min'] < 0 or d['max'] > dana or not d['min'] <= d['medijana'] <= d['max']:
            e.append(f'{p}:scd_dana')
        if abs(sum((x.get('scd_klase_ha') or {}).values()) - v) > tol:
            e.append(f'{p}:scd_klase')
        g60 = x.get('ha_scd_ge_60')
        if g60 is None or g60 > v + tol:
            e.append(f'{p}:ha_scd_ge_60')
        for k in ('sco', 'scm'):
            f = x.get(k) or {}
            if f.get('definisano_ha') is not None and g60 is not None and f['definisano_ha'] > g60 + tol:
                e.append(f'{p}:{k}_izvan_scd_ge_60')
        o, m = (x.get('sco') or {}).get('medijana_dan'), (x.get('scm') or {}).get('medijana_dan')
        if o is not None and m is not None and not 0 <= o <= m <= dana:
            e.append(f'{p}:sco_posle_scm')
    q = (s.get('kvalitet') or {}).get('scd_qa_pct_povrsine')
    if q and abs(sum(q.values()) + (s['kvalitet'].get('scd_qa_nema_pct') or 0) - 100) > 0.1:
        e.append('kvalitet:scd_qa_zbir')
    return e


def napravi(led, izvestaj, prenos_greske=None, sada=None):
    sada = sada or datetime.now(timezone.utc)
    nalazi = []

    def dodaj(nivo, kod, opis, broj=None, primeri=None):
        nalazi.append({'nivo': nivo, 'kod': kod, 'opis': opis, 'broj': broj, 'primeri': (primeri or [])[:5]})

    rows = led.sve()
    gres = [r for r in rows if r['stanje'] == 'greska']
    if gres:
        dodaj('kriticno' if any(r['pokusaja'] >= 3 for r in gres) else 'upozorenje', 'neuspesno_preuzimanje',
              'Производи који нису преузети (поново се покушава у сваком извршењу).', len(gres), [r['naziv'] for r in gres])
    nedost = [r for r in rows if r['stanje'] == 'nedostaje']
    if nedost:
        dodaj('kriticno', 'ostecene_ili_nestale_datoteke', 'Датотеке које недостају на одредишту или немају исправан SHA-256.',
              len(nedost), [r['naziv'] for r in nedost])
    # SP више није изузет: и годишњи производ мора имати статистику (стање 'bez_analize' је из верзије пре SP анализе)
    nepotpuno = [r for r in rows if r['stanje'] in ('novo', 'bez_analize') or (r['stanje'] == 'arhivirano' and not r['statistika'])]
    if nepotpuno:
        dodaj('upozorenje', 'nepotpuna_obrada', 'Производи пописани у каталогу, а још необрађени.', len(nepotpuno), [r['naziv'] for r in nepotpuno])
    blok = [r for r in rows if r['stanje'] == 'blokirana_verzija']
    if blok:
        dodaj('upozorenje', 'nova_verzija_proizvoda', 'Нова верзија производа сачувана, анализа чека проверу QA правила.', len(blok), [r['naziv'] for r in blok])
    lose = []
    for r in rows:
        if r['aktivna'] and r['statistika']:
            e = proveri_statistiku(json.loads(r['statistika']))
            if e:
                lose.append(f"{r['naziv']}: {','.join(e)}")
    if lose:
        dodaj('kriticno', 'greska_u_statistici', 'Статистички резултат није унутрашње доследан.', len(lose), lose)
    # прекид ажурирања
    oper = [r for r in rows if r['aktivna'] and r['izvor'] == 'operativni' and r['vrsta'] in ('FSC', 'GFSC')]
    if oper:
        posl = max(r['datum'] for r in oper)
        dana = (sada.date() - date.fromisoformat(posl)).days
        if dana > 5:
            dodaj('upozorenje', 'prekid_azuriranja',
                  f'Последњи оперативни производ је од {posl} ({dana} дана).', dana)
    izv = list(led.db.execute("SELECT run, kraj, status FROM izvrsenja WHERE rezim IN ('daily','backfill') ORDER BY kraj DESC LIMIT 1"))
    if izv:
        kraj = datetime.fromisoformat(izv[0]['kraj'])
        sati = (sada - kraj).total_seconds() / 3600
        if sati > 36:
            dodaj('upozorenje', 'nema_dnevnog_izvrsenja', f'Последње дневно извршење пре {sati:.0f} сати.', round(sati))
    if prenos_greske:
        dodaj('kriticno', 'neuspesan_prenos', 'Пренос на одредиште није успео.', len(prenos_greske), prenos_greske)
    if izvestaj.get('failed'):
        dodaj('upozorenje', 'neuspeh_u_izvrsenju', 'Производи са грешком у овом извршењу.', len(izvestaj['failed']),
              [f.get('product') for f in izvestaj['failed']])
    nivo = max((n['nivo'] for n in nalazi), key=NIVOI.index, default='ok')
    return {'schema_version': 1, 'provereno_utc': sada.replace(microsecond=0).isoformat(), 'nivo': nivo, 'nalazi': nalazi,
            'izvrsenje': {k: izvestaj.get(k) for k in ('mode', 'run_id', 'status')}, 'baza': led.pregled()}
