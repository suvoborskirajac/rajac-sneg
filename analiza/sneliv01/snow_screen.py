#!/usr/bin/env python3
"""Screen Rajac parcel-season pairs for spatial support and observed snow retreat."""

import argparse
import csv
import hashlib
import io
import json
import re
from datetime import date
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from osgeo import gdal, ogr, osr


gdal.UseExceptions()
ogr.UseExceptions()
FILES = {
    2016: ('450cddaae1f941309c0da9805cdc46c767347fed511269e2fd68abcd1b35518e', 17027805038),
    2017: ('271dc18bd152cbd2b3d0139c39f1d3b1da8b2bef646c305dc5cc4aad9a9b12e6', 17026218524),
    2018: ('960d90b1629bfc56410594bf70022f1c37150d913bcf59b2bc91193cb1019b3f', 17027805125),
    2019: ('4c8bbf82ccc647a56d4eef83fc5c583b8f41fea3b16ffe82be0dd0c8888cad3a', 17025093636),
    2020: ('aa315fab1d285ecd75b1c284bd798c8a00a42e459eb38d2310f87ccede31e8c7', 17025689054),
    2021: ('ef7ba676ddd8a6cb0a4ad457cf1a0df1cdc931b6c24472f9d55d64b356ee16a9', 17026974732),
    2022: ('373182862a5f0f1e72978a922515cb0967104e25137287aefcfbeae70e220378', 17026578322),
    2023: ('1253cdfadd347b788af3f44e7f5c49c48dad27825174987f7d621f6ee4a1f389', 17025639172),
}
MIN_CELLS = 20
MIN_VALID_FRACTION = 0.70
PRESENCE_FRACTION = 0.10
MAX_GAP = 21
MEM_RASTER = gdal.GetDriverByName('MEM')
MEM_VECTOR = ogr.GetDriverByName('Memory')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def original(directory, year):
    with ZipFile(directory / f'RAJAC-SNEG-{year}-github.zip') as wrapper:
        data = wrapper.read(f'RAJAC-SNEG-{year}.zip')
    if sha(data) != FILES[year][0]:
        raise ValueError('Original archive differs from the repository register')
    return ZipFile(io.BytesIO(data))


def grid_of(dataset):
    return (dataset.RasterXSize, dataset.RasterYSize, dataset.GetGeoTransform(),
            dataset.GetSpatialRef().GetAuthorityCode(None))


def read_tif(archive, member):
    path = '/vsimem/rvri-coverage.tif'
    gdal.FileFromMemBuffer(path, archive.read(member))
    try:
        with gdal.Open(path) as ds:
            return ds.ReadAsArray(), grid_of(ds)
    finally:
        gdal.Unlink(path)


def snow_observations(archive, year):
    pattern = re.compile(r'_(T\w{5})_(\d{8})T')
    seen = {}
    for member in sorted(archive.namelist()):
        if not member.startswith('FSC/') or not member.endswith('_FSCOG.tif'):
            continue
        _, digits = pattern.search(member).groups()
        day = date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))
        if day.year != year + 1 or day.month > 5:
            continue
        values, grid = read_tif(archive, member)
        quality, qa_grid = read_tif(archive, member.removesuffix('.tif') + '-QA.tif')
        if grid != qa_grid:
            raise ValueError(f'QA grid differs: {member}')
        valid = (values <= 100) & (quality <= 1)
        total = int(valid.sum())
        if day not in seen or total > seen[day][0]:
            seen[day] = (total, values, valid, grid, member)
    return dict(sorted(seen.items()))


def srid(code):
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(code)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


def transform(geometry, converter):
    shape = ogr.CreateGeometryFromJson(json.dumps(geometry)).MakeValid()
    shape.Transform(converter)
    return shape


def polygons(description):
    if description['type'] == 'FeatureCollection':
        return [feature['geometry'] for feature in description['features']]
    if description['type'] == 'Feature':
        return [description['geometry']]
    return [description]


def surface(zones, grid, additive=False):
    width, height, transform_grid, _ = grid
    ds = MEM_RASTER.Create('', width, height, 1, gdal.GDT_Int32)
    ds.SetGeoTransform(transform_grid)
    ds.SetSpatialRef(srid(32634))
    document = MEM_VECTOR.CreateDataSource('')
    layer = document.CreateLayer('parcels', srid(32634))
    layer.CreateField(ogr.FieldDefn('zone', ogr.OFTInteger))
    for identifier, region in zones:
        row = ogr.Feature(layer.GetLayerDefn())
        row.SetField('zone', identifier)
        row.SetGeometry(region)
        layer.CreateFeature(row)
    options = ['ATTRIBUTE=zone']
    if additive:
        options.append('MERGE_ALG=ADD')
    if gdal.RasterizeLayer(ds, [1], layer, options=options) != 0:
        raise ValueError('Parcel rasterization failed')
    return ds.ReadAsArray()


