"""
collection-01/scripts/polygons_asset_table.py

The REFERENCE side of step 07f's gate: dumps the attribute table of the landed GEE polygon layer
(`FINAL_PRODUCTS/burned_area_polygons_v<N>`, step 07e) to CSV, so that
`workflow/07-polygons_direct_download_zip.R --check` can prove the local download package is the same
set of fires, with the same values, as the asset users already have a link to
(docs/07-published_products "07f — the direct-download package").

Two files, both into data/polygons-download-cache/ (regenerable):

  asset_table_v<N>.csv      one row per asset FEATURE (not per object: FY2000's vertex split is 4
                            rows), the ten properties, no geometry
  asset_geo_sample_v<N>.csv a seeded random ~0.05 % of features with their GEE geodesic area, so
                            the gate checks the GEOMETRY too, not just the attributes

It reads the LANDED asset, never the `objects_raw_<fy>` sources: the sources hand an iterating
read duplicated FY2021 features that no metadata count reveals (docs/07-published_products
"`objects_raw_2021` is duplicated in storage"); the landed asset passed `--verify` clean.

Usage (from the repo root):
  $PYTHON collection-01/scripts/polygons_asset_table.py            # skips files that exist
  $PYTHON collection-01/scripts/polygons_asset_table.py --force
"""

import argparse
import sys
from pathlib import Path

import ee
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import utils.constants as C  # noqa: E402

PROPS = ["oid", "fire_year", "calendar_year", "area_ha",
         "date_med", "date_min", "date_max", "p_mean", "p_width", "seed_mean"]
FIRE_YEARS = range(1998, 2026)
SAMPLE_FRACTION = 0.0005
SEED = 7

OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "polygons-download-cache"


def fetch(fc):
    """A FeatureCollection -> DataFrame through computeFeatures (paginated server-side)."""
    return ee.data.computeFeatures({"expression": fc, "fileFormat": "PANDAS_DATAFRAME"})


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="rebuild files that already exist")
    ap.add_argument("--project", default=C.GEE_PROJECT)
    args = ap.parse_args()

    ee.Initialize(project=args.project)
    v = C.PRODUCT_VERSION
    asset = f"{C.FINAL_PRODUCTS}/burned_area_polygons_v{v}"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    f_tab = OUT_DIR / f"asset_table_v{v}.csv"
    f_geo = OUT_DIR / f"asset_geo_sample_v{v}.csv"
    fc = ee.FeatureCollection(asset)
    print(f"[asset] {asset}")

    if f_tab.exists() and not args.force:
        print(f"[skip] {f_tab} exists")
    else:
        parts = []
        for fy in FIRE_YEARS:
            sub = (fc.filter(ee.Filter.eq("fire_year", fy))
                   .map(lambda f: ee.Feature(None, f.toDictionary(PROPS))))
            df = fetch(sub)
            print(f"  FY{fy}: {len(df):,} rows", flush=True)
            parts.append(df[PROPS])
        tab = pd.concat(parts, ignore_index=True)
        tab.to_csv(f_tab, index=False)
        print(f"[out] {f_tab}  ({len(tab):,} rows, {tab.oid.nunique():,} distinct oid)")

    if f_geo.exists() and not args.force:
        print(f"[skip] {f_geo} exists")
    else:
        # The sample is drawn HERE, from the table, and fetched per fire-year with `inList`:
        # `randomColumn` over the whole 1 M-feature collection dies on "User memory limit
        # exceeded" (measured 2026-11-24).
        tab = pd.read_csv(f_tab, usecols=["oid", "fire_year"])
        pick = tab.drop_duplicates("oid").sample(frac=SAMPLE_FRACTION, random_state=SEED)
        parts = []
        for fy, g in pick.groupby("fire_year"):
            smp = (fc.filter(ee.Filter.eq("fire_year", int(fy)))
                   .filter(ee.Filter.inList("oid", g.oid.tolist()))
                   .map(lambda f: ee.Feature(None, {
                       "oid": f.get("oid"),
                       "geo_ha": f.geometry().area(1).divide(1e4)})))
            parts.append(fetch(smp)[["oid", "geo_ha"]])
        geo = pd.concat(parts, ignore_index=True)
        geo.to_csv(f_geo, index=False)
        print(f"[out] {f_geo}  ({len(geo):,} sampled features)")


if __name__ == "__main__":
    main()
