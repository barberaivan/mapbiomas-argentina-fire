# Backlog

**Pending work items that are not yet scheduled.** Ordered by topic, not by priority — nothing here
is a commitment to do it, and nothing here is next. What is next is [`ROADMAP.md`](ROADMAP.md); an
item moves BACKLOG → ROADMAP when it gets scheduled, never the other way.

Add new items at the top of their section. This file spans the whole repo: tag a section or an item
with its collection when it is not collection-01 (everything currently listed is **collection-01**).

---

## Data preparation

This is probably for collection 2.

- [ ] **Reconcile CHACO `id_local` gaps in the `areas_regiones` sheet vs the remap.** The remap's
  `local_class` "ID=NN" ids are missing from the sheet for some Chaco classes, so the long-run
  area crosswalk drops/undercounts them: **grassland_chaco (veg_fire 13)** ids 42/43 → 0 km²,
  **shrubland-open_chaco (veg_fire 23)** ids 44/45 → undercounted. This biases the area weights in
  `notebooks/lr_term_pruning.qmd` (worked around by imputing the **median** area to zero-area
  classes) and `land_cover_remap.qmd`'s `area_frac`. Fix the sheet ids (or the remap
  `local_class`), then drop the median workaround.

---

## Burn probability model (obs)

- [ ] Refine models. In Collection 1 the set was hardly decreased so that glmnet converged, but maybe that was not so necessary; maybe we can prune highly correlated variables by veg_fire class, not globally. Anyway, keeping a smaller set is good for reducing the prediction compute.

---

## Input imagery: add Sentinel-2 via HLS (collection 2)

- [ ] **Go on with the HLS trial.** `notebooks/hls_date_gaps.qmd` (100 points around Cholila,
  2016–2025, from `scripts/trial-hls_date_gaps.py`): adding HLS S30 to our Landsat stack takes
  the median gap between clear observations from 7 to 5 d and the 90th percentile from 23 to 13 d;
  HLS alone (L30 + S30) loses L7. Next: repeat over other regions (Chaco, Pampas, Delta) and the
  whole HLS period; then the harder question — whether S30 reflectance is consistent enough with
  Landsat for the step-02 models, which were fitted on Landsat alone (refit or harmonize?), and
  what the extra observations cost in step-03 compute.

---

## Patagonian forest late dieback as candidates for SNIC (step 04)

- [ ] For collection 2, correct the application of late dieback in Patagonian forests.
  Read docs/05, section **The Patagonia steppe dieback cut**. That should be applied before
  SNIC is run (step 4), not afterwards (in Col1 we discovered the problem too late).

---

## Object model and its upload (step 06)

- [ ] **Re-ingest `objects_raw_2021`.** It hands consumers 1,249 duplicated features that no
  metadata count reveals, and the surplus is query-dependent (still live 2026-09-18). The
  `distinct('oid')` guard in `07-burned_area_polygons.py::fires()` is a workaround, not the fix —
  docs/06 "Gotchas".
- [ ] **A randomly sampled set of small-object labels.** The labelled sample is not a random sample
  of objects, which is the binding limitation on every number step 06 produces — docs/06
  "Foundations".

---

## Reduce the statistics/docs/ file

These files should follow the ideas in collection-01/docs/TEMPLATE.md.
They were simply moved to statistics/docs from docs/, but not cleaned.

- [ ] `statistics/docs/statistics.md` (16.8 k, was `docs/09`) — **two sessions. FROZEN, with its
      move, until the launch lands (24 Sep 2026).**
- [ ] `statistics/docs/factsheet-2026-spec.md` (was `docs/10`) — **very long, full of history
      and exploration; needs a real clean-up, not a light pass.** Active again: it is being
      extended with the ~5 slides of the extended factsheet, so clean it once that lands (maybe
      Feb 2027). Stays Spanish. Keep the figure-by-figure content; strip the history, the
      abandoned explorations and the status chatter.

---

## Rethink validation

The initial validation had only one pass over all points, as we thought
fire was easy to determine, at least much easier than land cover. 
That came with 17/900 points in E3 (the no-map-burned stratum) labeled as burned,
which made the producer's accuracy terrible (~20 %). Iván reviewed those points
himself, finding only 4 burned, and 3 of those with low confidence. Most points were
clear errors from the interpreters, with cases where the NBR-NBR2 time series was flat.
So, the team needs more training and cross-reviewing to have a reliable validation set.
So, 

- [ ] run a second-pass for the whole validation;
- [ ] evaluate whether confidence of interpreters is related to the probability of matching.

---

*Format: `- [ ]` open, `- [x]` done.*
