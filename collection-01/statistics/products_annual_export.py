#!/usr/bin/env python
"""
collection-01/statistics/products_annual_export.py — burned area per CALENDAR YEAR from the
global products, against MapBiomas (statistics/docs/statistics.md "Global products: the annual series")

For the December 2026 workshop's comparison-with-other-databases talk. One number per product ×
calendar year × ecorregión: the area of pixels flagged burned at least once in that year.

PRODUCTS AND THEIR YEARS (only full calendar years inside 1999-2025; checked in GEE 2026-12-08)
    MCD64A1    MODIS/061/MCD64A1               463 m   2001-2025  (starts 2000-11)
    VNP64A1    NASA/VIIRS/002/VNP64A1          463 m   2013-2025  (starts 2012-03)
    FireCCI51  ESA/CCI/FireCCI/5_1             250 m   2001-2020  (ends 2020-12)
    GABAM      projects/sat-io/open-datasets/GABAM 30 m 2000-2021 (annual; 1999 missing)
MapBiomas is NOT computed here: its series is the network toolkit's
`annual_burned_Ecorregiones.csv` (statistics.md "The numerator"), already on disk.

NATIVE SCALE. Each product is reduced on ITS OWN grid (`crs` + `crsTransform` read from the
collection), and `ee.Image.pixelArea()` is evaluated on that grid, so every burned pixel counts
its full native area. Nothing is resampled. That is the point: a 463 m pixel flagged burned IS
21 ha of burned area in that product's own accounting.

PROGRAMMING STRATEGY — the network toolkit's (statistics.md "Follow their programming strategy"):
    * one band per year (burned pixel area in ha, 0 elsewhere), plus ONE territory band
      painted from the ecoregions, which is the ONLY mask driver;
    * `ee.Reducer.sum().repeat(n_years).group(territory)` — every year and region in one sweep;
    * the reduction geometry is the national `bounds()` rectangle; no `tileScale`;
    * one batch task per product.

STRAIGHT INTO THE STORE. Run as the comahue account (the default here), whose Drive is what
Insync syncs into STORE_ROOT. `Export.table.toDrive(folder=...)` takes a folder NAME and writes
into an existing folder of that name at any depth, so the tasks land in
`data/statistics/products_annual_raw/` with no download step. That only holds while the name is
UNIQUE in that Drive: checked 2026-12-08, one folder, at the store path. If GEE cannot find it,
it creates a new folder at the Drive root instead, and the CSVs show up there.

BURNED PREDICATE. MCD64A1, VNP64A1 and FireCCI51: day-of-burn >= 1 in any month of the year
(0 = unburned; negative = unobserved / not burnable). GABAM: b1 > 0 in the year's mosaic.

USAGE (from the repo ROOT)
    --test-rect   one small rectangle, every product, one year, interactive. Seconds.
    --export      four batch tasks (one per product) -> the store. `--only mcd64 ...` to pick.
    --status      state of those tasks.
    --check       once Insync has synced them: decode, merge with MapBiomas, write the two
                  CSVs, run the gate. No network.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "collection-01"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ee  # noqa: E402

import legends  # noqa: E402
from burnable_export import initialize, national_bounds  # noqa: E402
from utils import constants as C  # noqa: E402

OUT_DIR = REPO_ROOT / "collection-01" / "data" / "statistics"
RAW_DIR = OUT_DIR / "products_annual_raw"                # the tasks' CSVs, verbatim, via Insync
ECO_CSV = OUT_DIR / "products_annual_eco13.csv"          # product x year x ecorregión
NAT_CSV = OUT_DIR / "products_annual.csv"                # product x year, Argentina
MB_CSV = OUT_DIR / "annual_burned_Ecorregiones.csv"      # the toolkit's MapBiomas series
TASK_PREFIX = "arg09_products_annual"

PRODUCTS = {
    "mcd64": dict(label="MCD64A1", collection="MODIS/061/MCD64A1", band="BurnDate",
                  years=range(2001, 2026), res_m=463),
    "vnp64": dict(label="VNP64A1", collection="NASA/VIIRS/002/VNP64A1", band="Burn_Date",
                  years=range(2013, 2026), res_m=463),
    "fcci51": dict(label="FireCCI51", collection="ESA/CCI/FireCCI/5_1", band="BurnDate",
                   years=range(2001, 2021), res_m=250),
    "gabam": dict(label="GABAM", collection="projects/sat-io/open-datasets/GABAM", band="b1",
                  years=range(2000, 2022), res_m=30),
}
MB = dict(label="MapBiomas", years=range(1999, 2026), res_m=30)

# Islas del Atlántico Sur (GEOCODE 13) is not reported anywhere in the factsheet (statistics.md
# "Islas del Atlántico Sur is NOT reported") and the toolkit CSV has no row for it.
DROP_ECO = {13}


# ---------------------------------------------------------------------------
# the image
# ---------------------------------------------------------------------------
def burned(key: str, year: int) -> ee.Image:
    """0/1, unmasked, on the product's native grid."""
    p = PRODUCTS[key]
    ic = ee.ImageCollection(p["collection"]).filterDate(f"{year}-01-01", f"{year + 1}-01-01")
    ic = ic.select(p["band"])
    if key == "gabam":
        b = ic.mosaic().gt(0)
    else:
        b = ic.max().gte(1)
    return b.unmask(0)


