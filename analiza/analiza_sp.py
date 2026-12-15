"""Годишња снежна фенологија (Copernicus CLMS SP S2 V100, 20 m) за ПИО „Рајац“, без мреже.

Употреба: python analiza_sp.py PROIZVOD.zip GRANICA.geojson IZLAZ/
Улазни ZIP (исти облик као FSC/GFSC пакети лабораторије) се само чита.

Слојеви производа (опис производа clms_wsi_snow-phenology-s2_europe_utm_20m_yearly_v1):
  SCD      трајање снежног покривача у сезони, дана (1. септембар – 31. август)
  SCO/SCM  почетак и крај најдужег снежног периода, дан у сезони (дан 0 = 1. септембар);
           производ их даје само где је SCD ≥ 60 дана
  SCD-QA   0 висок, 1 средњи, 2 низак, 3 минималан квалитет; Copernicus аутоматски
           додељује 3 сваком пикселу са SCD < 60 дана
  SCO-QA/SCM-QA  дана до најближег осматрања снега око почетка/краја
  NOBS     број осматрања у сезони
  65535    нема податка (никада се не тумачи као нула)
QAFLAGS нису документовани у доступном опису производа и не користе се као филтер.

Сви збирови су пондерисани тачним уделом пиксела унутар границе ПИО.
"""
import argparse, hashlib, json, re, zipfile
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
import numpy as np

SLOJEVI = ('SCD.tif', 'SCO.tif', 'SCM.tif', 'NOBS.tif', 'QAFLAGS.tif', 'SCD-QA.tif', 'SCO-QA.tif', 'SCM-QA.tif')
NEMA = 65535
SCD_MIN_SCO = 60
# Фиксне класе (исте за све сезоне, ради поређења).
SCD_KLASE = [(0, 1, '0 дана'), (1, 30, '1–29 дана'), (30, 60, '30–59 дана'), (60, 90, '60–89 дана'),
             (90, 120, '90–119 дана'), (120, 367, '120 дана и више')]
QA_OPIS = {0: 'висок', 1: 'средњи', 2: 'низак', 3: 'минималан'}
# Кодови у слојевима атласа (uint16): изван ПИО, нема податка, није дефинисано јер је SCD < 60.
IZVAN, NEMA_SLOJ, NEDEF = 65534, 65535, 65533


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def wq(v, w, q):
    """Пондерисани квантил (линеарно, средишње тежине)."""
    if v.size == 0 or w.sum() <= 0:
        return None
    o = np.argsort(v, kind='stable')
    v, w = v[o].astype(float), w[o]
    c = (np.cumsum(w) - 0.5 * w) / w.sum()
    return float(np.interp(q, c, v))


def r(v, n=2):
    return None if v is None else round(float(v), n)


def datum_dana(pocetak, dan):
    return None if dan is None else (pocetak + timedelta(days=int(round(dan)))).isoformat()


