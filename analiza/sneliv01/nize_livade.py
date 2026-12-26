#!/usr/bin/env python3
"""Nize livade severno od postojecih 77 (Близанац Рајца, захтев управљача 26.12.2026).

Prozor EPSG:32634 10 m prosiren ka severu. Travnjak = CLMS HRL VLCC GRA = 1 svih godina 2017-2024.
Krpe travnjaka (jezgro posle erozije 1 piksel) >= MIN_CELLS. Visina: Copernicus DEM GLO-30 (javni AWS).
Po krpi i godini: medijana HR-VPP SOSD (dan u godini) na pikselima dobrog kvaliteta (QFLAG 7-10, nominalna godina),
ako je validno >= 50 % jezgra. Upisuje CSV i JSON sa poreklom. Nista drugo ne menja.
"""
import csv, hashlib, json, os, subprocess, sys, urllib.parse, urllib.request
from pathlib import Path
import numpy as np
from scipy import ndimage
import boto3
from osgeo import gdal, osr
gdal.UseExceptions()

src, out_csv, out_json = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
YEARS = range(2017, 2025)
KML = 'https://www.google.com/maps/d/u/0/kml?forcekml=1&mid=1_BVwNjOoX3syNvJMWNA6PlvKOoqpH_Y'
import re
kml = urllib.request.urlopen(urllib.request.Request(KML, headers={'User-Agent': 'Mozilla/5.0'}), timeout=120).read().decode('utf-8')
rings = []
for blk in re.findall(r'<coordinates>(.*?)</coordinates>', kml, re.S):
    pts = [tuple(map(float, t.split(',')[:2])) for t in blk.split() if ',' in t]
    if len(pts) >= 4: rings.append(pts)
