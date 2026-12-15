"""Провера радне границе ПИО „Рајац“ према потврђеној GIS граници (1.768,23 ha).

Радна граница (ulazi/granica_radna.geojson) користи се за све прорачуне; њен SHA-256 је записан
у сваком сачуваном пакету, па се не мења. GIS граница (konfiguracija/granica_GIS_PIO_Rajac.geojson,
„Граница заштићеног предела“ из ПИО РАЈАЦ.kmz) служи као независна потврда.

Покретање: python operativni/proveri_granicu.py [--input ulazi] [--izlaz granica-provera.json]
Излаз 0 = граница потврђена; 1 = одступање веће од дозвољеног.
"""
import argparse, hashlib, json, sys
from pathlib import Path

POTVRDJENO_HA = 1768.23
DOZVOLJENO_HA = 0.05      # заокруживање на 0,01 ha уз резерву
DOZVOLJENO_M = 1.0        # највеће растојање између граница (Хаусдорф)


def ucitaj(put):
    from shapely.geometry import shape
    from shapely.ops import unary_union, transform
    from pyproj import Transformer
    d = json.loads(Path(put).read_text(encoding='utf-8'))
    feats = d['features'] if d.get('type') == 'FeatureCollection' else [d]
    g = unary_union([shape(f['geometry']) for f in feats])
    return transform(Transformer.from_crs(4326, 32634, always_xy=True).transform, g)


def proveri(radna, gis):
    r, g = ucitaj(radna), ucitaj(gis)
    rez = {'potvrdjena_povrsina_ha': POTVRDJENO_HA, 'crs_racuna': 'EPSG:32634 (UTM 34N)',
           'radna': {'datoteka': Path(radna).name, 'sha256': hashlib.sha256(Path(radna).read_bytes()).hexdigest(),
                     'povrsina_ha': round(r.area / 1e4, 4), 'temena': len(r.exterior.coords) if r.geom_type == 'Polygon' else None,
                     'ispravna': r.is_valid},
           'gis': {'datoteka': Path(gis).name, 'sha256': hashlib.sha256(Path(gis).read_bytes()).hexdigest(),
                   'povrsina_ha': round(g.area / 1e4, 4), 'temena': len(g.exterior.coords) if g.geom_type == 'Polygon' else None,
                   'ispravna': g.is_valid},
           'hausdorff_m': round(r.hausdorff_distance(g), 3),
           'simetricna_razlika_m2': round(r.symmetric_difference(g).area, 1)}
    rez['razlika_radna_potvrdjena_ha'] = round(abs(rez['radna']['povrsina_ha'] - POTVRDJENO_HA), 4)
    rez['potvrdjena'] = (r.is_valid and g.is_valid and rez['razlika_radna_potvrdjena_ha'] <= DOZVOLJENO_HA
                         and abs(rez['gis']['povrsina_ha'] - POTVRDJENO_HA) <= DOZVOLJENO_HA and rez['hausdorff_m'] <= DOZVOLJENO_M)
    return rez


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('--input', type=Path, default=Path('ulazi'))
    a.add_argument('--gis', type=Path, default=Path(__file__).resolve().parent.parent / 'konfiguracija/granica_GIS_PIO_Rajac.geojson')
    a.add_argument('--izlaz', type=Path)
    x = a.parse_args()
    rez = proveri(x.input / 'granica_radna.geojson', x.gis)
    t = json.dumps(rez, ensure_ascii=False, indent=1)
    print(t)
    if x.izlaz:
        x.izlaz.write_text(t, encoding='utf-8')
    sys.exit(0 if rez['potvrdjena'] else 1)
