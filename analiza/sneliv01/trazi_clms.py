#!/usr/bin/env python3
"""Pretraga javnog CDSE OData kataloga za CLMS travnjacke slojeve oko Rajca (samo citanje, bez preuzimanja)."""
import json, sys, urllib.parse, urllib.request
out = {}
pt = "geography'SRID=4326;POINT(20.25 44.145)'"
for label, f in [
    ('gra_name', "contains(Name,'GRA') and OData.CSC.Intersects(area=%s)" % pt),
    ('grassland_name', "contains(Name,'rassland') and OData.CSC.Intersects(area=%s)" % pt),
    ('clms_point', "startswith(Name,'CLMS') and OData.CSC.Intersects(area=%s)" % pt),
    ('hrl_point', "contains(Name,'HRL') and OData.CSC.Intersects(area=%s)" % pt),
]:
    url = 'https://catalogue.dataspace.copernicus.eu/odata/v1/Products?' + urllib.parse.urlencode({'$filter': f, '$top': '200', '$select': 'Name,S3Path,ContentLength'})
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            v = json.load(r).get('value', [])
        out[label] = [{'Name': p['Name'], 'S3Path': p.get('S3Path')} for p in v]
    except Exception as e:
        out[label] = {'error': repr(e)}
json.dump(out, open(sys.argv[1], 'w'), ensure_ascii=False, indent=1)
for k, v in out.items():
    print(k, len(v) if isinstance(v, list) else v)
    if isinstance(v, list):
        for p in v[:40]: print('  ', p['Name'], p['S3Path'])
