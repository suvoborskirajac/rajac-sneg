"""Слојеви интерактивног дневног атласа.

Из слоја sloj_<pravilo>.tif (UTM 34N, изворна мрежа; 0–100 снежна фракција,
254 изван ПИО, 255 нема поузданог осматрања) прави провидни PNG у Web Mercator-у
(EPSG:3857) и враћа границе у WGS84 за Leaflet imageOverlay.

Боје: снежна фракција у 5 класа (фиксне границе, исте за све датуме и сезоне);
„нема поузданог осматрања“ је сива шрафура, никада боја „без снега“.
"""
import io, json
from pathlib import Path
import numpy as np

KLASE = [  # (od, do_iskljucivo, RGBA, opis)
    (0, 5, (205, 170, 125, 150), '0–5 % (без снега)'),
    (5, 25, (198, 219, 239, 190), '5–25 %'),
    (25, 50, (107, 174, 214, 210), '25–50 %'),
    (50, 75, (33, 113, 181, 225), '50–75 %'),
    (75, 101, (8, 48, 107, 235), '75–100 %'),
]
BEZ_OSMATRANJA = (120, 120, 120, 150)
LEGENDA = {'jedinica': '% снежне фракције пиксела',
           'klase': [{'od': a, 'do': min(b, 100), 'boja': '#%02x%02x%02x' % c[:3], 'opis': o} for a, b, c, o in KLASE],
           'bez_osmatranja': {'boja': '#787878', 'opis': 'нема поузданог осматрања (облаци, сенка, QA)'},
           'napomena': 'Сива шрафура није дан без снега. Изван границе ПИО слој је провидан.'}


def obojeni_png(tif_bytes, sirina_max=1400):
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.warp import calculate_default_transform, reproject, Resampling, transform_bounds
    from PIL import Image
    with MemoryFile(tif_bytes) as mem, mem.open() as src:
        dst_t, w, h = calculate_default_transform(src.crs, 'EPSG:3857', src.width, src.height, *src.bounds)
        arr = np.full((h, w), 254, dtype='uint8')
        reproject(rasterio.band(src, 1), arr, src_transform=src.transform, src_crs=src.crs, dst_transform=dst_t,
                  dst_crs='EPSG:3857', resampling=Resampling.nearest, src_nodata=254, dst_nodata=254)
        l, b = dst_t * (0, h)
        r, t = dst_t * (w, 0)
        zapad, jug, istok, sever = transform_bounds('EPSG:3857', 'EPSG:4326', l, b, r, t)
    rgba = np.zeros((h, w, 4), dtype='uint8')
    for a, b_, c, _ in KLASE:
        m = (arr >= a) & (arr < b_) & (arr <= 100)
        rgba[m] = c
    nema = arr == 255
    yy, xx = np.indices(arr.shape)
    srafura = ((xx + yy) % 6) < 2
    rgba[nema] = (200, 200, 200, 90)
    rgba[nema & srafura] = BEZ_OSMATRANJA
    img = Image.fromarray(rgba, 'RGBA')
    if w > sirina_max:
        img = img.resize((sirina_max, round(h * sirina_max / w)), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    return buf.getvalue(), [[round(jug, 6), round(zapad, 6)], [round(sever, 6), round(istok, 6)]]


def slojevi_iz_analize(zip_path, datum, vrsta, cilj):
    """Враћа {pravilo: {'png': ime, 'granice': [[S,W],[N,E]]}} и уписује PNG у cilj."""
    import zipfile
    out = {}
    with zipfile.ZipFile(zip_path) as z:
        for pravilo in ('raw', 'qa1'):
            ime = f'sloj_{pravilo}.tif'
            if ime not in z.namelist():
                continue
            png, granice = obojeni_png(z.read(ime))
            naziv = f'sloj-{datum}-{vrsta}-{pravilo}.png'
            (Path(cilj) / naziv).write_bytes(png)
            out[pravilo] = {'png': naziv, 'granice': granice}
    return out
