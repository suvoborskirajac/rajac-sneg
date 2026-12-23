#!/usr/bin/env python3
"""Udeo travnjaka (CLMS HRL VLCC GRA, 10 m, godisnji) po kandidatskoj livadi, 2017-2024.

Preuzima GRA plocicu E51N23 sa CDSE (postojeci nalog), iseca je na mrezu EPSG:32634 10 m oko PIO
(najblizi sused, bez interpolacije), racuna po parceli udeo piksela sa GRA=1 svake godine i udeo
piksela koji su travnjak svih godina. Upisuje CSV i JSON sa poreklom (kljuc, velicina, SHA-256).
"""
import csv, hashlib, json, os, sys, urllib.parse, urllib.request
from pathlib import Path
import numpy as np
import boto3
from osgeo import gdal, ogr, osr
gdal.UseExceptions(); ogr.UseExceptions()

src, overlap_csv, out_csv, out_json = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
YEARS = range(2017, 2025)
X0, Y0, X1, Y1 = 432240, 4885400, 444260, 4890700
W, H = (X1 - X0) // 10, (Y1 - Y0) // 10
s3 = boto3.client('s3', endpoint_url='https://eodata.dataspace.copernicus.eu',
                  aws_access_key_id=os.environ['CDSE_ACCESS_KEY'].strip(),
                  aws_secret_access_key=os.environ['CDSE_SECRET_KEY'].strip(), region_name='default')

def odata(f):
    url = 'https://catalogue.dataspace.copernicus.eu/odata/v1/Products?' + urllib.parse.urlencode({'$filter': f, '$top': '20'})
    with urllib.request.urlopen(url, timeout=120) as r:
        return json.load(r).get('value', [])

cand = sorted({r['parcel_id'] for r in csv.DictReader(open(overlap_csv, encoding='utf-8-sig'))})
srs = osr.SpatialReference(); srs.ImportFromEPSG(32634)
vec = gdal.VectorTranslate('/vsimem/p.gpkg', str(src / 'parcele-rajac.geojson'), format='GPKG', dstSRS='EPSG:32634')
vec = None
ds = ogr.Open('/vsimem/p.gpkg'); lyr = ds.GetLayer(0)
mem = ogr.GetDriverByName('Memory').CreateDataSource('m'); ml = mem.CreateLayer('p', srs)
ml.CreateField(ogr.FieldDefn('idx', ogr.OFTInteger))
ids, cent = [], {}
for f in lyr:
    pid = str(f.GetField('parcela_id'))
    if pid not in cand:
        continue
    g = f.GetGeometryRef().Clone()
    ids.append(pid); n = len(ids)
    c = g.Centroid(); cent[pid] = (round(c.GetX(), 1), round(c.GetY(), 1))
    nf = ogr.Feature(ml.GetLayerDefn()); nf.SetField('idx', n); nf.SetGeometry(g); ml.CreateFeature(nf)
zones_ds = gdal.GetDriverByName('MEM').Create('', W, H, 1, gdal.GDT_Int32)
zones_ds.SetGeoTransform((X0, 10, 0, Y1, 0, -10)); zones_ds.SetProjection(srs.ExportToWkt())
gdal.RasterizeLayer(zones_ds, [1], ml, options=['ATTRIBUTE=idx'])
zones = zones_ds.ReadAsArray(); size = len(ids) + 1
area = np.bincount(zones.ravel(), minlength=size)

prov, grass_years = {}, []
for y in YEARS:
    prods = [p for p in odata(f"startswith(Name,'CLMS_HRLVLCC_GRA_S{y}_R10m_E51N23')")]
    if not prods:
        prov[y] = {'error': 'no product'}; grass_years.append(None); continue
    p = sorted(prods, key=lambda q: q['Name'])[-1]
    base = p['S3Path'].lstrip('/').removeprefix('eodata/')
    keys = [o['Key'] for o in s3.list_objects_v2(Bucket='eodata', Prefix=base).get('Contents', []) if o['Key'].lower().endswith('.tif')]
    key = sorted(keys)[0]
    local = f'/tmp/gra_{y}.tif'
    s3.download_file('eodata', key, local)
    h = hashlib.sha256(open(local, 'rb').read()).hexdigest()
    warped = gdal.Warp(f'/vsimem/gra_{y}.tif', local, dstSRS='EPSG:32634', outputBounds=(X0, Y0, X1, Y1),
                       xRes=10, yRes=10, resampleAlg='near', format='GTiff')
    a = warped.ReadAsArray(); warped = None
    info = gdal.Info(local, format='json')
    band = info['bands'][0]
    prov[y] = {'product': p['Name'], 'key': key, 'bytes': os.path.getsize(local), 'sha256': h,
               'type': band.get('type'), 'nodata': band.get('noDataValue'),
               'values_in_window': {int(k): int(v) for k, v in zip(*np.unique(a, return_counts=True))}}
    os.remove(local)
    grass_years.append(a == 1)

rows = []
valid_years = [g for g in grass_years if g is not None]
stable = np.logical_and.reduce(valid_years) if valid_years else None
for i, pid in enumerate(ids, 1):
    r = {'parcel_id': pid, 'x_32634': cent[pid][0], 'y_32634': cent[pid][1], 'cells_10m': int(area[i])}
    fr = []
    for y, g in zip(YEARS, grass_years):
        v = float(np.bincount(zones[g], minlength=size)[i] / area[i]) if (g is not None and area[i]) else None
        r[f'gra_{y}'] = None if v is None else round(v, 4); fr.append(v)
    ok = [v for v in fr if v is not None]
    r['gra_min'] = round(min(ok), 4) if ok else None
    r['gra_stable_all_years'] = round(float(np.bincount(zones[stable], minlength=size)[i] / area[i]), 4) if (stable is not None and area[i]) else None
    rows.append(r)
with open(out_csv, 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
json.dump({'window_32634': [X0, Y0, X1, Y1], 'candidates': len(ids), 'years': prov}, open(out_json, 'w'), ensure_ascii=False, indent=1)
print(json.dumps(prov, ensure_ascii=False, indent=1))
print('parcels', len(rows), 'stable>=0.8:', sum(1 for r in rows if (r['gra_stable_all_years'] or 0) >= 0.8))