def native(key: str) -> tuple[str, list[float]]:
    """`crs`, `crsTransform` of the product, read from a year inside its range."""
    p = PRODUCTS[key]
    y = p["years"][0]
    img = (ee.ImageCollection(p["collection"])
           .filterDate(f"{y}-01-01", f"{y + 1}-01-01").first().select(p["band"]))
    info = img.projection().getInfo()
    return info.get("crs") or info.get("wkt"), info["transform"]


def area_image(key: str) -> ee.Image:
    years = list(PRODUCTS[key]["years"])
    ha = ee.Image.pixelArea().divide(1e4)
    bands = [ha.multiply(burned(key, y)).rename(f"y{y}") for y in years]
    eco = ee.Image().paint(ee.FeatureCollection(C.ECOREGIONS13), C.ECOREGION_ID_PROPERTY)
    return ee.Image.cat(bands).addBands(eco.rename("eco").toInt())   # eco masks everything


def grouped(key: str, geometry: ee.Geometry) -> ee.FeatureCollection:
    years = list(PRODUCTS[key]["years"])
    crs, tr = native(key)
    d = area_image(key).reduceRegion(
        reducer=ee.Reducer.sum().repeat(len(years)).group(groupField=len(years), groupName="eco"),
        geometry=geometry, crs=crs, crsTransform=tr, maxPixels=1e13)
    names = ee.List([f"y{y}" for y in years])

    def to_feat(g):
        g = ee.Dictionary(g)
        return ee.Feature(None, ee.Dictionary.fromLists(names, g.get("sum")).set("eco", g.get("eco")))
    return ee.FeatureCollection(ee.List(d.get("groups")).map(to_feat))


def selectors(key: str) -> list[str]:
    return ["eco"] + [f"y{y}" for y in PRODUCTS[key]["years"]]


def desc(key: str) -> str:
    return f"{TASK_PREFIX}_{key}"


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------
def test_rect(args) -> int:
    """Delta del Paraná, 2020 (the big wetland year): every product should see fire."""
    rect = ee.Geometry.Rectangle([-60.6, -33.6, -59.6, -32.6], None, False)
    for key in args.only:
        fc = grouped(key, rect).getInfo()["features"]
        y = 2020 if 2020 in PRODUCTS[key]["years"] else PRODUCTS[key]["years"][-1]
        tot = sum(f["properties"].get(f"y{y}", 0) for f in fc)
        print(f"  {PRODUCTS[key]['label']:<10} {y}  {tot:>12,.0f} ha   "
              f"(ecoregions: {sorted(int(f['properties']['eco']) for f in fc)})")
    return 0


def export(args) -> int:
    for key in args.only:
        task = ee.batch.Export.table.toDrive(
            collection=grouped(key, national_bounds()), description=desc(key),
            folder=RAW_DIR.name, fileNamePrefix=desc(key), fileFormat="CSV",
            selectors=selectors(key))
        if args.dry_run:
            print(f"[dry] {desc(key)} -> Drive:{RAW_DIR.name}/{desc(key)}.csv")
            continue
        task.start()
        print(f"[launched] {task.id}  {desc(key)}")
    return 0


