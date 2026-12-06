# `validation/`

Design-based accuracy assessment of the collection-1 burned-area product: a stratified random
sample of pixels, Olofsson/Stehman estimators, error-adjusted national burned area with
confidence intervals.

**Episodic.** Validation is not a stage of the mapping chain — it *consumes* the finished map, and
a collection can ship without it. That is why it lives here beside its code instead of in
[`../docs/`](../docs/), which holds the map-making chain and nothing else.

Everything here is **fire-year** (1 May → 30 Apr), including every external product it compares
against.

→ **[`docs/design.md`](docs/design.md)** — the design, the strata recipe, the frozen sample lists
and the response design. **Read its status box first**: the strata were built against the `_v1`
map and the published product is now `_v2`.
→ [`docs/notes/abandoned-paths.md`](docs/notes/abandoned-paths.md) — routes already tried and
dropped. Read it before re-inventing one.

Scripts run in order: `01_strata_export.py` → `02_sample_pool.py` → `03_ceo_export.py` →
`05_stehman_export.py` → `06_stehman_compute.R`. The second wave of points comes from
`03_ceo_export.py --wave 2`; `05` joins both waves per fire-year (`--waves 1` for wave 1 alone). `--help` on each; `colab_sample_pool_export.ipynb`
is the distributed variant of the draw, `demo_small_region.py` is a tutorial that touches nothing
frozen, and `04_geodash_nbr.py` is a standalone Geo-Dash chart, not a pipeline step.
`07_stehman_v1v2_compare.py` → `08_stehman_v1v2_compute.R` score the **published** maps (v1 and v2)
at the same points, with the reference after the second-interpreter reviews in `ceo_data/review/`
(applied by `05`; re-run `05 --export --all-years` → `07 --compute` → `08` after a review changes); the numbers to quote come from there (see `docs/design.md`'s status box).
`09_products_compare.py` measures MCD64A1, VNP64A1, FireCCI51 and GABAM with the same sample.

## Where the data lives (not in git)

`ceo_data/` and `outputs/` are untracked on purpose: the sample lists and the CEO answers reveal
the map. Rule of thumb: **`outputs/` is what our scripts write, `ceo_data/` is what comes back
from CEO.**

They are plain local folders, **not** links into the data store: the store is shared widely, and
this data must reach only the people running the validation. The copy that moves between them is a
private Drive folder shared only among those people. Ask Iván for access, and never move it into
the store or link to it from a tracked file.

| Folder | Written by | What it holds |
|---|---|---|
| `outputs/raw/` | `02` | the raw draw: every candidate pixel per fire-year, plus the pilot |
| `outputs/frozen/` | `02` | the **frozen** sample list per fire-year and stratum. Never edited |
| `outputs/ceo/` | `03` | per fire-year: `ceo_upload_*` (LON/LAT/PLOTID only, what was uploaded to CEO), `ceo_crosswalk_*` (the key PLOTID → stratum + map class, never uploaded) and `*_meta.json`. No suffix = wave 1, `_w2` = wave 2 |
| `outputs/demo/` | `demo_small_region.py` | the tutorial's output, unrelated to the real sample |
| `outputs/*.csv` | `01`, `05`, `07` | strata weights and estimator inputs/results |
| `ceo_data/wave1/` | `ceo_merge_lican.py` | the **definitive** wave-1 sample data, one file per fire-year: the CEO export with Lican's answers filled in. `05` reads it |
| `ceo_data/wave2/` | CEO download | the definitive wave-2 sample data (2026-12-04, complete), one file per fire-year (64265 = 2003, 64267 = 2013, 64268 = 2022), renamed to `<project id>-samples.csv` so `05` finds it. `05` joins it with wave 1 |
| `ceo_data/review/` | a second interpreter | re-checks of CEO answers, one CSV per review, keyed by `fire_year` + `plotid`. Each CSV has `fire_year`, `plotid` and one `<reviewer>_burned` column (0/1; blank = not reviewed yet, so a half-done review can sit here). `05` puts the reviewed answer in `ref_burned` and keeps CEO's in `ref_burned_ceo`; `--no-review` ignores the folder. `e3_burned_review.csv` (2026-12-06): Iván's re-check of the 17 S3 points called burned; `e2_burned_review.csv`: the 66 S2 ones, in progress. The copy that moves between people is in the private Drive folder |
| `ceo_data/old/<date>_<what>/` | CEO download | superseded or partial exports, kept as backup. Nothing reads them |

To refresh wave 1: Lican's 98 points (2026-11-17) were interpreted outside the CEO projects and
are in no project export, so a fresh download alone **loses them**. Download the **sample data**
export of the three wave-1 projects (63667 = 2003, 63668 = 2013, 63669 = 2022) into a new
`ceo_data/old/<date>_samples-ceo/`, move the files in `wave1/` to `ceo_data/old/<date>_samples-merged/`,
then run `ceo_merge_lican.py --src <that folder>` and `05 --check --all-years`. Steps in its docstring.

CEO names its downloads `ceo-<project title>-sample-data-<date>.csv`; `05` only reads
`*-samples.csv`, so rename each one to `<project id>-samples.csv` and keep the raw download in
`ceo_data/old/<date>_<what>/`. A plot answered more than once (CEO keeps every submission) makes
`05` stop: keep one row per PLOTID by hand. On 2026-12-04 the fy2022 wave-2 export had four such
plots, all by the same validator; three repeated the same answer, and plot 338 (Si, Si, No) was
settled as burned after review.
