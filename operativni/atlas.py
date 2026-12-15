"""Слојеви интерактивног атласа.

Из слоја sloj_<pravilo>.tif (UTM 34N, изворна мрежа) прави провидни PNG у Web Mercator-у
(EPSG:3857) и враћа границе у WGS84 за Leaflet imageOverlay.

FSC/GFSC: 0–100 снежна фракција, 254 изван ПИО, 255 нема поузданог осматрања.
SP: SCD дана, SCO/SCM дан у сезони, SCD-QA; 65534 изван ПИО, 65535 нема податка,
65533 SCO/SCM није дефинисано (SCD < 60 дана).

Боје и класе су фиксне за све датуме и сезоне (analiza/atlas_boje.py).
„Нема поузданог осматрања“ је сива шрафура, никада боја најниже класе.

Назив слоја је јединствен по производу, времену осматрања, ревизији и правилу:
  sloj-<датум>-<врста>-<осматрање>-<верзија>-<ревизија>-<правило>.png
  осматрање: T<ччммсс>-S2<A|B|C> (FSC), P7D (GFSC), P1Y (SP); ревизија: 8 хекс. знакова кључа ревизије у бази.
Пример: sloj-2025-04-25-FSC-T093825-S2B-V200-1a2b3c4d-raw.png
"""
import hashlib, io, re
from pathlib import Path
import numpy as np
import atlas_boje as ab

KLASE = ab.FRAKCIJA
BEZ_OSMATRANJA = (120, 120, 120, 150)
LEGENDA = {'jedinica': '% снежне фракције пиксела',
           'klase': [{'od': a, 'do': min(b, 100), 'boja': '#%02x%02x%02x' % c[:3], 'opis': o} for a, b, c, o in KLASE],
           'bez_osmatranja': {'boja': '#787878', 'opis': 'нема поузданог осматрања (облаци, сенка, QA)'},
           'napomena': 'Сива шрафура није дан без снега. Испод 5 % не значи сигурно без снега. Изван границе ПИО слој је провидан.'}
SP_SLOJEVI = ('scd', 'sco', 'scm', 'qa')
PRAVILA = {'FSC': ('raw', 'qa1'), 'GFSC': ('raw', 'qa1'), 'SP': SP_SLOJEVI}
OBRAZAC = re.compile(r'\Asloj-\d{4}-\d{2}-\d{2}-(FSC|GFSC|SP)-(T\d{6}-S2[A-D]|P7D|P1Y)-V\d{3}-[0-9a-f]{8}-(raw|qa1|scd|sco|scm|qa)\.png\Z')


def oznaka(naziv, kljuc):
    """Јединствена ознака осматрања и ревизије производа (део назива слоја и карте)."""
    m = re.search(r'_T34TDP_(\d{8})(?:T(\d{6})_(S2[A-D])|P7D_COMB|P1Y_S2)_(V\d{3})\Z', naziv)
    if m is None:
        raise ValueError('Neocekivan naziv proizvoda ' + naziv)
    vreme = f'T{m[2]}-{m[3]}' if m[2] else ('P7D' if 'P7D' in naziv else 'P1Y')
    return f'{vreme}-{m[4]}-{hashlib.sha256(kljuc.encode()).hexdigest()[:8]}'


def ime_sloja(datum, vrsta, oz, pravilo):
    ime = f'sloj-{datum}-{vrsta}-{oz}-{pravilo}.png'
    if not OBRAZAC.match(ime):
        raise ValueError('Neispravan naziv sloja ' + ime)
    return ime


