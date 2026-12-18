# Allocation weight search results

These two files hold the saved output of the allocation weight search that was
run before clinician enrollment began. They contain **simulated settings and
summary scores only**: no patients, no clinicians and no study outcomes.

| File | Contents |
| --- | --- |
| `simulation_search.json` | Simulation environment grid, objectives, search stages, the selected weight setting and the final confirmation candidates |
| `simulation_table_labels.json` | Row and column headings for the simulation tables |

The search code is in `packages/simulation`. The selected weights are the
defaults in `packages/study_app/src/study_app/study_algorithm_defaults.py`.

To rebuild the simulation tables and the simulation environments figure
(needs the Arial font):

```sh
uv run --locked --package analysis python packages/analysis/scripts/simulation_results.py \
  --out /tmp/simulation-results
```