def meadow_zones(source, boundary, grid):
    converter = osr.CoordinateTransformation(srid(4326), srid(32634))
    area = ogr.Geometry(ogr.wkbGeometryCollection)
    for shape in polygons(boundary):
        area.AddGeometry(transform(shape, converter))
    masks = [area.GetGeometryRef(i).Clone() for i in range(area.GetGeometryCount())]
    mask = surface([(1, shape) for shape in masks], grid) == 1
    parcels = []
    for feature in source['features']:
        p = feature['properties']
        if not str(p['kultura']).upper().startswith('ЛИВАДА') or p['suma_pct'] is None:
            continue
        if float(p['suma_pct']) >= 10 or float(p['povrsina_u_pio_m2']) < 8000:
            continue
        parcels.append((str(p['parcela_id']), p, transform(feature['geometry'], converter)))
    parcels.sort(key=lambda x: x[0])
    indices = list(enumerate((item[2] for item in parcels), 1))
    zones = surface(indices, grid)
    overlap = surface([(1, shape) for _, shape in indices], grid, additive=True) > 1
    zones[~mask | overlap] = 0
    counts = np.bincount(zones.ravel(), minlength=len(parcels) + 1)
    return parcels, zones, counts, int((overlap & mask).sum())


def screen(scenes, zones, counts):
    by_parcel = [[] for _ in counts]
    for day, (_, fsc, valid, _, _) in scenes.items():
        ids = zones[valid]
        valid_counts = np.bincount(ids, minlength=len(counts))
        totals = np.bincount(ids, weights=fsc[valid], minlength=len(counts))
        for i in np.flatnonzero((counts >= MIN_CELLS) & (valid_counts >= counts * MIN_VALID_FRACTION)):
            if i:
                fraction = totals[i] / (100 * valid_counts[i])
                by_parcel[i].append((day, fraction, valid_counts[i] / counts[i]))
    return by_parcel


def window(days, cells):
    row = dict(valid_dates=len(days), snow_dates=0, last_snow='', first_clear='', interval_days='',
               min_endpoint_coverage='', status='insufficient_cells' if cells < MIN_CELLS else 'no_observed_snow')
    if cells < MIN_CELLS:
        return row
    snow = [item for item in days if item[1] >= PRESENCE_FRACTION]
    row['snow_dates'] = len(snow)
    if not snow:
        return row
    last = snow[-1]
    row['last_snow'] = last[0].isoformat()
    row['status'] = 'no_clear_after_snow'
    clear = next((item for item in days if item[0] > last[0] and item[1] == 0), None)
    if clear:
        delta = (clear[0] - last[0]).days
        row.update(first_clear=clear[0].isoformat(), interval_days=delta,
                   min_endpoint_coverage=round(min(clear[2], last[2]), 6),
                   status='interval_eligible' if delta <= MAX_GAP else 'interval_over_21_days')
    return row


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source', type=Path)
    cli.add_argument('outfile', type=Path)
    args = cli.parse_args()
    features = json.loads((args.source / 'parcele-rajac.geojson').read_bytes())
    rows = []
    common_grid = None
    for year in FILES:
        with original(args.source, year) as archive:
            scenes = snow_observations(archive, year)
            grid = next(iter(scenes.values()))[3]
            if grid[3] != '32634' or any(value[3] != grid for value in scenes.values()):
                raise ValueError('Unexpected or inconsistent source georeferencing')
            boundary = archive.read('granica_radna.geojson')
            if common_grid is None:
                common_grid = (grid, sha(boundary))
                parcels, zones, counts, overlaps = meadow_zones(features, json.loads(boundary), grid)
            elif common_grid != (grid, sha(boundary)):
                raise ValueError('The grid and working boundary must match between seasons')
            observations = screen(scenes, zones, counts)
            for idx, (key, p, _) in enumerate(parcels, 1):
                rows.append(dict(season=f'{year}/{year + 1}', parcel_id=key, ko=p['ko'], parcel=p['broj'],
                                 fsc_cells=int(counts[idx]), season_fsc_dates=len(scenes),
                                 **window(observations[idx], counts[idx])))
    with args.outfile.open('x', newline='', encoding='utf-8-sig') as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f'{len(parcels)} mapped candidate plots, {len(rows)} records, {overlaps} excluded overlapping cells')
    for year in FILES:
        items = [row for row in rows if row['season'] == f'{year}/{year + 1}']
        print(items[0]['season'], len(items), 'scenes', items[0]['season_fsc_dates'],
              {status: sum(row['status'] == status for row in items) for status in sorted({row['status'] for row in items})})
    print('parcel Ба 1910:', [row for row in rows if row['ko'] == 'БА' and row['parcel'] == '1910'])


if __name__ == '__main__':
    main()
