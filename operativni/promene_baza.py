#!/usr/bin/env python3
"""Допуна нумеричке базе за поређење снега (страница promene-3d-v18) новим FSC снимцима.

Покреће се у дневном току, после operativni.py, само уз одредиште server.
Користи GPT-ов програм kartoni_v261 (operativni/promene/) без измене алгоритма.
Чита књигу (baza/ledger.sqlite) само за читање и сирове пакете из dnevni-proizvodi;
ништа не преузима са Copernicus-а. Пише само у javno/ са префиксом pb263-:
  pb263-katalog.json, pb263-mreza.bin, pb263-p-<rev>.bin, pb263-k-<sha>.json
Јавна страница их чита преко promene-baza-v263.php. Архивска база (809 снимака
до 31.8.2026) у public_html се не дира. Каталог се замењује тек кад су сви нови
слојеви потврђени на серверу. Неуспех једног снимка не брише претходне резултате.
"""
import argparse, datetime as dt, hashlib, json, sqlite3, sys, tempfile, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'promene'))
from odrediste import iz_okruzenja, require  # noqa: E402

PRE = 'pb263-'
ARHIVA_URL = 'https://piorajac.rs/istrazivacke-laboratorije/snezna-laboratorija/promene-baza-v261/'
GEO_ZIP = 'geopodaci-v261.zip'
GEO_SHA = 'cb5a209c140f7d66c1a6a43bd5b877432b04ecdadfe91023213906b81200377c'
POSLE = '2026-08-31'   # архивска база завршава овим датумом


def sha(b):
    return hashlib.sha256(b).hexdigest()


def javno_ime(f):
    """Путања из каталога -> назив у javno/ (равна фасцикла пријема)."""
    if f == 'mreza.bin':
        return PRE + 'mreza.bin'
    a, b = f.split('/', 1)
    require(a in ('proizvodi', 'kartoni'), 'Neocekivana putanja ' + f)
    return PRE + ('p-' if a == 'proizvodi' else 'k-') + b


def arhiva(izvor):
    def citaj(n):
        if izvor:
            return (Path(izvor) / n).read_bytes()
        req = urllib.request.Request(ARHIVA_URL + n, headers={'User-Agent': 'rajac-sneg-promene/1'})
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read()
    kat = json.loads(citaj('katalog.json'))
    mreza = citaj(kat['grid']['data']['file'])
    require(sha(mreza) == kat['grid']['data']['sha256'], 'Arhivska mreza nije ispravna')
    return kat, mreza



def uskladi_tezine(K, mreza_bin, n):
    """Површине ћелија из shapely/GEOS разликују се од архивских највише ~1e-8 m²
    (рачунска бука између верзија). Алгоритам остаје исти; ако се маска поклапа и
    разлика је испод 1e-6 m², користе се тачне архивске тежине да провера прође
    и да нови снимци буду упоредиви са архивом. Већа разлика и даље зауставља рад."""
    import gzip
    import numpy as np
    arh = np.frombuffer(gzip.decompress(mreza_bin), '<f8', count=n).copy()
    izvorni = K.grid
    def grid(geo):
        sh, t, crs, w, m = izvorni(geo)
        unutra = w > 0
        require(int(unutra.sum()) == n, 'Broj celija se ne poklapa sa arhivom')
        razlika = float(np.abs(w[unutra] - arh).max())
        require(razlika < 1e-6, f'Tezine celija odstupaju od arhive ({razlika})')
        w = w.copy(); w[unutra] = arh
        return sh, t, crs, w, m
    K.grid = grid

