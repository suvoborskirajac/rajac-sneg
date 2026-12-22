#!/usr/bin/env python3
"""Check both FSC endpoints on the same native 20 m parcel pixels."""

import argparse
import csv
import json
from collections import Counter
from datetime import date
from pathlib import Path

import numpy as np

from snow_screen import (FILES, MAX_GAP, MIN_CELLS, MIN_VALID_FRACTION, PRESENCE_FRACTION,
                         meadow_zones, original, sha, snow_observations)


def audited_overlap(root, rows):
    features = json.loads((root / "parcele-rajac.geojson").read_bytes())
    reference = None
    for year in FILES:
        with original(root, year) as archive:
            boundary = archive.read("granica_radna.geojson")
            readings = snow_observations(archive, year)
            grid = next(iter(readings.values()))[3]
            if any(scene[3] != grid for scene in readings.values()):
                raise ValueError("Inconsistent grid within snow season")
            identity = grid, sha(boundary)
            if reference is None:
                parcels, zones, totals, _ = meadow_zones(features, json.loads(boundary), grid)
                by_id = {item[0]: i for i, item in enumerate(parcels, 1)}
                reference = identity
            elif reference != identity:
                raise ValueError("Snow seasons differ in grid or boundary")
            for row in rows:
                if row["season"] != f"{year}/{year + 1}" or row["status"] != "interval_eligible":
                    continue
                key = by_id[row["parcel_id"]]
                if str(totals[key]) != row["fsc_cells"]:
                    raise ValueError("Parcel pixel count differs from initial screening")
                last = readings[date.fromisoformat(row["last_snow"])]
                clear = readings[date.fromisoformat(row["first_clear"])]
                parcel = zones == key
                shared = parcel & last[2] & clear[2]
                n = int(np.count_nonzero(shared))
                shared_share = n / totals[key]
                last_fsc = float(np.mean(last[1][shared]) / 100) if n else None
                clear_fsc = float(np.mean(clear[1][shared]) / 100) if n else None
                accepted = (shared_share >= MIN_VALID_FRACTION and last_fsc >= PRESENCE_FRACTION and clear_fsc == 0
                            and int(row["fsc_cells"]) >= MIN_CELLS and int(row["interval_days"]) <= MAX_GAP)
                yield {**row, "shared_fsc_pixels": n, "shared_fsc_fraction": round(float(shared_share), 6),
                       "last_fsc_on_shared": round(last_fsc, 6) if last_fsc is not None else None,
                       "clear_fsc_on_shared": round(clear_fsc, 6) if clear_fsc is not None else None,
                       "last_product": last[4].split("/")[1], "clear_product": clear[4].split("/")[1],
                       "shared_snow_support": "passed" if accepted else "insufficient_or_changed_snow_fraction"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("screen", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.screen.open(encoding="utf-8-sig", newline="") as file:
        result = list(audited_overlap(args.source, list(csv.DictReader(file))))
    if not result:
        raise ValueError("No eligible intervals to audit")
    with args.output.open("x", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(result[0]))
        writer.writeheader()
        writer.writerows(result)
    print(dict(Counter(row["shared_snow_support"] for row in result)))
