# Analysis and figures

This package computes the study statistics and draws the scripted figures
from one flat study table. The real study table is private. A synthetic table
in the same format is provided in [`synthetic_data`](../../synthetic_data).

## Layout

| Path | Contents |
| --- | --- |
| `src/analysis/flat/schema.py`, `study_table.schema.json` | Table columns, allowed values and validation rules |
| `src/analysis/flat/access.py` | Loads the table and returns cases, assignments, reviews, ratings and timing pairs |
| `src/analysis/flat/stats.py`, `src/analysis/stats*.py` | Bootstrap intervals, agreement statistics, signed-rank test and Hodges–Lehmann estimates |
| `src/analysis/flat/results/` | One module per group of tables, text values or figure panels |
| `src/analysis/flat/seeds.py` | Fixed random seeds and resampling units |
| `src/analysis/flat/mock.py` | Generator for the synthetic dataset |
| `src/analysis/flat/run.py` | Entry point: computes all results and draws all figures |
| `src/analysis/publication/` | Figure code (Matplotlib) and the static figure assets |
| `inputs/asa_literature.csv` | Published ASA agreement values from prior studies, used as external comparators |

## Run on the synthetic dataset

**All example data and figures are synthetic.** Use them to test the
software. They do not reproduce the clinical results.

The figures need the Arial font, LibreOffice (`soffice`) and Poppler
(`pdftoppm`) on the PATH. Run from the repository root and choose an output
folder that does not exist yet.

```sh
uv run --locked --package analysis python -m analysis.flat.run --synthetic \
  --table synthetic_data/example/study_table/study_table.parquet \
  --out /tmp/synthetic-results
```

The output folder contains `tables_and_text.csv` (every computed value by
location in the article), three supplementary table files and a `figures`
folder with the figures, their source data and a manifest with checksums.
Every synthetic figure carries a watermark.

`make check-synthetic` generates a new synthetic dataset in a temporary
folder, runs the same pipeline and checks the output inventory.

## The study table

The table has one row per case, rater role and question. A case and role with
a submitted questionnaire has 17 rows (15 chart sections, Near Miss and Plan
Impact). A case and role without answers has one row with no question. Case
and clinician identifiers are random codes (`C001`, `R01`).

`study_table.schema.json` lists every column with its type, level (case,
assignment, clinician or rating), allowed values and whether it may be empty.
Key rules:

- Harm severity (0–4) and operational consequence (0–2) are recorded only for
  Helpful or Harmful sections, a Yes answer to Near Miss and a Plan Impact
  other than No Impact. Elsewhere they are empty. Zero is a recorded grade.
- Planning times are in minutes. Timing uses manual minus AI time. Tukey
  fences are computed on paired differences in whole seconds.
- Age is capped at 90 years.

Projections in `access.py`:

| Method | Unit |
| --- | --- |
| `cases()` | accrued case |
| `cases(analyzed_only=True)` | analyzed case |
| `assignments()` | case and role |
| `reviews()` | case and role with answers |
| `ratings()` | question in one review |
| `harmful_ratings()` | Harmful section from reviewer 1 |
| `timing_pairs()` | eligible paired case |

Count unique cases or assignments before calculating population statistics.

## Side inputs

Besides the table, the run reads a few small files from the folder above the
table folder (or from `--side-inputs`). The synthetic dataset includes a
synthetic version of each.

| File | Contents |
| --- | --- |
| `enrollment_summary.csv` | Enrollment counts and accrual duration |
| `asa_order_private.json` | Case code order for ASA resampling |
| `allocation_replay_private.json` | Case codes in accrual order and clinician codes in roster order |
| `bootstrap_order_private.json` | Case and clinician code order for resampling (study table only) |
| `simulation_search.json` | Summary of the allocation weight search |
| `simulation_table_labels.json` | Headings for the simulation tables |

## Fixed random seeds

All intervals use 10,000 bootstrap resamples unless stated. The stream is
restarted for each stratum.

| Analysis | Seed | Resampling unit |
| --- | ---: | --- |
| Utility by stratum | 20261018 | clinician within stratum |
| Plan impact comparisons | 20261019 | clinician, multinomial weights |
| Interrater agreement | 20261103 | case, including all paired items |
| Reviewer differences | 11 | case with both assessments |
| ASA agreement | 20260604 | case |
| Allocation benchmark | 20260604 | 20,000 subset draws, then 2,000 assignment draws |
| Display jitter in figures | 20261031 | display only |

## Tests

```sh
make check-analysis
```

All test fixtures are synthetic and hand-constructed.
