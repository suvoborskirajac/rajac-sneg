#!/usr/bin/env python3
"""Preuzima izvorne HR-VPP SOSD i QFLAG za jednu godinu i plocicu sa CDSE (postojeci CDSE nalog iz Secrets).

Trazi proizvod po imenu u javnom CDSE OData katalogu, cita S3Path i preuzima samo SOSD i QFLAG.
Upisuje dijagnostiku (sta je nadjeno, velicine, SHA-256) u JSON. Nista drugo ne menja.
"""
import hashlib, json, os, sys, urllib.parse, urllib.request
from pathlib import Path

manifest, year, out_dir, report = Path(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
items = {int(x['time'][:4]): x for x in json.loads(manifest.read_text())['items']}
item = items[year]
wanted = {k: Path(urllib.parse.urlsplit(item['assets'][k]['href']).path).name for k in ('SOSD', 'QFLAG')}
sizes = {k: item['assets'][k]['file:size'] for k in wanted}
diag = {'year': year, 'stac_id': item['id'], 'wanted': wanted, 'stac_sizes': sizes, 'catalogue': [], 'files': {}}

def odata(filter_):
    url = 'https://catalogue.dataspace.copernicus.eu/odata/v1/Products?' + urllib.parse.urlencode(
        {'$filter': filter_, '$top': '50'})
    with urllib.request.urlopen(url, timeout=120) as r:
        return json.load(r).get('value', [])

stem = wanted['SOSD'].rsplit('_SOSD', 1)[0]  # VPP_2022_S2_T34TDP-010m_V105_s1
prefix = stem.split('_V1')[0]               # VPP_2022_S2_T34TDP-010m
found = []
for f in (f"contains(Name,'{prefix}')", f"startswith(Name,'{prefix}')"):
    try:
        found = odata(f)
    except Exception as e:  # zabelezi i nastavi
        diag['catalogue'].append({'filter': f, 'error': repr(e)})
        continue
    diag['catalogue'].append({'filter': f, 'results': [{'Name': p.get('Name'), 'S3Path': p.get('S3Path'),
                                                         'ContentLength': p.get('ContentLength')} for p in found]})
    if found:
        break

import boto3
s3 = boto3.client('s3', endpoint_url='https://eodata.dataspace.copernicus.eu',
                  aws_access_key_id=os.environ['CDSE_ACCESS_KEY'], aws_secret_access_key=os.environ['CDSE_SECRET_KEY'],
                  region_name='default')

def keys_under(prefix_key):
    out, token = [], None
    while True:
        kw = dict(Bucket='eodata', Prefix=prefix_key, MaxKeys=1000)
        if token:
            kw['ContinuationToken'] = token
        r = s3.list_objects_v2(**kw)
        out += [o['Key'] for o in r.get('Contents', [])]
        if not r.get('IsTruncated'):
            return out
        token = r['NextContinuationToken']

candidates = []
for p in found:
    path = (p.get('S3Path') or '').removeprefix('s3://').lstrip('/').removeprefix('eodata/').rstrip('/')
    if path:
        candidates.append(path)
# rezervni put: isti raspored kao u VITO adresi
candidates.append('/'.join(urllib.parse.urlsplit(item['assets']['SOSD']['href']).path.lstrip('/').split('/')[:-1]))
diag['tried_prefixes'] = candidates
out_dir.mkdir(parents=True, exist_ok=True)
for base in candidates:
    try:
        keys = keys_under(base)
    except Exception as e:
        diag.setdefault('list_errors', []).append({'prefix': base, 'error': repr(e)})
        continue
    for kind, name in wanted.items():
        if kind in diag['files']:
            continue
        hit = [k for k in keys if k.endswith('/' + name) or k == name]
        if not hit:
            hit = [k for k in keys if k.endswith(f'_{kind}.tif') and prefix in k]
        if hit:
            target = out_dir / name
            s3.download_file('eodata', hit[0], str(target))
            h = hashlib.sha256(target.read_bytes()).hexdigest()
            diag['files'][kind] = {'key': hit[0], 'saved_as': name, 'bytes': target.stat().st_size, 'sha256': h}
    if len(diag['files']) == 2:
        break
report.write_text(json.dumps(diag, ensure_ascii=False, indent=1))
print(json.dumps(diag, ensure_ascii=False, indent=1))
sys.exit(0 if len(diag['files']) == 2 else 3)
