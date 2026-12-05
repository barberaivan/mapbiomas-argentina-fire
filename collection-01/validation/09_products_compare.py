#!/usr/bin/env python3
"""
collection-01/validation/09_products_compare.py

Exactitud de MCD64A1 (MODIS), VNP64A1 (VIIRS) y FireCCI51 medida a 30 m con la MISMA muestra de
referencia del mapa, y comparación mapa contra mapa en celdas de 5 km. El mapa MapBiomas es siempre
el PUBLICADO (`FINAL_PRODUCTS/..._monthly_burned_v2`); `stratum` es el diseño congelado y
`map_burned` de `stehman_input_*` NO se usa.

QUÉ SE PUEDE Y QUÉ NO
---------------------
La unidad de evaluación es el píxel de 30 m: cada punto toma el valor del píxel del producto que lo
contiene, en la grilla nativa de ese producto (vecino más cercano), como Boschetti et al. 2019
(MCD64A1, RSE 235:111490) y Giglio et al. 2025 (VNP64A1, RSE 331:115006). El resultado es exactitud
a 30 m: mezcla error del algoritmo y tamaño de píxel. No valida el píxel de 463 m ni el de 250 m.
GABAM es anual de calendario y sin fecha, y la referencia es de año-fuego: entra solo en versión
PERMISIVA, quemado si GABAM marca el año calendario Y o el Y+1. Así su PA es un techo (no puede
detectar más fuego del año-fuego que eso) y su UA sale castigada por fuegos de fuera de la ventana
(aproximada, no es un piso estricto). No es comparable de igual a igual con los otros. En GEE
(`projects/sat-io/open-datasets/GABAM`) llega a 2021, así que no hay FY2022. GABAM no entró en S2.
FireCCI51 termina en 2020: sin dato para FY2022. VNP64A1 empieza en 2012: sin dato para FY2003.

ESTIMADOR
---------
Estratificado con estratos distintos de las clases del mapa (Stehman 2014, IJRS 35:4923), razón de
totales, con cada punto pesado por el área de su píxel, 0.09*cos(lat) ha (misma corrección que
06/08). Los tres años juntos: 9 estratos (año x estrato). Diferencias entre productos: linealización
de la diferencia de razones, pareada por punto (la misma muestra entra en los dos).
Dos dominios: país, y sin la zona agrícola (agricultura anual `veg_fire` 1-3 del año previo, o
dentro del AOI de la regla A, docs/07 "Object exclusion ruleset"). El recorte sale de capas
independientes del fuego y es el mismo para todos los productos.

PASOS (en orden; sample y grid leen GEE de forma interactiva, sin tareas de export)
    $PYTHON collection-01/validation/09_products_compare.py --sample     # valores por punto
    $PYTHON collection-01/validation/09_products_compare.py --grid       # fracciones 5 km (lento)
    $PYTHON collection-01/validation/09_products_compare.py --estimate   # tablas, 100 % local
    $PYTHON collection-01/validation/09_products_compare.py --figures
Todo va a `outputs/products/` (no versionado: los puntos revelan el mapa).
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import utils.constants as C  # noqa: E402

OUT = HERE / "outputs" / "products"
OUTPUTS = HERE / "outputs"
YEARS = [2003, 2013, 2022]
LABEL = {"mb": "MapBiomas", "mcd64": "MCD64A1", "vnp64": "VNP64A1", "fcci51": "FireCCI51",
         "gabam": "GABAM (permisivo)"}
AVAIL = {"mb": YEARS, "mcd64": YEARS, "vnp64": [2013, 2022], "fcci51": [2003, 2013],
         "gabam": [2003, 2013]}
WAVE2_PROJECT = {2003: 64265, 2013: 64267, 2022: 64268}
Z = 1.959963985
GABAM = "projects/sat-io/open-datasets/GABAM"   # teselas 10x10 grados, una imagen por año calendario


# ----------------------------------------------------------------------------------------- GEE
def gee():
    import ee
    s1 = import_module("01_strata_export")
    s7 = import_module("07_stehman_v1v2_compare")
    s1.initialize(s1.VAL_PROJECT)
    return ee, s1, s7


def images(ee, s1, s7, fy):
    """{producto: (imagen 0/1 con proyección nativa, proyección)} del año-fuego."""
    t0, t1 = s1.fire_year_window(fy)

    def ba(cid, band):
        ic = ee.ImageCollection(cid).filterDate(t0, t1).select(band)
        pr = ee.Image(ic.first()).projection()
        return ic.max().gte(1).unmask(0).setDefaultProjection(pr), pr

    fine = ee.Projection(C.SNIC_CRS, C.SNIC_TRANSFORM)
    out = {"mb": (s7.our_burn(s7.MOB_ASSET["v2"], fy).setDefaultProjection(fine), fine),
           "mcd64": ba(s1.MCD64A1, "BurnDate")}
    if fy in AVAIL["vnp64"]:
        out["vnp64"] = ba(s1.VNP64A1, "Burn_Date")
    if fy in AVAIL["fcci51"]:
        out["fcci51"] = ba(s1.FIRECCI, "BurnDate")
    if fy in AVAIL["gabam"]:
        g = ee.ImageCollection(GABAM)
        pr = ee.Image(g.first()).projection()
        img = (g.filterDate(f"{fy}-01-01", f"{fy + 1}-01-01").mosaic().gt(0).unmask(0)
               .Or(g.filterDate(f"{fy + 1}-01-01", f"{fy + 2}-01-01").mosaic().gt(0).unmask(0)))
        out["gabam"] = (img.setDefaultProjection(pr), pr)
    return out


SIN_R, SIN_C, SIN_X0, SIN_Y0 = 6371007.181, 463.31271652791656, -20015109.354, 10007554.677


def cell_sin(lon, lat):
    """Vértices lon/lat de la celda sinusoidal de 463 m (MCD64A1 / VNP64A1) que contiene el punto."""
    x = SIN_R * math.radians(lon) * math.cos(math.radians(lat))
    y = SIN_R * math.radians(lat)
    i, j = math.floor((x - SIN_X0) / SIN_C), math.floor((SIN_Y0 - y) / SIN_C)

    def inv(x, y):
        return [math.degrees(x / (SIN_R * math.cos(y / SIN_R))), math.degrees(y / SIN_R)]
    xs = [SIN_X0 + i * SIN_C, SIN_X0 + (i + 1) * SIN_C]
    ys = [SIN_Y0 - j * SIN_C, SIN_Y0 - (j + 1) * SIN_C]
    return [inv(xs[0], ys[0]), inv(xs[1], ys[0]), inv(xs[1], ys[1]), inv(xs[0], ys[1])]


def cell_cci(tr):
    dx, x0, dy, y0 = tr[0], tr[2], tr[4], tr[5]

    def f(lon, lat):
        i, j = math.floor((lon - x0) / dx), math.floor((lat - y0) / dy)
        X, Y = [x0 + i * dx, x0 + (i + 1) * dx], [y0 + j * dy, y0 + (j + 1) * dy]
        return [[X[0], Y[0]], [X[1], Y[0]], [X[1], Y[1]], [X[0], Y[1]]]
    return f


def full_crosswalk(fy):
    """Los 600 puntos sorteados (olas 1 y 2), con `answered`/`usable` y la etiqueta si existe."""
    c = pd.concat([pd.read_csv(OUTPUTS / "ceo" / f"ceo_crosswalk_fy{fy}{s}.csv").assign(wave=w)
                   for w, s in ((1, ""), (2, "_w2"))], ignore_index=True)
    c = c.rename(columns={"PLOTID": "plotid", "LON": "lon", "LAT": "lat"})
    c["stratum"] = c.stratum.astype(int)
    d = pd.read_csv(OUTPUTS / f"stehman_input_fy{fy}.csv")
    c = c.merge(d[["plotid", "ref_burned", "confidence", "is_border", "uninterpretable"]],
                on="plotid", how="left")
    c["answered"] = c.uninterpretable.notna()
    c["usable"] = c.answered & ~c.uninterpretable.fillna(True).astype(bool)
    return c


def cmd_sample():
    ee, s1, s7 = gee()
    OUT.mkdir(parents=True, exist_ok=True)
    rm = pd.read_csv(HERE.parent / "config" / "veg_fire_remap.csv")
    ag = set(map(tuple, rm[rm.veg_fire.isin([1, 2, 3])][["region_num", "mb_class_raw"]].values))
    ring = C.rule_a_aoi_ring()
    cci_tr = (ee.Image(ee.ImageCollection(s1.FIRECCI).filterDate("2013-05-01", "2014-01-01")
                       .select("BurnDate").first()).projection().getInfo()["transform"])
    for fy in YEARS:
        d = full_crosswalk(fy)
        d["agri"] = [(a, b) in ag for a, b in zip(d.region_id, d.mb_class_raw)]
        d["aoi_a"] = [_pip(x, y, ring) for x, y in zip(d.lon, d.lat)]
        imgs = images(ee, s1, s7, fy)
        for p, (im, pr) in imgs.items():
            got = {}
            for i in range(0, len(d), 250):
                fc = ee.FeatureCollection([
                    ee.Feature(ee.Geometry.Point([r.lon, r.lat]), {"plotid": int(r.plotid)})
                    for r in d.iloc[i:i + 250].itertuples()])
                for x in (im.rename("v").sampleRegions(collection=fc, properties=["plotid"],
                                                       projection=pr, geometries=False)
                          .getInfo()["features"]):
                    got[x["properties"]["plotid"]] = x["properties"]["v"]
            d[p] = d.plotid.map(got)
            if d[p].isna().any():
                sys.exit(f"[error] fy{fy} {p}: {d[p].isna().sum()} puntos sin valor")
        fine_img = imgs["mb"][0].rename("v")
        for name, cf in (("f463", cell_sin), ("f250", cell_cci(cci_tr))):
            got = {}
            for i in range(0, len(d), 50):
                fc = ee.FeatureCollection([
                    ee.Feature(ee.Geometry.Polygon([cf(r.lon, r.lat)], None, False),
                               {"plotid": int(r.plotid)}) for r in d.iloc[i:i + 50].itertuples()])
                for x in (fine_img.reduceRegions(collection=fc, reducer=ee.Reducer.mean(),
                                                 crs=C.SNIC_CRS, crsTransform=C.SNIC_TRANSFORM)
                          .getInfo()["features"]):
                    got[x["properties"]["plotid"]] = x["properties"].get("mean")
            d[name] = d.plotid.map(got)
        d.to_csv(OUT / f"points_fy{fy}.csv", index=False)
        print(f"[sample] fy{fy}: {len(d)} sorteados, {int(d.usable.sum())} usables", flush=True)


def _pip(x, y, ring):
    ins, j = False, len(ring) - 1
    for i in range(len(ring)):
        (xi, yi), (xj, yj) = ring[i][:2], ring[j][:2]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            ins = not ins
        j = i
    return ins


# ------------------------------------------------------------------------------------ 5 km grid
# Sinusoidal de MODIS (área igual). La celda son 11 x 11 píxeles de 463 m = 5.1 km de lado, anidada en
# la grilla de MCD64A1/VNP64A1; está en el rango de 3 a 6 km que usa Boschetti et al. 2019.
# (GEE no reconoce EPSG:6933.)
GRID_CRS, CELL, TILE = "SR-ORG:6974", 11 * 463.31271652791656, 20
CELL_KHA = CELL ** 2 / 1e7
_o = (-20015109.354, 10007554.677)
_span = CELL * TILE
EXT = (_o[0] + _span * math.floor((-7320000 - _o[0]) / _span), -6150000,
       -3880000, _o[1] - _span * math.floor((_o[1] + 2400000) / _span))   # xmin, ymin, xmax, ymax


def cmd_grid():
    ee, s1, s7 = gee()
    OUT.mkdir(parents=True, exist_ok=True)
    coarse = s1.coarse_projection()
    aoi = ee.Image(0).paint(ee.FeatureCollection([ee.Feature(C.rule_a_aoi_ee())]), 1)
    frame = ee.Image(s1.strata_asset(2022)).select("stratum").mask()

    def two_step(img):  # 30 m -> 480 m anidada -> 5 km, fracción media
        return (img.setDefaultProjection(ee.Projection(C.SNIC_CRS, C.SNIC_TRANSFORM))
                .reduceResolution(ee.Reducer.mean(), maxPixels=1024).reproject(coarse)
                .reduceResolution(ee.Reducer.mean(), maxPixels=2048))

    tiles = [(i, j) for i in range(math.ceil((EXT[2] - EXT[0]) / _span))
             for j in range(math.ceil((EXT[3] - EXT[1]) / _span))]

    def xy(tile):
        return EXT[0] + tile[0] * _span, EXT[3] - tile[1] * _span

    def get(img, tile):
        x, y = xy(tile)
        req = {"expression": img.toFloat(), "fileFormat": "NUMPY_NDARRAY",
               "grid": {"dimensions": {"width": TILE, "height": TILE},
                        "affineTransform": {"scaleX": CELL, "shearX": 0, "translateX": x,
                                            "shearY": 0, "scaleY": -CELL, "translateY": y},
                        "crsCode": GRID_CRS}}
        for k in range(6):
            try:
                return ee.data.computePixels(req)
            except ee.EEException as e:
                if k == 5 or "parse" in str(e):
                    raise RuntimeError(f"tile {tile}: {e}") from e
                time.sleep(4 * 2 ** k)

    def rows(tile, arr):
        out, (x0, y0) = [], xy(tile)
        for r in range(TILE):
            for c in range(TILE):
                out.append({"ti": tile[0], "tj": tile[1], "r": r, "c": c,
                            "x": x0 + (c + .5) * CELL, "y": y0 - (r + .5) * CELL,
                            **{b: float(arr[b][r, c]) for b in arr.dtype.names}})
        return out

    base = OUT / "grid5km_frame.csv"
    if not base.exists():
        img = ee.Image.cat([two_step(frame.unmask(0)).rename("frame"), aoi.rename("aoi_a")]).unmask(0)
        with ThreadPoolExecutor(8) as ex:
            res = list(ex.map(lambda t: rows(t, get(img, t)), tiles))
        f = pd.DataFrame([r for q in res for r in q])
        f[f.frame > 0].to_csv(base, index=False)
    f = pd.read_csv(base)
    need = set(zip(f.ti, f.tj))
    print(f"[grid] {len(f)} celdas con país, {len(need)} tiles", flush=True)
    for fy in YEARS:
        dst = OUT / f"grid5km_fy{fy}.csv"
        if dst.exists():
            print(f"[skip] {dst.name}")
            continue
        bands = []
        for p, (im, pr) in images(ee, s1, s7, fy).items():
            b = two_step(im) if p == "mb" else im.reduceResolution(ee.Reducer.mean(), maxPixels=4096)
            bands.append(b.rename(p))
        img = ee.Image.cat(bands).unmask(0)
        with ThreadPoolExecutor(8) as ex:
            res = list(ex.map(lambda t: rows(t, get(img, t)), sorted(need)))
        g = pd.DataFrame([r for q in res for r in q]).merge(f.drop(columns=["x", "y"]), on=["ti", "tj", "r", "c"])
        g.to_csv(dst, index=False)
        print(f"[grid] fy{fy}: {len(g)} celdas", flush=True)


# ------------------------------------------------------------------------------------ estimator
def px_ha(lat):
    return 0.09 * np.cos(np.radians(np.asarray(lat, float)))


def load(drop_block0=False):
    L = []
    for fy in YEARS:
        d = pd.read_csv(OUT / f"points_fy{fy}.csv")
        d["h"] = d.fire_year.astype(str) + "_" + d.stratum.astype(str)
        L.append(d)
    A = pd.concat(L, ignore_index=True)
    A["agzone"] = A.agri | A.aoi_a
    u = A[A.usable].copy()
    if drop_block0:
        u = u[~((u.wave == 2) & (u.plotid <= 330))]
    N = {}
    for fy in YEARS:
        w = pd.read_csv(OUTPUTS / f"strata_weights_fy{fy}.csv")
        N.update({f"{fy}_{int(h)}": float(n) for h, n in zip(w.stratum, w.n_pixels)})
    return A, u, N


def totals(d, N, y):
    return sum(N[h] * y[ix].mean() for h, ix in _ix(d).items())


def _ix(d):
    return {h: np.flatnonzero(d.h.values == h) for h in pd.unique(d.h)}


def _var(d, N, e):
    v = 0.0
    for h, ix in _ix(d).items():
        n = len(ix)
        v += N[h] ** 2 * (1 - n / N[h]) * e[ix].var(ddof=1) / n
    return v


def ratio(d, N, y, x):
    Y, X = totals(d, N, y), totals(d, N, x)
    if X == 0:
        return float("nan"), float("nan"), np.full(len(d), np.nan)
    R = Y / X
    e = (y - R * x) / X
    return R, math.sqrt(_var(d, N, e)), e


def metrics(d, N, p, dom):
    a = px_ha(d.lat) * dom
    m = d[p].values.astype(float)
    r = (d.ref_burned == "burned").values.astype(float)
    return {"UA": ratio(d, N, m * r * a, m * a), "PA": ratio(d, N, m * r * a, r * a),
            "Dice": ratio(d, N, 2 * m * r * a, (m + r) * a),
            "map_ref": ratio(d, N, m * a, r * a)}


def cmd_estimate():
    A, U, N = load()
    rows, diffs, dec = [], [], []
    scopes = [(str(y), [y]) for y in YEARS] + [("2003+2013+2022", YEARS), ("2013+2022", [2013, 2022]),
                                               ("2003+2013", [2003, 2013])]
    for sens, u in (("principal", U), ("sin_bloque0_ola2", load(True)[1])):
        for (sc, ys), (dn, agout) in itertools.product(scopes, (("pais", False), ("sin_zona_agricola", True))):
            d = u[u.fire_year.isin(ys)].reset_index(drop=True)
            dom = (~d.agzone).values.astype(float) if agout else np.ones(len(d))
            ps = [p for p in LABEL if set(ys) <= set(AVAIL[p])]
            M = {p: metrics(d, N, p, dom) for p in ps}
            for p in ps:
                row = {"sens": sens, "scope": sc, "domain": dn, "product": p, "n": int(dom.sum()),
                       "n_map": int((d[p] * dom).sum()),
                       "n_ref": int(((d.ref_burned == "burned") * dom).sum())}
                for k, (v, se, _) in M[p].items():
                    row[k], row[f"{k}_se"] = v, se
                rows.append(row)
            for p, q in itertools.combinations(ps, 2):
                for k in ("UA", "PA", "Dice"):
                    dv = M[p][k][0] - M[q][k][0]
                    se = math.sqrt(_var(d, N, M[p][k][2] - M[q][k][2]))
                    diffs.append({"sens": sens, "scope": sc, "domain": dn, "a": p, "b": q, "metric": k,
                                  "diff": dv, "lo": dv - Z * se, "hi": dv + Z * se,
                                  "signif": abs(dv) > Z * se})
    R, D = pd.DataFrame(rows), pd.DataFrame(diffs)
    R.to_csv(OUT / "accuracy.csv", index=False)
    D.to_csv(OUT / "differences.csv", index=False)

    # de dónde sale la omisión: parte del área de referencia quemada omitida, por estrato
    for fy, p in itertools.product(YEARS, LABEL):
        if fy not in AVAIL[p]:
            continue
        d = U[U.fire_year == fy]
        a = px_ha(d.lat) * ((d.ref_burned == "burned") & (d[p] == 0)).values
        t = {h: N[h] * a[ix].mean() for h, ix in _ix(d).items()}
        k = sum(t.values())
        for h, v in t.items():
            s = d[d.h == h]
            dec.append({"fire_year": fy, "product": p, "stratum": int(h[-1]), "share_omission": v / k,
                        "n_ref_burned": int((s.ref_burned == "burned").sum()),
                        "n_omitted": int(((s.ref_burned == "burned") & (s[p] == 0)).sum())})
    pd.DataFrame(dec).to_csv(OUT / "omission_by_stratum.csv", index=False)
    floor_and_commission(U, N)
    nonresponse(A)
    if all((OUT / f"grid5km_fy{y}.csv").exists() for y in YEARS):
        grid_tables()
    pd.set_option("display.width", 220, "display.max_columns", 30)
    x = R[(R.sens == "principal")].drop(columns="sens").round(3)
    print(x.to_string(index=False))
    print(D[(D.sens == "principal") & (D.metric != "Dice")].round(3).to_string(index=False))


def floor_and_commission(U, N):
    """Piso de resolución (Pareto, Boschetti et al. 2004) usando MapBiomas v2 como verdad, y tipo de
    celda de cada comisión. Orientativo: la verdad del piso es nuestro mapa."""
    out = []
    s = U[(U.stratum == 1) & (U.mb == 1)].copy()
    nh = U.groupby("h").size()
    s["w"] = px_ha(s.lat) * s.h.map(N) / s.h.map(nh)
    for col, res in (("f463", 463), ("f250", 250)):
        f, w = s[col].values, s.w.values
        for t in (.1, .25, .5, .75, .9):
            k = f >= t
            out.append({"cell_m": res, "threshold": t, "omission": 1 - w[k].sum() / w.sum(),
                        "commission": 1 - w[k].sum() / (w[k] / f[k]).sum()})
        out.append({"cell_m": res, "threshold": "share_px_f>0.9", "omission": (w[f > .9].sum() / w.sum()),
                    "commission": np.nan})
    pd.DataFrame(out).to_csv(OUT / "resolution_floor.csv", index=False)
    c = []
    for p, col in (("mcd64", "f463"), ("vnp64", "f463"), ("fcci51", "f250")):
        q = U[(U[p] == 1) & (U.ref_burned == "unburned")]
        w = px_ha(q.lat) * q.h.map(N) / q.h.map(nh)
        for nm, k in (("mixta", (q[col] > 0) & (q[col] < 1)), ("vacia", q[col] == 0), ("llena", q[col] >= 1)):
            c.append({"product": p, "cell": nm, "n": int(k.sum()), "share_n": k.mean(),
                      "share_weighted": w[k].sum() / w.sum()})
    pd.DataFrame(c).to_csv(OUT / "commission_by_cell.csv", index=False)


def nonresponse(A):
    """¿Los puntos sin interpretar faltan al azar? Los bloques de 30 PLOTID son las asignaciones."""
    out = []
    for fy in YEARS:
        d = A[(A.fire_year == fy) & (A.wave == 2)].copy()
        d["block"] = (d.plotid - 301) // 30
        full = d.groupby("block").answered.transform("mean")
        d["tipo"] = np.where(full == 1, "bloque completo", np.where(full == 0, "bloque sin hacer", "parcial"))
        for (t), g in d.groupby("tipo"):
            out.append({"fire_year": fy, "tipo": t, "n": len(g), "answered": int(g.answered.sum())})
    pd.DataFrame(out).to_csv(OUT / "nonresponse_blocks.csv", index=False)
    w2 = A[A.wave == 2]
    o2 = []
    for h in (1, 2, 3):
        for v in ("mb", "mcd64", "agzone"):
            s = w2[w2.stratum == h]
            a, b = s[s.answered][v].mean(), s[~s.answered][v].mean()
            na, nb = int(s.answered.sum()), int((~s.answered).sum())
            p = (a * na + b * nb) / (na + nb)
            se = math.sqrt(p * (1 - p) * (1 / na + 1 / nb)) if 0 < p < 1 else np.nan
            o2.append({"stratum": h, "var": v, "answered": a, "n_ans": na, "missing": b, "n_mis": nb,
                       "z": (a - b) / se if se and not np.isnan(se) else np.nan})
    pd.DataFrame(o2).to_csv(OUT / "nonresponse_tests.csv", index=False)


def grid_tables():
    out = []
    for fy in YEARS:
        g = pd.read_csv(OUT / f"grid5km_fy{fy}.csv")
        g = g[g.frame >= .99]
        for dn, q in (("pais", g), ("pampa_agricola_AOI", g[g.aoi_a > 0]), ("resto", g[g.aoi_a == 0])):
            for p in LABEL:
                if p not in q or fy not in AVAIL[p]:
                    continue
                x, y = q.mb.values, q[p].values
                r = {"fire_year": fy, "domain": dn, "product": p, "n_cells": len(q),
                     "area_kha": y.sum() * CELL_KHA}
                if p != "mb":
                    b, a = np.polyfit(x, y, 1)
                    r.update({"area_ratio_vs_mb": y.sum() / x.sum(), "slope": b, "intercept": a,
                              "r2": np.corrcoef(x, y)[0, 1] ** 2,
                              "overlap_min_max": np.minimum(x, y).sum() / np.maximum(x, y).sum(),
                              "only_mb_kha": x[y == 0].sum() * CELL_KHA, "only_prod_kha": y[x == 0].sum() * CELL_KHA})
                out.append(r)
    G = pd.DataFrame(out)
    G.to_csv(OUT / "grid5km_comparison.csv", index=False)
    print(G.round(3).to_string(index=False))


# ---------------------------------------------------------------------------------------- figures
COL = {"mb": "#2a78d6", "mcd64": "#eb6834", "vnp64": "#1baf7a", "fcci51": "#eda100", "gabam": "#e87ba4"}
MK = {"mb": "o", "mcd64": "s", "vnp64": "D", "fcci51": "^", "gabam": "v"}
INK, INK2 = "#0b0b0b", "#52514e"


def cmd_figures():
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 9, "text.color": INK, "axes.labelcolor": INK2,
                         "xtick.color": INK2, "ytick.color": INK})
    R = pd.read_csv(OUT / "accuracy.csv", dtype={"scope": str})
    R = R[(R.sens == "principal") & (R.domain == "pais") & R.scope.isin(["2003", "2013", "2022"])]
    fig, axs = plt.subplots(1, 2, figsize=(9, 4.4), sharey=True)
    for ax, k, t in zip(axs, ("UA", "PA"), ("Exactitud de usuario (1 - comisión)",
                                           "Exactitud de productor (1 - omisión)")):
        pos, ticks = 0, []
        for sc in ("2003", "2013", "2022"):
            q = R[R.scope == sc]
            y0 = pos
            for p in LABEL:
                s = q[q["product"] == p]
                if s.empty:
                    continue
                s = s.iloc[0]
                v, e = s[k] * 100, Z * s[f"{k}_se"] * 100
                ax.plot([max(v - e, 0), min(v + e, 100)], [pos, pos], color=COL[p], lw=2, solid_capstyle="round")
                ax.plot(v, pos, MK[p], color=COL[p], ms=8, mec="white", mew=1.5)
                ax.text(min(v + e, 100) + 1.5, pos, f"{v:.0f}", va="center", color=INK2, fontsize=8)
                pos -= 1
            ticks.append(((y0 + pos + 1) / 2, sc))
            pos -= .9
        ax.set_yticks([a for a, _ in ticks], [b for _, b in ticks])
        ax.set_xlim(0, 108 if k == "UA" else 60)
        ax.set_xlabel("% (punto e IC 95 %)")
        ax.set_title(t, fontsize=10, loc="left")
        ax.grid(axis="x", color="#e6e5e0", lw=.7)
        ax.set_axisbelow(True)
        for sp in ("top", "right", "left"):
            ax.spines[sp].set_visible(False)
        ax.tick_params(axis="y", length=0)
    h = [plt.Line2D([], [], color=COL[p], marker=MK[p], lw=2, ms=7, label=LABEL[p]) for p in LABEL]
    fig.legend(handles=h, ncol=5, loc="lower center", frameon=False, bbox_to_anchor=(.5, -.06))
    fig.tight_layout()
    fig.savefig(OUT / "fig1_accuracy.png", dpi=160, bbox_inches="tight")
    plt.close(fig)
    if not (OUT / "grid5km_comparison.csv").exists():
        return
    G = pd.read_csv(OUT / "grid5km_comparison.csv")
    prods = ["mcd64", "vnp64", "fcci51"]
    fig, axs = plt.subplots(3, 3, figsize=(8.6, 8.6), sharex=True, sharey=True)
    for i, p in enumerate(prods):
        for j, fy in enumerate(YEARS):
            ax = axs[i, j]
            if fy not in AVAIL[p]:
                ax.text(.5, .5, "sin datos", ha="center", va="center", color=INK2, transform=ax.transAxes)
            else:
                g = pd.read_csv(OUT / f"grid5km_fy{fy}.csv")
                g = g[(g.frame >= .99) & ((g.mb > 0) | (g[p] > 0))]
                ax.hexbin(g.mb * 100, g[p] * 100, gridsize=28, bins="log", cmap="Blues", mincnt=1,
                          extent=(0, 100, 0, 100), linewidths=0)
                s = G[(G.fire_year == fy) & (G.domain == "pais") & (G["product"] == p)].iloc[0]
                ax.text(3, 93, f"r² = {s.r2:.2f}   pend. = {s.slope:.2f}", color=INK, fontsize=8, va="top")
            ax.plot([0, 100], [0, 100], color=INK2, lw=.8, ls=(0, (4, 3)))
            ax.set_xlim(0, 100)
            ax.set_ylim(0, 100)
            if i == 0:
                ax.set_title(str(fy), fontsize=10)
            if j == 0:
                ax.set_ylabel(f"{LABEL[p]} (% de la celda)")
            if i == 2:
                ax.set_xlabel("MapBiomas (% de la celda)")
            for sp in ("top", "right"):
                ax.spines[sp].set_visible(False)
    fig.suptitle("Fracción quemada por celda de ~5 km (color: log del número de celdas)", fontsize=10, y=.995)
    fig.tight_layout()
    fig.savefig(OUT / "fig2_grid5km.png", dpi=160, bbox_inches="tight")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in ("sample", "grid", "estimate", "figures"):
        ap.add_argument(f"--{k}", action="store_true")
    a = ap.parse_args()
    if not any(vars(a).values()):
        ap.error("elegir al menos un paso")
    for k, f in (("sample", cmd_sample), ("grid", cmd_grid), ("estimate", cmd_estimate), ("figures", cmd_figures)):
        if getattr(a, k):
            f()


if __name__ == "__main__":
    main()