def status(args) -> int:
    for op in ee.data.listOperations():
        md = op.get("metadata", {})
        if md.get("description", "").startswith(TASK_PREFIX):
            print(f"{md['description']:<36} {md.get('state')}  {md.get('updateTime', '')}")
    return 0


def check(args) -> int:
    rows = []
    for key, p in PRODUCTS.items():
        f = RAW_DIR / f"{desc(key)}.csv"
        if not f.exists():
            print(f"[skip] {f.name} not in the store yet (task running, or Insync not synced)")
            continue
        with f.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                eco = int(float(r["eco"]))
                for y in p["years"]:
                    rows.append({"product": p["label"], "res_m": p["res_m"], "year": y,
                                 "ecoregion_id": eco, "ecoregion": legends.ECO13_NAMES[eco],
                                 "burned_ha": float(r[f"y{y}"])})
    name_to_id = {v: k for k, v in legends.ECO13_NAMES.items()}
    with MB_CSV.open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["Situación"] != "Fuego":
                continue
            rows.append({"product": MB["label"], "res_m": MB["res_m"], "year": int(r["Ano"]),
                         "ecoregion_id": name_to_id[r["Ecorregión"]], "ecoregion": r["Ecorregión"],
                         "burned_ha": float(r["Área ha"])})
    rows = [r for r in rows if r["ecoregion_id"] not in DROP_ECO]
    rows.sort(key=lambda r: (r["product"], r["year"], r["ecoregion_id"]))
    cols = ["product", "res_m", "year", "ecoregion_id", "ecoregion", "burned_ha"]
    with ECO_CSV.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows({**r, "burned_ha": f"{r['burned_ha']:.1f}"} for r in rows)
    nat: dict[tuple, float] = {}
    for r in rows:
        k = (r["product"], r["res_m"], r["year"])
        nat[k] = nat.get(k, 0.0) + r["burned_ha"]
    with NAT_CSV.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["product", "res_m", "year", "burned_ha"])
        for (p, res, y), v in sorted(nat.items()):
            w.writerow([p, res, y, f"{v:.1f}"])
    print(f"wrote {ECO_CSV.relative_to(REPO_ROOT)}\nwrote {NAT_CSV.relative_to(REPO_ROOT)}")

    # gate: MapBiomas national total must equal factsheet_annual.csv's Argentina row
    with (OUT_DIR / "factsheet_annual.csv").open(encoding="utf-8") as fh:
        fa = {int(r["year"]): float(r["burned_ha"]) for r in csv.DictReader(fh)
              if r["ecoregion"] == "Argentina"}
    bad = [y for y, v in fa.items() if abs(nat.get(("MapBiomas", 30, y), 0) - v) > 1]
    print("gate MapBiomas == factsheet_annual:", "PASS" if not bad else f"FAIL {bad}")
    labels = sorted({k[0] for k in nat})
    print("\nyear  " + "".join(f"{p:>11}" for p in labels) + "   (Mha)")
    for y in range(1999, 2026):
        print(f"{y}  " + "".join(f"{nat[(p, r, y)] / 1e6:>11.2f}" if (p, r, y) in nat else f"{'':>11}"
                                  for p in labels for r in {k[1] for k in nat if k[0] == p}))
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in ("test-rect", "export", "status", "check"):
        ap.add_argument(f"--{k}", action="store_true")
    ap.add_argument("--only", nargs="+", choices=list(PRODUCTS), default=list(PRODUCTS))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--credentials", default="~/.config/earthengine/credentials.comahue")
    ap.add_argument("--project", default="mapbiomas-argentina")
    a = ap.parse_args()
    if a.check:
        return check(a)
    initialize(a.project, a.credentials)
    rc = 0
    for k, f in (("test_rect", test_rect), ("export", export), ("status", status)):
        if getattr(a, k):
            rc |= f(a)
    return rc


if __name__ == "__main__":
    sys.exit(main())
