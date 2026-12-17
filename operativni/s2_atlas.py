"""Sentinel-2 L2A слојеви за 3Д атлас (v2612): GeoTIFF маска и katalog.json.

Не преузима нове сателитске снимке. Чита само оно што постојећи метеоролошки
снежни сервис на piorajac.rs већ објављује (низ ?niz=1 и слој ?slika=ДАТУМ&vrsta=bela),
а из јавног Copernicus каталога (само метаподаци, без растера) узима тачан назив
производа и време снимања. FSC/GFSC се овде не користе и не мешају.

За сваки дан са довољно ведрим снимком (ведро >= 60 %) прави:
  atlas/s2-maska-<производ>.tif   GeoTIFF маска (EPSG:4326): 1 снег, 0 без снега или облак, 255 изван ПИО (приватно)
  javno/s2-<sha>.png               слој за 3Д атлас на заједничком обухвату атласа
  javno/s2-katalog.json            каталог који 3Д атлас проверава (goodS2Cat)
Постојеће датотеке се не преписују; нови дан само додаје ставку у каталог.
"""
import argparse, hashlib, io, json, os, re, sys, tempfile, time, urllib.parse, urllib.request, zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from odrediste import iz_okruzenja, require  # noqa: E402

GRANICA_SHA = 'fcbde440b4750dc7bf77897bc911bed0611d34939910e8f3a76e957b39645a00'
API = 'https://piorajac.rs/amsrajac/sneg/api/satelit.php'
ODATA = 'https://catalogue.dataspace.copernicus.eu/odata/v1/Products'
BELA_BBOX = (20.1625, 44.1255, 20.2935, 44.1605)          # SN_BBOX_LL у satelit.php
ATLAS_BBOX = (20.152466, 44.118551, 20.304077, 44.167564)  # CATALOG_BOUNDS у sneg-3d.html
PRAG_VEDRO = 0.60                                          # METEO_PRAG у sneg-3d.html
ID_RE = re.compile(r'^S2[A-D]_MSIL2A_\d{8}T\d{6}_[A-Za-z0-9_]{1,160}$')
METOD = ('метео сервис ПИО: SCL=11 или NDSI>0,42 уз B08>0,15 и B03>0,18; облаци SCL 3, 8, 9, 10 искључени; '
         'маска из слоја bela, удео из низа сервиса; производ из Copernicus каталога')
UA = {'User-Agent': 'rajac-sneg-s2-atlas/1'}
KATALOG = 's2-katalog.json'


def sada():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def sha(b):
    return hashlib.sha256(b).hexdigest()


def preuzmi(url, pokusaja=4, timeout=120):
    for i in range(pokusaja):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 or i + 1 == pokusaja:
                return e.code, e.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if i + 1 == pokusaja:
                raise
        time.sleep(5 * (i + 1))


def niz_servisa(get=preuzmi):
    k, b = get(API + '?niz=1')
    require(k == 200, f'Meteo niz nije dostupan (HTTP {k})')
    n = json.loads(b)
    require(n.get('ok') is True and isinstance(n.get('dani'), list), 'Neispravan meteo niz')
    return n


