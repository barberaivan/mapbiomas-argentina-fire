#!/usr/bin/env python3
"""
collection-01/validation/05_stehman_export.py

Paso 5 de la validación — junta la interpretación de Collect Earth Online (CEO) con la tabla
llave (`ceo_crosswalk_fy<FY>.csv`, paso 3) y arma el input listo para `mapaccuracy::stehman2014()`
en R. Este paso no corre el estimador: deja preparado exactamente lo que
`stehman2014(s, r, m, Nh_strata)` espera, y `06_stehman_compute.R` lo corre
(`Rscript collection-01/validation/06_stehman_compute.R`; R 4.6 + `mapaccuracy` están instalados
en la máquina de Ramón desde 2026-11).

100% LOCAL — no toca GEE.

QUÉ HACE
--------
Por año-fuego y por ola (`--waves`, por defecto 1 y 2; agregado 2026-11-17):
  0. Cada ola es un proyecto de CEO distinto, con su export en `ceo_data/wave<N>/` (uno por año)
     y su crosswalk (`ceo_crosswalk_fy<FY>.csv` la ola 1, `..._w2.csv` la 2). Las olas se juntan
     en un solo input por año: ambas salen de rangos consecutivos de la MISMA lista congelada por
     estrato (`03_ceo_export.py`, "SEGUNDA OLA"), así que su unión sigue siendo una muestra
     aleatoria simple dentro de cada estrato, y los PLOTID no se pisan (1-300 / 301-600).
     Una ola a medias entra con lo interpretado: los PLOTID se sortearon al azar dentro de la
     ola, así que lo hecho es una submuestra aleatoria mientras no se salteen puntos por difíciles.
  1. Lee el export de CEO del año (`ceo_data/wave<N>/`, uno por año) y se queda con las filas YA
     INTERPRETADAS (`collection_time` no vacío). Acepta los dos formatos que exporta CEO:
       - "sample data" (`<projectid>-samples.csv`): una columna por pregunta, respuesta en texto
         (`Si`/`No`, `Confianza` entera). El nombre no dice el año, así que se elige el archivo
         cuya pregunta `¿Se quemó de mayo del <FY> ...` coincide. Se prefiere este formato: el
         export "plot data" de 2026-10-06 salió vacío (sólo encabezado).
       - "plot data" (`ceo-MB-Fuego-Col-01---Validación-<FY>-plot-data-*.csv`): columnas one-hot
         `pregunta:respuesta`. Queda como respaldo.
  2. Construye la etiqueta de referencia (`ref_burned`, "burned"/"unburned") desde la pregunta
     `¿Se quemó...?` — el texto cambia por año (el rango de fechas), por eso se matchea por
     prefijo, no por el string completo.
  3. Excluye del input al estimador las filas marcadas `flagged == true` (intérprete no pudo
     responder con confianza) — se cuentan y reportan aparte, nunca se les inventa una etiqueta.
  4. Junta por `PLOTID` con `outputs/ceo/ceo_crosswalk_fy<FY>.csv` (paso 3) para traer `stratum` y
     la clase del mapa (`map_burned`, la propia banda `burned` con la que se sorteó — no se
     recalcula ni se vuelve a mirar el asset).
  5. Aplica las revisiones de `ceo_data/review/*.csv` (agregado 2026-12-06; `--no-review` las
     ignora): donde un segundo intérprete re-chequeó un punto, su respuesta reemplaza a la de CEO
     en `ref_burned`; la original queda en `ref_burned_ceo` y el origen en `reviewed_by`. Formato
     en `load_reviews()`. Todo lo de aguas abajo lee `ref_burned`, así que 06 y 07 → 08 dan los
     números revisados sin cambios propios (07 hay que volver a correrlo: copia `ref_burned`).
  6. Escribe `outputs/stehman_input_fy<FY>.csv`, una fila por punto interpretado, listo para:

         s <- df$stratum;  r <- df$ref_burned;  m <- df$map_burned
         w <- read.csv("outputs/strata_weights_fy<FY>.csv")
         Nh_strata <- setNames(w$n_pixels, w$stratum)
         stehman2014(s, r, m, Nh_strata)

     `outputs/strata_weights_fy<FY>.csv` (paso 1, `--weights`) ya trae `Nh_strata` — este paso no
     lo duplica, sólo dejamos ambos archivos con la misma clave `stratum` para que el join en R
     sea directo.

NO calcula el área ajustada ni el accuracy — esos son la salida de `stehman2014()`, no de este
paso (docs/10 §9: "el estimador usado es Stehman 2014, no Olofsson", ver docstring de
`01_strata_export.py::weights_launch()` y el header de este módulo).

USO
---
    $PYTHON collection-01/validation/05_stehman_export.py --check --all-years
    $PYTHON collection-01/validation/05_stehman_export.py --export --all-years --waves 1
    $PYTHON collection-01/validation/05_stehman_export.py --export --year 2022
    $PYTHON collection-01/validation/05_stehman_export.py --export --all-years
    $PYTHON collection-01/validation/05_stehman_export.py --export --all-years --no-review
"""
from __future__ import annotations

