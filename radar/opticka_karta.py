"""Карта снега ПИО „Рајац“ из оптичког снимка Sentinel-2 L2A (20 m) за дан када Copernicus нема готову FSC карту.

Метод: рефлектанса BOA из L2A (померај 1000, размера 10000), NDSI = (B03 - B11) / (B03 + B11).
Снег: NDSI > 0,4 и B03 > 0,10, или SCL класа 11 (снег). Облак и сенка: SCL 3, 8, 9, 10. Без података: SCL 0, 1.
Вода: SCL 6. Остало: без снега. Тачни удели пиксела у радној граници ПИО (1.768,23 ha).
Испод крошњи шуме оптички снимак снег често не види, па је површина снега доња процена.
"""
import argparse, hashlib, json, math, re, sys, tempfile
from pathlib import Path
import requests
sys.path.insert(0, str(Path(__file__).resolve().parent))
from radar_tok import granica_utm, s3_klijent, require, ODATA, AOI, POVRSINA_HA

KLASE = {1: 'Снег', 2: 'Без снега', 3: 'Облак или сенка облака', 4: 'Вода', 5: 'Без података'}
BOJE = {1: (74, 163, 223), 2: (174, 145, 99), 3: (187, 194, 199), 4: (47, 89, 120), 5: (225, 230, 235)}
METOD = 'rajac-opticki-ndsi-v1 (NDSI > 0,4 и B03 > 0,10 или SCL 11; Sentinel-2 L2A, 20 m)'
NAPOMENE = ['Карта је израђена у Снежној лабораторији из оптичког снимка Sentinel-2, јер Copernicus за овај дан нема готову карту снега.',
            'Испод крошњи шуме снег се са сателита често не види, па је површина снега доња процена.',
            'Облак и „без података“ нису доказ да снега нема.',
            'Карта показује распрострањеност, не висину снега нити проходност стаза.']


def proizvod(dan, ploca='T34TDP'):
    f = ("Collection/Name eq 'SENTINEL-2' and contains(Name,'MSIL2A') and contains(Name,'_%s_') and "
         "ContentDate/Start ge %sT00:00:00.000Z and ContentDate/Start lt %sT23:59:59.999Z and "
         "OData.CSC.Intersects(area=geography'SRID=4326;%s')") % (ploca, dan, dan, AOI)
    r = requests.get(ODATA, params={'$filter': f, '$top': 20, '$expand': 'Attributes'}, timeout=120)
    r.raise_for_status()
    v = [p for p in r.json()['value'] if p['Name'].endswith('.SAFE') and 'COG' not in p['Name']] or r.json()['value']
    require(v, 'Nema L2A snimka za ' + dan)
    v.sort(key=lambda p: p['Name'])
    return v[-1]


def preuzmi(s3, p, td):
    pref = p['S3Path'].removeprefix('s3://').lstrip('/').removeprefix('eodata/').rstrip('/') + '/'
    require(pref.startswith('Sentinel-2/MSI/L2A'), 'Neocekivana S3 putanja')
    kljucevi = []
    tok = None
    while True:
        kw = {'Bucket': 'eodata', 'Prefix': pref + 'GRANULE/'}
        if tok: kw['ContinuationToken'] = tok
        o = s3.list_objects_v2(**kw)
        kljucevi += [x['Key'] for x in o.get('Contents', [])]
        if not o.get('IsTruncated'): break
        tok = o['NextContinuationToken']
    out = {}
    for b in ('B02', 'B03', 'B04', 'B11', 'SCL'):
        k = [x for x in kljucevi if re.search(r'/R20m/.*_%s_20m\.(jp2|tif)$' % b, x)]
        require(len(k) == 1, 'Nije nadjen sloj ' + b)
        out[b] = Path(td) / (b + Path(k[0]).suffix)
        s3.download_file('eodata', k[0], str(out[b]))
    return out


