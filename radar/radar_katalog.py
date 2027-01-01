"""Попис радарских производа CLMS HR-WSI (SWS и WDS) за плочицу T34TDP, без преузимања растера.

Служи да се пре обраде утврде тачни идентификатори скупова података и називи слојева на S3.
Исписује JSON на стандардни излаз и у radar-katalog-provera.json.
"""
import json
import os
import sys
from datetime import date, timedelta

import requests

ODATA = 'https://catalogue.dataspace.copernicus.eu/odata/v1/Products'
KANDIDATI = ('WDS.tif', 'WDS-QA.tif', 'SSC.tif', 'SSC-QA.tif', 'WSM.tif', 'WSM-QA.tif', 'QAFLAGS.tif', 'MTD.xml', 'QA.tif')
AOI = 'POLYGON((20.10 44.04,20.35 44.04,20.35 44.24,20.10 44.24,20.10 44.04))'


def upit(vrsta, od, do):
    f = (f"contains(Name,'_{vrsta}_') and contains(Name,'T34TDP') and "
         f"OData.CSC.Intersects(area=geography'SRID=4326;{AOI}') and "
         f"ContentDate/Start ge {od}T00:00:00.000Z and ContentDate/Start lt {do}T00:00:00.000Z")
    r = requests.get(ODATA, params={'$filter': f, '$top': 50, '$orderby': 'ContentDate/Start desc',
                                    '$expand': 'Attributes', '$count': 'true'}, timeout=120)
    r.raise_for_status()
    return r.json()


def s3_lista(prefix):
    kljuc, tajna = os.environ.get('CDSE_ACCESS_KEY', '').strip(), os.environ.get('CDSE_SECRET_KEY', '').strip()
    if not kljuc or not tajna:
        return None
    import boto3
    from botocore.config import Config
    s3 = boto3.client('s3', endpoint_url='https://eodata.dataspace.copernicus.eu', aws_access_key_id=kljuc,
                      aws_secret_access_key=tajna, region_name='default',
                      config=Config(signature_version='s3v4', s3={'addressing_style': 'path'}))
    rez = {}
    try:
        out = s3.list_objects_v2(Bucket='eodata', Prefix=prefix.rstrip('/') + '/', MaxKeys=100)
        rez['lista'] = [{'key': o['Key'].rsplit('/', 1)[-1], 'bytes': o['Size']} for o in out.get('Contents', [])]
    except Exception as e:
        rez['lista_greska'] = (type(e).__name__ + ': ' + str(e))[:300]
    ime = prefix.rstrip('/').rsplit('/', 1)[-1]
    rez['probe'] = {}
    for sloj in KANDIDATI:
        try:
            h = s3.head_object(Bucket='eodata', Key=prefix.rstrip('/') + '/' + ime + '_' + sloj)
            rez['probe'][sloj] = h['ContentLength']
        except Exception as e:
            rez['probe'][sloj] = type(e).__name__
    return rez