import argparse
import glob
import re
import sys
from importlib import import_module
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
_s1 = import_module("01_strata_export")
FIRE_YEARS = _s1.FIRE_YEARS

CEO_DATA = Path(__file__).resolve().parent / "ceo_data"
REVIEW_DIR = CEO_DATA / "review"
WAVES = (1, 2)


def ceo_dir(wave):
    return CEO_DATA / f"wave{wave}"


def wave_suffix(wave):
    """Sufijo de los archivos de `03_ceo_export.py` (mismo criterio que su `suffix()`)."""
    return "" if wave == 1 else f"_w{wave}"
CROSSWALK_DIR = Path(__file__).resolve().parent / "outputs" / "ceo"
OUT_DIR = Path(__file__).resolve().parent / "outputs"

BURNED_Q_RE = re.compile(r"^¿Se quemó.*:(Si|No)$")
BORDER_Q_RE = re.compile(r"^¿Es borde\?:(Si|No)$")
CONFIDENCE_Q_RE = re.compile(r"^Confianza:(\d+)$")
SAMPLES_BURNED_Q_RE = re.compile(r"^¿Se quemó de mayo del (\d{4})\b.*\?$")


# ---------------------------------------------------------------------------
def _burned_question_year(src):
    """Año-fuego de un export "sample data", leído de la pregunta de quema del encabezado."""
    header = pd.read_csv(src, encoding="utf-8-sig", nrows=0).columns
    for c in header:
        m = SAMPLES_BURNED_Q_RE.match(c)
        if m:
            return int(m.group(1))
    return None


def find_ceo_csv(fy, wave=1):
    """(ruta, formato) del export de CEO para `fy` y `wave`. Prefiere "samples" sobre "plot-data"."""
    d = ceo_dir(wave)
    samples = [Path(f) for f in sorted(glob.glob(str(d / "*-samples.csv")))
               if _burned_question_year(f) == fy]
    if len(samples) > 1:
        sys.exit(f"[error] fy{fy} ola {wave}: {len(samples)} exports 'samples' para el mismo año: "
                 f"dejar uno: {[p.name for p in samples]}")
    if samples:
        return samples[0], "samples"

    pattern = str(d / f"ceo-MB-Fuego-Col-01---Validación-{fy}-plot-data-*.csv")
    hits = sorted(glob.glob(pattern))
    if not hits:
        sys.exit(f"[error] no encontré ningún export de CEO para fy{fy} en {d}")
    if len(hits) > 1:
        print(f"[warn] fy{fy}: {len(hits)} exports de CEO encontrados, uso el más reciente "
              f"por nombre: {Path(hits[-1]).name}")
    return Path(hits[-1]), "plot-data"


def _answers_plot_data(df):
    """(si, no, border, confidence) desde las columnas one-hot `pregunta:respuesta`."""
    burned_si_col = next(c for c in df.columns if BURNED_Q_RE.match(c) and c.endswith(":Si"))
    burned_no_col = next(c for c in df.columns if BURNED_Q_RE.match(c) and c.endswith(":No"))
    border_si_col = next(c for c in df.columns if BORDER_Q_RE.match(c) and c.endswith(":Si"))
    conf_cols = [c for c in df.columns if CONFIDENCE_Q_RE.match(c)]

    def confidence(row):
        for c in conf_cols:
            if row.get(c, 0) and float(row[c]) > 0:
                return int(CONFIDENCE_Q_RE.match(c).group(1))
        return pd.NA
    return (df[burned_si_col].fillna(0) > 0, df[burned_no_col].fillna(0) > 0,
            df[border_si_col].fillna(0) > 0, df.apply(confidence, axis=1))


