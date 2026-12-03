#!/usr/bin/env python3
"""TRIAL — how often is a pixel actually seen? Landsat (ours) vs HLS, around Cholila.

Toy test of whether HLS (Harmonized Landsat Sentinel-2) would shorten the gaps between
clear observations that the burn-probability series (step 03) is built on. Not a pipeline
step; it feeds `notebooks/hls_date_gaps.qmd`.

For a few random points around the 2015 Cholila fire, it lists every date on which each
point has a *clear* observation, from three sources:

  * `landsat`  — exactly what the pipeline uses: `utils.functions.get_landsat`
                 (L5/L7/L8/L9 C2 T1 L2, QA_PIXEL mask: dilated cloud, cirrus, cloud,
                 shadow, snow, water). The `sensor` is kept per row.
  * `hls_l30`  — NASA/HLS/HLSL30/v002 (L8/L9 only — HLS has no L7).
  * `hls_s30`  — NASA/HLS/HLSS30/v002 (S2A/S2B/S2C).

HLS is masked with Fmask bits 1-5 (cloud, adjacent cloud/shadow, shadow, snow/ice,
water), the closest match to our QA_PIXEL mask. Aerosol (bits 6-7) is not masked.

Output: one row per (source, sensor, pid, date) with a clear observation — duplicates
from overlapping paths/rows or MGRS tiles are left in, the notebook dedups by date.
Scenarios (Landsat alone, HLS alone, Landsat + S30, …) are built in the notebook as
unions of these date sets, so nothing here decides them.

Cost: one reduceRegions per (source, year), 4 in parallel, retried on 429 (the compute
project is shared with the network). Each finished (source, year) is cached under
`data/hls-trial-cache/`, so a killed run resumes.

Usage (from the repo root):
    $PYTHON collection-01/scripts/trial-hls_date_gaps.py
    $PYTHON collection-01/scripts/trial-hls_date_gaps.py --n-points 50 --start 2019 --end 2024
"""
import argparse
import csv
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import ee  # noqa: E402

from utils import constants as C  # noqa: E402
from utils import functions as F  # noqa: E402

CENTER = [-71.50, -42.55]          # centre of the 2015 Cholila scar (scripts/test-03-bp_ts.py)
OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "hls-trial")
CACHE_DIR = OUT_DIR + "-cache"     # one csv per (points, source, year); regenerable

# Fmask bits: 1 cloud, 2 adjacent to cloud/shadow, 3 cloud shadow, 4 snow/ice, 5 water.
_FMASK_BAD = sum(1 << b for b in (1, 2, 3, 4, 5))


def _hls(col_id, id_prop, n):
    """`sensor` = first `n` chars of the source product id (LC08/LC09, S2A/S2B/S2C)."""
    def prep(img):
        valid = img.select("Fmask").bitwiseAnd(_FMASK_BAD).eq(0)
        return (ee.Image(1).rename("v").updateMask(valid.And(img.select("B4").mask()))
                .copyProperties(img, ["system:time_start"])
                .set("sensor", ee.String(img.get(id_prop)).slice(0, n)))
    return col_id, prep


def collection(source, roi, start, end):
    if source == "landsat":
        col = F.get_landsat(roi, start, end)
        return col.map(lambda img: ee.Image(1).rename("v")
                       .updateMask(img.select("NIR").mask())
                       .copyProperties(img, ["system:time_start", "sensor"]))
    col_id, prep = {
        "hls_l30": _hls("NASA/HLS/HLSL30/v002", "LANDSAT_PRODUCT_ID", 4),
        "hls_s30": _hls("NASA/HLS/HLSS30/v002", "PRODUCT_URI", 3),
    }[source]
    return ee.ImageCollection(col_id).filterBounds(roi).filterDate(start, end).map(prep)


