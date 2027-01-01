"""Радарски снег ПИО „Рајац“: CLMS HR-WSI Wet/Dry Snow (WDS, Sentinel-1 + оптика), 60 m, плочица T34TDP.

Ток: попис каталога (OData) -> преузимање слојева SSC и SSC-QA (S3, само две мале датотеке по снимку)
-> тачни удели пиксела у радној граници ПИО (1.768,23 ha) -> класе у хектарима -> PNG карта
-> radar-katalog.json. Ништа се не закључује испод маски: облак, шума, радарска маска и „без података“
нису „без снега“. Сирови растери се не објављују.

Покретање:
  python radar/radar_tok.py --granica ulazi/granica_radna.geojson --izlaz radar-izlaz [--od 2026-09-01] [--server]
"""
import argparse, hashlib, json, math, os, re, sys, tempfile
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse

ODATA = 'https://catalogue.dataspace.copernicus.eu/odata/v1/Products'
SKUP = 'clms_wsi_wet-dry-snow_europe_utm_60m_daily_v2'
VERZIJA = '_V200'
AOI = 'POLYGON((20.10 44.04,20.35 44.04,20.35 44.24,20.10 44.24,20.10 44.04))'
POVRSINA_HA = 1768.23
METOD = 'rajac-radar-wds-v1 (kodovi klasa provereni na proizvodima V200, 1.1.2027)'
KLASE = {110: 'Влажан снег', 115: 'Сув снег (комбиновано са оптичким осматрањем)', 120: 'Без снега или местимичан снег',
         200: 'Радарска геометријска маска', 205: 'Облак или сенка облака', 210: 'Вода', 220: 'Шума', 230: 'Насеље',
         255: 'Без података'}
QA = {0, 1, 2, 3, 250, 255}
BOJE = {110: (21, 125, 199), 115: (182, 225, 249), 120: (174, 145, 99), 200: (101, 87, 113), 205: (187, 194, 199),
        210: (47, 89, 120), 220: (59, 108, 71), 230: (117, 105, 94), 255: (225, 230, 235)}
NAPOMENE = ['Влажан снег (110) радар препознаје поуздано; сув снег (115) долази из комбинације са оптичким снимком.',
            'Облак, шума, радарска маска и „без података“ нису доказ да снега нема.',
            'QA 0–1 односи се на откривен влажан снег.',
            'Карта показује распрострањеност, не висину снега нити проходност стаза.']


def require(c, msg):
    if not c:
        raise RuntimeError(msg)


def tajna(k):
    v = os.environ.get(k, '').strip()
    require(bool(v) and not any(c.isspace() for c in v), 'Nedostaje ' + k)
    return v


def katalog(od, do):
    import requests
    q = ("Attributes/OData.CSC.StringAttribute/any(a:a/Name eq 'datasetIdentifier' and a/OData.CSC.StringAttribute/Value eq '"
         + SKUP + f"') and OData.CSC.Intersects(area=geography'SRID=4326;{AOI}') and "
         f"ContentDate/Start ge {od}T00:00:00.000Z and ContentDate/Start lt {do}T00:00:00.000Z")
    params = {'$filter': q, '$count': 'true', '$top': 200, '$orderby': 'ContentDate/Start asc'}
    nxt, vidjeno, redovi, broj = ODATA, set(), {}, None
    while nxt:
        require(urlparse(nxt).hostname == urlparse(ODATA).hostname and nxt not in vidjeno, 'Neispravna paginacija')
        vidjeno.add(nxt)
        r = requests.get(nxt, params=params, timeout=120)
        r.raise_for_status()
        d = r.json()
        broj = d.get('@odata.count') if broj is None else broj
        for p in d.get('value', []):
            redovi[p['Id']] = p
        nxt = urljoin(ODATA, d['@odata.nextLink']) if d.get('@odata.nextLink') else None
        params = None
    require(broj is None or len(redovi) == int(broj), 'Nepotpun katalog')
    out = [p for p in redovi.values() if '_T34TDP_' in p.get('Name', '') and p['Name'].endswith(VERZIJA)]
    for p in out:
        require(re.fullmatch(r'CLMS_WSI_WDS_060m_T34TDP_\d{8}T\d{6}_S1[A-D]_V200', p['Name']) is not None, 'Neocekivan naziv ' + p['Name'])
    return sorted(out, key=lambda p: (p['ContentDate']['Start'], p['Name']))


