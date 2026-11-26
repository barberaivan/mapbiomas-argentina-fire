#!/usr/bin/env Rscript
# =============================================================================
# collection-01/workflow/07-polygons_direct_download_zip.R  —  STEP 07f
#
# The fire-object polygon layer as ONE downloadable file: a zipped GeoPackage
# with exactly the fires, and exactly the ten properties, of the GEE layer
# FINAL_PRODUCTS/burned_area_polygons_v<N> (step 07e). It is for users who will
# never open Earth Engine (the MapBiomas Argentina download page, a Drive link).
# docs/07-published_products "07f — the direct-download package".
#
# BUILT LOCALLY, NOT EXPORTED FROM GEE. GEE's table export writes no GeoPackage
# (and no Parquet); its Shapefile caps at 2 GB and truncates `calendar_year` to
# 10 characters, and GeoJSON is several times the size. The local store already
# holds everything the asset was made from — the step-05 geometry, the step-06
# call, the metrics and the rule-A AOI tag — so the package is rebuilt here
# under the same selection, and then PROVEN equal to the asset (the gate below).
#
# THE SELECTION IS THE PUBLISHED ONE. `fire == 1 & area_ha >= 1 & not(rule A) &
# not(rule B)` (docs/07 "Object exclusion ruleset"), mirrored from
# workflow/07-calendar_scars.R and statistics/fire_counts.R. The thresholds are
# repeated because R cannot read utils/constants.py — KEEP IN SYNC. A drift is
# not silent: the gate compares every oid against the asset and fails.
#
# THE GATE (`--check`, and again on the written file at the end of `--build`).
# Reference: data/polygons-download-cache/asset_table_v<N>.csv and
# asset_geo_sample_v<N>.csv, the LANDED asset's attribute table and a geometry
# sample, written by scripts/polygons_asset_table.py. Per fire-year:
#   - the oid sets are identical, both ways;
#   - every one of the ten values agrees (dates and years exactly, reals to 1e-6
#     — the asset went through a 10-decimal DBF on its way into GEE);
#   - asset rows == local objects + the known vertex split (FY2000: +3);
# and on the sample, local geodesic area within 0.5 % of GEE's.
#
# ONE ROW PER OBJECT, which the asset is not. FY2000's 2000_57529 is 4 rows in
# GEE (a vertex split forced by the upload, docs/07-published_products "`oid` is
# unique per OBJECT, not per row"); a GeoPackage has no vertex limit, so here it
# is the single whole multipolygon, and `area_ha` sums correctly over rows.
#
# OUTPUT (STORE_ROOT, synced by Insync):
#   data/polygons-download/burned_area_polygons_v<N>.gpkg.zip
#     burned_area_polygons_v<N>.gpkg   layer `burned_area_polygons`, EPSG:4326
#     README.txt                       what the fields mean and the two caveats
#   data/polygons-download-cache/      the reference tables + the unzipped GPKG
#
# Usage (from the repo ROOT; --build runs ~tens of minutes, use tmux):
#   $PYTHON collection-01/scripts/polygons_asset_table.py           # reference, once per version
#   Rscript collection-01/workflow/07-polygons_direct_download_zip.R --check
#   Rscript collection-01/workflow/07-polygons_direct_download_zip.R --build
#   ... [--years 2012,2013]   restrict to some fire-years (check only; a build is always all 28)
# =============================================================================

suppressPackageStartupMessages({
  library(data.table)
  library(sf)
})

# ── constants — KEEP IN SYNC with utils/constants.py ──────────────────────────
PRODUCT_VERSION <- 2                     # C.PRODUCT_VERSION
FIRE_YEARS      <- 1998:2025
MIN_FIRE_HA     <- 1                     # C.MIN_FIRE_HA
T_GRASS         <- 0.70                  # C.T_GRASS        rule A: frac_c15 above this
GRASS_WINDOW    <- c("07-01", "11-15")   # C.GRASS_WINDOW   rule A: date_median inside (MM-DD)
RULE_A_MAX_HA   <- 150                   # C.RULE_A_MAX_HA  rule A: only objects below this
T_AGRI          <- 0.40                  # C.T_AGRI         rule B: frac_agri above this
KNOWN_VERTEX_SPLITS <- c("2000" = 3L)    # 07-burned_area_polygons.py::KNOWN_VERTEX_SPLITS
EPOCH <- as.Date("1970-01-01")

