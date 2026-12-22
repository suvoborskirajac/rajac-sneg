#!/usr/bin/env python3
"""Measure common FSC and HR-VPP support on the native SOSD 10 m grid."""

import argparse
import calendar
import csv
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
from osgeo import gdal

from snow_screen import (FILES, MIN_VALID_FRACTION, PRESENCE_FRACTION,
                         meadow_zones, original, sha, snow_observations)


def fine_grid(snow_grid):
    width, height, (x, dx, shear_x, y, shear_y, dy), crs = snow_grid
    if (dx, dy, shear_x, shear_y, crs) != (20, -20, 0, 0, "32634"):
        raise ValueError("Expected an unrotated 20 m snow grid in EPSG:32634")
    return width * 2, height * 2, (x, 10, 0, y, 0, -10), crs


def read_window(path, grid):
    width, height, (x, dx, _, y, _, dy), crs = grid
    with gdal.Open(str(path)) as raster:
        band = raster.GetRasterBand(1)
        spatial = raster.GetSpatialRef()
        rx, rdx, sx, ry, sy, rdy = raster.GetGeoTransform()
        if spatial is None or spatial.GetAuthorityCode(None) != crs or (rdx, rdy, sx, sy) != (dx, dy, 0, 0):
            raise ValueError(f"Unexpected CRS or pixel size: {path.name}")
        row, column = (y - ry) / dy, (x - rx) / dx
        start_row, start_col = round(row), round(column)
        if abs(row - start_row) > 1e-6 or abs(column - start_col) > 1e-6:
            raise ValueError(f"Non-aligned raster grid: {path.name}")
        if (start_row < 0 or start_col < 0 or start_row + height > raster.RasterYSize
                or start_col + width > raster.RasterXSize):
            raise ValueError(f"Raster does not cover the required snow grid: {path.name}")
        return band.ReadAsArray(start_col, start_row, width, height), band.GetNoDataValue()


def read_phenology(source, item, grid, year):
    paths = {key: source / Path(urlsplit(item["assets"][key]["href"]).path).name for key in ("SOSD", "QFLAG")}
    (encoded, no_date), (quality, no_quality) = (read_window(path, grid) for path in paths.values())
    if not np.issubdtype(encoded.dtype, np.integer) or encoded.dtype.itemsize < 2:
        raise ValueError(f"SOSD requires a raster that can store full YYDOY codes: {paths['SOSD'].name}")
    day = encoded.astype(np.int32) % 1000
    years = encoded // 1000
    nominal = years == year % 100
    good_quality = (quality >= 7) & (quality <= 10)
    if no_quality is not None:
        good_quality &= quality != no_quality
    # Include legitimate cross-year values in the diagnostic count, including leap day 366.
    earliest, latest = (year - 1) % 100, (year + 1) % 100
    adjacent = (years == earliest) | nominal | (years == latest)
    leap = np.isin(years, [y % 100 for y in (year - 1, year, year + 1) if calendar.isleap(y)])
    has_date = adjacent & (day >= 1) & (day <= 365 + leap)
    if no_date is not None:
        has_date &= encoded != no_date
    return day, has_date & nominal & good_quality, has_date & ~nominal & good_quality, paths


def finer(array):
    return array.repeat(2, axis=0).repeat(2, axis=1)


def counts(labels, mask, size, values=None):
    return np.bincount(labels[mask], weights=values[mask] if values is not None else None, minlength=size)


def per_pair(labels, size, last, clear, days, phenology_valid):
    both_snow = finer(last[2] & clear[2])
    overlap = both_snow & phenology_valid
    return (counts(labels, both_snow, size), counts(labels, overlap, size), counts(labels, overlap, size, days),
            counts(labels, overlap, size, finer(last[1])), counts(labels, overlap, size, finer(clear[1])))


def audit(source, screen, manifest, only_year):
    features = json.loads((source / "parcele-rajac.geojson").read_bytes())
    catalogue = {int(x["time"][:4]): x for x in manifest["items"]}
    reference = None
    for season in FILES:
        year = season + 1
        if only_year is not None and year != only_year:
            continue
        entries = [x for x in screen if x["season"] == f"{season}/{year}" and x["shared_snow_support"] == "passed"]
        if not entries:
            continue
        with original(source, season) as archive:
            snow = snow_observations(archive, season)
            native_grid = next(iter(snow.values()))[3]
            if any(s[3] != native_grid for s in snow.values()):
                raise ValueError("Inconsistent snow grid")
            boundary = archive.read("granica_radna.geojson")
            grid = fine_grid(native_grid)
            key = grid, sha(boundary)
            if reference is None:
                parcels, labels, area, _ = meadow_zones(features, json.loads(boundary), grid)
                by_id = {p[0]: n for n, p in enumerate(parcels, 1)}
                reference = key
            elif reference != key:
                raise ValueError("Working grid or boundary differs between years")
            days, phen_valid, other_year, paths = read_phenology(source, catalogue[year], grid, year)
            phen_pixels = counts(labels, phen_valid, len(area))
            outside_year = counts(labels, other_year, len(area))
            pairs = {}
            for row in entries:
                i = by_id[row["parcel_id"]]
                dates = date.fromisoformat(row["last_snow"]), date.fromisoformat(row["first_clear"])
                last, clear = (snow[d] for d in dates)
                if (last[4].split("/")[1], clear[4].split("/")[1]) != (row["last_product"], row["clear_product"]):
                    raise ValueError("Archive endpoints differ from the snow overlap table")
                if dates not in pairs:
                    pairs[dates] = per_pair(labels, len(area), last, clear, days, phen_valid)
                valid_snow, common, sum_days, sum_last, sum_clear = pairs[dates]
                parcel_area = int(area[i])
                n = int(common[i])
                share = n / parcel_area if parcel_area else 0.0
                last_fraction = float(sum_last[i] / (n * 100)) if n else None
                clear_fraction = float(sum_clear[i] / (n * 100)) if n else None
                meets = share >= MIN_VALID_FRACTION and last_fraction >= PRESENCE_FRACTION and clear_fraction == 0
                yield {
                    **row, "parcel_cells_10m": parcel_area, "fsc_shared_cells_10m": int(valid_snow[i]),
                    "valid_phenology_cells_10m": int(phen_pixels[i]), "other_year_phenology_cells_10m": int(outside_year[i]),
                    "joint_valid_cells_10m": n, "joint_valid_fraction": round(share, 6),
                    "joint_greenup_day_since_jan1": round(float(sum_days[i] / n - 1), 6) if n else None,
                    "joint_last_snow_fraction": last_fraction, "joint_first_clear_fraction": clear_fraction,
                    "joint_status": "passed" if meets else "failed", "sosd_file": paths["SOSD"].name,
                    "qflag_file": paths["QFLAG"].name,
                }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("snow_overlap", type=Path)
    parser.add_argument("stac_manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--year", type=int, choices=tuple(y + 1 for y in FILES))
    args = parser.parse_args()
    with args.snow_overlap.open(encoding="utf-8-sig", newline="") as infile:
        rows = list(audit(args.source, list(csv.DictReader(infile)), json.loads(args.stac_manifest.read_bytes()), args.year))
    if not rows:
        raise ValueError("No parcel/season combinations to compare")
    with args.output.open("x", encoding="utf-8-sig", newline="") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{sum(r['joint_status'] == 'passed' for r in rows)} of {len(rows)} parcel/seasons pass joint support")
