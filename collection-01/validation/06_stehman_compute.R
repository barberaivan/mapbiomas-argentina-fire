#!/usr/bin/env Rscript
# collection-01/validation/06_stehman_compute.R
#
# Paso 6 de la validación — corre `mapaccuracy::stehman2014()` (docs/10-validation.md §9) sobre
# el input que arma `05_stehman_export.py` (`outputs/stehman_input_fy<FY>.csv`) y los pesos de
# `01_strata_export.py --weights` (`outputs/strata_weights_fy<FY>.csv`). Excluye las filas
# `uninterpretable == TRUE` (no entran al estimador, se reportan aparte).
#
# Las hectáreas usan el área de píxel según la latitud de cada punto, 0.09 * cos(lat) (aproximación
# esférica: ~0.3 % sobre el elipsoide WGS84), no 0.09 ha fijo.
#
# USO
# ---
#   Rscript collection-01/validation/06_stehman_compute.R

suppressPackageStartupMessages(library(mapaccuracy))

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
OUT_DIR <- "collection-01/validation/outputs"  # correr desde la raíz del repo

results <- list()

for (fy in FIRE_YEARS) {
  pts <- read.csv(file.path(OUT_DIR, sprintf("stehman_input_fy%d.csv", fy)))
  w   <- read.csv(file.path(OUT_DIR, sprintf("strata_weights_fy%d.csv", fy)))
  # pandas escribe "True"/"False" (Python), no "TRUE"/"FALSE" (R) — read.csv los deja como string
  pts$uninterpretable <- pts$uninterpretable == "True"

  n_total <- nrow(pts)
  n_uninterp <- sum(pts$uninterpretable)
  usable <- pts[!pts$uninterpretable, ]

  Nh_strata <- setNames(w$n_pixels, as.character(w$stratum))

  e <- stehman2014(
    s = as.character(usable$stratum),
    r = usable$ref_burned,
    m = usable$map_burned,
    Nh_strata = Nh_strata
  )

  z <- qnorm(0.975)
  total_px <- sum(Nh_strata)

  ba <- burned_area_ha(usable$stratum, usable$ref_burned == "burned", usable$lat, Nh_strata)
  est_area_ha <- ba[["area"]]
  est_ci_ha   <- z * ba[["se"]]
  # S1 = el mapa con el que se sortearon los estratos, NO el publicado. Área media del píxel de S1
  # estimada con los puntos de S1.
  mapped_area_ha <- Nh_strata[["1"]] * mean(pixel_area_ha(usable$lat[usable$stratum == 1]))

  cat(sprintf("\n=== fy%d ===\n", fy))
  cat(sprintf("interpretados: %d   no-interpretables (excluidos): %d   usables: %d\n",
              n_total, n_uninterp, nrow(usable)))
  cat(sprintf("usables por estrato: %s\n",
              paste(sprintf("S%s=%d", names(table(usable$stratum)), table(usable$stratum)),
                    collapse = ", ")))
  cat(sprintf("Nh (pixeles) por estrato: %s   (total %s px)\n",
              paste(sprintf("S%s=%s", names(Nh_strata), format(Nh_strata, big.mark = ",")),
                    collapse = ", "),
              format(total_px, big.mark = ",")))
  cat(sprintf("area mapeada (S1, nuestra propia llamada):      %s ha\n",
              format(round(mapped_area_ha), big.mark = ",")))
  cat(sprintf("area estimada (error-adjusted, Stehman 2014):   %s ha  +/- %s ha (IC 95%%)\n",
              format(round(est_area_ha), big.mark = ","), format(round(est_ci_ha), big.mark = ",")))
  cat(sprintf("overall accuracy:  %.4f  (SE %.4f)\n", e$OA, e$SEoa))
  cat(sprintf("user's accuracy (burned):     %.4f  (SE %.4f)\n",
              e$UA["burned"], e$SEua["burned"]))
  cat(sprintf("producer's accuracy (burned): %.4f  (SE %.4f)\n",
              e$PA["burned"], e$SEpa["burned"]))
  cat("matriz de confusion (proporcion de area; filas=mapa, columnas=referencia):\n")
  print(round(e$matrix, 5))

  results[[as.character(fy)]] <- list(
    fire_year = fy, n_total = n_total, n_uninterpretable = n_uninterp, n_usable = nrow(usable),
    Nh_strata = Nh_strata, mapped_area_ha = mapped_area_ha,
    estimated_area_ha = est_area_ha, estimated_area_ci95_ha = est_ci_ha,
    OA = e$OA, SEoa = e$SEoa,
    UA_burned = unname(e$UA["burned"]), SEua_burned = unname(e$SEua["burned"]),
    PA_burned = unname(e$PA["burned"]), SEpa_burned = unname(e$SEpa["burned"])
  )
}

summary_df <- do.call(rbind, lapply(results, function(r) data.frame(
  fire_year = r$fire_year, n_usable = r$n_usable, n_uninterpretable = r$n_uninterpretable,
  mapped_area_ha = round(r$mapped_area_ha), estimated_area_ha = round(r$estimated_area_ha),
  ci95_ha = round(r$estimated_area_ci95_ha),
  OA = round(r$OA, 4), UA_burned = round(r$UA_burned, 4), PA_burned = round(r$PA_burned, 4)
)))
out_csv <- file.path(OUT_DIR, "stehman_results_summary.csv")
write.csv(summary_df, out_csv, row.names = FALSE)
cat(sprintf("\n[escrito] %s\n", out_csv))