def clear_obs(source, year, points):
    """Rows (source, sensor, pid, date) for every clear point-observation in `year`."""
    col = collection(source, points.geometry(), f"{year}-01-01", f"{year + 1}-01-01")

    def per_image(img):
        date = ee.Date(img.get("system:time_start")).format("YYYY-MM-dd")
        fc = img.reduceRegions(points, ee.Reducer.first(), scale=30, crs="EPSG:32719")
        return (fc.filter(ee.Filter.notNull(["first"]))
                .map(lambda f: ee.Feature(None, {"pid": f.get("pid"), "date": date,
                                                 "sensor": img.get("sensor")})))

    feats = col.map(per_image).flatten()
    cols = feats.reduceColumns(ee.Reducer.toList(3), ["pid", "date", "sensor"]).get("list")
    for attempt in range(8):
        try:
            return [(source, s, int(p), d) for p, d, s in cols.getInfo()]
        except ee.EEException as e:   # the project is shared: 429s are routine, back off
            if "Too many" not in str(e) or attempt == 7:
                raise
            time.sleep(15 * 2 ** min(attempt, 3))


def cached_job(source, year, points, tag):
    """clear_obs, cached per (source, year) so a killed run resumes where it stopped."""
    path = os.path.join(CACHE_DIR, f"{tag}_{source}_{year}.csv")
    if os.path.exists(path):
        with open(path) as fh:
            return [(r[0], r[1], int(r[2]), r[3]) for r in csv.reader(fh)], True
    rows = clear_obs(source, year, points)
    with open(path + ".tmp", "w", newline="") as fh:
        csv.writer(fh).writerows(rows)
    os.replace(path + ".tmp", path)
    return rows, False


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n-points", type=int, default=100)
    ap.add_argument("--radius-km", type=float, default=15)
    ap.add_argument("--start", type=int, default=2016, help="first calendar year")
    ap.add_argument("--end", type=int, default=2025, help="last calendar year (inclusive)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workers", type=int, default=4,
                    help="parallel requests; keep low, the compute project is shared")
    args = ap.parse_args()

    ee.Initialize(project=C.GEE_PROJECT)
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(CACHE_DIR, exist_ok=True)
    tag = f"n{args.n_points}_r{args.radius_km:g}_s{args.seed}"

    roi = ee.Geometry.Point(CENTER).buffer(args.radius_km * 1000)
    pts = ee.FeatureCollection.randomPoints(roi, args.n_points, args.seed)
    pts = ee.FeatureCollection(pts.toList(args.n_points).zip(ee.List.sequence(1, args.n_points))
                               .map(lambda z: ee.Feature(ee.List(z).get(0))
                                    .set("pid", ee.List(z).get(1))))

    # Point coordinates, so the notebook can map them.
    coords = pts.map(lambda f: f.set("lon", f.geometry().coordinates().get(0),
                                     "lat", f.geometry().coordinates().get(1)))
    coords = coords.reduceColumns(ee.Reducer.toList(3), ["pid", "lon", "lat"]).get("list").getInfo()
    with open(os.path.join(OUT_DIR, "points.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["pid", "lon", "lat"])
        w.writerows([[int(p), x, y] for p, x, y in coords])

    jobs = [(s, y) for s in ("landsat", "hls_l30", "hls_s30")
            for y in range(args.start, args.end + 1)]
    rows, t0 = [], time.time()
    with ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(cached_job, s, y, pts, tag): (s, y) for s, y in jobs}
        for fut in as_completed(futs):
            s, y = futs[fut]
            r, hit = fut.result()
            rows.extend(r)
            print(f"  {s:8s} {y}: {len(r):6d} obs  ({time.time() - t0:5.0f} s)"
                  f"{'  [cached]' if hit else ''}", flush=True)

    out = os.path.join(OUT_DIR, "clear_obs.csv")
    with open(out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["source", "sensor", "pid", "date"])
        w.writerows(sorted(rows))
    print(f"wrote {len(rows)} rows -> {os.path.normpath(out)}")


if __name__ == "__main__":
    main()