def analiziraj(f, g):
    import numpy as np, rasterio
    from rasterio.features import rasterize
    from rasterio.windows import Window, from_bounds
    from shapely.geometry import box
    with rasterio.open(f['SCL']) as d:
        require(d.crs.to_epsg() == 32634 and (d.transform.a, d.transform.e) == (20, -20), 'Ocekivana mreza 20 m EPSG:32634')
        w = from_bounds(*g.bounds, transform=d.transform)
        c, r = math.floor(w.col_off), math.floor(w.row_off)
        w = Window(c, r, math.ceil(w.col_off + w.width) - c, math.ceil(w.row_off + w.height) - r)
        require(c >= 0 and r >= 0 and c + w.width <= d.width and r + w.height <= d.height, 'Snimak ne pokriva PIO')
        scl = d.read(1, window=w)
        t = d.window_transform(w)
        mreza = (d.transform, d.shape)
    b = {}
    for k in ('B02', 'B03', 'B04', 'B11'):
        with rasterio.open(f[k]) as d:
            require((d.transform, d.shape) == mreza, 'Slojevi nisu na istoj mrezi')
            dn = d.read(1, window=w).astype('float64')
            b[k] = np.where(dn == 0, np.nan, (dn - 1000.0) / 10000.0)
    sve = rasterize([(g, 1)], out_shape=scl.shape, transform=t, all_touched=True).astype(bool)
    centar = rasterize([(g.buffer(-30), 1)], out_shape=scl.shape, transform=t, all_touched=True).astype(bool) if not g.buffer(-30).is_empty else np.zeros_like(sve)
    tez = np.zeros(scl.shape)
    tez[centar] = 400.0
    for rr, cc in zip(*np.where(sve & ~centar)):
        x, y = t * (int(cc), int(rr))
        tez[rr, cc] = g.intersection(box(x, y - 20, x + 20, y)).area
    require(abs(tez.sum() - g.area) < 1.0, 'Nepotpun presek sa granicom')
    u = tez > 0
    with np.errstate(invalid='ignore', divide='ignore'):
        ndsi = (b['B03'] - b['B11']) / (b['B03'] + b['B11'])
    kl = np.full(scl.shape, 2, 'uint8')
    kl[(ndsi > 0.4) & (b['B03'] > 0.10)] = 1
    kl[scl == 11] = 1
    kl[scl == 6] = 4
    kl[np.isin(scl, [3, 8, 9, 10])] = 3
    kl[np.isin(scl, [0, 1]) | np.isnan(b['B03']) | np.isnan(b['B11'])] = 5
    ha = lambda m: float(tez[u & m].sum() / 1e4)
    pct = lambda m: float(100 * tez[u & m].sum() / tez.sum())
    vidljivo = np.isin(kl, [1, 2, 4])
    rez = {'snow_ha': ha(kl == 1), 'snow_pct_vidljivog': float(100 * ha(kl == 1) / ha(vidljivo)) if ha(vidljivo) > 0 else None,
           'cloud_pct': pct(kl == 3), 'nodata_pct': pct(kl == 5), 'visible_pct': pct(vidljivo),
           'classes': [{'code': k, 'label': v, 'ha': ha(kl == k)} for k, v in KLASE.items() if ha(kl == k) > 0]}
    rgba = np.zeros((*scl.shape, 4), 'uint8')
    for k, col in BOJE.items():
        rgba[u & (kl == k)] = (*col, 255)
    rgb = np.stack([b['B04'], b['B03'], b['B02']], -1)
    rgb = np.clip(np.nan_to_num(rgb) / 0.35, 0, 1) ** (1 / 1.6)
    prava = np.zeros((*scl.shape, 4), 'uint8')
    prava[..., :3] = (rgb * 255).astype('uint8')
    prava[..., 3] = np.where(u, 255, 60)
    return rez, rgba, prava


def main():
    from PIL import Image
    ap = argparse.ArgumentParser()
    ap.add_argument('--granica', required=True); ap.add_argument('--izlaz', required=True)
    ap.add_argument('--datumi', nargs='+', required=True); ap.add_argument('--server', action='store_true')
    a = ap.parse_args()
    iz = Path(a.izlaz); iz.mkdir(parents=True, exist_ok=True)
    g = granica_utm(a.granica); s3 = s3_klijent(); redovi = []
    for dan in a.datumi:
        p = proizvod(dan)
        with tempfile.TemporaryDirectory() as td:
            f = preuzmi(s3, p, td)
            rez, rgba, prava = analiziraj(f, g)
            izvor = {k: hashlib.sha256(v.read_bytes()).hexdigest() for k, v in f.items()}
        kljuc = 'opticka-S2-' + dan + '-' + hashlib.sha256(p['Name'].encode()).hexdigest()[:12]
        Image.fromarray(rgba).save(iz / (kljuc + '.png'), format='PNG', optimize=True)
        Image.fromarray(prava).save(iz / (kljuc + '-rgb.png'), format='PNG', optimize=True)
        at = {x['Name']: x.get('Value') for x in p.get('Attributes', [])}
        rez.update(date=dan, time=p['ContentDate']['Start'], kind='S2-NDSI', product=p['Name'].removesuffix('.SAFE'),
                   tile_cloud_pct=at.get('cloudCover'), image=kljuc + '.png', image_rgb=kljuc + '-rgb.png', source_sha256=izvor)
        redovi.append(rez)
        print(dan, p['Name'][:60], json.dumps({k: rez[k] for k in ('snow_ha', 'snow_pct_vidljivog', 'cloud_pct', 'nodata_pct', 'visible_pct')}), rez['classes'])
    redovi.sort(key=lambda r: r['date'], reverse=True)
    kat = {'status': 'observations', 'shema': 'rajac-opticki.v1', 'metod': METOD, 'izvor': 'Copernicus Sentinel-2 L2A (Copernicus Data Space)',
           'povrsina_ha': POVRSINA_HA, 'rows': redovi, 'napomene': NAPOMENE}
    (iz / 'opticka-katalog.json').write_text(json.dumps(kat, ensure_ascii=False, indent=1, allow_nan=False), encoding='utf-8')
    if a.server:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'operativni'))
        from odrediste import iz_okruzenja
        with iz_okruzenja() as o:
            for png in sorted(iz.glob('opticka-S2-*.png')):
                o.upload('javno', png)
            o.replace('javno', iz / 'opticka-katalog.json')
        print('Poslato na server')


if __name__ == '__main__':
    main()
