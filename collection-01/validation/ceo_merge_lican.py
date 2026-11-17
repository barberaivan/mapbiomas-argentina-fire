#!/usr/bin/env python3
"""
collection-01/validation/ceo_merge_lican.py

Completa el export "sample data" de la ola 1 con las respuestas que Lican cargó FUERA de los
proyectos de CEO (export "plot data" aparte, 2026-11-17). Esos puntos no aparecen en ningún
export de los proyectos 63667/63668/63669, así que **hay que volver a correr este script cada vez
que se baja un export nuevo de la ola 1**, o se pierden.

100% LOCAL. No toca GEE ni CEO.

QUÉ HACE
--------
Por año-fuego:
  1. Lee `<src>/<projectid>-samples.csv` (export de CEO tal cual) y el archivo de Lican del año
     (`<lican>/*<FY>*`, formato "plot data", columnas one-hot `pregunta:respuesta`).
  2. Sólo completa filas que en el samples están VACÍAS (`collection_time` vacío): copia email,
     flagged, collection_time, analysis_duration, used_geodash, used_kml y las tres respuestas.
     Los campos que el export de Lican no trae (imagery_title, confidence, ...) quedan vacíos.
  3. Si un punto ya estaba interpretado en el samples, se deja la respuesta original. Frena con
     error si la respuesta de quema no coincide; diferencias de borde/confianza sólo se reportan.
  4. Escribe `<out>/<projectid>-samples.csv` con las mismas columnas, BOM y fin de línea.

USO (desde la raíz del repo)
---
Al bajar un export nuevo de la ola 1:
    1. mover los samples de `ceo_data/wave1/` a `ceo_data/old/<fecha>_samples-merged/`
    2. dejar los samples NUEVOS de CEO en `ceo_data/old/<fecha>_samples-ceo/`
    3. $PYTHON collection-01/validation/ceo_merge_lican.py \\
           --src collection-01/validation/ceo_data/old/<fecha>_samples-ceo
    4. $PYTHON collection-01/validation/05_stehman_export.py --check --all-years
"""
from __future__ import annotations

import argparse
import csv
import glob
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CEO_DATA = HERE / "ceo_data"
WAVE1_PROJECTS = {2003: 63667, 2013: 63668, 2022: 63669}
COPY_FIELDS = ("email", "flagged", "collection_time", "analysis_duration", "used_geodash", "used_kml")


def read(p):
    raw = p.read_bytes()
    nl = "\r\n" if b"\r\n" in raw else "\n"
    with open(p, encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        return r.fieldnames, list(r), nl


def one_hot(row, prefix):
    hits = [c[len(prefix):] for c in row if c.startswith(prefix) and row[c] not in ("", "0", "0.0")]
    if len(hits) != 1:
        sys.exit(f"[error] plot {row['plotid']}: {prefix!r} tiene {len(hits)} respuestas: {hits}")
    return hits[0]


def merge(fy, pid, src_dir, lican_dir, out_dir):
    sp = src_dir / f"{pid}-samples.csv"
    cols, rows, nl = read(sp)
    hits = glob.glob(str(lican_dir / f"*{fy}*"))
    if len(hits) != 1:
        sys.exit(f"[error] fy{fy}: esperaba 1 archivo de Lican en {lican_dir}, hay {len(hits)}")
    _, lrows, _ = read(Path(hits[0]))
    qs = next(c for c in cols if c.startswith("¿Se quemó"))
    by_id = {r["plotid"]: r for r in rows}

    filled = kept = 0
    for L in lrows:
        if not L["collection_time"].strip():
            continue
        burned = one_hot(L, qs + ":")
        border = one_hot(L, "¿Es borde?:")
        conf = one_hot(L, "Confianza:")
        S = by_id[L["plotid"]]
        if S["collection_time"].strip():
            if S[qs] != burned:
                sys.exit(f"[error] fy{fy} plot {L['plotid']}: quema samples={S[qs]} lican={burned}")
            if (S["¿Es borde?"], S["Confianza"]) != (border, conf):
                print(f"   [se deja el original] fy{fy} plot {L['plotid']} ({S['collection_time']}): "
                      f"borde/conf {S['¿Es borde?']}/{S['Confianza']} vs lican {border}/{conf}")
            kept += 1
            continue
        for k in COPY_FIELDS:
            S[k] = L[k]
        S[qs], S["¿Es borde?"], S["Confianza"] = burned, border, conf
        filled += 1

    out = out_dir / sp.name
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator=nl)
        w.writeheader()
        w.writerows(rows)
    missing = [r["plotid"] for r in rows if not r["collection_time"].strip()]
    print(f"fy{fy}: completadas {filled}, ya estaban (quema coincide) {kept}, "
          f"interpretadas {len(rows) - len(missing)}/{len(rows)}, faltan {missing}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, required=True,
                    help="carpeta con los <projectid>-samples.csv tal cual salen de CEO")
    ap.add_argument("--lican", type=Path, default=CEO_DATA / "old" / "2026-11-17_lican")
    ap.add_argument("--out", type=Path, default=CEO_DATA / "wave1")
    args = ap.parse_args()
    if args.src.resolve() == args.out.resolve():
        sys.exit("[error] --src y --out no pueden ser la misma carpeta (se pisaría el export de CEO)")
    args.out.mkdir(parents=True, exist_ok=True)
    for fy, pid in WAVE1_PROJECTS.items():
        merge(fy, pid, args.src, args.lican, args.out)


if __name__ == "__main__":
    main()
