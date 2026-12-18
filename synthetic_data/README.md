# Synthetic example dataset

**Every value in this folder is invented.** The files were produced by a
random generator with a fixed seed (`packages/analysis/src/analysis/flat/mock.py`,
seed 42). They contain no patient data and no clinician data, and analyses
run on them do not reproduce the published results.

The dataset exists so that the analysis and figure code can be run end to
end. It has the same layout, column names and allowed values as the private
study table, and the same study dimensions as the protocol.

| File in `example/` | Synthetic content |
| --- | --- |
| `study_table/study_table.parquet`, `.csv` | The synthetic study table: one row per case, rater role and question |
| `study_table/study_table.schema.json` | Column types and allowed values |
| `enrollment_summary.csv` | Synthetic enrollment counts |
| `simulation_search.json`, `simulation_table_labels.json`, `synthetic_defaults.txt` | Synthetic stand-ins for the simulation search summary and weights |
| `asa_order_private.json`, `allocation_replay_private.json` | Synthetic case and clinician code orders used for resampling |

Two file names end in `_private` only because the analysis code looks for
those names. In the study they hold private orderings. Here they hold
synthetic codes such as `C001` and `R01`.

To regenerate the same files:

```sh
uv run --locked --package analysis python -m analysis.flat.mock --out /tmp/synthetic-example
```