def _answers_samples(df):
    """(si, no, border, confidence) desde una columna por pregunta con la respuesta en texto."""
    burned_col = next(c for c in df.columns if SAMPLES_BURNED_Q_RE.match(c))
    burned = df[burned_col].fillna("").astype(str).str.strip()
    border = df["¿Es borde?"].fillna("").astype(str).str.strip()
    conf = pd.to_numeric(df["Confianza"], errors="coerce").astype("Int64")
    return burned == "Si", burned == "No", border == "Si", conf


def load_ceo(fy, wave=1):
    """Filas YA interpretadas (`collection_time` no vacío), con `ref_burned`/`is_border`/
    `confidence` ya extraídas de las respuestas. NO excluye `flagged==true` acá — eso se
    reporta y se filtra en `build()`, para que el conteo de no-interpretables quede visible."""
    src, fmt = find_ceo_csv(fy, wave)
    df = pd.read_csv(src, encoding="utf-8-sig")
    df = df[df["collection_time"].notna() & (df["collection_time"] != "")].copy()

    df["uninterpretable"] = df["flagged"].astype(str).str.lower() == "true"
    if "flagged_reason" not in df.columns:      # el export "samples" no la trae
        df["flagged_reason"] = pd.NA

    si, no, border, conf = (_answers_samples if fmt == "samples" else _answers_plot_data)(df)
    unanswered = ~(si | no)
    # una fila `flagged==true` (intérprete no pudo decidir) legítimamente no responde la pregunta
    # de quema — se excluye del estimador en build(), no es un error del export.
    bad = unanswered & ~df["uninterpretable"]
    if bad.any():
        sys.exit(f"[error] fy{fy}: {bad.sum()} filas interpretadas y NO flaggeadas sin Si/No en "
                  f"la pregunta de quema — revisar el export de CEO ({src.name})")
    df["ref_burned"] = si.map({True: "burned", False: "unburned"})
    df.loc[unanswered, "ref_burned"] = pd.NA
    df["is_border"] = border
    df["confidence"] = conf
    df["plotid"] = df["plotid"].astype(int)
    if df["plotid"].duplicated().any():
        sys.exit(f"[error] fy{fy} ola {wave}: PLOTID repetidos en {src.name}: "
                 f"{sorted(df.loc[df['plotid'].duplicated(), 'plotid'].unique())}")
    df["wave"] = wave

    return df[["plotid", "wave", "email", "collection_time", "analysis_duration", "ref_burned",
               "is_border", "confidence", "uninterpretable", "flagged_reason"]]


def load_crosswalk(fy, wave=1):
    src = CROSSWALK_DIR / f"ceo_crosswalk_fy{fy}{wave_suffix(wave)}.csv"
    if not src.exists():
        sys.exit(f"[error] {src} no existe: correr 03_ceo_export.py --export --year {fy} "
                 f"--wave {wave} primero")
    df = pd.read_csv(src)
    df["PLOTID"] = df["PLOTID"].astype(int)
    df["stratum"] = df["stratum"].astype(int)
    df["map_burned"] = df["burned"].map({1: "burned", 1.0: "burned", 0: "unburned", 0.0: "unburned"})
    return df[["PLOTID", "LON", "LAT", "stratum", "map_burned"]]


REVIEW_COL_RE = re.compile(r"^(\w+)_burned$")


