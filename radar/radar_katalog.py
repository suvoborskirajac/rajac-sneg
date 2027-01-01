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
