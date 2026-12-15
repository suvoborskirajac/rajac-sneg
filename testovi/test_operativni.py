"""Пријемни тестови без мреже: лажни OData каталог и S3 са синтетичким растерима
(у Git-у нема сателитских снимака), привремено локално одредиште.

Покриће: нови производ, поновљено извршење без дупликата, ревизија истог назива,
закаснели производ, нулта валидна површина, непозната верзија, делимичан неуспех и наставак,
нестала и оштећена датотека на одредишту, прекинут пренос (.part), празан каталог,
нестанак из каталога, враћање базе из резерве, јавни изводи.
Покретање: python testovi/test_operativni.py   (из корена репозиторијума, после распакивања rajac-ulazi.zip у ulazi/)
"""
import json, os, shutil, sqlite3, sys, tempfile, zipfile
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
ULAZI = ROOT / 'ulazi'
sys.path.insert(0, str(ROOT / 'operativni'))
sys.path.insert(0, str(ULAZI))
import operativni as op  # noqa: E402

GRID = {'FSC': (20, 431960, 4891020, 700, 300), 'GFSC': (60, 431940, 4891020, 240, 100), 'SP': (20, 431960, 4891020, 700, 300)}


def tif(path, arr, res, x0, y0, nodata):
    with rasterio.open(path, 'w', driver='GTiff', width=arr.shape[1], height=arr.shape[0], count=1, dtype=arr.dtype,
                       crs='EPSG:32634', transform=from_origin(x0, y0, res, res), nodata=nodata, compress='deflate') as d:
        d.write(arr, 1)


def sloj(kind, layer, seed, dan, prazno=False):
    res, x0, y0, w, h = GRID[kind]
    rng = np.random.default_rng(seed)
    if layer in ('FSCOG', 'FSCTOC', 'GF', 'NDSI'):
        a = rng.integers(0, 101, (h, w)).astype('uint8')
        a[rng.random((h, w)) < 0.15] = 205
        if prazno:
            a[:] = 205
        return a, 255
    if layer.endswith('-QA'):
        return rng.integers(0, 4, (h, w)).astype('uint8'), 255
    if layer == 'QAFLAGS':
        a = rng.integers(0, 64, (h, w)).astype('uint8')
        a[rng.random((h, w)) < 0.1] |= 128
        return a, 255
    if layer == 'CLD':
        return rng.integers(0, 2, (h, w)).astype('uint8'), 255
    if layer == 'AT':
        t0 = int(datetime(dan.year, dan.month, dan.day, 9, 30, tzinfo=timezone.utc).timestamp())
        return (t0 - 86400 * rng.integers(0, 7, (h, w))).astype('uint32'), 0
    if kind == 'SP':
        return rng.integers(0, 200, (h, w)).astype('uint8'), 255
    raise ValueError(layer)


class LazniS3:
    def __init__(self, tmp):
        self.tmp = Path(tmp)
        self.obj = {}
        self.pokvareno = set()
        self.preuzimanja = 0

    def dodaj(self, kind, p, seed, prazno=False):
        from preuzmi_sezonu import LAYERS
        prefix = p['S3Path'].lstrip('/').removeprefix('eodata/')
        dan = datetime.fromisoformat(p['ContentDate']['Start'].replace('Z', '+00:00')).date()
        for layer in LAYERS[kind]:
            key = prefix + '/' + p['Name'] + '_' + layer
            f = self.tmp / (str(len(self.obj)) + '_' + layer)
            if layer == 'MTD.xml':
                f.write_text(f'<metadata><name>{p["Name"]}</name></metadata>')
            else:
                arr, nd = sloj(kind, layer[:-4], seed + len(self.obj), dan, prazno)
                tif(f, arr, GRID[kind][0], GRID[kind][1], GRID[kind][2], nd)
            self.obj[key] = f

    def head_object(self, Bucket, Key):
        assert Bucket == 'eodata'
        if Key in self.pokvareno:
            raise RuntimeError('S3 nedostupan (test)')
        return {'ContentLength': self.obj[Key].stat().st_size, 'ETag': '"test"'}

    def download_file(self, bucket, key, target):
        self.preuzimanja += 1
        shutil.copyfile(self.obj[key], target)