def main():
    do = date.today() + timedelta(days=1)
    od = do - timedelta(days=int(sys.argv[1]) if len(sys.argv) > 1 else 60)
    rez = {'od': od.isoformat(), 'do': do.isoformat(), 'vrste': {}}
    for vrsta in ('SWS', 'WDS'):
        d = upit(vrsta, od.isoformat(), do.isoformat())
        redovi = []
        for i, p in enumerate(d.get('value', [])):
            attrs = {a.get('Name'): a.get('Value') for a in p.get('Attributes', [])}
            red = {'name': p.get('Name'), 'start': p.get('ContentDate', {}).get('Start'),
                   'modified': p.get('ModificationDate'), 's3': p.get('S3Path'),
                   'datasetIdentifier': attrs.get('datasetIdentifier'),
                   'productType': attrs.get('productType'), 'processingBaseline': attrs.get('processingBaseline')}
            if i < 2 and p.get('S3Path'):
                pref = p['S3Path'].removeprefix('s3://').lstrip('/').removeprefix('eodata/')
                try:
                    red['datoteke'] = s3_lista(pref)
                except Exception as e:  # samo popis; greska se belezi
                    red['datoteke_greska'] = type(e).__name__
            redovi.append(red)
        rez['vrste'][vrsta] = {'ukupno': d.get('@odata.count'), 'proizvodi': redovi}
    # svi CLMS WSI skupovi za T34TDP u periodu (da se vidi gde je SWS)
    f = (f"contains(Name,'CLMS_WSI_') and contains(Name,'T34TDP') and not contains(Name,'_FSC_') and not contains(Name,'_GFSC_') and "
         f"ContentDate/Start ge {od.isoformat()}T00:00:00.000Z and ContentDate/Start lt {do.isoformat()}T00:00:00.000Z")
    r = requests.get(ODATA, params={'$filter': f, '$top': 200, '$expand': 'Attributes'}, timeout=120)
    skupovi = {}
    if r.ok:
        for p in r.json().get('value', []):
            a = {x.get('Name'): x.get('Value') for x in p.get('Attributes', [])}
            k = str(a.get('datasetIdentifier'))
            skupovi.setdefault(k, {'broj': 0, 'primer': p.get('Name')})['broj'] += 1
    else:
        skupovi['greska'] = r.status_code
    rez['ostali_skupovi'] = skupovi
    s = json.dumps(rez, ensure_ascii=False, indent=1)
    print(s)
    with open('radar-katalog-provera.json', 'w', encoding='utf-8') as fh:
        fh.write(s)


if __name__ == '__main__':
    main()


def legenda_i_vrednosti(prefix_primer):
    """Legenda SSC/SSC-QA (clr, qml) i vrednosti piksela u okviru PIO za jedan proizvod."""
    import boto3, tempfile
    from botocore.config import Config
    s3 = boto3.client('s3', endpoint_url='https://eodata.dataspace.copernicus.eu',
                      aws_access_key_id=os.environ['CDSE_ACCESS_KEY'].strip(),
                      aws_secret_access_key=os.environ['CDSE_SECRET_KEY'].strip(), region_name='default',
                      config=Config(signature_version='s3v4', s3={'addressing_style': 'path'}))
    pref = prefix_primer.rstrip('/')
    ime = pref.rsplit('/', 1)[-1]
    out = {}
    for f in ('clms_wsi_wet-dry-snow_europe_utm_60m_daily_v2_ssc.clr', 'clms_wsi_wet-dry-snow_europe_utm_60m_daily_v2_ssc-qa.clr',
              'clms_wsi_wet-dry-snow_europe_utm_60m_daily_v2_ssc.qml', 'clms_wsi_wet-dry-snow_europe_utm_60m_daily_v2_ssc-qa.qml'):
        try:
            out[f] = s3.get_object(Bucket='eodata', Key=pref + '/' + f)['Body'].read(20000).decode('utf-8', 'replace')
        except Exception as e:
            out[f] = type(e).__name__
    import numpy as np
    import rasterio
    from rasterio.windows import from_bounds
    from pyproj import Transformer
    tr = Transformer.from_crs(4326, 32634, always_xy=True)
    x0, y0 = tr.transform(20.152466, 44.118551)
    x1, y1 = tr.transform(20.304077, 44.167564)
    for sloj in ('SSC.tif', 'SSC-QA.tif'):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, sloj)
            s3.download_file('eodata', pref + '/' + ime + '_' + sloj, p)
            with rasterio.open(p) as d:
                w = from_bounds(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1), transform=d.transform)
                a = d.read(1, window=w.round_offsets().round_lengths())
                vals, cnt = np.unique(a, return_counts=True)
                out[sloj] = {'crs': str(d.crs), 'transform': list(d.transform)[:6], 'shape': d.shape, 'dtype': d.dtypes[0],
                             'nodata': d.nodata, 'okvir_pio': dict(zip([int(v) for v in vals], [int(c) for c in cnt]))}
    return out


if __name__ == '__main__' and os.environ.get('RADAR_LEGENDA'):
    primer = os.environ['RADAR_LEGENDA'].removeprefix('s3://').lstrip('/').removeprefix('eodata/')
    print(json.dumps(legenda_i_vrednosti(primer), ensure_ascii=False, indent=1))