DATA     <- "collection-01/data"
OBJ_DIR  <- file.path(DATA, "objects-raw")
PRED_DIR <- file.path(DATA, "objects-pred")
ANA_DIR  <- file.path(DATA, "objects-analysis")
CACHE    <- file.path(DATA, "polygons-download-cache")
OUT_DIR  <- file.path(DATA, "polygons-download")
NAME     <- sprintf("burned_area_polygons_v%d", PRODUCT_VERSION)
LAYER    <- "burned_area_polygons"
F_TAB    <- file.path(CACHE, sprintf("asset_table_v%d.csv", PRODUCT_VERSION))
F_GEO    <- file.path(CACHE, sprintf("asset_geo_sample_v%d.csv", PRODUCT_VERSION))
F_GPKG   <- file.path(CACHE, paste0(NAME, ".gpkg"))
F_ZIP    <- file.path(OUT_DIR, paste0(NAME, ".gpkg.zip"))

PROPS <- c("oid", "fire_year", "calendar_year", "area_ha",
           "date_med", "date_min", "date_max", "p_mean", "p_width", "seed_mean")
REAL_TOL <- 1e-6
GEO_TOL  <- 0.005

msg <- function(...) cat(sprintf(...), "\n", sep = "")

# ── the published selection, for one fire-year ───────────────────────────────
# Rule A's window in day numbers: a month >= 5 belongs to fy, <= 4 to fy + 1.
grass_window_days <- function(fy) {
  vapply(GRASS_WINDOW, function(md) {
    mm <- as.integer(substr(md, 1, 2))
    as.integer(as.Date(sprintf("%d-%s", if (mm >= 5) fy else fy + 1L, md)) - EPOCH)
  }, numeric(1))
}

# A day number -> ISO date, the way 07e did it server-side: ee.Date(days * 86400000)
# formatted to a day, i.e. FLOOR (a median of an even count can end in .5).
iso <- function(d) format(EPOCH + floor(d), "%Y-%m-%d")

accepted <- function(fy) {
  fa <- file.path(ANA_DIR, sprintf("aoi_rule_a_%d.csv", fy))
  if (!file.exists(fa))
    stop(sprintf("rule-A AOI tag missing for FY%d — Rscript collection-01/scripts/rule_a_aoi_tag.R %d", fy, fy))
  p <- fread(file.path(PRED_DIR, sprintf("objects_%d_pred.csv", fy)),
             select = c("oid", "fire", "p_mean", "p_width"))
  m <- fread(file.path(OBJ_DIR, sprintf("objects_%d_raster_metrics.csv", fy)),
             select = c("oid", "area_ha", "seed_mean", "date_median", "date_min", "date_max",
                        "year_calendar", "frac_c1", "frac_c2", "frac_c3", "frac_c15"))
  a <- merge(p, m, by = "oid")[fire == 1 & area_ha >= MIN_FIRE_HA & !is.na(date_median)]
  n0 <- nrow(a)
  tag <- fread(fa, select = c("oid", "in_aoi"))
  a[tag, on = "oid", in_aoi := i.in_aoi]
  if (anyNA(a$in_aoi))
    stop(sprintf("FY%d: %d accepted objects absent from the rule-A AOI tag — stale", fy, sum(is.na(a$in_aoi))))
  w <- grass_window_days(fy)
  a <- a[!(frac_c15 > T_GRASS & date_median >= w[1] & date_median <= w[2] &
           area_ha < RULE_A_MAX_HA & in_aoi == 1L)]
  nA <- n0 - nrow(a)
  a <- a[frac_c1 + frac_c2 + frac_c3 <= T_AGRI]
  nB <- n0 - nA - nrow(a)
  if (anyDuplicated(a$oid)) stop(sprintf("FY%d: duplicated oid in the local tables", fy))
  out <- a[, .(oid, fire_year = as.integer(fy), calendar_year = as.integer(year_calendar),
               area_ha, date_med = iso(date_median), date_min = iso(date_min),
               date_max = iso(date_max), p_mean, p_width, seed_mean)]
  attr(out, "rules") <- c(n0 = n0, A = nA, B = nB)
  out
}