def proizvod(kind, dan, ver=None, mod='2026-12-10T10:00:00.000Z', pid=None):
    d = dan.replace('-', '')
    if kind == 'FSC':
        name = f'CLMS_WSI_FSC_020m_T34TDP_{d}T093819_S2A_{ver or "V200"}'
        coll = 'clms_wsi_fractional-snow-cover_europe_utm_20m_daily_v2'
    elif kind == 'SP':
        name = f'CLMS_WSI_SP_020m_T34TDP_{d}P1Y_S2_{ver or "V100"}'
        coll = 'clms_wsi_snow-phenology-s2_europe_utm_20m_yearly_v1'
    else:
        name = f'CLMS_WSI_GFSC_060m_T34TDP_{d}P7D_COMB_{ver or "V102"}'
        coll = 'clms_wsi_gap-filled-fractional-snow-cover_europe_utm_60m_daily_v1'
    return {'Id': pid or f'id-{kind}-{d}-{ver or "x"}', 'Name': name, 'ModificationDate': mod, 'PublicationDate': mod,
            'S3Path': f'/eodata/CLMS/bio-geophysical/snow_cover_extent/{coll}/{dan[:4]}/{dan[5:7]}/{dan[8:]}/{name}',
            'ContentDate': {'Start': dan + 'T09:38:19.000Z', 'End': dan + 'T09:38:19.000Z'}}


class LazniKatalog:
    def __init__(self):
        self.rows = []

    def __call__(self, start, end, kinds=('FSC', 'GFSC', 'SP')):
        return [(k, p) for k, p in self.rows if k in kinds and str(start) <= p['ContentDate']['Start'][:10] < str(end)]


def broj(dest, folder, kraj='.zip'):
    return len([n for n in os.listdir(dest / folder) if n.endswith(kraj)])