_s = osr.SpatialReference(); _s.ImportFromEPSG(4326); _s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
_u = osr.SpatialReference(); _u.ImportFromEPSG(32634)
_t = osr.CoordinateTransformation(_s, _u)
rings_u = [[_t.TransformPoint(x, y)[:2] for x, y in r] for r in rings]
allx = [p[0] for r in rings_u for p in r]; ally = [p[1] for r in rings_u for p in r]
X0 = int(min(allx) // 10 * 10 - 200); X1 = int(max(allx) // 10 * 10 + 210)
Y0 = int(min(ally) // 10 * 10 - 200); Y1 = int(max(ally) // 10 * 10 + 210)
X0 -= (X0 - 399960) % 10; Y1 += (4900020 - Y1) % 10
W, H = (X1 - X0) // 10, (Y1 - Y0) // 10
MIN_CELLS = 60
s3 = boto3.client('s3', endpoint_url='https://eodata.dataspace.copernicus.eu',
                  aws_access_key_id=os.environ['CDSE_ACCESS_KEY'].strip(),
                  aws_secret_access_key=os.environ['CDSE_SECRET_KEY'].strip(), region_name='default')

def odata(f):
    url = 'https://catalogue.dataspace.copernicus.eu/odata/v1/Products?' + urllib.parse.urlencode({'$filter': f, '$top': '20'})
    with urllib.request.urlopen(url, timeout=120) as r:
        return json.load(r).get('value', [])

def sha(p):
    return hashlib.sha256(open(p, 'rb').read()).hexdigest()

def window(path, alg='near'):
    d = gdal.Warp('/vsimem/w.tif', str(path), dstSRS='EPSG:32634', outputBounds=(X0, Y0, X1, Y1),
                  xRes=10, yRes=10, resampleAlg=alg, format='GTiff')
    b = d.GetRasterBand(1); a = b.ReadAsArray(); nd = b.GetNoDataValue(); d = None
    gdal.Unlink('/vsimem/w.tif')
    return a, nd

prov = {'window_32634': [X0, Y0, X1, Y1], 'min_core_cells_10m': MIN_CELLS, 'gra': {}, 'vpp': {},
        'granica': {'izvor': KML, 'prstenova': len(rings), 'sha256': hashlib.sha256(kml.encode()).hexdigest()}}
from osgeo import ogr
_ds = gdal.GetDriverByName('MEM').Create('', W, H, 1, gdal.GDT_Byte)
_ds.SetGeoTransform((X0, 10, 0, Y1, 0, -10)); _ds.SetProjection(_u.ExportToWkt())
_m = ogr.GetDriverByName('Memory').CreateDataSource('g'); _l = _m.CreateLayer('g', _u)
for r in rings_u:
    ring = ogr.Geometry(ogr.wkbLinearRing)
    for x, y in r: ring.AddPoint_2D(x, y)
    ring.CloseRings(); poly = ogr.Geometry(ogr.wkbPolygon); poly.AddGeometry(ring)
    f = ogr.Feature(_l.GetLayerDefn()); f.SetGeometry(poly); _l.CreateFeature(f)
gdal.RasterizeLayer(_ds, [1], _l, burn_values=[1])
PIO = _ds.ReadAsArray() == 1
print('window', X0, Y0, X1, Y1, 'pio cells', int(PIO.sum()), flush=True)

# 1) travnjak svih godina
grass = np.ones((H, W), bool)
for y in YEARS:
    prods = odata(f"startswith(Name,'CLMS_HRLVLCC_GRA_S{y}_R10m_E51N23')")
    p = sorted(prods, key=lambda q: q['Name'])[-1]
    base = p['S3Path'].lstrip('/').removeprefix('eodata/')
    key = sorted(o['Key'] for o in s3.list_objects_v2(Bucket='eodata', Prefix=base).get('Contents', []) if o['Key'].lower().endswith('.tif'))[0]
    local = f'/tmp/gra_{y}.tif'; s3.download_file('eodata', key, local)
    prov['gra'][y] = {'product': p['Name'], 'key': key, 'sha256': sha(local)}
    a, _ = window(local); os.remove(local)
    grass &= (a == 1)
    print('GRA', y, int((a == 1).sum()), flush=True)

# 2) visina
dem_url = '/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N44_00_E020_00_DEM/Copernicus_DSM_COG_10_N44_00_E020_00_DEM.tif'
dem, _ = window(dem_url, 'bilinear')
prov['dem'] = {'source': 'Copernicus DEM GLO-30 (AWS Open Data)', 'tile': 'N44_00_E020_00', 'resample': 'bilinear 10 m'}

# 3) krpe
core = ndimage.binary_erosion(grass, iterations=1) & PIO
lab, nlab = ndimage.label(core)
sizes = np.bincount(lab.ravel())
keep = [i for i in range(1, nlab + 1) if sizes[i] >= MIN_CELLS]
print('patches', nlab, 'kept', len(keep), flush=True)

# 4) SOSD po godini
manifest = src / 'sosd-qflag-T34TDP-stac.json'
items = {int(x['time'][:4]): x for x in json.loads(manifest.read_text())['items']}
yearly = {}
for y in YEARS:
    d = Path(f'/tmp/vpp{y}'); d.mkdir(exist_ok=True)
    r = subprocess.run([sys.executable, 'analiza/sneliv01/preuzmi_vpp.py', str(manifest), str(y), str(d), f'/tmp/vpp{y}.json'],
                       capture_output=True, text=True)
    if r.returncode:
        prov['vpp'][y] = {'error': r.stdout[-400:] + r.stderr[-400:]}; continue
    diag = json.loads(Path(f'/tmp/vpp{y}.json').read_text())
    prov['vpp'][y] = {k: {'key': v['key'], 'sha256': v['sha256']} for k, v in diag['files'].items()}
    enc, nd = window(d / diag['files']['SOSD']['saved_as'])
    q, qnd = window(d / diag['files']['QFLAG']['saved_as'])
    for f in d.iterdir(): f.unlink()
    enc = enc.astype(np.int32)
    day, yy = enc % 1000, enc // 1000
    ok = (yy == y % 100) & (day >= 1) & (day <= 366) & (q >= 7) & (q <= 10)
    if nd is not None: ok &= enc != nd
    med = {}
    for i in keep:
        m = (lab == i)
        v = day[m & ok]
        if v.size >= 0.5 * sizes[i]:
            med[i] = float(np.median(v))
    yearly[y] = med
    print('VPP', y, len(med), flush=True)

# 5) zapis
s = osr.SpatialReference(); s.ImportFromEPSG(32634)
t = osr.SpatialReference(); t.ImportFromEPSG(4326); t.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
tr = osr.CoordinateTransformation(s, t)
rows = []
for i in keep:
    rr, cc = np.nonzero(lab == i)
    x = X0 + (cc.mean() + 0.5) * 10; yv = Y1 - (rr.mean() + 0.5) * 10
    lon, lat, _ = tr.TransformPoint(x, yv)
    e = dem[rr, cc]
    g = {y: yearly.get(y, {}).get(i) for y in YEARS}
    vals = [v for v in g.values() if v is not None]
    row = {'patch': int(i), 'x': round(x, 1), 'y': round(yv, 1), 'lat': round(lat, 6), 'lon': round(lon, 6),
           'cells': int(sizes[i]), 'elev': round(float(e.mean()), 1), 'elev_min': round(float(e.min()), 1),
           'elev_max': round(float(e.max()), 1)}
    for y in YEARS:
        row[f'g{y}'] = None if g[y] is None else round(g[y], 1)
    row['green'] = round(float(np.mean(vals)), 2) if vals else None
    row['n'] = len(vals)
    rows.append(row)
rows.sort(key=lambda r: r['elev'])
with open(out_csv, 'w', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
json.dump(prov, open(out_json, 'w'), ensure_ascii=False, indent=1)
print('rows', len(rows))
json.dump({'prstenovi_lonlat': rings}, open(out_json.with_name('granica-pio.json'), 'w'))
