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

GRID = {'FSC': (20, 431960, 4891020, 700, 300), 'GFSC': (60, 431940, 4891020, 240, 100)}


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

            # 11. цео оперативни период (као daily): нестанак из каталога се бележи, подаци остају
            kat.rows = [x for x in kat.rows if x[1]['Name'] != kasni['Name']]
            r = run()
            assert r['counts'].get('nestalo_iz_kataloga') == 1 and (dest / 'dnevni-proizvodi' / (op.identity(kasni) + '.zip')).is_file()
            print('PASS 11 daily ceo period; nestanak iz kataloga zabelezen, podaci sacuvani')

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
        finally:
            os.chdir(cwd)
    print('SVI TESTOVI PROSLI')


if __name__ == '__main__':
    main()