# ── the gate: a local attribute table vs the asset's, one fire-year ──────────
compare_year <- function(fy, loc, ref) {
  r <- ref[fire_year == fy]
  split <- if (as.character(fy) %in% names(KNOWN_VERTEX_SPLITS)) KNOWN_VERTEX_SPLITS[[as.character(fy)]] else 0L
  problems <- character(0)
  if (nrow(r) != nrow(loc) + split)
    problems <- c(problems, sprintf("asset rows %d != local objects %d + split %d", nrow(r), nrow(loc), split))
  only_l <- setdiff(loc$oid, r$oid); only_r <- setdiff(r$oid, loc$oid)
  if (length(only_l)) problems <- c(problems, sprintf("%d oid local-only (e.g. %s)", length(only_l), only_l[1]))
  if (length(only_r)) problems <- c(problems, sprintf("%d oid asset-only (e.g. %s)", length(only_r), only_r[1]))
  r1 <- unique(r, by = "oid")            # split parts repeat the whole object's values
  j <- merge(loc, r1, by = "oid", suffixes = c("", ".a"))
  for (k in setdiff(PROPS, "oid")) {
    x <- j[[k]]; y <- j[[paste0(k, ".a")]]
    bad <- if (is.numeric(x) && !is.integer(x)) abs(x - y) > REAL_TOL else as.character(x) != as.character(y)
    na_x <- is.na(x); na_y <- is.na(y)
    bad <- ifelse(na_x | na_y, na_x != na_y, bad)   # NA on both sides agrees (an unscored label)
    if (any(bad)) problems <- c(problems, sprintf("%s: %d mismatches (e.g. %s: %s vs %s)",
                                                  k, sum(bad), j$oid[bad][1], x[bad][1], y[bad][1]))
  }
  problems
}

load_reference <- function() {
  if (!file.exists(F_TAB) || !file.exists(F_GEO))
    stop(sprintf("reference missing (%s) — run:\n  $PYTHON collection-01/scripts/polygons_asset_table.py", CACHE))
  ref <- fread(F_TAB, colClasses = list(character = c("oid", "date_med", "date_min", "date_max")))
  ref[, `:=`(fire_year = as.integer(fire_year), calendar_year = as.integer(calendar_year))]
  list(tab = ref, geo = fread(F_GEO, colClasses = list(character = "oid")))
}

# Geometry: the sampled oids, read from a GPKG, geodesic area vs GEE's.
# Split objects are skipped — GEE's sample holds one PART, the GPKG the whole.
check_geometry <- function(geo, read_geom) {
  split_oids <- c("2000_57529")
  g <- geo[!oid %in% split_oids]
  loc <- rbindlist(lapply(split(g$oid, substr(g$oid, 1, 4)), function(o) {
    s <- read_geom(as.integer(substr(o[1], 1, 4)), o)
    data.table(oid = s$oid, loc_ha = as.numeric(st_area(s)) / 1e4)
  }))
  j <- merge(g, loc, by = "oid", all.x = TRUE)
  rel <- abs(j$loc_ha / j$geo_ha - 1)
  msg("[geom] %d sampled features: %d missing locally | |local/GEE - 1| median %.2e, max %.2e (tol %.1e)",
      nrow(j), sum(is.na(j$loc_ha)), median(rel, na.rm = TRUE), max(rel, na.rm = TRUE), GEO_TOL)
  !anyNA(j$loc_ha) && max(rel) <= GEO_TOL
}

sql_in <- function(o) paste0("('", paste(o, collapse = "','"), "')")

