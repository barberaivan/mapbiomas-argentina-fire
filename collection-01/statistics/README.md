# `statistics/`

Every number and figure the factsheet reports, computed from the **published** maps. **None of
this is part of the product** — it exists to communicate results.

**Episodic, and per launch.** Statistics are produced only for the products a given launch
actually shows, so they live here beside their code rather than in [`../docs/`](../docs/), which
holds the map-making chain and nothing else.

Three sources, and every figure must say which one it used: the **numerator** is the network's
toolkit run on our ecoregión layer, the **denominator** is ours and constant, and the **fire
counts** are local, off the polygons.

→ **[`docs/statistics.md`](docs/statistics.md)** — where every number comes from, which of the four
`factsheet_*` notebooks is the deliverable, and the verification gates.
→ [`docs/factsheet-2026-spec.md`](docs/factsheet-2026-spec.md) — what each slide *says* and
why (Spanish, tied to the September 2026 launch).

The GEE exports are the `*_export.py` files; `factsheet_tables.R` turns the downloads into
plot-ready tables and `fire_counts.R` is the vector pass. The notebooks that render it all are in
[`../notebooks/`](../notebooks/).

The event slides (láminas 6–8) have their own pair: `factsheet_events_maps.R` draws the three
maps and `factsheet_events_stats.py` computes the numbers their text quotes — see
[`docs/factsheet-2026-spec.md`](docs/factsheet-2026-spec.md) "Láminas 6 a 8: los mapas de
eventos".

`excel_workbook.R` turns those same tables into **`mapbiomas-arg-fire-stats.xlsx`**
(`../data/statistics/`), the Spanish, nine-sheet workbook (ecorregiones + provincias) published on the web page alongside the
maps — see [`docs/statistics.md`](docs/statistics.md) "Excel table for the web page".

For the December 2026 workshop, `products_annual_export.py` + `products_annual_plot.R` build
Argentina's annual burned-area series from MapBiomas, MCD64A1, VNP64A1, FireCCI51 and GABAM, each
at its native resolution — see [`docs/statistics.md`](docs/statistics.md) "Global products: the
annual series".