def _u_mercator(tif_bytes, nodata):
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.warp import calculate_default_transform, reproject, Resampling, transform_bounds
    with MemoryFile(tif_bytes) as mem, mem.open() as src:
        dst_t, w, h = calculate_default_transform(src.crs, 'EPSG:3857', src.width, src.height, *src.bounds)
        arr = np.full((h, w), nodata, dtype=src.dtypes[0])
        reproject(rasterio.band(src, 1), arr, src_transform=src.transform, src_crs=src.crs, dst_transform=dst_t,
                  dst_crs='EPSG:3857', resampling=Resampling.nearest, src_nodata=nodata, dst_nodata=nodata)
        l, b = dst_t * (0, h)
        r, t = dst_t * (w, 0)
        zapad, jug, istok, sever = transform_bounds('EPSG:3857', 'EPSG:4326', l, b, r, t)
    return arr, [[round(jug, 6), round(zapad, 6)], [round(sever, 6), round(istok, 6)]]


def _png(rgba, sirina_max):
    from PIL import Image
    h, w = rgba.shape[:2]
    img = Image.fromarray(rgba, 'RGBA')
    if w > sirina_max:
        img = img.resize((sirina_max, round(h * sirina_max / w)), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    return buf.getvalue()


def _srafura(maska, rgba):
    yy, xx = np.indices(maska.shape)
    s = ((xx + yy) % 6) < 2
    rgba[maska] = (200, 200, 200, 90)
    rgba[maska & s] = BEZ_OSMATRANJA


def obojeni_png(tif_bytes, sirina_max=1400):
    """Снежна фракција FSC/GFSC."""
    arr, granice = _u_mercator(tif_bytes, 254)
    rgba = np.zeros(arr.shape + (4,), dtype='uint8')
    for a, b_, c, _ in KLASE:
        rgba[(arr >= a) & (arr < b_) & (arr <= 100)] = c
    _srafura(arr == 255, rgba)
    return _png(rgba, sirina_max), granice


def obojeni_sp_png(tif_bytes, k, pocetak, sirina_max=1400):
    """Годишња фенологија SP (SCD, SCO, SCM, SCD-QA)."""
    arr, granice = _u_mercator(tif_bytes, ab.IZVAN)
    kl, leg = ab.sp_klase(k, arr, pocetak)
    rgba = np.zeros(arr.shape + (4,), dtype='uint8')
    for i, (boja, opis) in enumerate(leg):
        m = kl == i
        if boja == ab.SIVO_NEMA:
            _srafura(m, rgba)
        else:
            rgba[m] = ab.hex_rgb(boja) + ((140,) if boja == ab.SIVO_NEDEF else (215,))
    return _png(rgba, sirina_max), granice


def slojevi_iz_analize(zip_path, datum, vrsta, cilj, naziv, kljuc):
    """Враћа {pravilo: {'png': ime, 'granice': [[S,W],[N,E]]}} и уписује PNG у cilj."""
    import zipfile
    from datetime import date
    oz = oznaka(naziv, kljuc)
    out = {}
    with zipfile.ZipFile(zip_path) as z:
        for pravilo in PRAVILA[vrsta]:
            ime = f'sloj_{pravilo}.tif'
            if ime not in z.namelist():
                continue
            if vrsta == 'SP':
                png, granice = obojeni_sp_png(z.read(ime), pravilo, date.fromisoformat(datum))
            else:
                png, granice = obojeni_png(z.read(ime))
            naziv_png = ime_sloja(datum, vrsta, oz, pravilo)
            (Path(cilj) / naziv_png).write_bytes(png)
            out[pravilo] = {'png': naziv_png, 'granice': granice}
    return out


def karte_iz_analize(zip_path, datum, vrsta, cilj, naziv, kljuc):
    """Статичке карте из пакета анализе: karta-<датум>-<врста>-<ознака>-<правило>.png."""
    import zipfile
    oz = oznaka(naziv, kljuc)
    out = {}
    with zipfile.ZipFile(zip_path) as z:
        for pravilo in PRAVILA[vrsta]:
            nm = f'karta_{pravilo}.png'
            if nm in z.namelist():
                ime = f'karta-{datum}-{vrsta}-{oz}-{pravilo}.png'
                (Path(cilj) / ime).write_bytes(z.read(nm))
                out[pravilo] = ime
    return out