def run(package, boundary, out, karte=True):
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.features import rasterize
    import shapely
    from shapely.geometry import shape
    from shapely.ops import unary_union, transform
    from pyproj import Transformer
    gb = Path(boundary).read_bytes()
    g = unary_union([shape(f['geometry']) for f in json.loads(gb)['features']])
    g = transform(Transformer.from_crs(4326, 32634, always_xy=True).transform, g)
    require(g.is_valid and abs(g.area / 10000 - 1768.23) < 0.05, 'Invalid PIO geometry: area differs from confirmed 1768.23 ha')
    area = g.area / 10000
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package) as z:
        names = z.namelist()
        require(len(names) == len(set(names)) and len(names) <= 16, 'Unexpected ZIP entries')
        for i in z.infolist():
            p = PurePosixPath(i.filename)
            require(not p.is_absolute() and len(p.parts) == 1 and '..' not in p.parts and '\\' not in i.filename
                    and i.file_size < 100_000_000, 'Unsafe ZIP entry')
        m = json.loads(z.read('manifest.json'))
        p = m['katalog']
        name = p['Name']
        require(m['proizvod'] == 'SP' and re.fullmatch(r'CLMS_WSI_SP_020m_T34TDP_(\d{4})0901P1Y_S2_V\d{3}', name) is not None, 'Unknown product')
        require(m['granica_sha256'] == sha(gb), 'Boundary digest mismatch')
        g0 = int(re.search(r'_T34TDP_(\d{4})0901P1Y', name)[1])
        pocetak = date(g0, 9, 1)
        require(p['ContentDate']['Start'][:10] == pocetak.isoformat(), 'Product date mismatch')
        tif = {name + '_' + s for s in SLOJEVI}
        dat = {r_['datoteka'] for r_ in m['slojevi']}
        require(tif <= dat and dat <= tif | {name + '_MTD.xml'}, 'Missing layer')
        require(set(names) == dat | {'manifest.json', 'IZVOR.txt'}, 'Unexpected ZIP content')
        for r_ in m['slojevi']:
            require(sha(z.read(r_['datoteka'])) == r_['sha256_izlaza'], 'Invalid layer SHA')
        grid = None

        def rd(s):
            nonlocal grid
            with MemoryFile(z.read(name + '_' + s)) as mem, mem.open() as src:
                require(src.crs.to_epsg() == 32634 and src.res == (20, 20) and src.count == 1, 'Incorrect CRS/resolution')
                if grid is None:
                    t = src.transform
                    rr, cc = np.indices(src.shape)
                    left, top = t.c + cc * t.a, t.f + rr * t.e
                    allc = rasterize([(g, 1)], out_shape=src.shape, transform=t, all_touched=True).astype(bool)
                    edge = rasterize([(g.boundary, 1)], out_shape=src.shape, transform=t, all_touched=True).astype(bool)
                    w = np.where(allc, 0.04, 0.).astype(float)
                    cells = shapely.box(left[edge], top[edge] + t.e, left[edge] + t.a, top[edge])
                    w[edge] = shapely.area(shapely.intersection(cells, g)) / 10000
                    require(abs(w.sum() - area) < 1e-5, 'Grid does not cover entire PIO')
                    grid = (w, t, src.bounds)
                require(src.shape == grid[0].shape and src.transform == grid[1], 'Misaligned layers')
                return src.read(1).astype(np.int64)

        L = {s[:-4]: rd(s) for s in SLOJEVI}
    w, t, b = grid
    u = w > 0
    scd, sco, scm, q = L['SCD'], L['SCO'], L['SCM'], L['SCD-QA']
    duz = (date(g0 + 1, 9, 1) - pocetak).days
    raw = u & (scd != NEMA) & (scd >= 0) & (scd <= duz)
    qv = (q != NEMA) & (q >= 0) & (q <= 3)
    rules = {'raw': raw, 'qa1': raw & qv & (q <= 1)}

    def tezinski(v, mask):
        x, ww = v[mask].astype(float), w[mask]
        if ww.sum() <= 0:
            return None
        sr = float((ww * x).sum() / ww.sum())
        return {'sredina': r(sr), 'sd': r(np.sqrt((ww * (x - sr) ** 2).sum() / ww.sum())), 'p10': r(wq(x, ww, .1)),
                'medijana': r(wq(x, ww, .5)), 'p90': r(wq(x, ww, .9)), 'min': r(x.min()), 'max': r(x.max())}

    def fenologija(v, mask):
        d = mask & (scd >= SCD_MIN_SCO) & (v != NEMA) & (v >= 0) & (v <= duz)
        x, ww = v[d].astype(float), w[d]
        if ww.sum() <= 0:
            return {'definisano_ha': 0.0, 'definisano_pct_validne': 0.0, 'medijana_dan': None, 'p10_dan': None, 'p90_dan': None,
                    'medijana_datum': None, 'p10_datum': None, 'p90_datum': None}
        o = {'definisano_ha': r(ww.sum(), 4), 'definisano_pct_validne': r(100 * ww.sum() / w[mask].sum())}
        for k, qq in (('p10', .1), ('medijana', .5), ('p90', .9)):
            dv = wq(x, ww, qq)
            o[k + '_dan'] = r(dv, 1)
            o[k + '_datum'] = datum_dana(pocetak, dv)
        o['najraniji_datum'], o['najkasniji_datum'] = datum_dana(pocetak, x.min()), datum_dana(pocetak, x.max())
        return o

    stat = []
    for rule, mask in rules.items():
        v = float(w[mask].sum())
        pct = min(100.0, 100 * v / area)  # рубни удели у покретном зарезу
        row = {'pravilo': rule, 'valid_ha': min(v, area), 'valid_pct': pct, 'bez_osmatranja_pct': 100 - pct,
               'statut': 'validno' if v else 'nema_validnih_piksela'}
        if v:
            row['scd_dana'] = tezinski(scd, mask)
            row['scd_hektar_dana'] = r((w[mask] * scd[mask]).sum(), 1)
            row['scd_klase_ha'] = {o: r(w[mask & (scd >= a) & (scd < bb)].sum(), 4) for a, bb, o in SCD_KLASE}
            row['ha_scd_ge_60'] = r(w[mask & (scd >= 60)].sum(), 4)
            row['sco'] = fenologija(sco, mask)
            row['scm'] = fenologija(scm, mask)
        else:
            row.update(scd_dana=None, scd_hektar_dana=None, scd_klase_ha=None, ha_scd_ge_60=None, sco=None, scm=None)
        stat.append(row)
    sve = w[u].sum()
    kval = {'scd_qa_pct_povrsine': {str(k): r(100 * w[u & (q == k)].sum() / sve) for k in range(4)},
            'scd_qa_nema_pct': r(100 * w[u & ~qv].sum() / sve),
            'scd_qa_3_zbog_scd_ispod_60_pct': r(100 * w[u & (q == 3) & raw & (scd < 60)].sum() / sve),
            'nobs': tezinski(L['NOBS'], u & (L['NOBS'] != NEMA)),
            'sco_qa_dana': tezinski(L['SCO-QA'], raw & (L['SCO-QA'] != NEMA)),
            'scm_qa_dana': tezinski(L['SCM-QA'], raw & (L['SCM-QA'] != NEMA)),
            'opis_klasa': QA_OPIS}
    payload = {'schema_version': 1, 'proizvod': 'SP', 'datum_proizvoda': pocetak.isoformat(), 'sezona': f'{g0}/{g0 + 1}',
               'product_id': p['Id'], 'naziv': name, 'granica_sha256': sha(gb), 'area_ha': area, 'rezolucija_m': 20,
               'publication_utc': p.get('PublicationDate'), 'modification_utc': p.get('ModificationDate'),
               'dana_u_sezoni': duz, 'dan_0': pocetak.isoformat(), 'statistika': stat, 'kvalitet': kval,
               'upozorenje': ('SCO и SCM постоје само где је SCD ≥ 60 дана и описују најдужи снежни период. '
                              'Copernicus додељује SCD-QA 3 сваком пикселу са SCD < 60 дана, па правило qa1 систематски '
                              'изоставља краће трајање и не замењује просек целог ПИО. Сателитска процена, не висина снега.')}
    (out / 'statistika.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')

    # Слојеви атласа: изворна мрежа, uint16; IZVAN изван ПИО, NEMA_SLOJ нема податка, NEDEF није дефинисано (SCD < 60).
    def pisi(ime, arr):
        with rasterio.open(out / ime, 'w', driver='GTiff', height=arr.shape[0], width=arr.shape[1], count=1, dtype='uint16',
                           crs='EPSG:32634', transform=t, nodata=IZVAN, compress='deflate') as dst:
            dst.write(arr.astype('uint16'), 1)
    pisi('sloj_scd.tif', np.where(u, np.where(raw, scd, NEMA_SLOJ), IZVAN))
    for k, v in (('sco', sco), ('scm', scm)):
        ok = raw & (scd >= SCD_MIN_SCO) & (v != NEMA) & (v <= duz)
        pisi(f'sloj_{k}.tif', np.where(u, np.where(ok, v, np.where(raw & (scd < SCD_MIN_SCO), NEDEF, NEMA_SLOJ)), IZVAN))
    pisi('sloj_qa.tif', np.where(u, np.where(qv, q, NEMA_SLOJ), IZVAN))
    if not karte:
        return payload
    karte_sp(out, g, b, pocetak, {k: (out / f'sloj_{k}.tif') for k in ('scd', 'sco', 'scm', 'qa')})
    return payload