def main():
    assert (ULAZI / 'preuzmi_sezonu.py').is_file(), 'Prvo raspakovati rajac-ulazi.zip u ulazi/'
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        dest = td / 'odrediste'
        cwd = os.getcwd()
        os.chdir(td)
        s3 = LazniS3(td / 's3'); (td / 's3').mkdir()
        kat = LazniKatalog()
        run = lambda mode='daily', **kw: op.rad(mode, ULAZI, dest, katalog_fn=kat, s3f=lambda: s3, **kw)
        try:
            # 1. нови производи обе резолуције
            for k, dan, seed in (('FSC', '2026-12-01', 1), ('GFSC', '2026-12-01', 2)):
                p = proizvod(k, dan); kat.rows.append((k, p)); s3.dodaj(k, p, seed)
            r = run(from_date='2026-11-25', to_date='2026-12-05')
            assert r['counts'] == {'novi_rasteri': 2}, r['counts']
            assert broj(dest, 'dnevni-proizvodi') == 2 and broj(dest, 'rezultati-ulaz') == 2
            st = json.loads((dest / 'javno/status.json').read_text())
            assert st['status'] in ('novi_podaci', 'zastareli_podaci') and st['najnovije']['FSC']['datum_proizvoda'] == '2026-12-01'
            assert (dest / 'javno/index.json').is_file() and (dest / 'javno/karta-2026-12-01-GFSC-qa1.png').is_file()
            with zipfile.ZipFile(dest / 'dnevni-proizvodi' / (op.identity(kat.rows[0][1]) + '.zip')) as z:
                with rasterio.open(z.open([n for n in z.namelist() if n.endswith('FSCOG.tif')][0])) as src:
                    assert src.res == (20.0, 20.0) and src.crs.to_epsg() == 32634  # изворна мрежа, без ресемпловања
            print('PASS 1 novi FSC i GFSC: arhiva, analiza, javni izvodi')

            # 2. поновљено извршење: нула нових преноса
            n0 = s3.preuzimanja
            r = run(from_date='2026-11-25', to_date='2026-12-05')
            assert r['counts'] == {'vec_sacuvano': 2} and s3.preuzimanja == n0
            print('PASS 2 ponovljeno izvrsenje bez duplikata')

            # 3. ревизија истог назива + закаснели производ старијег датума
            stari = kat.rows[1][1]
            nov = dict(stari, ModificationDate='2026-12-12T08:00:00.000Z')
            kat.rows.append(('GFSC', nov)); s3.dodaj('GFSC', nov, 7)  # исти S3 кључ: нова верзија садржаја
            kasni = proizvod('FSC', '2026-11-28'); kat.rows.append(('FSC', kasni)); s3.dodaj('FSC', kasni, 8)
            r = run(from_date='2026-11-25', to_date='2026-12-05')
            assert r['counts'] == {'vec_sacuvano': 2, 'novi_rasteri': 2}, r['counts']
            shutil.copyfile(dest / 'baza/ledger.sqlite', td / 'kopija.sqlite')
            db = sqlite3.connect(td / 'kopija.sqlite')
            rev = db.execute("SELECT kljuc, aktivna FROM proizvodi WHERE naziv=? ORDER BY modification", (stari['Name'],)).fetchall()
            assert len(rev) == 2 and rev[0][1] == 0 and rev[1][1] == 1, rev
            assert (dest / 'dnevni-proizvodi' / (rev[0][0] + '.zip')).is_file()  # стара ревизија није обрисана
            db.close()
            print('PASS 3 revizija (stara sacuvana, nova aktivna) i zakasneli proizvod')

            # 4. нулта валидна површина и 5. непозната верзија
            nula = proizvod('FSC', '2026-12-02'); kat.rows.append(('FSC', nula)); s3.dodaj('FSC', nula, 9, prazno=True)
            nepoz = proizvod('FSC', '2026-12-03', ver='V201'); kat.rows.append(('FSC', nepoz)); s3.dodaj('FSC', nepoz, 10)
            r = run(from_date='2026-11-25', to_date='2026-12-05')
            assert r['counts'] == {'vec_sacuvano': 4, 'novi_rasteri': 1, 'blokirana_verzija': 1}, r['counts']
            shutil.copyfile(dest / 'baza/ledger.sqlite', td / 'kopija.sqlite')
            db = sqlite3.connect(td / 'kopija.sqlite')
            s = json.loads(db.execute('SELECT statistika FROM proizvodi WHERE naziv=?', (nula['Name'],)).fetchone()[0])
            assert all(x['valid_ha'] == 0 and x['snow_ha'] is None and x['statut'] == 'nema_validnih_piksela' for x in s['statistika'])
            b = db.execute('SELECT stanje, analiza_zip FROM proizvodi WHERE naziv=?', (nepoz['Name'],)).fetchone()
            assert b == ('blokirana_verzija', None)
            db.close()
            kal = json.loads((dest / 'javno/index.json').read_text())['daily']
            d2 = [x for x in kal if x['datum'] == '2026-12-02' and x['proizvod'] == 'FSC']
            assert d2 and all(x['snow_pct_valid'] is None and x['status'] == 'nema_validnih' for x in d2)
            d4 = [x for x in kal if x['datum'] == '2026-12-04']
            assert d4 and all(x['status'] == 'nema_proizvoda' and x['valid_pct'] is None for x in d4)
            print('PASS 4-5 nulta validnost (null, ne nula snega), dan bez proizvoda, nepoznata verzija blokirana')

            # 6. делимичан неуспех: остали се обрађују, па наставак
            p6a = proizvod('FSC', '2026-12-04'); p6b = proizvod('GFSC', '2026-12-04')
            for p, sd, k in ((p6a, 11, 'FSC'), (p6b, 12, 'GFSC')):
                kat.rows.append((k, p)); s3.dodaj(k, p, sd)
            losi = [k for k in s3.obj if p6a['Name'] in k][0]
            s3.pokvareno.add(losi)
            try:
                run(from_date='2026-11-25', to_date='2026-12-05'); raise AssertionError('ocekivan delimican neuspeh')
            except RuntimeError as e:
                assert 'Delimicna' in str(e)
            st = json.loads(Path('operativni-status.json').read_text())
            assert st['counts'].get('novi_rasteri') == 1 and len(st['failed']) == 1 and st['failed'][0]['product'] == p6a['Name']
            assert json.loads((dest / 'javno/status.json').read_text())['status'] == 'delimican_uvoz'
            s3.pokvareno.clear()
            r = run(from_date='2026-11-25', to_date='2026-12-05')
            assert r['counts'].get('novi_rasteri') == 1 and r['status'] == 'success'
            print('PASS 6 delimican neuspeh izolovan, nastavak u sledecem izvrsenju')

            # 7. нестала датотека: провера је налази, daily је поново преузима
            nestala = op.identity(p6b) + '.zip'
            (dest / 'dnevni-proizvodi' / nestala).unlink()
            try:
                run('provera'); raise AssertionError('provera je morala da prijavi nestalu datoteku')
            except RuntimeError:
                pass
            r = run(from_date='2026-11-25', to_date='2026-12-05')
            assert (dest / 'dnevni-proizvodi' / nestala).is_file() and r['counts'].get('novi_rasteri') == 1, r['counts']
            print('PASS 7 nestala datoteka otkrivena i obnovljena')

            # 8. оштећена датотека: провера је налази, преписивање се одбија (без тихе замене)
            f = dest / 'dnevni-proizvodi' / nestala
            f.write_bytes(f.read_bytes()[:-10] + b'0123456789')
            try:
                run('provera'); raise AssertionError
            except RuntimeError:
                pass
            try:
                run(from_date='2026-11-25', to_date='2026-12-05'); raise AssertionError
            except RuntimeError:
                st = json.loads(Path('operativni-status.json').read_text())
                assert 'ne prepisujem' in st['failed'][0]['poruka'], st['failed']
            f.unlink(); (dest / 'dnevni-proizvodi' / (nestala + '.sha256')).unlink()
            run(from_date='2026-11-25', to_date='2026-12-05')
            print('PASS 8 neispravan SHA otkriven, bez tihog prepisivanja; obnova posle uklanjanja')

            # 9. прекинут пренос: остатак .part не смета
            p9 = proizvod('GFSC', '2026-12-02'); kat.rows.append(('GFSC', p9)); s3.dodaj('GFSC', p9, 13)
            (dest / 'dnevni-proizvodi' / (op.identity(p9) + '.zip.part')).write_bytes(b'prekinuto')
            r = run(from_date='2026-11-25', to_date='2026-12-05')
            assert r['counts'].get('novi_rasteri') == 1 and not (dest / 'dnevni-proizvodi' / (op.identity(p9) + '.zip.part')).exists()
            print('PASS 9 prekinut prenos nastavljen')

            # 10. празан каталог
            r = run(from_date='2026-09-01', to_date='2026-09-10')
            assert r['status'] == 'no_products' and r['catalog_products'] == 0
            print('PASS 10 prazan katalog')

            # 11. цео оперативни период (backfill): нестанак из каталога се бележи, подаци остају
            kat.rows = [x for x in kat.rows if x[1]['Name'] != kasni['Name']]
            r = run('backfill')
            assert r['counts'].get('nestalo_iz_kataloga') == 1 and (dest / 'dnevni-proizvodi' / (op.identity(kasni) + '.zip')).is_file()
            print('PASS 11 backfill ceo period; nestanak iz kataloga zabelezen, podaci sacuvani')

            # 12. враћање базе из резерве
            dan = datetime.now(timezone.utc).strftime('%Y%m%d')
            assert (dest / 'backup' / f'ledger-{dan}.sqlite').is_file()
            (dest / 'baza/ledger.sqlite').write_bytes(b'ostecena baza')
            try:
                run(); raise AssertionError('ostecena baza mora da zaustavi rad')
            except RuntimeError:
                pass
            r = run(vrati=dan)
            assert r['status'] == 'success' and r['counts'].get('vec_sacuvano', 0) >= 8
            print('PASS 12 ostecena baza zaustavlja rad; vracanje iz rezerve')
            dodatni(td, dest, kat, s3, run)
        finally:
            os.chdir(cwd)
    print('SVI TESTOVI PROSLI')