def proizvod_za_dan(d, granica_ll, get=preuzmi):
    """Назив L2A производа и време снимања из Copernicus каталога (само метаподаци)."""
    from shapely.geometry import shape, box
    w, s, e, n = ATLAS_BBOX
    poli = f'POLYGON(({w} {s},{e} {s},{e} {n},{w} {n},{w} {s}))'
    d2 = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
    filt = (f"Collection/Name eq 'SENTINEL-2' and contains(Name,'MSIL2A') and "
            f"OData.CSC.Intersects(area=geography'SRID=4326;{poli}') and "
            f"ContentDate/Start ge {d}T00:00:00.000Z and ContentDate/Start lt {d2}T00:00:00.000Z")
    k, b = get(ODATA + '?' + urllib.parse.urlencode({'$filter': filt, '$top': '50', '$expand': 'Attributes'}))
    require(k == 200, f'Copernicus katalog nije dostupan (HTTP {k})')
    plocice = []
    for p in json.loads(b).get('value', []):
        ime = re.sub(r'\.SAFE$', '', str(p.get('Name', '')))
        if not ID_RE.match(ime) or ime[11:19] != d.replace('-', ''):
            continue
        try:
            fp = shape(p['GeoFootprint']).intersection(granica_ll)
        except Exception:
            continue
        if fp.is_empty:
            continue
        cc = next((a.get('Value') for a in p.get('Attributes', []) if a.get('Name') == 'cloudCover'), None)
        bl = re.search(r'_N(\d{4})_', ime)
        plocice.append((cc if isinstance(cc, (int, float)) else 101.0, -(int(bl.group(1)) if bl else 0), ime, p['ContentDate']['Start'], fp))
    # Сервис слаже плоче по најмањој облачности (leastCC): пиксел ПИО узима из прве плоче која га покрива.
    plocice.sort(key=lambda c: c[:3])
    pokriveno, doprinos = None, []
    for c in plocice:
        novo = c[4] if pokriveno is None else c[4].difference(pokriveno)
        if novo.area / granica_ll.area > 1e-4:
            doprinos.append(c)
            pokriveno = c[4] if pokriveno is None else pokriveno.union(c[4])
        if pokriveno is not None and pokriveno.area / granica_ll.area >= 0.999:
            break
    if pokriveno is None or pokriveno.area / granica_ll.area < 0.999:
        return {'greska': 'nijedna plocica ne pokriva celu PIO'}
    if len({c[2][:26] for c in doprinos}) != 1:
        return {'greska': 'PIO je sastavljena iz vise snimanja istog dana: ' + ', '.join(c[2][:26] for c in doprinos)}
    return {'id': doprinos[0][2], 'start_utc': doprinos[0][3], 'plocice': [c[2] for c in doprinos]}


def granica():
    from shapely.geometry import shape
    with zipfile.ZipFile(Path(__file__).resolve().parents[1] / 'rajac-ulazi.zip') as z:
        gj = json.loads(z.read('granica_radna.geojson'))
    return shape(gj['features'][0]['geometry'])


def obradi_sliku(png, granica_ll):
    """Из слоја bela: GeoTIFF маска на изворној мрежи и PNG на обухвату атласа (најближи пиксел)."""
    import numpy as np
    from PIL import Image
    import rasterio
    from rasterio.transform import from_bounds
    from rasterio.features import geometry_mask
    im = Image.open(io.BytesIO(png)).convert('RGBA')
    a = np.asarray(im)
    H, W = a.shape[:2]
    sneg = a[:, :, 3] > 0
    t = from_bounds(*BELA_BBOX, W, H)
    unutra = ~geometry_mask([granica_ll.__geo_interface__], (H, W), t, all_touched=False)
    maska = np.where(unutra, np.where(sneg, 1, 0), 255).astype('uint8')
    tif = io.BytesIO()
    with rasterio.MemoryFile() as mf:
        with mf.open(driver='GTiff', width=W, height=H, count=1, dtype='uint8', crs='EPSG:4326', transform=t,
                     nodata=255, compress='deflate') as ds:
            ds.write(maska, 1)
            ds.update_tags(1, VREDNOSTI='1 sneg; 0 bez snega ili oblak; 255 izvan PIO')
        tif.write(mf.read())
    # PNG за атлас: иста величина пиксела, обухват CATALOG_BOUNDS
    dx, dy = (BELA_BBOX[2] - BELA_BBOX[0]) / W, (BELA_BBOX[3] - BELA_BBOX[1]) / H
    W2 = round((ATLAS_BBOX[2] - ATLAS_BBOX[0]) / dx)
    H2 = round((ATLAS_BBOX[3] - ATLAS_BBOX[1]) / dy)
    lon = ATLAS_BBOX[0] + (np.arange(W2) + .5) * (ATLAS_BBOX[2] - ATLAS_BBOX[0]) / W2
    lat = ATLAS_BBOX[3] - (np.arange(H2) + .5) * (ATLAS_BBOX[3] - ATLAS_BBOX[1]) / H2
    cx = np.floor((lon - BELA_BBOX[0]) / dx).astype(int)
    cy = np.floor((BELA_BBOX[3] - lat) / dy).astype(int)
    okx, oky = (cx >= 0) & (cx < W), (cy >= 0) & (cy < H)
    out = np.zeros((H2, W2, 4), 'uint8')
    sub = a[np.clip(cy, 0, H - 1)][:, np.clip(cx, 0, W - 1)]
    sub[~oky, :, :] = 0
    sub[:, ~okx, :] = 0
    out[:] = sub
    b = io.BytesIO()
    Image.fromarray(out, 'RGBA').save(b, 'PNG', optimize=True)
    return tif.getvalue(), b.getvalue(), int(sneg.sum()), int((maska == 1).sum())