def karte_sp(out, g, b, pocetak, slojevi):
    """Статичке карте (PNG) у изворној мрежи, фиксне класе исте за све сезоне."""
    import rasterio
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap, BoundaryNorm
    from matplotlib.patches import Patch
    from matplotlib.ticker import FuncFormatter
    import atlas_boje as ab
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10})
    sez = f'{pocetak.year}/{pocetak.year + 1}'
    for k, f in slojevi.items():
        with rasterio.open(f) as s:
            a = s.read(1).astype(np.int64)
        klase, legenda = ab.sp_klase(k, a, pocetak)
        fig, ax = plt.subplots(figsize=(10, 4.6), layout='constrained')
        boje = [c for c, _ in legenda]
        img = np.ma.masked_less(klase, 0)
        ax.imshow(img, extent=(b.left, b.right, b.bottom, b.top), cmap=ListedColormap(boje),
                  norm=BoundaryNorm(np.arange(len(boje) + 1) - .5, len(boje)), interpolation='nearest')
        for poly in ([g] if g.geom_type == 'Polygon' else g.geoms):
            ax.plot(*poly.exterior.xy, color='#28343e', lw=.7)
        naslov = {'scd': 'трајање снежног покривача (SCD)', 'sco': 'почетак најдужег снежног периода (SCO)',
                  'scm': 'крај најдужег снежног периода (SCM)', 'qa': 'квалитет процене трајања (SCD-QA)'}[k]
        ax.set(xlim=(g.bounds[0] - 250, g.bounds[2] + 250), ylim=(g.bounds[1] - 250, g.bounds[3] + 250),
               title=f'ПИО „Рајац“ • сезона {sez} • {naslov}', xlabel='UTM 34N, исток (km)', ylabel='север (km)')
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x, p: f'{x / 1000:.0f}'))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda x, p: f'{x / 1000:.1f}'))
        ax.legend(handles=[Patch(facecolor=c, edgecolor='#555', lw=.3, label=o) for c, o in legenda], loc='center left',
                  bbox_to_anchor=(1.01, .5), fontsize=8, frameon=False)
        fig.text(.5, .005, 'Copernicus CLMS Snow Phenology S2, 20 m. Сателитска процена, не висина снега.', ha='center', fontsize=8)
        fig.savefig(out / f'karta_{k}.png', dpi=120)
        plt.close(fig)


if __name__ == '__main__':
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    a = argparse.ArgumentParser()
    a.add_argument('package', type=Path)
    a.add_argument('boundary', type=Path)
    a.add_argument('output', type=Path)
    x = a.parse_args()
    run(x.package, x.boundary, x.output)
