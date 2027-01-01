"""Дијагноза: шта CDSE има за Рајац после датума (WDS, SWS, FSC/GFSC, S1 GRD, S2 L2A) и шта стоји на S3 за WDS."""
import json, os, sys, re
import requests
ODATA = 'https://catalogue.dataspace.copernicus.eu/odata/v1/Products'
AOI = 'POLYGON((20.10 44.04,20.35 44.04,20.35 44.24,20.10 44.24,20.10 44.04))'
OD = sys.argv[1] if len(sys.argv) > 1 else '2026-11-25'

def upit(f, top=500):
    out, nxt, p = [], ODATA, {'$filter': f, '$top': top, '$orderby': 'ContentDate/Start asc', '$expand': 'Attributes'}
    while nxt:
        r = requests.get(nxt, params=p, timeout=120); r.raise_for_status(); d = r.json()
        out += d.get('value', []); nxt = d.get('@odata.nextLink'); p = None
    return out

def ds(name):
    return ("Attributes/OData.CSC.StringAttribute/any(a:a/Name eq 'datasetIdentifier' and a/OData.CSC.StringAttribute/Value eq '%s')" % name)

vreme = f"ContentDate/Start ge {OD}T00:00:00.000Z"
geo = f"OData.CSC.Intersects(area=geography'SRID=4326;{AOI}')"
rez = {}
for ime in ['clms_wsi_wet-dry-snow_europe_utm_60m_daily_v2', 'clms_wsi_sar-wet-snow_europe_utm_60m_daily_v2',
            'clms_wsi_sar-wet-snow_europe_utm_60m_daily_v1', 'clms_wsi_fractional-snow-cover_europe_utm_20m_daily_v2',
            'clms_wsi_fractional-snow-cover_europe_utm_20m_daily_v1', 'clms_wsi_gapfilled-fractional-snow-cover_europe_utm_60m_daily_v2',
            'clms_wsi_gapfilled-fractional-snow-cover_europe_utm_60m_daily_v1']:
    try:
        a = upit(ds(ime) + ' and ' + vreme + ' and ' + geo)
        b = upit(ds(ime) + ' and ' + vreme + " and contains(Name,'T34TDP')")
        rez[ime] = {'sa_geo': [p['Name'] for p in a], 'po_imenu_T34TDP': [p['Name'] for p in b]}
    except Exception as e:
        rez[ime] = {'greska': str(e)[:200]}
for ime, v in rez.items():
    print('==', ime)
    if 'greska' in v: print('  greska', v['greska']); continue
    print('  geo:', len(v['sa_geo']), ' po imenu T34TDP:', len(v['po_imenu_T34TDP']))
    for n in sorted(set(v['sa_geo']) | set(v['po_imenu_T34TDP'])): print('   ', n, '' if n in v['sa_geo'] else '(nije u geo)')
# Sentinel-1 GRD preleti
print('== S1 GRD preleti nad AOI')
for p in upit("Collection/Name eq 'SENTINEL-1' and " + vreme + ' and ' + geo + " and contains(Name,'GRD')"):
    orb = {a['Name']: a.get('Value') for a in p.get('Attributes', [])}
    print('   ', p['Name'], orb.get('relativeOrbitNumber'), orb.get('orbitDirection'))
# Sentinel-2 L2A sa oblacnoscu plocice
print('== S2 L2A nad AOI (oblacnost plocice %)')
for p in upit("Collection/Name eq 'SENTINEL-2' and " + vreme + ' and ' + geo + " and contains(Name,'MSIL2A')"):
    at = {a['Name']: a.get('Value') for a in p.get('Attributes', [])}
    print('   ', p['Name'][:60], at.get('cloudCover'))