def dodatni(td, dest, kat, s3, run):
    from datetime import date, timedelta
    import istorija, dijagnostika, izvodi
    danas = datetime.now(timezone.utc).date()

    # 13. сезона и провера уназад: daily = последњих 30 дана за FSC/GFSC, SP од почетка рада
    pozivi = []
    def spijun(start, end, kinds=('FSC', 'GFSC', 'SP')):
        pozivi.append((str(start), tuple(kinds)))
        return kat(start, end, kinds)
    sp = proizvod('SP', '2026-09-01'); kat.rows.append(('SP', sp)); s3.dodaj('SP', sp, 20)
    r = op.rad('daily', ULAZI, dest, katalog_fn=spijun, s3f=lambda: s3)
    od = str(max(op.OPERATIVNI_POCETAK, danas - timedelta(days=30)))
    assert ((od, ('FSC', 'GFSC')) in pozivi) and (('2026-09-01', ('SP',)) in pozivi), pozivi
    assert r['counts'].get('novi_rasteri') == 1 and r['sezona'] == izvodi.sez(danas), r
    db = sqlite3.connect(dest / 'baza/ledger.sqlite')
    assert db.execute('SELECT stanje, sezona FROM proizvodi WHERE naziv=?', (sp['Name'],)).fetchone() == ('bez_analize', '2026/2027')
    db.close()
    print('PASS 13 sezona, provera poslednjih 30 dana, godisnji SP ukljucen automatski')

    # 14. JSON интерфејс и атлас
    j = lambda n: json.loads((dest / 'javno' / n).read_text())
    for n in ('api-aktuelno.json', 'api-atlas.json', 'api-klimatologija.json', 'api-studija.json', 'api-turizam.json',
              'api-kamere.json', 'api-parcele.json', 'api-laboratorija.json', 'api-dijagnostika.json', 'atlas-2026-2027.json'):
        assert j(n)['schema_version'] == 1, n
    ak = j('api-aktuelno.json')
    g = ak['najnovije']['GFSC']
    assert g['pravila']['raw']['starost_dana']['medijana'] >= 0 and 'klasa_dana' in g['pravila']['raw']
    assert g['pravila']['raw']['snow_ha_ekvivalentno'] <= g['pravila']['raw']['valid_ha']
    at = j('atlas-2026-2027.json')['datumi']
    sl = at['2026-12-01']['FSC'][0]['atlas']['qa1']
    (s_, w_), (n_, e_) = sl['granice']
    assert 44.0 < s_ < n_ < 44.3 and 20.0 < w_ < e_ < 20.4, sl
    from PIL import Image
    im = Image.open(dest / 'javno' / sl['png'])
    assert im.mode == 'RGBA' and im.size[0] > 100
    nula = at['2026-12-02']['FSC'][0]['pravila']['raw']
    assert nula['klasa_dana'] == 'nema_pouzdanih_osmatranja' and nula['snow_pct_valid'] is None  # нема осматрања ≠ без снега
    assert '2026-12-04' not in at or 'GFSC' in at['2026-12-04']
    print('PASS 14 JSON interfejs (8 komponenti + dijagnostika), atlas u WGS84, nema osmatranja != bez snega')

    # 15. камере: само одобрене и само јавна поља
    kfg = td / 'konfig'; kfg.mkdir()
    (kfg / 'kamere.json').write_text(json.dumps({'povezano': False, 'kamere': [
        {'oznaka': 'K1', 'javni_naziv': 'Поглед ка врху', 'interni_naziv': 'TAJNO-IME', 'adresa': '10.0.0.5', 'odobreno': True},
        {'oznaka': 'K2', 'javni_naziv': 'Друга', 'odobreno': False}]}))
    import tempfile as _tf
    with _tf.TemporaryDirectory() as t2:
        t2 = Path(t2); (t2 / 'agg').mkdir()
        from ledger import Ledger
        led = Ledger(dest / 'baza/ledger.sqlite')
        izvodi.napravi(led, danas + timedelta(days=1), 'success', {'counts': {}}, t2 / 'agg', t2, konfig=kfg)
        led.close()
        txt = (t2 / 'agg/api-kamere.json').read_text()
        k = json.loads(txt)['kamere']
        assert len(k) == 1 and set(k[0]) == {'oznaka', 'javni_naziv', 'zona_opis', 'odobreno'} and 'TAJNO' not in txt and '10.0.0.5' not in txt
    print('PASS 15 kamere: interni nazivi i adrese se ne objavljuju')

    # 16. историјска архива: увоз без преузимања, јединствена база и поређење сезона
    arh = td / 'arhiva'; arh.mkdir()
    sz = arh / 'RAJAC-SNEG-2025.zip'
    hs3 = LazniS3(td / 's3h'); (td / 's3h').mkdir()
    man, ulazi = [], []
    with zipfile.ZipFile(sz, 'w') as z:
        for i, (k, dan) in enumerate((('FSC', '2025-12-03'), ('GFSC', '2025-12-03'), ('GFSC', '2026-01-10'))):
            p = proizvod(k, dan); hs3.dodaj(k, p, 40 + i)
            tmp = td / f'h{i}'; tmp.mkdir()
            root = op.preuzmi_i_iseci(hs3, k, p, tmp, ULAZI, op.granica(ULAZI), {'source_bytes': 0})
            m = json.loads((root / 'manifest.json').read_text())
            for s in m['slojevi']:
                put = f"{k}/{p['Name']}/{s['datoteka']}"
                z.write(root / s['datoteka'], put)
                man.append({**s, 'datoteka': put})
        z.writestr('manifest.jsonl', ''.join(json.dumps(x) + '\n' for x in man))
        z.write(ULAZI / 'granica_radna.geojson', 'granica_radna.geojson')
        z.writestr('USPESNO.json', json.dumps({'sezona': '2025/2026', 'proizvodi': 3, 'datoteke': len(man)}))
    n0 = s3.preuzimanja + hs3.preuzimanja
    izv = istorija.obradi_sezonu(sz, 2025, ULAZI, td / 'istorija')
    assert izv['obradjeno'] == 3 and not izv['greske'], izv
    os.environ['RAJAC_ISTORIJA_DIR'] = str(td / 'istorija')
    r = run('istorija')
    assert r['counts'].get('istorija_upisano') == 3, r['counts']
    r = run('istorija')
    assert r['counts'].get('istorija_vec_upisano') == 3 and s3.preuzimanja + hs3.preuzimanja == n0
    kl = j('api-klimatologija.json')
    assert kl['sezone'] == ['2025/2026', '2026/2027'] and (dest / 'javno/graf_poredjenje_sezona.png').is_file()
    assert '2025/2026' in [s['sezona'] for s in j('api-atlas.json')['sezone']]
    lab = j('api-laboratorija.json')['baza']
    assert lab['po_izvoru_aktivnih'].get('istorijski') == 3 and '2025/2026' in lab['po_sezoni_aktivnih']
    r = run('provera')
    assert r['status'] == 'success', r
    print('PASS 16 istorijska arhiva: uvoz bez preuzimanja, jedinstvena baza, poredjenje sezona, provera')

    # 17. дијагностика: неисправна статистика се открива
    s = {'area_ha': 1780.0, 'statistika': [{'pravilo': 'raw', 'valid_ha': 100.0, 'snow_ha': 150.0, 'snow_pct_valid': 150.0},
                                           {'pravilo': 'qa1', 'valid_ha': 0.0, 'snow_ha': None, 'snow_pct_valid': 12.0}]}
    e = dijagnostika.proveri_statistiku(s)
    assert {'raw:snow_ha', 'raw:snow_pct', 'qa1:snow_pct_bez_osmatranja'} <= set(e), e
    # стварни случај (GitHub 49628068557): осмотрена цела површина, разлика 1e-5 ha у покретном зарезу није грешка
    s_ok = {'area_ha': 1780.123456, 'statistika': [{'pravilo': 'raw', 'valid_ha': 1780.123456 + 9e-6, 'snow_ha': 1780.123456 + 9e-6, 'snow_pct_valid': 100.0000001}]}
    assert dijagnostika.proveri_statistiku(s_ok) == [], dijagnostika.proveri_statistiku(s_ok)
    d = j('api-dijagnostika.json')
    assert d['nivo'] in ('ok', 'upozorenje'), d
    print('PASS 17 dijagnostika: greske u statistici, stanje sistema')


if __name__ == '__main__':
    main()