def statistika(dan, povrsina):
    v = round(dan['vedro'] * 100, 2)
    if v == 0:
        return {'valid_pct': 0, 'bez_osmatranja_pct': 100, 'snow_ha_ekvivalentno': None, 'snow_pct_valid': None,
                'donja_granica_pct_ukupno': None, 'gornja_granica_pct_ukupno': None}
    s = round(dan['sneg'] * 100, 2)
    donja = round(v * s / 100, 3)
    return {'valid_pct': v, 'bez_osmatranja_pct': round(100 - v, 2), 'snow_pct_valid': s,
            'snow_ha_ekvivalentno': round(dan['sneg'] * dan['vedro'] * povrsina, 1),
            'donja_granica_pct_ukupno': donja, 'gornja_granica_pct_ukupno': round(min(100, donja + 100 - v), 3)}


def valjana_stavka(e):
    """Иста провера као goodS2/goodStat246 у sneg-3d.html."""
    p = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 100  # noqa: E731
    s = e['stats']['raw']
    ok = (ID_RE.match(e['id']) and e['id'][11:19] == e['date'].replace('-', '') and e['type'] == 'S2-L2A'
          and e['resolution'] == 10 and e['boundary_sha256'] == GRANICA_SHA and len(e['method']) <= 240
          and e['layers']['raw']['png'] == 'stranica-podaci.php?s2=' + e['revision_sha256']
          and e['observation']['start_utc'][:10] == e['date'] and p(s['valid_pct']) and p(s['bez_osmatranja_pct'])
          and abs(s['valid_pct'] + s['bez_osmatranja_pct'] - 100) <= .12)
    if ok and s['valid_pct'] > 0:
        ok = (p(s['snow_pct_valid']) and abs(s['donja_granica_pct_ukupno'] - s['valid_pct'] * s['snow_pct_valid'] / 100) <= .12
              and abs(s['gornja_granica_pct_ukupno'] - min(100, s['donja_granica_pct_ukupno'] + 100 - s['valid_pct'])) <= .12)
    return bool(ok)


