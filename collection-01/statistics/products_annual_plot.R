#!/usr/bin/env Rscript
# =============================================================================
# collection-01/statistics/products_annual_plot.R — MapBiomas vs the global products
#
# The annual burned-area series, 1999-2025, one line per database, told apart by
# colour AND point shape. For the December 2026 workshop's comparison-with-other-
# databases talk. Two figures, both slide-ready (no caption; the slide carries it):
#   products_annual_series      Argentina, 16:7 — a 16:9 slide minus the bottom band
#   products_annual_series_eco  one panel per ecorregión, free y, shared x, 16:8
# each also as `_sin_gabam`: identical (colours, shapes, panel order) minus GABAM, whose
# Pampa commission otherwise sets the y range. y always starts at 0.
#
# Reads data/statistics/products_annual{,_eco13}.csv (products_annual_export.py
# --check). Each product is counted at its NATIVE resolution: statistics/docs/
# statistics.md "Global products: the annual series".
#
# Run from the repo root:  Rscript collection-01/statistics/products_annual_plot.R
# =============================================================================

source("collection-01/statistics/factsheet_style.R")

PROD <- c("MapBiomas", "FireCCI51", "MCD64A1", "VNP64A1", "GABAM")   # legend order
# IBM colour-blind-safe palette, MapBiomas on its middle colour (magenta). The others are
# assigned so the series that run CLOSE together get the most different hues:
# FireCCI51 (blue) against MapBiomas, which it tracks until 2009; VNP64A1 (gold) against
# MCD64A1 (violet), which overlap from 2013. GABAM (orange) runs apart from the rest for
# most of the series. The shapes repeat the distinction for a grey projector.
COL <- c(MapBiomas = "#DC267F", FireCCI51 = "#648FFF", MCD64A1 = "#785EF0",
         VNP64A1 = "#FFB000", GABAM = "#FE6100")
SHP <- c(MapBiomas = 16, MCD64A1 = 15, VNP64A1 = 18, FireCCI51 = 17, GABAM = 25)

prep <- function(d) {
  res <- d[, .(res_m = res_m[1]), by = product][match(PROD, product)]
  lab <- setNames(sprintf("%s (%s m)", res$product, res$res_m), res$product)
  d[, label := factor(lab[product], levels = lab)]
  list(d = d, col = setNames(COL[names(lab)], lab), shp = setNames(SHP[names(lab)], lab))
}

series <- function(x, point_size = 2.2) {
  ggplot(x$d, aes(year, burned_ha / 1e6, colour = label, shape = label, fill = label)) +
    geom_line(linewidth = 0.5, alpha = 0.8) +
    geom_point(size = point_size) +
    scale_colour_manual(values = x$col, name = NULL) +
    scale_fill_manual(values = x$col, name = NULL) +
    scale_shape_manual(values = x$shp, name = NULL) +
    scale_x_continuous(breaks = seq(2000, 2025, 5), limits = c(1999, 2025)) +
    scale_y_continuous(limits = c(0, NA), expand = expansion(mult = c(0, 0.05)),
                       labels = function(v) format(v, decimal.mark = ",", trim = TRUE)) +
    labs(x = NULL, y = "Área quemada (Mha)") +
    theme(legend.position = "right")
}

# The same figure without GABAM: drop its rows and its legend entry, keep every colour.
sin_gabam <- function(x) {
  keep <- !grepl("^GABAM", names(x$col))
  d <- x$d[product != "GABAM"][, label := droplevels(label)]
  list(d = d, col = x$col[keep], shp = x$shp[keep])
}
VARIANTS <- list(list(suffix = "", f = identity), list(suffix = "_sin_gabam", f = sin_gabam))

# ── Argentina, 16:7 ─────────────────────────────────────────────────────────────
nat <- prep(fread(file.path(STATS_DIR, "products_annual.csv")))
for (v in VARIANTS)
  save_fig(series(v$f(nat)), paste0("products_annual_series", v$suffix), w = 10, h = 10 * 7 / 16)

# ── por ecorregión, 16:8 ────────────────────────────────────────────────────────
eco <- prep(fread(file.path(STATS_DIR, "products_annual_eco13.csv")))
# Panels by row in decreasing MapBiomas burned area summed over 1999-2025: the largest
# contributors to the national total come first.
eco_order <- eco$d[product == "MapBiomas", .(tot = sum(burned_ha)), by = ecoregion][order(-tot), ecoregion]
eco$d[, ecoregion := factor(ecoregion, levels = eco_order)]
for (v in VARIANTS) {
  p <- series(v$f(eco), point_size = 1.1) +
    facet_wrap(~ecoregion, ncol = 4, scales = "free_y") +
    theme(strip.text = element_text(face = "bold", hjust = 0),
          panel.spacing.x = unit(0.8, "lines"),
          axis.text = element_text(size = rel(0.75)))
  save_fig(p, paste0("products_annual_series_eco", v$suffix), w = 12, h = 12 * 8 / 16)
}

cat("wrote", file.path(FIG_DIR, "products_annual_series{,_eco}{,_sin_gabam}.{png,pdf}"), "\n")