src_geom <- function(fy, oids) {
  f <- file.path(OBJ_DIR, sprintf("objects_%d.gpkg", fy))
  st_read(f, query = sprintf("SELECT * FROM objects_%d WHERE oid IN %s", fy, sql_in(oids)), quiet = TRUE)
}
out_geom <- function(fy, oids)
  st_read(F_GPKG, query = sprintf("SELECT * FROM %s WHERE oid IN %s", LAYER, sql_in(oids)), quiet = TRUE)

report <- function(fails) {
  if (length(fails)) {
    msg("\n[gate] ❌ %d fire-year(s) disagree with the asset: %s", length(fails), paste(names(fails), collapse = ", "))
    for (fy in names(fails)) msg("   FY%s: %s", fy, paste(fails[[fy]], collapse = " | "))
    FALSE
  } else { msg("\n[gate] ✅ every fire-year matches the asset: oid sets, all ten values, row counts"); TRUE }
}

# ── --check: local selection vs asset, no file written ───────────────────────
run_check <- function(years) {
  ref <- load_reference()
  fails <- list(); n <- 0L; ha <- 0
  for (fy in years) {
    loc <- accepted(fy)
    ids <- st_read(file.path(OBJ_DIR, sprintf("objects_%d.gpkg", fy)),
                   query = sprintf("SELECT oid FROM objects_%d", fy), quiet = TRUE)$oid
    miss <- setdiff(loc$oid, ids)
    p <- compare_year(fy, loc, ref$tab)
    if (length(miss)) p <- c(p, sprintf("%d accepted oid have no geometry in objects_%d.gpkg", length(miss), fy))
    if (anyDuplicated(ids[ids %in% loc$oid])) p <- c(p, "an accepted oid has several geometries in the source GPKG")
    r <- attr(loc, "rules")
    msg("[FY%d] %6d fires (of %6d; A -%d, B -%d) | asset %6d rows  %s",
        fy, nrow(loc), r[["n0"]], r[["A"]], r[["B"]], nrow(ref$tab[fire_year == fy]),
        if (length(p)) "⚠️" else "ok")
    if (length(p)) fails[[as.character(fy)]] <- p
    n <- n + nrow(loc); ha <- ha + sum(loc$area_ha)
  }
  msg("[total] %s objects, %s ha", format(n, big.mark = ","), format(round(ha), big.mark = ","))
  geo <- ref$geo[as.integer(substr(oid, 1, 4)) %in% years]
  ok_geo <- check_geometry(geo, src_geom)
  report(fails) && ok_geo
}

# ── --build: write the GPKG one fire-year at a time, re-gate it, zip it ──────
README <- function(n, ha) c(
  sprintf("MapBiomas Argentina — Fire Collection 1 — burned-area polygons (v%d)", PRODUCT_VERSION),
  "",
  sprintf("%s.gpkg, layer '%s', EPSG:4326. One polygon per mapped fire object,", NAME, LAYER),
  sprintf("fire-years 1998-2025: %s objects, %s ha.", format(n, big.mark = ","), format(round(ha), big.mark = ",")),
  sprintf("The same fires and values as the Earth Engine asset FINAL_PRODUCTS/%s.", NAME),
  "",
  "Fields",
  "  oid            stable object id <fire_year>_<n>",
  "  fire_year      non-calendar mapping year: 1 May <fire_year> to 30 Apr <fire_year>+1",
  "  calendar_year  the MODE of the object's per-pixel calendar years",
  "  area_ha        pixel-count area (30 m Landsat pixels), not a geodesic polygon area",
  "  date_med       median burn date of the object's pixels (YYYY-MM-DD)",
  "  date_min       earliest burn date",
  "  date_max       latest burn date",
  "  p_mean         posterior mean probability that the object is a fire (probit BART)",
  "  p_width        width of that probability's 90% credible interval (q95 - q05)",
  "  seed_mean      mean burn probability of the object's segmentation seeds",
  "",
  "Caveats",
  "  - The published raster products assign the calendar year per PIXEL, so a fire that",
  "    straddles 31 December is split between two years there and lands whole in one",
  "    calendar_year here. The two will not cross-tabulate exactly.",
  "  - Fire-year 1998 is included and appears in no published raster: the calendar series",
  "    starts in 1999.",
  "  - One row per object: summing area_ha over rows gives the mapped area."
)