def load_reviews():
    """Todas las revisiones de `ceo_data/review/*.csv`, una fila por punto revisado.

    Cada CSV trae `fire_year`, `plotid` y UNA columna `<revisor>_burned` (0/1; p. ej.
    `ivan_burned`), más `<revisor>_confidence` opcional. Las filas con `<revisor>_burned` vacío
    son puntos todavía sin revisar y se ignoran, así que una revisión a medias puede estar en la
    carpeta. Un mismo punto en dos revisiones es un error: no hay regla para elegir."""
    frames = []
    for src in sorted(REVIEW_DIR.glob("*.csv")):
        rv = pd.read_csv(src)
        cols = [c for c in rv.columns
                if REVIEW_COL_RE.match(c) and c not in ("map_burned", "ref_burned")]
        if len(cols) != 1 or not {"fire_year", "plotid"} <= set(rv.columns):
            sys.exit(f"[error] {src.name}: hace falta `fire_year`, `plotid` y exactamente una "
                     f"columna `<revisor>_burned` (encontré {cols})")
        col = cols[0]
        rv = rv[rv[col].notna()]
        bad = ~rv[col].isin([0, 1])
        if bad.any():
            sys.exit(f"[error] {src.name}: `{col}` tiene que ser 0/1, no {sorted(rv.loc[bad, col].unique())}")
        frames.append(pd.DataFrame({
            "fire_year": rv["fire_year"].astype(int), "plotid": rv["plotid"].astype(int),
            "ref_burned_review": rv[col].map({1: "burned", 0: "unburned"}),
            "reviewed_by": f"{REVIEW_COL_RE.match(col).group(1)} ({src.name})"}))
    if not frames:
        return pd.DataFrame(columns=["fire_year", "plotid", "ref_burned_review", "reviewed_by"])
    out = pd.concat(frames, ignore_index=True)
    dup = out.duplicated(["fire_year", "plotid"], keep=False)
    if dup.any():
        sys.exit("[error] puntos revisados en más de un CSV de `ceo_data/review/`: "
                 + ", ".join(f"fy{r.fire_year}/{r.plotid}" for r in out[dup].itertuples()))
    return out


def apply_reviews(df, fy, reviews):
    """Reemplaza `ref_burned` por la respuesta del revisor donde la haya.

    La respuesta original de CEO queda en `ref_burned_ceo` y el origen en `reviewed_by`, así que
    el input dice qué cambió. Todo lo de aguas abajo (06, 07 → 08, 09) lee `ref_burned` y usa la
    referencia revisada sin cambios propios."""
    rv = reviews[reviews["fire_year"] == fy].drop(columns="fire_year")
    df = df.merge(rv, on="plotid", how="left", validate="one_to_one")
    missing = set(rv["plotid"]) - set(df["plotid"])
    if missing:
        sys.exit(f"[error] fy{fy}: puntos revisados que no están en la muestra: {sorted(missing)}")
    hit = df["ref_burned_review"].notna()
    if (hit & df["uninterpretable"]).any():
        sys.exit(f"[error] fy{fy}: revisión sobre puntos no-interpretables: "
                 f"{sorted(df.loc[hit & df['uninterpretable'], 'plotid'])}")
    df["ref_burned_ceo"] = df["ref_burned"]
    df.loc[hit, "ref_burned"] = df.loc[hit, "ref_burned_review"]
    changed = hit & (df["ref_burned"] != df["ref_burned_ceo"])
    print(f"          revisión: {int(hit.sum())} puntos revisados, {int(changed.sum())} cambian "
          f"de respuesta")
    return df.drop(columns="ref_burned_review")


def weights_csv_exists(fy):
    return (OUT_DIR / f"strata_weights_fy{fy}.csv").exists()


