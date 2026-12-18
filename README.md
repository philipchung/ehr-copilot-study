# ehr-copilot-study

Code that accompanies a prospective evaluation of an electronic health record
copilot for preoperative chart review. The repository holds three parts:

| Part | Folder | What it is |
| --- | --- | --- |
| Study application | `packages/study_app` | Web application for case entry, reviewer assignment and the utility questionnaire |
| Allocation simulation | `packages/simulation` | Simulation and weight search for the subset selection and reviewer assignment algorithms |
| Analysis and figures | `packages/analysis` | Statistical analysis and the code that draws every scripted figure |

`packages/utils` holds one small helper shared by the packages,
`synthetic_data` holds a synthetic example dataset, and `simulation_results`
holds the saved summary of the allocation weight search (simulated values only).

## No study data

The study data contain protected health information and are not shared. This
repository contains **no patient-level or clinician-level data**. Everything
under `synthetic_data` and every account, password and case in the study
application demo is invented. Figures drawn from the synthetic data carry a
"synthetic" watermark and do not reproduce the published results.

Aggregate study dimensions that are reported in the article, such as the
numbers of cases and clinicians, appear in the code, tests and synthetic data
generator. The selected allocation weights and the summary of the weight
search are simulation outputs and are included.

## Status

This is a static snapshot for the article. It is not maintained and does not
accept contributions (see [CONTRIBUTING.md](CONTRIBUTING.md)). The software is
research code and is **not intended for clinical or production use**.

The study application published here is an adaptation of the application used
in the study. In the study, harm severity and operational consequence grades
were collected in a separate grading step. This version collects the same
grades inside the utility questionnaire and has no separate grading interface.

## Requirements

- Python 3.11 and [uv](https://docs.astral.sh/uv/)
- For the figures: the Arial font, LibreOffice (`soffice`) and Poppler (`pdftoppm`)
- For the study application: Docker Compose, Node 22 and npm

Install the Python environment from the lock file:

```sh
uv sync --locked --all-packages
```

## Run the analysis on the synthetic dataset

```sh
uv run --locked --package analysis python -m analysis.flat.run --synthetic \
  --table synthetic_data/example/study_table/study_table.parquet \
  --out /tmp/synthetic-results
```

The run writes the tables, the text values and all figures to the output
folder, which must not exist yet. See
[packages/analysis/README.md](packages/analysis/README.md) for the table
format, the methods and the fixed random seeds.

## Run the allocation simulation

```sh
uv run --locked preop-sim --help
```

See [HYPERPARAMETER_SEARCH_PROCEDURE.md](packages/simulation/HYPERPARAMETER_SEARCH_PROCEDURE.md)
for the weight search procedure.

## Run the study application demo

See [packages/study_app/README.md](packages/study_app/README.md). The demo
runs on localhost with public example accounts and invented cases.

## Tests

```sh
make check-analysis
make check-simulation
make check-study-app-python
```

## Reproducibility notes

- Dependency versions are fixed in `uv.lock`. Figures were rendered with
  Matplotlib 3.10.8.
- Every random procedure in the analysis uses a fixed seed, listed in
  `packages/analysis/src/analysis/flat/seeds.py` and in the analysis README.
- The allocation algorithm files are published unchanged from the version
  used for the study simulations.

## Licence

The code is released under the [MIT licence](LICENSE). The images under
`packages/analysis/src/analysis/publication/natmed/assets` (the study design
slide and the two interface screenshots) are included so the figure code can
run. They are not covered by the MIT licence and may show third-party
trademarks.

## Citation

Please cite the accompanying article.