run_build <- function() {
  if (!run_check(FIRE_YEARS)) stop("the pre-build gate failed — nothing written")
  dir.create(CACHE, showWarnings = FALSE, recursive = TRUE)
  dir.create(OUT_DIR, showWarnings = FALSE, recursive = TRUE)
  if (file.exists(F_GPKG)) unlink(F_GPKG)
  n <- 0L; ha <- 0
  for (fy in FIRE_YEARS) {
    loc <- accepted(fy)
    g <- st_read(file.path(OBJ_DIR, sprintf("objects_%d.gpkg", fy)), quiet = TRUE)
    g <- g[g$oid %in% loc$oid, "oid"]
    g <- merge(g, as.data.frame(loc), by = "oid")
    g <- st_cast(g, "MULTIPOLYGON", warn = FALSE)
    g$date_med <- as.Date(g$date_med); g$date_min <- as.Date(g$date_min); g$date_max <- as.Date(g$date_max)
    g <- g[order(g$oid), c(PROPS, "geom")]
    st_write(g, F_GPKG, layer = LAYER, append = file.exists(F_GPKG), quiet = TRUE)
    msg("[write] FY%d %6d polygons  (GPKG %.0f MB)", fy, nrow(g), file.size(F_GPKG) / 1e6)
    n <- n + nrow(g); ha <- ha + sum(g$area_ha)
    rm(g); gc(verbose = FALSE)
  }

  # Re-gate what was WRITTEN, not what was meant to be written.
  msg("\n[verify] re-reading the written GPKG")
  ref <- load_reference()
  w <- as.data.table(st_read(F_GPKG, query = sprintf("SELECT %s FROM %s", paste(PROPS, collapse = ","), LAYER), quiet = TRUE))
  for (k in c("date_med", "date_min", "date_max")) w[[k]] <- format(as.Date(w[[k]]), "%Y-%m-%d")
  if (anyDuplicated(w$oid)) stop("the written GPKG has a duplicated oid")
  fails <- list()
  for (fy in FIRE_YEARS) {
    p <- compare_year(fy, w[fire_year == fy], ref$tab)
    if (length(p)) fails[[as.character(fy)]] <- p
  }
  ok <- report(fails) && check_geometry(ref$geo, out_geom)
  if (!ok) stop("the written GPKG failed the gate — not zipped")

  rd <- file.path(CACHE, "README.txt")
  writeLines(README(n, ha), rd)
  if (file.exists(F_ZIP)) unlink(F_ZIP)
  # ABSOLUTE destination: `root =` changes directory before writing, so a relative path breaks.
  zip::zip(file.path(normalizePath(OUT_DIR), basename(F_ZIP)), files = c(basename(F_GPKG), "README.txt"),
           root = CACHE, compression_level = 9)
  msg("\n[out] %s\n      GPKG %.2f GB -> zip %.2f GB  (%s polygons, %s ha)",
      F_ZIP, file.size(F_GPKG) / 1e9, file.size(F_ZIP) / 1e9,
      format(n, big.mark = ","), format(round(ha), big.mark = ","))
}

# ── main ─────────────────────────────────────────────────────────────────────
args <- commandArgs(trailingOnly = TRUE)
yrs <- FIRE_YEARS
if (length(i <- which(args == "--years")))
  yrs <- as.integer(strsplit(args[i + 1], ",")[[1]])
if ("--build" %in% args) {
  run_build()
} else if ("--check" %in% args) {
  if (!run_check(yrs)) quit(status = 1)
} else {
  cat("usage: 07-polygons_direct_download_zip.R --check [--years 2012,2013] | --build\n")
  quit(status = 2)
}