# ---------------------------------------------------------------------------
def build(fy, waves=WAVES, reviews=None):
    parts = []
    for wave in waves:
        ceo = load_ceo(fy, wave)
        cross = load_crosswalk(fy, wave)
        part = ceo.merge(cross, left_on="plotid", right_on="PLOTID", how="left",
                         validate="one_to_one")
        missing = part["stratum"].isna()
        if missing.any():
            sys.exit(f"[error] fy{fy} ola {wave}: {missing.sum()} PLOTID interpretados no aparecen "
                     f"en el crosswalk: ¿export de CEO de un año/ola distinta?")
        parts.append(part)
    df = pd.concat(parts, ignore_index=True)
    if df["plotid"].duplicated().any():
        sys.exit(f"[error] fy{fy}: PLOTID repetidos entre olas: revisar los exports de CEO")

    if reviews is not None:
        df = apply_reviews(df, fy, reviews)
    else:
        df["ref_burned_ceo"] = df["ref_burned"]
        df["reviewed_by"] = pd.NA

    n_total = len(df)
    n_uninterp = int(df["uninterpretable"].sum())
    usable = df[~df["uninterpretable"]].copy()

    df.insert(0, "fire_year", fy)
    df = df.rename(columns={"LON": "lon", "LAT": "lat"})
    cols = ["fire_year", "plotid", "wave", "lon", "lat", "stratum", "map_burned", "ref_burned",
            "ref_burned_ceo", "reviewed_by", "confidence", "is_border", "uninterpretable",
            "flagged_reason", "email", "collection_time", "analysis_duration"]
    df = df[cols].sort_values("plotid")

    OUT_DIR.mkdir(exist_ok=True)
    out = OUT_DIR / f"stehman_input_fy{fy}.csv"
    df.to_csv(out, index=False)

    by_stratum = usable["stratum"].value_counts().sort_index()
    by_wave = df["wave"].value_counts().sort_index()
    print(f"[export] fy{fy}: {n_total} interpretados ("
          + ", ".join(f"ola {w}: {n}" for w, n in by_wave.items())
          + f"), {n_uninterp} no-interpretables excluidos, {len(usable)} usables")
    print(f"          usables por estrato: " +
          ", ".join(f"S{h}={by_stratum.get(h, 0)}" for h in (1, 2, 3)))
    if not weights_csv_exists(fy):
        print(f"          [warn] outputs/strata_weights_fy{fy}.csv no existe todavía — "
              f"correr 01_strata_export.py --weights --year {fy} antes de pasarle esto a Iván")
    print(f"          escrito: {out}")
    return df


def check(fy, waves=WAVES):
    for wave in waves:
        ceo_src, fmt = find_ceo_csv(fy, wave)
        ceo = load_ceo(fy, wave)
        print(f"[check] fy{fy} ola {wave}: CEO ({fmt}): {ceo_src.name}  ({len(ceo)} interpretados, "
              f"{int(ceo['uninterpretable'].sum())} no-interpretables)")
        cross_src = CROSSWALK_DIR / f"ceo_crosswalk_fy{fy}{wave_suffix(wave)}.csv"
        print(f"         crosswalk: {'ok' if cross_src.exists() else 'FALTA'} ({cross_src})")
    rv = load_reviews()
    print(f"         revisión:  {int((rv['fire_year'] == fy).sum())} puntos en {REVIEW_DIR}")
    w_src = OUT_DIR / f"strata_weights_fy{fy}.csv"
    print(f"         weights:   {'ok' if w_src.exists() else 'FALTA'} ({w_src})")


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="sólo reporta qué inputs existen")
    ap.add_argument("--export", action="store_true", help="arma outputs/stehman_input_fy<FY>.csv")
    ap.add_argument("--year", type=int, choices=FIRE_YEARS)
    ap.add_argument("--all-years", action="store_true")
    ap.add_argument("--waves", type=int, nargs="+", choices=WAVES, default=list(WAVES),
                    help="olas a juntar (por defecto todas: 1 2); `--waves 1` = sólo la ola 1")
    ap.add_argument("--no-review", action="store_true",
                    help="ignorar ceo_data/review/: las respuestas de CEO tal cual (la tabla "
                         "original de Ramón)")
    args = ap.parse_args()

    if not (args.year or args.all_years):
        ap.error("elegir --year <FY> o --all-years")
    years = FIRE_YEARS if args.all_years else [args.year]
    waves = sorted(set(args.waves))

    if args.check:
        for fy in years:
            check(fy, waves)
    elif args.export:
        reviews = None if args.no_review else load_reviews()
        frames = [build(fy, waves, reviews) for fy in years]
        if len(frames) > 1:
            combined = pd.concat(frames, ignore_index=True)
            out = OUT_DIR / "stehman_input_all.csv"
            combined.to_csv(out, index=False)
            print(f"[export] combinado: {out}  ({len(combined)} filas)")
    else:
        ap.error("elegir uno: --check o --export")


if __name__ == "__main__":
    main()