def s3_klijent():
    import boto3
    from botocore.config import Config
    return boto3.client('s3', endpoint_url='https://eodata.dataspace.copernicus.eu', aws_access_key_id=tajna('CDSE_ACCESS_KEY'),
                        aws_secret_access_key=tajna('CDSE_SECRET_KEY'), region_name='default',
                        config=Config(signature_version='s3v4', s3={'addressing_style': 'path'}, connect_timeout=30,
                                      read_timeout=120, retries={'max_attempts': 4, 'mode': 'standard'}))


def preuzmi(s3, p, tmp):
    ime = p['Name']
    pref = p['S3Path'].removeprefix('s3://').lstrip('/').removeprefix('eodata/').rstrip('/')
    require(pref.startswith('CLMS/') and pref.endswith('/' + ime), 'Neocekivana S3 putanja')
    out = {}
    for sloj in ('SSC.tif', 'SSC-QA.tif'):
        k = pref + '/' + ime + '_' + sloj
        require(s3.head_object(Bucket='eodata', Key=k)['ContentLength'] < 50_000_000, 'Prevelik sloj')
        out[sloj] = Path(tmp) / sloj
        s3.download_file('eodata', k, str(out[sloj]))
    return out


def granica_utm(putanja):
    from shapely.geometry import shape
    from shapely.ops import unary_union
    from shapely import transform as _t
    from pyproj import Transformer
    d = json.loads(Path(putanja).read_text(encoding='utf-8'))
    feats = d['features'] if d.get('type') == 'FeatureCollection' else [d]
    tr = Transformer.from_crs(4326, 32634, always_xy=True)
    g = _t(unary_union([shape(f['geometry']) for f in feats]), lambda xy: __import__('numpy').column_stack(tr.transform(xy[:, 0], xy[:, 1])))
    require(g.is_valid and abs(g.area / 1e4 - POVRSINA_HA) < 0.05, 'Granica ne odgovara potvrdjenoj povrsini')
    return g


def analiziraj(ssc, qa, g):
    import numpy as np
    import rasterio
    from rasterio.features import rasterize
    from rasterio.windows import Window, from_bounds
    from shapely.geometry import box
    with rasterio.open(ssc) as d, rasterio.open(qa) as qd:
        require(d.count == 1 and d.crs is not None and d.crs.to_epsg() == 32634, 'Ocekivan EPSG:32634')
        require((d.transform.a, d.transform.e, d.transform.b, d.transform.d) == (60, -60, 0, 0), 'Ocekivana mreza 60 m')
        require((d.shape, d.transform, d.crs) == (qd.shape, qd.transform, qd.crs), 'SSC i QA nisu na istoj mrezi')
        w = from_bounds(*g.bounds, transform=d.transform)
        c, r = math.floor(w.col_off), math.floor(w.row_off)
        w = Window(c, r, math.ceil(w.col_off + w.width) - c, math.ceil(w.row_off + w.height) - r)
        require(c >= 0 and r >= 0 and c + w.width <= d.width and r + w.height <= d.height, 'Snimak ne pokriva PIO')
        a = d.read(1, window=w, masked=True).filled(255)
        q = qd.read(1, window=w, masked=True).filled(255)
        t = d.window_transform(w)
    unutra = rasterize([(g, 1)], out_shape=a.shape, transform=t, all_touched=True).astype(bool)
    tez = np.zeros(a.shape)
    for rr, cc in zip(*np.where(unutra)):
        x, y = t * (int(cc), int(rr))
        tez[rr, cc] = g.intersection(box(x, y - 60, x + 60, y)).area
    require(abs(tez.sum() - g.area) < 0.5, 'Nepotpun presek sa granicom')
    u = tez > 0
    nepoznato = sorted(set(np.unique(a[u]).tolist()) - set(KLASE))
    require(not nepoznato, 'Nepoznat kod klase ' + str(nepoznato) + '; proveriti PUM nove verzije')
    require(set(np.unique(q[u]).tolist()) <= QA, 'Nepoznat QA kod')
    ukupno = tez.sum()
    ha = lambda m: float(tez[u & m].sum() / 1e4)
    pct = lambda m: float(100 * tez[u & m].sum() / ukupno)
    klas = np.isin(a, [110, 115, 120])
    vlazan = a == 110
    ima = bool((u & klas).any())
    rez = {'classified_pct': pct(klas), 'wet_ha': ha(vlazan) if ima else None,
           'wet_qa01_ha': ha(vlazan & np.isin(q, [0, 1])) if ima else None,
           'dry_ha': ha(a == 115) if ima else None, 'cloud_pct': pct(a == 205), 'nodata_pct': pct(a == 255),
           'classes': [{'code': k, 'label': v, 'ha': ha(a == k)} for k, v in KLASE.items() if ha(a == k) > 0]}
    rgba = np.zeros((*a.shape, 4), 'uint8')
    for k, col in BOJE.items():
        rgba[u & (a == k)] = (*col, 255)
    return rez, rgba


