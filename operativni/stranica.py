"""Подаци за страницу Снежне лабораторије на piorajac.rs (Оперативни центар, v24.3).

Страница управљача чита три датотеке поред себе: stanje.json, karte-v17.json и
operativno-stanje-v243.json. Овде их правимо из истих јавних извода (atlas-*.json,
api-aktuelno.json) и стављамо у javno/ као stranica-*.json. На серверу их
stranica-podaci.php служи под називима које страница очекује.

Све провере су исте као у скрипти странице (validStat, validState, validCatalog):
производ који их не прође не улази, да страница не би одбацила цео каталог.
"""
import hashlib, json, re
from datetime import date, datetime, timezone
from pathlib import Path

GRANICA_STRANICE = 'fcbde440b4750dc7bf77897bc911bed0611d34939910e8f3a76e957b39645a00'  # S.boundary у index.html
REZOLUCIJA = {'FSC': 20, 'GFSC': 60}
STARO_IME_KLASE = {'ispod_5_pct': 'bez_snega'}  # страница је рађена на шеми 1
SLOJ = re.compile(r'sloj-\d{4}-\d{2}-\d{2}-(FSC|GFSC)-(T\d{6}-S2[A-D]|P7D)-V\d{3}-[0-9a-f]{8}-(raw|qa1)\.png')
PRAG = 80.0
ID = re.compile(r'[A-Za-z0-9_.-]{1,200}')