def main(lokalno=None, arhiva_izvor=None, geo_lokalno=None):
    import kartoni_v261 as K
    work = Path(tempfile.mkdtemp(prefix='promene-'))
    izvestaj = {'pocetak_utc': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'), 'dodato': 0, 'nepromenjeno': 0, 'greske': []}
    akat, amreza = arhiva(arhiva_izvor)
    arhivski = {r['id'] for r in akat['products']}
    with iz_okruzenja(lokalno) as dest:
        geo = work / 'geo'
        geo.mkdir()
        if geo_lokalno:
            gz = Path(geo_lokalno)
        else:
            gz = work / GEO_ZIP
            dest.retrieve('baza', GEO_ZIP, gz)
        require(sha(gz.read_bytes()) == GEO_SHA, 'Geopodaci se ne poklapaju sa ocekivanim SHA-256')
        with zipfile.ZipFile(gz) as z:
            for n in z.namelist():
                require('/' not in n and not n.startswith('.'), 'Neispravan naziv u geopodacima')
            z.extractall(geo)
        led = work / 'ledger.sqlite'
        dest.retrieve('baza', 'ledger.sqlite', led)
        out = work / 'pb'
        (out / 'proizvodi').mkdir(parents=True)
        (out / 'kartoni').mkdir()
        javno = dest.names('javno')
        if PRE + 'katalog.json' in javno:
            dest.retrieve('javno', PRE + 'katalog.json', out / 'katalog.json')
            kat = json.loads((out / 'katalog.json').read_text(encoding='utf-8'))
            require(kat.get('grid') == akat['grid'] and kat.get('boundary_sha256') == akat['boundary_sha256'], 'Sezonski katalog ne odgovara arhivskoj mrezi')
        else:
            kat = {k: v for k, v in akat.items() if k not in ('products', 'default_pair', 'archive_sha256')}
            kat.update(version='26.3-sezona', products=[], default_pair=[])
            (out / 'katalog.json').write_text(json.dumps(kat, ensure_ascii=False), encoding='utf-8')
        (out / kat['grid']['data']['file']).write_bytes(amreza)
        uskladi_tezine(K, amreza, kat['grid']['cells'])
        c = K.Context(geo, out)
        with sqlite3.connect(led.resolve().as_uri() + '?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            aktivni = db.execute("SELECT naziv,datum,sirovi_zip,sirovi_sha,kljuc FROM proizvodi WHERE aktivna=1 AND stanje='arhivirano' "
                                 "AND izvor='operativni' AND vrsta='FSC' ORDER BY datum,naziv").fetchall()
        redovi = {r['id']: r for r in kat['products']}
        novi = []
        for rec in aktivni:
            pid = rec['naziv']
            if pid in arhivski or (rec['datum'] or '') <= POSLE:
                continue
            try:
                stari = redovi.get(pid)
                if stari and stari.get('ledger_raw_sha256') == rec['sirovi_sha'] and stari.get('ledger_key') == rec['kljuc'] \
                        and javno_ime(stari['file']) in javno and javno_ime(stari['card']['file']) in javno:
                    izvestaj['nepromenjeno'] += 1
                    continue
                fn = rec['sirovi_zip']
                require(isinstance(fn, str) and K.re.fullmatch(r'[A-Za-z0-9_.-]+\.zip', fn) is not None, 'Neispravan naziv paketa')
                p = work / 'sirovo' / fn
                p.parent.mkdir(exist_ok=True)
                h = dest.retrieve('dnevni-proizvodi', fn, p)
                require(h == rec['sirovi_sha'], 'Paket se ne poklapa sa knjigom')
                p.with_name(p.name + '.sha256').write_text(h + '  ' + fn + '\n')
                r = K.ingest(c, p)
                p.unlink()
                if not r:
                    continue
                require(r['id'] == pid and r['date'] == rec['datum'], 'Proizvod se ne poklapa sa knjigom')
                karton = json.loads((out / r['card']['file']).read_bytes())
                r['raw_snow_pct'] = karton['rules']['raw']['zones']['all']['snow_pct'] or 0
                r['ledger_raw_sha256'] = rec['sirovi_sha']
                r['ledger_key'] = rec['kljuc']
                for f in (r['file'], r['card']['file']):
                    dest.upload('javno', out / f, javno_ime(f))
                redovi[pid] = r
                novi.append(pid)
            except Exception as e:  # један лош снимак не зауставља остале
                izvestaj['greske'].append({'id': pid, 'greska': str(e)[:300]})
        dest.upload('javno', out / kat['grid']['data']['file'], PRE + 'mreza.bin')
        kat['products'] = sorted(redovi.values(), key=lambda r: (r['date'], r['id']))
        kat['azurirano_utc'] = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
        kat['source'] = 'Проверени примљени FSC производи (дневни ток); допуна архиве до 31.8.2026.'
        if novi or PRE + 'katalog.json' not in javno:
            b = json.dumps(kat, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
            (out / 'katalog-novi.json').write_bytes(b)
            dest.replace('javno', out / 'katalog-novi.json', PRE + 'katalog.json')
        izvestaj['dodato'] = len(novi)
        izvestaj['ukupno'] = len(kat['products'])
        izvestaj['najnoviji'] = kat['products'][-1]['date'] if kat['products'] else None
    print('PROMENE BAZA:', json.dumps(izvestaj, ensure_ascii=False))
    return 2 if izvestaj['greske'] else 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--lokalno', help='lokalna fascikla odredista (proba)')
    ap.add_argument('--arhiva', help='lokalna kopija promene-baza-v261 (proba)')
    ap.add_argument('--geo-zip', help='lokalni geopodaci (proba)')
    a = ap.parse_args()
    raise SystemExit(main(a.lokalno, a.arhiva, a.geo_zip))
