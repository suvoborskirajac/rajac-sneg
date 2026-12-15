"""Јавни изведени подаци и JSON интерфејс лабораторије (документација: API.md).

Сви јавни излази су изведени: статистика, карте и обојени слојеви атласа.
Изворни растери остају приватни. Недостајући подаци су увек null уз разлог,
никада 0: „нема производа“ и „нема поузданог осматрања“ нису „нема снега“.
"""
import csv, json, math, statistics
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

PRAG_POKRIVENOSTI = 80.0      # % валидне површине ПИО да би дан био прихваћен (agregiraj)
PRAG_BEZ_SNEGA = 5.0          # % снежне фракције валидне површине: испод = без снега
PRAG_SNEG = 50.0              # ≥ = снежни дан
ATRIBUCIJA = 'Copernicus Land Monitoring Service (CLMS), Европска унија. Изведени подаци ПИО „Рајац“.'
SCHEMA = 1


def sada():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def pocetak_sezone(d):
    return date(d.year if d.month >= 9 else d.year - 1, 9, 1)


def sez(d):
    g = pocetak_sezone(d).year
    return f'{g}/{g + 1}'


def klasa_dana(r):
    """Строго раздваја дан без снега од дана без поузданих осматрања."""
    if r.get('valid_pct') is None:
        return 'nema_proizvoda'
    if r['valid_pct'] <= 0:
        return 'nema_pouzdanih_osmatranja'
    if r['valid_pct'] < PRAG_POKRIVENOSTI:
        return 'nedovoljno_osmatranja'
    s = r.get('snow_pct_valid')
    if s is None:
        return 'nema_pouzdanih_osmatranja'
    return 'bez_snega' if s < PRAG_BEZ_SNEGA else 'sneg' if s >= PRAG_SNEG else 'delimicno'


OPIS_KLASE = {'nema_proizvoda': 'нема сателитског производа', 'nema_pouzdanih_osmatranja': 'нема поузданог осматрања (облаци, QA)',
              'nedovoljno_osmatranja': 'осматрано мање од 80 % парка', 'bez_snega': 'без снега (испод 5 %)',
              'delimicno': 'делимичан снег (5–50 %)', 'sneg': 'снег (50 % и више)'}


def pravilo(stat, ime):
    for x in stat['statistika']:
        if x['pravilo'] == ime:
            return x
    return None


def kratko(stat, ime):
    x = pravilo(stat, ime)
    if x is None:
        return None
    o = {'valid_ha': r2(x['valid_ha']), 'valid_pct': r2(x['valid_pct']), 'snow_pct_valid': r2(x['snow_pct_valid']),
         'snow_ha_ekvivalentno': r2(x['snow_ha']), 'bez_osmatranja_pct': r2(x.get('bez_osmatranja_pct', 100 - x['valid_pct'])),
         'donja_granica_pct_ukupno': r2(x['lower_pct_total']), 'gornja_granica_pct_ukupno': r2(x['upper_pct_total'])}
    if 'starost_dana' in x:
        o['starost_dana'] = x['starost_dana']
    o['klasa_dana'] = klasa_dana(x)
    return o


def r2(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), 2)


def proizvod_opis(stat):
    kind = stat['proizvod']
    osm = (stat.get('osmatranja_utc_po_pravilu') or {}).get('raw')
    return {'vrsta': kind, 'naziv': stat['naziv'], 'datum_proizvoda': stat['datum_proizvoda'], 'rezolucija_m': stat.get('rezolucija_m'),
            'osmatranje_utc': osm, 'objavljeno_utc': stat.get('publication_utc'), 'izmenjeno_utc': stat.get('modification_utc'),
            'pravila': {p: kratko(stat, p) for p in ('raw', 'qa1')},
            'karte': {p: f"karta-{stat['datum_proizvoda']}-{kind}-{p}.png" for p in ('raw', 'qa1')},
            'atlas': stat.get('atlas') or {}}


def pisi(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False), encoding='utf-8')