def run(dest, najvise=10, od=None, get=preuzmi, rad=None):
    rad = Path(rad or tempfile.mkdtemp(prefix='s2atlas-'))
    rad.mkdir(parents=True, exist_ok=True)
    g = granica()
    n = niz_servisa(get)
    povrsina = float(n.get('povrsina_ha') or 1769)
    with dest:
        stari = {'schema': 1, 'boundary_sha256': GRANICA_SHA, 'entries': []}
        if dest.complete('javno', KATALOG):
            stari = json.loads(dest.read_bytes('javno', KATALOG))
        unos = {e['date']: e for e in stari.get('entries', [])}
        dani = [d for d in n['dani'] if isinstance(d.get('vedro'), (int, float)) and d['vedro'] >= PRAG_VEDRO
                and isinstance(d.get('sneg'), (int, float)) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(d.get('datum')))
                and (od is None or d['datum'] >= od) and d['datum'] not in unos]
        dani.sort(key=lambda d: d['datum'], reverse=True)
        izv = {'dodato': [], 'preskoceno': []}
        for d in dani[:najvise]:
            dt = d['datum']
            pr = proizvod_za_dan(dt, g, get)
            if 'greska' in pr:
                izv['preskoceno'].append({'datum': dt, 'razlog': 'proizvod nije jednoznacan u Copernicus katalogu: ' + pr['greska']})
                continue
            k, png = get(f'{API}?slika={dt}&vrsta=bela', timeout=180)
            if k != 200 or png[:4] != b'\x89PNG':
                izv['preskoceno'].append({'datum': dt, 'razlog': f'sloj bela nije dostupan (HTTP {k})'})
                continue
            tif, apng, px_bela, px_maska = obradi_sliku(png, g)
            rev = sha(apng)
            ime_tif = f"s2-maska-{pr['id']}.tif"
            ime_png = f's2-{rev}.png'
            (rad / ime_tif).write_bytes(tif)
            (rad / ime_png).write_bytes(apng)
            sha_tif = dest.upload('atlas', rad / ime_tif)
            dest.upload('javno', rad / ime_png)
            e = {'id': pr['id'], 'date': dt, 'type': 'S2-L2A', 'resolution': 10, 'source': 'meteo-sentinel2-l2a',
                 'boundary_sha256': GRANICA_SHA, 'revision_sha256': rev, 'source_raster_sha256': sha(png),
                 'method': METOD, 'observation': {'start_utc': pr['start_utc'], 'plocice': pr['plocice']},
                 'layers': {'raw': {'png': 'stranica-podaci.php?s2=' + rev, 'sha256': rev,
                                    'bounds': [[ATLAS_BBOX[1], ATLAS_BBOX[0]], [ATLAS_BBOX[3], ATLAS_BBOX[2]]]}},
                 'stats': {'raw': statistika(d, povrsina)},
                 'maska': {'datoteka': ime_tif, 'sha256': sha_tif, 'crs': 'EPSG:4326', 'obuhvat': list(BELA_BBOX),
                           'vrednosti': '1 sneg; 0 bez snega ili oblak; 255 izvan PIO', 'snezni_pikseli': px_maska},
                 'meteo': {'vedro': d['vedro'], 'sneg': d['sneg'], 'ha': povrsina}}
            require(valjana_stavka(e), 'Stavka ne prolazi proveru atlasa: ' + dt)
            unos[dt] = e
            izv['dodato'].append({'datum': dt, 'proizvod': pr['id'], 'sneg_ha': e['stats']['raw']['snow_ha_ekvivalentno']})
            print('S2 DODATO', dt, pr['id'], 'snezni pikseli', px_maska, flush=True)
        kat = {'schema': 1, 'boundary_sha256': GRANICA_SHA, 'published_utc': sada(),
               'izvor': 'meteo snezni servis PIO Rajac (Copernicus Sentinel-2 L2A, CDSE)',
               'entries': sorted(unos.values(), key=lambda e: e['date'], reverse=True)}
        require(len({e['id'] for e in kat['entries']}) == len(kat['entries']), 'Dupli proizvod u katalogu')
        if izv['dodato'] or not dest.complete('javno', KATALOG):
            (rad / KATALOG).write_text(json.dumps(kat, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
            dest.replace('javno', rad / KATALOG, KATALOG)
        izv['ukupno_u_katalogu'] = len(kat['entries'])
        izv['preostalo'] = max(0, len(dani) - najvise)
        return izv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--lokalno', help='lokalna fascikla umesto servera (proba)')
    ap.add_argument('--najvise', type=int, default=10)
    ap.add_argument('--od', default=None)
    a = ap.parse_args()
    izv = run(iz_okruzenja(a.lokalno), a.najvise, a.od)
    print('S2 IZVESTAJ', json.dumps(izv, ensure_ascii=False), flush=True)
    Path('s2-atlas-izvestaj.json').write_text(json.dumps(izv, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
