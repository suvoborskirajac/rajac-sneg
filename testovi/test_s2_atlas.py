"""Проба s2_atlas без мреже: лажни метео сервис и лажни Copernicus каталог."""
import io, json, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'operativni'))
import numpy as np
from PIL import Image
import s2_atlas
from odrediste import LokalnoOdrediste

img = np.zeros((389, 1047, 4), 'uint8')
img[150:250, 400:700] = [255, 255, 255, 217]
b = io.BytesIO(); Image.fromarray(img, 'RGBA').save(b, 'PNG'); PNG = b.getvalue()
NIZ = {'ok': True, 'povrsina_ha': 1769, 'dani': [
    {'datum': '2026-12-16', 'vedro': 0.92, 'sneg': 0.41}, {'datum': '2026-12-10', 'vedro': 0.3, 'sneg': 0.5},
    {'datum': '2026-12-05', 'vedro': 0.8, 'sneg': 0.0}]}
FOOT = {'type': 'Polygon', 'coordinates': [[[19.9, 43.9], [20.6, 43.9], [20.6, 44.4], [19.9, 44.4], [19.9, 43.9]]]}

def get(url, **k):
    if '?niz=1' in url: return 200, json.dumps(NIZ).encode()
    if 'slika=' in url: return 200, PNG
    if 'odata' in url:
        d = '20261216' if '2026-12-16' in url else '20261205'
        return 200, json.dumps({'value': [
            {'Name': f'S2B_MSIL2A_{d}T094339_N0511_R036_T34TDQ_{d}T113211.SAFE', 'ContentDate': {'Start': f'{d[:4]}-{d[4:6]}-{d[6:]}T09:43:39.024Z'}, 'GeoFootprint': FOOT},
            {'Name': f'S2B_MSIL2A_{d}T094339_N0500_R036_T34TDQ_{d}T100000.SAFE', 'ContentDate': {'Start': f'{d[:4]}-{d[4:6]}-{d[6:]}T09:43:39.024Z'}, 'GeoFootprint': FOOT}]}).encode()
    raise AssertionError(url)

t = Path(tempfile.mkdtemp())
for f in ('javno', 'atlas', 'dnevni-proizvodi', 'rezultati-ulaz', 'baza', 'backup', 'logovi', 'istorijska-arhiva'):
    (t / f).mkdir()
izv = s2_atlas.run(LokalnoOdrediste(t), get=get, rad=t / 'rad')
assert [x['datum'] for x in izv['dodato']] == ['2026-12-16', '2026-12-05'], izv
kat = json.loads((t / 'javno' / 's2-katalog.json').read_text())
e = kat['entries'][0]
assert e['id'] == 'S2B_MSIL2A_20261216T094339_N0511_R036_T34TDQ_20261216T113211', e['id']
assert all(s2_atlas.valjana_stavka(x) for x in kat['entries'])
assert (t / 'javno' / ('s2-' + e['revision_sha256'] + '.png')).exists()
import rasterio
with rasterio.open(t / 'atlas' / e['maska']['datoteka']) as ds:
    m = ds.read(1); assert ds.crs.to_epsg() == 4326 and set(np.unique(m)) <= {0, 1, 255}
    assert (m == 1).sum() == e['maska']['snezni_pikseli'] > 0
izv2 = s2_atlas.run(LokalnoOdrediste(t), get=get, rad=t / 'rad2')
assert izv2['dodato'] == [] and izv2['ukupno_u_katalogu'] == 2
print('PASS s2_atlas: katalog', len(kat['entries']), 'stavke, maska', e['maska']['snezni_pikseli'], 'snezna piksela, ponovno pokretanje ne prepisuje')
shutil.rmtree(t)