def napravi(led, end, status, izvestaj, agg, td, dijagnostika_fn=None, konfig=None):
    """Пише све јавне датотеке у agg. Враћа речник са сажетком."""
    import agregiraj
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    agg, td = Path(agg), Path(td)
    konfig = Path(konfig) if konfig else Path(__file__).resolve().parent.parent / 'konfiguracija'
    danas = end - timedelta(days=1)
    tek_od = pocetak_sezone(danas)
    tek = sez(danas)
    stats = led.aktivne_statistike()
    # --- текућа сезона (компатибилно са index.json пробне странице)
    act = td / 'tekuca'
    act.mkdir()
    sve = td / 'sve'
    sve.mkdir()
    for key, s in stats:
        (sve / (key + '.json')).write_text(json.dumps(s, ensure_ascii=False), encoding='utf-8')
        if date.fromisoformat(s['datum_proizvoda']) >= tek_od:
            (act / (key + '.json')).write_text(json.dumps(s, ensure_ascii=False), encoding='utf-8')
    if any(act.iterdir()):
        agregiraj.run(act, agg, tek_od, end)
    # --- све сезоне
    rows = []
    if stats:
        prvi = pocetak_sezone(min(date.fromisoformat(s['datum_proizvoda']) for _, s in stats))
        rows, months, seasons = agregiraj.run(sve, td / 'agg-sve', prvi, end)
    for r in rows:
        r['klasa_dana'] = klasa_dana(r)
    sezone = sorted({r['sezona'] for r in rows})

    # --- 3. климатологија и поређење сезона (GFSC raw: најпотпунији низ; FSC qa1: строг)
    def sezonski(k, rule):
        out = []
        for s_ in sezone:
            rr = [r for r in rows if r['sezona'] == s_ and r['proizvod'] == k and r['pravilo'] == rule]
            cnt = defaultdict(int)
            for r in rr:
                cnt[r['klasa_dana']] += 1
            sn = [r for r in rr if r['klasa_dana'] == 'sneg']
            prih = [r for r in rr if r['klasa_dana'] in ('bez_snega', 'delimicno', 'sneg')]
            out.append({'sezona': s_, 'proizvod': k, 'pravilo': rule, 'dana_u_intervalu': len(rr), 'po_klasi_dana': dict(cnt),
                        'prihvaceni_dani': len(prih), 'snezni_dani_prihvaceni': len(sn),
                        'udeo_sneznih_medju_prihvacenim_pct': r2(100 * len(sn) / len(prih)) if prih else None,
                        'prvi_snezni_dan': sn[0]['datum'] if sn else None, 'poslednji_snezni_dan': sn[-1]['datum'] if sn else None,
                        'max_snow_ha_ekvivalentno': r2(max((r['snow_ha'] for r in prih if r['snow_ha'] is not None), default=None)),
                        'srednja_snezna_frakcija_prihvaceni_pct': r2(statistics.fmean([r['snow_pct_valid'] for r in prih])) if prih else None,
                        'potpuna_sezona': s_ != tek})
        return out
    klima = {'GFSC_raw': sezonski('GFSC', 'raw'), 'FSC_qa1': sezonski('FSC', 'qa1')}
    mesecno = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r['proizvod'] == 'GFSC' and r['pravilo'] == 'raw' and r['klasa_dana'] in ('bez_snega', 'delimicno', 'sneg'):
            mesecno[r['mesec'][5:]][r['sezona']].append(r['snow_pct_valid'])
    poredjenje = []
    for m in ['09', '10', '11', '12', '01', '02', '03', '04', '05', '06', '07', '08']:
        ist = [statistics.fmean(v) for s_, v in mesecno[m].items() if s_ != tek and v]
        cur = mesecno[m].get(tek)
        poredjenje.append({'mesec': m, 'tekuca_sezona_srednja_pct': r2(statistics.fmean(cur)) if cur else None,
                           'tekuca_prihvacenih_dana': len(cur or []),
                           'prethodne_sezone_medijana_pct': r2(statistics.median(ist)) if ist else None,
                           'prethodne_sezone_min_pct': r2(min(ist)) if ist else None, 'prethodne_sezone_max_pct': r2(max(ist)) if ist else None,
                           'broj_prethodnih_sezona': len(ist)})
    with open(agg / 'klimatologija-sezone.csv', 'w', newline='', encoding='utf-8') as f:
        polja = ['sezona', 'proizvod', 'pravilo', 'dana_u_intervalu', 'prihvaceni_dani', 'snezni_dani_prihvaceni',
                 'udeo_sneznih_medju_prihvacenim_pct', 'prvi_snezni_dan', 'poslednji_snezni_dan', 'max_snow_ha_ekvivalentno',
                 'srednja_snezna_frakcija_prihvaceni_pct', 'potpuna_sezona']
        w = csv.DictWriter(f, fieldnames=polja, extrasaction='ignore')
        w.writeheader()
        for k in klima.values():
            w.writerows(k)
    # графикон поређења: дан сезоне, GFSC raw еквивалентна површина под снегом
    if rows:
        plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10})
        fig, ax = plt.subplots(figsize=(11, 4.6), layout='constrained')
        po_danu = defaultdict(list)
        for r in rows:
            if r['proizvod'] == 'GFSC' and r['pravilo'] == 'raw' and r['klasa_dana'] in ('bez_snega', 'delimicno', 'sneg') and r['sezona'] != tek:
                d = date.fromisoformat(r['datum'])
                po_danu[(d - pocetak_sezone(d)).days].append(r['snow_ha'])
        if po_danu:
            xs = sorted(po_danu)
            med = [statistics.median(po_danu[x]) for x in xs]
            lo = [sorted(po_danu[x])[int(0.1 * (len(po_danu[x]) - 1))] for x in xs]
            hi = [sorted(po_danu[x])[int(0.9 * (len(po_danu[x]) - 1))] for x in xs]
            ax.fill_between(xs, lo, hi, color='#9ecae1', alpha=.5, label=f'претходне сезоне, 10–90 % ({len(sezone) - (tek in sezone)})')
            ax.plot(xs, med, color='#3182bd', lw=1, label='претходне сезоне, медијана')
        cur = [(date.fromisoformat(r['datum']), r) for r in rows if r['sezona'] == tek and r['proizvod'] == 'GFSC' and r['pravilo'] == 'raw']
        cx = [(d - tek_od).days for d, r in cur if r['klasa_dana'] in ('bez_snega', 'delimicno', 'sneg')]
        cy = [r['snow_ha'] for d, r in cur if r['klasa_dana'] in ('bez_snega', 'delimicno', 'sneg')]
        ax.plot(cx, cy, 'o-', color='#d94801', ms=3, lw=1.2, label=f'текућа сезона {tek}')
        ux = [(d - tek_od).days for d, r in cur if r['klasa_dana'] not in ('bez_snega', 'delimicno', 'sneg')]
        ax.plot(ux, [0] * len(ux), '|', color='#777', ms=8, label='текућа: нема поузданог осматрања')
        meseci = ['сеп', 'окт', 'нов', 'дец', 'јан', 'феб', 'мар', 'апр', 'мај', 'јун', 'јул', 'авг']
        poz = [(date(2001 if i < 4 else 2002, (i + 8) % 12 + 1, 1) - date(2001, 9, 1)).days for i in range(12)]
        ax.set_xticks(poz, meseci)
        ax.set(xlim=(0, 365), ylabel='Еквивалентна површина под снегом (ha)',
               title='ПИО „Рајац“: GFSC 60 m, дани са ≥80 % осматране површине')
        ax.legend(loc='upper right', fontsize=8)
        fig.text(.5, .005, 'Извор: Copernicus CLMS. Дани без поузданог осматрања нису приказани као дани без снега.', ha='center', fontsize=8)
        fig.savefig(agg / 'graf_poredjenje_sezona.png', dpi=120)
        plt.close(fig)
    pisi(agg / 'api-klimatologija.json', {
        'schema_version': SCHEMA, 'azurirano_utc': sada(), 'tekuca_sezona': tek, 'sezone': sezone,
        'pragovi': {'prihvacen_dan_valid_pct': PRAG_POKRIVENOSTI, 'bez_snega_pct': PRAG_BEZ_SNEGA, 'sneg_pct': PRAG_SNEG},
        'sezonski_pregled': klima, 'mesecno_poredjenje_GFSC_raw': poredjenje,
        'datoteke': {'tabela': 'klimatologija-sezone.csv', 'grafikon': 'graf_poredjenje_sezona.png'},
        'napomena': 'Сателитске процене снежне фракције, не висина снега. Снежни дан = прихваћен дан са ≥50 % снежне фракције осматране површине.',
        'atribucija': ATRIBUCIJA})

    # --- 1. актуелно
    def naj(kind, validno=False):
        r = led.najnovije(kind, validno=validno)
        return proizvod_opis(json.loads(r['statistika'])) if r is not None else None
    najnovije = {k: naj(k) for k in ('FSC', 'GFSC')}
    najnovije_val = {k: naj(k, True) for k in ('FSC', 'GFSC')}
    poslednje = max([v['datum_proizvoda'] for v in najnovije.values() if v] or [None], key=lambda x: x or '')
    if status == 'success' and poslednje and (datetime.now(timezone.utc).date() - date.fromisoformat(poslednje)).days > 5:
        jstatus = 'zastareli_podaci'
    else:
        jstatus = {'success': 'novi_podaci' if izvestaj.get('counts', {}).get('novi_rasteri') or izvestaj.get('counts', {}).get('nove_analize') else 'nema_novih',
                   'partial': 'delimican_uvoz', 'source_error': 'izvor_nedostupan'}.get(status, 'nepoznato')
    pisi(agg / 'status.json', {
        'schema_version': SCHEMA, 'azurirano_utc': sada(), 'status': jstatus, 'sezona': tek, 'operativni_pocetak': '2026-09-01',
        'kraj_iskljucivo': str(end), 'najnovije': {k: legacy(v) for k, v in najnovije.items()}, 'izvrsenje': izvestaj, 'atribucija': ATRIBUCIJA})
    pisi(agg / 'api-aktuelno.json', {
        'schema_version': SCHEMA, 'azurirano_utc': sada(), 'status': jstatus, 'sezona': tek,
        'najnovije': najnovije, 'najnovije_sa_osmatranjem': najnovije_val, 'opis_klasa': OPIS_KLASE, 'atribucija': ATRIBUCIJA})

    # --- 2. атлас
    po_sez = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for _, s in stats:
        d = s['datum_proizvoda']
        p = proizvod_opis(s)
        p.pop('karte')
        po_sez[sez(date.fromisoformat(d))][d][s['proizvod']].append(p)
    lista = []
    for s_, dani in sorted(po_sez.items()):
        ime = 'atlas-' + s_.replace('/', '-') + '.json'
        pisi(agg / ime, {'schema_version': SCHEMA, 'sezona': s_, 'datumi': {d: dict(v) for d, v in sorted(dani.items())}})
        lista.append({'sezona': s_, 'datoteka': ime, 'broj_datuma': len(dani), 'od': min(dani), 'do': max(dani),
                      'slojeva': sum(len(p['atlas']) for v in dani.values() for ps in v.values() for p in ps)})
    import atlas as at
    pisi(agg / 'api-atlas.json', {'schema_version': SCHEMA, 'azurirano_utc': sada(), 'sezone': lista, 'legenda': at.LEGENDA,
                                   'pravila': {'raw': 'пре QA филтра', 'qa1': 'строга контрола квалитета (QA 0–1; GFSC и старост ≤3 дана)'},
                                   'podloga': {'naziv': 'Esri World Imagery', 'url': 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
                                               'atribucija': 'Подлога: Esri, Maxar, Earthstar Geographics'},
                                   'napomena': 'Датум без уноса = нема производа. Слој без PNG датотеке још није постављен на сервер.'})

    # --- 5. зимски туризам (без висине снега и стања стаза)
    g = najnovije_val.get('GFSC')
    tek_kl = [k for k in klima['GFSC_raw'] if k['sezona'] == tek]
    pisi(agg / 'api-turizam.json', {
        'schema_version': SCHEMA, 'azurirano_utc': sada(), 'sezona': tek,
        'aktuelno': None if g is None else {'datum': g['datum_proizvoda'], 'klasa': g['pravila']['raw']['klasa_dana'],
                                             'opis': OPIS_KLASE[g['pravila']['raw']['klasa_dana']],
                                             'snezna_frakcija_pct': g['pravila']['raw']['snow_pct_valid'],
                                             'osmotreno_pct_parka': g['pravila']['raw']['valid_pct']},
        'snezni_dani_u_sezoni': tek_kl[0]['snezni_dani_prihvaceni'] if tek_kl else None,
        'poslednji_snezni_dan': tek_kl[0]['poslednji_snezni_dan'] if tek_kl else None,
        'napomena': 'Сателитска процена покривености снегом. Није висина снега, стање стаза ни прогноза.', 'atribucija': ATRIBUCIJA})

    # --- 6. камере (само јавни називи из конфигурације)
    kam_cfg = konfig / 'kamere.json'
    kc = json.loads(kam_cfg.read_text(encoding='utf-8')) if kam_cfg.exists() else {'kamere': []}
    javna_polja = ('oznaka', 'javni_naziv', 'zona_opis', 'odobreno')
    kamere = [{k: c.get(k) for k in javna_polja} for c in kc.get('kamere', []) if c.get('odobreno') is True]
    pisi(agg / 'api-kamere.json', {'schema_version': SCHEMA, 'azurirano_utc': sada(),
                                    'status': 'povezano' if kc.get('povezano') else 'nije_povezano', 'kamere': kamere, 'osmatranja': [],
                                    'napomena': 'Интерфејс за касније повезивање. Постојећи камерски систем није мењан; интерни називи се не објављују.'})
    # --- 7. топоклиматски картони парцела
    pisi(agg / 'api-parcele.json', {'schema_version': SCHEMA, 'azurirano_utc': sada(), 'status': 'ceka_granice_parcela', 'parcele': [],
                                     'napomena': 'Израчунава се када управник одобри приватни слој граница парцела (ulazi/parcele.geojson).'})
    # --- 4. научна студија
    pisi(agg / 'api-studija.json', {'schema_version': SCHEMA, 'azurirano_utc': sada(), 'status': 'u_pripremi',
                                     'naslov': 'Снежни покривач ПИО „Рајац“ из Copernicus CLMS производа', 'autori': 'ПИО „Рајац“',
                                     'link': None, 'skupovi_podataka': ['klimatologija-sezone.csv', 'dnevni_kalendar.csv', 'mesecni_pregled.csv', 'sezonski_pregled.csv'],
                                     'slike': ['graf_poredjenje_sezona.png', 'graf_FSC.png', 'graf_GFSC.png'],
                                     'napomena': 'Научни рад и даљу разраду наставља ChatGPT; link се уписује после одобрења управљача.'})
    # --- 8. виртуелна лабораторија
    pisi(agg / 'api-laboratorija.json', {
        'schema_version': SCHEMA, 'azurirano_utc': sada(), 'baza': led.pregled(),
        'metode': {'algoritam': 'analiza/analiza_proizvoda.py', 'algoritam_sha16': izvestaj.get('algoritam'),
                   'mreza': 'изворна мрежа производа (FSC 20 m, GFSC 60 m), UTM 34N, стварна граница ПИО',
                   'ekvivalentna_povrsina': 'Σ (површина пиксела у ПИО × снежна фракција / 100), ha'},
        'skupovi': [{'datoteka': n, 'opis': o} for n, o in (
            ('api-aktuelno.json', 'најновији производи'), ('api-atlas.json', 'попис слојева атласа по сезонама'),
            ('api-klimatologija.json', 'сезонска и месечна статистика'), ('dnevni_kalendar.csv', 'дневни календар текуће сезоне'),
            ('klimatologija-sezone.csv', 'преглед свих сезона'), ('api-dijagnostika.json', 'стање рада система'))],
        'izvrsenje': {k: izvestaj.get(k) for k in ('mode', 'run_id', 'status', 'sezona')}, 'atribucija': ATRIBUCIJA})
    # --- 9. дијагностика
    if dijagnostika_fn:
        pisi(agg / 'api-dijagnostika.json', dijagnostika_fn())
    return {'status': jstatus, 'sezone': sezone, 'atlas_sezona': len(lista)}


def legacy(p):
    """Облик „najnovije“ из прве верзије status.json (пробна страница)."""
    if p is None:
        return None
    return {'datum_proizvoda': p['datum_proizvoda'], 'naziv': p['naziv'], 'karte': p['karte'],
            'statistika': [dict(pravilo=k, valid_pct=v['valid_pct'], snow_pct_valid=v['snow_pct_valid'], valid_ha=v['valid_ha'],
                                snow_ha=v['snow_ha_ekvivalentno']) for k, v in p['pravila'].items() if v]}