def sada():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _p(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 100


def valjana_stat(s):
    """Иста провера као validStat() у index.html."""
    if not s or not _p(s.get('valid_pct')) or not _p(s.get('bez_osmatranja_pct')):
        return False
    if abs(s['valid_pct'] + s['bez_osmatranja_pct'] - 100) > .12:
        return False
    if s['valid_pct'] == 0:
        return all(s.get(k) is None for k in ('snow_ha_ekvivalentno', 'snow_pct_valid', 'donja_granica_pct_ukupno', 'gornja_granica_pct_ukupno'))
    if not (_p(s.get('snow_pct_valid')) and _p(s.get('donja_granica_pct_ukupno')) and _p(s.get('gornja_granica_pct_ukupno'))):
        return False
    h = s.get('snow_ha_ekvivalentno')
    if not isinstance(h, (int, float)) or h < 0:
        return False
    if abs(s['donja_granica_pct_ukupno'] - s['valid_pct'] * s['snow_pct_valid'] / 100) > .12:
        return False
    return abs(s['gornja_granica_pct_ukupno'] - min(100, s['donja_granica_pct_ukupno'] + 100 - s['valid_pct'])) <= .12


def _stat1(s):
    if s is None:
        return None
    o = dict(s)
    if o.get('bez_osmatranja_pct') is not None and o['bez_osmatranja_pct'] < 0:
        o['bez_osmatranja_pct'] = 0.0  # -0.0 из заокруживања
    o['klasa_dana'] = STARO_IME_KLASE.get(o.get('klasa_dana'), o.get('klasa_dana'))
    return o


def _proizvodi(agg):
    """Сви FSC/GFSC производи из atlas-*.json, по сезонама."""
    sve = []
    for f in sorted(Path(agg).glob('atlas-*.json')):
        a = json.loads(f.read_text(encoding='utf-8'))
        for d, po_vrsti in a.get('datumi', {}).items():
            for vrsta, lista in po_vrsti.items():
                if vrsta not in REZOLUCIJA:
                    continue
                for p in lista:
                    sve.append((a['sezona'], p))
    return sve


def _revizija(p):
    return hashlib.sha256(('%s|%s|%s' % (p['naziv'], p.get('oznaka') or '', p.get('izmenjeno_utc') or '')).encode()).hexdigest()


def napravi(agg, jstatus, tekuca_sezona):
    """Пише stranica-stanje.json, stranica-karte.json и stranica-operativno.json у agg. Враћа сажетак."""
    agg = Path(agg)
    sad = sada()
    sve = _proizvodi(agg)
    sezone, izostavljeno, tekuci, karte = {}, 0, [], []
    for sezona, p in sve:
        raw, qa1 = _stat1((p.get('pravila') or {}).get('raw')), _stat1((p.get('pravila') or {}).get('qa1'))
        ok = (ID.fullmatch(p.get('naziv') or '') and REZOLUCIJA.get(p.get('vrsta')) == p.get('rezolucija_m')
              and valjana_stat(raw) and valjana_stat(qa1))
        if not ok:
            izostavljeno += 1
            continue
        sezone[sezona] = sezone.get(sezona, 0) + 1
        if sezona != tekuca_sezona:
            continue
        tekuci.append({'sezona': sezona, 'vrsta': p['vrsta'], 'naziv': p['naziv'], 'datum_proizvoda': p['datum_proizvoda'],
                       'rezolucija_m': p['rezolucija_m'], 'osmatranje_utc': p.get('osmatranje_utc'),
                       'objavljeno_utc': p.get('objavljeno_utc'), 'izmenjeno_utc': p.get('izmenjeno_utc'),
                       'pravila': {'raw': raw, 'qa1': qa1}})
        atlas = p.get('atlas') or {}
        if all(SLOJ.fullmatch((atlas.get(q) or {}).get('png') or '') for q in ('raw', 'qa1')):
            rev = _revizija(p)
            karte.append({'id': p['naziv'], 'date': p['datum_proizvoda'], 'type': p['vrsta'], 'resolution': p['rezolucija_m'],
                          'revision_sha256': rev, 'boundary_sha256': GRANICA_STRANICE,
                          'observation': p.get('osmatranje_utc'), 'publication': p.get('objavljeno_utc'),
                          'stats': {'raw': raw, 'qa1': qa1},
                          'layers': {q: {'png': 'karte-v17/%s-%s.png' % (rev, q), 'bounds': atlas[q].get('granice'),
                                         'sloj': atlas[q]['png']} for q in ('raw', 'qa1')}})
    if not tekuci:
        return {'stanje': False, 'razlog': 'nema proizvoda tekuce sezone'}
    tekuci.sort(key=lambda x: (x['datum_proizvoda'], x['naziv']))
    poslednji = max(x['datum_proizvoda'] for x in tekuci)
    stanje = {'schema_version': 1, 'arhivski_presek_utc': sad, 'poslednji_uvoz_utc': sad, 'poslednji_datum': poslednji,
              'sezona': tekuca_sezona, 'broj_proizvoda': sum(sezone.values()), 'sezone': dict(sorted(sezone.items())),
              'proizvodi': tekuci, 'izostavljeno_proizvoda': izostavljeno,
              'izvor': 'Copernicus Land Monitoring Service (CLMS); obrada Snezna laboratorija Rajac'}
    (agg / 'stranica-stanje.json').write_text(json.dumps(stanje, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    (agg / 'stranica-karte.json').write_text(json.dumps({'schema': 1, 'boundary_sha256': GRANICA_STRANICE, 'published_utc': sad,
                                                         'entries': karte}, ensure_ascii=False, allow_nan=False), encoding='utf-8')

    def najnoviji(vrsta):
        x = [k for k in tekuci if k['vrsta'] == vrsta]
        if not x:
            return None
        k = max(x, key=lambda k: (k['datum_proizvoda'], k['naziv']))
        q = k['pravila']['qa1']['valid_pct']
        kraj = (k.get('osmatranje_utc') or {}).get('end_utc')
        return {'date': k['datum_proizvoda'], 'id': k['naziv'], 'observation_end_utc': kraj, 'qa_valid_pct': q,
                'qualified': bool(kraj) and q >= PRAG}
    st = {'novi_podaci': 'updated', 'nema_novih': 'no_change', 'zastareli_podaci': 'no_change'}.get(jstatus, 'error')
    oper = {'schema': 1, 'status': st, 'checked_utc': sad, 'last_success_utc': sad if st != 'error' else None,
            'published_products': len(karte), 'latest': {v: najnoviji(v) for v in REZOLUCIJA}}
    (agg / 'stranica-operativno.json').write_text(json.dumps(oper, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    return {'stanje': True, 'proizvoda_tekuce': len(tekuci), 'karata': len(karte), 'izostavljeno': izostavljeno,
            'poslednji_datum': poslednji}