def obradi(od, do, granica, izlaz, s3=None, katalog_fn=katalog):
    from PIL import Image
    izlaz = Path(izlaz)
    izlaz.mkdir(parents=True, exist_ok=True)
    g = granica_utm(granica)
    s3 = s3 or s3_klijent()
    redovi, bez, odbijeno = [], [], []
    for p in katalog_fn(od, do):
        with tempfile.TemporaryDirectory() as td:
            f = preuzmi(s3, p, td)
            try:
                rez, rgba = analiziraj(f['SSC.tif'], f['SSC-QA.tif'], g)
            except RuntimeError as e:
                odbijeno.append({'product': p['Name'], 'razlog': str(e)[:200]})
                continue
            izvor = {k: hashlib.sha256(v.read_bytes()).hexdigest() for k, v in f.items()}
        dan = p['ContentDate']['Start'][:10]
        if rez['nodata_pct'] >= 99.9:
            bez.append({'date': dan, 'product': p['Name']})
            continue
        kljuc = 'radar-WDS-' + dan + '-' + hashlib.sha256((p['Name'] + p['ModificationDate']).encode()).hexdigest()[:12]
        Image.fromarray(rgba).save(izlaz / (kljuc + '.png'), format='PNG', optimize=True)
        rez.update(date=dan, time=p['ContentDate']['Start'], kind='WDS', product=p['Name'], modified=p['ModificationDate'],
                   image=kljuc + '.png', source_sha256=izvor)
        redovi.append(rez)
    redovi.sort(key=lambda r: (r['date'], r['time']), reverse=True)
    kat = {'status': 'observations' if redovi else 'no_observations', 'shema': 'rajac-radar.v1', 'metod': METOD,
           'izvor': 'Copernicus Land Monitoring Service, HR-WSI Wet/Dry Snow ' + SKUP, 'period': [od, do],
           'povrsina_ha': POVRSINA_HA, 'rows': redovi, 'bez_pokrivenosti': bez, 'odbijeno': odbijeno, 'napomene': NAPOMENE}
    (izlaz / 'radar-katalog.json').write_text(json.dumps(kat, ensure_ascii=False, indent=1, allow_nan=False), encoding='utf-8')
    return kat


def na_server(izlaz):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'operativni'))
    from odrediste import iz_okruzenja
    izlaz = Path(izlaz)
    with iz_okruzenja() as o:
        for png in sorted(izlaz.glob('radar-WDS-*.png')):
            o.upload('javno', png)
        o.replace('javno', izlaz / 'radar-katalog.json')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--granica', required=True)
    ap.add_argument('--izlaz', required=True)
    ap.add_argument('--od', default='2026-09-01')
    ap.add_argument('--do', default=(date.today() + timedelta(days=1)).isoformat())
    ap.add_argument('--server', action='store_true')
    a = ap.parse_args()
    kat = obradi(a.od, a.do, a.granica, a.izlaz)
    print(json.dumps({'snimaka': len(kat['rows']), 'bez_pokrivenosti': len(kat['bez_pokrivenosti']), 'odbijeno': kat['odbijeno'],
                      'poslednji': kat['rows'][0]['date'] if kat['rows'] else None}, ensure_ascii=False))
    for r in kat['rows']:
        print(r['date'], r['product'][-22:], 'klas %.1f%%' % r['classified_pct'], 'vlazan', r['wet_ha'], 'suv', r['dry_ha'],
              'oblak %.1f%%' % r['cloud_pct'])
    if a.server:
        na_server(a.izlaz)
        print('Poslato na server: javno/radar-katalog.json i', len(kat['rows']), 'karata')


if __name__ == '__main__':
    main()
