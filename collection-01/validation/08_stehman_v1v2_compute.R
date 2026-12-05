#!/usr/bin/env Rscript
# collection-01/validation/08_stehman_v1v2_compute.R
#
# `stehman2014()` (mapaccuracy) corrido POR SEPARADO para v1 y v2 (el post-procesado
# FINAL_PRODUCTS de cada versión, ver docstring de 07_stehman_v1v2_compare.py), sobre el mismo
# input de `06_stehman_compute.R` pero con `map_burned_v1`/`map_burned_v2` en vez de la columna
# `map_burned` cruda (`outputs/stehman_input_v1v2_fy<FY>.csv`, paso 7).
#
# Pedido de Iván (WhatsApp, 2026-09-21): la versión Stehman-ponderada (área ajustada, OA/UA/PA
# con su varianza de diseño) para comparar v1 vs v2, en vez del hit-rate simple por estrato de
# `stratum_accuracy_v1_v2.csv`. NO pooled entre años-fuego — cada año tiene su propio `Nh`/área.
#
# `Nh_strata` sale de `outputs/strata_weights_fy<FY>.csv` (paso 1, `--weights`) — es el mismo
# censo de píxeles para las dos versiones, el estrato no cambió, sólo la llamada del mapa.
#
# USO
# ---
#   Rscript collection-01/validation/08_stehman_v1v2_compute.R

suppressPackageStartupMessages(library(mapaccuracy))

# Mismas dos funciones que 06_stehman_compute.R: si se cambia una, cambiar la otra.
# Área de un píxel (ha) según su latitud. La grilla es EPSG:4326 (C.SNIC_TRANSFORM, paso ~30 m en
# el ecuador), así que el ancho E-O se achica con cos(lat): 0.09 ha fijo inflaba el área.
pixel_area_ha <- function(lat) 0.09 * cos(lat * pi / 180)

# Área de referencia quemada (ha) y su SE: estimador estratificado con y = quemado * área del píxel
# del punto. `stehman2014()` no admite áreas de píxel distintas, por eso va aparte; OA/UA/PA siguen
# saliendo de `stehman2014()` (pesos por píxel).
burned_area_ha <- function(stratum, burned, lat, Nh) {
  y <- burned * pixel_area_ha(lat)
  h <- as.character(stratum)
  tot <- 0
  v <- 0
  for (k in names(Nh)) {
    yk <- y[h == k]
    n <- length(yk)
    tot <- tot + Nh[[k]] * mean(yk)
    v <- v + Nh[[k]]^2 * (1 - n / Nh[[k]]) * var(yk) / n
  }
  c(area = tot, se = sqrt(v))
}
FIRE_YEARS <- c(2003, 2013, 2022)
VERSIONS <- c("v1", "v2")
OUT_DIR <- "collection-01/validation/outputs"  # correr desde la raíz del repo

results <- list()

for (fy in FIRE_YEARS) {
  pts <- read.csv(file.path(OUT_DIR, sprintf("stehman_input_v1v2_fy%d.csv", fy)))
  if (is.null(pts$lat)) stop("stehman_input_v1v2_fy", fy, ".csv no trae `lat`: volver a correr 07 --compute")
  w   <- read.csv(file.path(OUT_DIR, sprintf("strata_weights_fy%d.csv", fy)))
  Nh_strata <- setNames(w$n_pixels, as.character(w$stratum))
  z <- qnorm(0.975)

  for (ver in VERSIONS) {
    e <- stehman2014(
      s = as.character(pts$stratum),
      r = pts$ref_burned,
      m = pts[[sprintf("map_burned_%s", ver)]],
      Nh_strata = Nh_strata
    )

    # sale de la referencia y los estratos: idéntica para v1 y v2
    ba <- burned_area_ha(pts$stratum, pts$ref_burned == "burned", pts$lat, Nh_strata)
    est_area_ha <- ba[["area"]]
    est_ci_ha   <- z * ba[["se"]]

    cat(sprintf("\n=== fy%d — %s ===\n", fy, ver))
    cat(sprintf("n usable: %d\n", nrow(pts)))
    cat(sprintf("area estimada (error-adjusted, Stehman 2014): %s ha +/- %s ha (IC 95%%)\n",
                format(round(est_area_ha), big.mark = ","), format(round(est_ci_ha), big.mark = ",")))
    cat(sprintf("overall accuracy:  %.4f  (SE %.4f)\n", e$OA, e$SEoa))
    cat(sprintf("user's accuracy (burned):     %.4f  (SE %.4f)\n",
                e$UA["burned"], e$SEua["burned"]))
    cat(sprintf("producer's accuracy (burned): %.4f  (SE %.4f)\n",
                e$PA["burned"], e$SEpa["burned"]))

    results[[paste(fy, ver)]] <- data.frame(
      fire_year = fy, version = ver, n_usable = nrow(pts),
      estimated_area_ha = round(est_area_ha),
      ci95_ha = round(est_ci_ha),
      OA = round(e$OA, 4), SEoa = round(e$SEoa, 4),
      UA_burned = round(unname(e$UA["burned"]), 4), SEua_burned = round(unname(e$SEua["burned"]), 4),
      PA_burned = round(unname(e$PA["burned"]), 4), SEpa_burned = round(unname(e$SEpa["burned"]), 4)
    )
  }
}

summary_df <- do.call(rbind, results)
out_csv <- file.path(OUT_DIR, "stehman_results_summary_v1_v2.csv")
write.csv(summary_df, out_csv, row.names = FALSE)
cat(sprintf("\n[escrito] %s\n", out_csv))
