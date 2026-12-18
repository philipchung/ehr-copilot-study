# Robust Hyperparameter Search Procedure for `anes_matching`

## Purpose

This document describes the manuscript-grade hyperparameter search procedure for the `anes_matching` simulation study. The goal is to select planner and subset-selection weights that remain scientifically acceptable and operationally stable across a wide range of study conditions that are not fully under prospective control, including the number of raters, study duration, specialty concentration in the recruiting pool, contribution skew across raters, and challenging accrual scenarios.

The procedure is intentionally designed to be easier to explain than an exhaustive Cartesian search across every possible hyperparameter combination. Instead, it uses broad low-discrepancy coverage of a structured ratio-and-dropout search space, direct Pareto-frontier estimation, repeated local refinement around the frontier, durable checkpoint/resume, and final selection using regret-based robustness criteria.

## Tuned hyperparameters

The search still tunes the same seven conceptual terms, but it no longer searches raw integer weights. Instead, each term is represented by:

- an `active` bit in `{0,1}`
- a log-ratio `bucket` in `[-6, 6]`

Inactive terms decode to exact weight `0.0`. Active terms decode to normalized positive weights within their group, so the search learns relative importance and can explicitly drop terms that do not help.

No additional tuned policy terms are introduced in this v1 redesign.

### Subset-selection weights

The subset-selection rule considers whether a newly finalized `Anes-A` case should enter the fixed `N=60` subset. The runtime receives these explicitly as `SubsetSelectionWeights`.

- `X`: target-fraction weight
  - penalizes deviation from the running `60/250` subset trajectory
- `Y`: specialty-balance weight
  - penalizes imbalance in the subset specialty composition
- `Z`: Anes-A proportionality weight
  - penalizes mismatch between subset inclusion and the overall contribution share of each `Anes-A` rater

### Planner weights

The planner assigns downstream `B`, `C`, and `D` work. The runtime receives these explicitly as `PlannerScoringWeights`.

- `A`: load-balance weight
  - penalizes uneven downstream assignment burden across raters
- `B`: directed dyad repeat penalty
  - penalizes reusing the same `Anes-A -> downstream reviewer` pairing
- `C`: reciprocal dyad asymmetry penalty
  - penalizes imbalanced pairwise exchange relationships across raters
- `D`: reviewer specialty-exposure balancing weight
  - penalizes concentrating one specialty's downstream work on too few reviewers

## Environment grid

The search evaluates candidate settings across a fixed environment grid. These are robustness conditions, not tunable settings.

### Main axes

- `Raters`: `30`, `35`, `40`
- `Study weeks`: `4`, `6`, `8`
- `Scenario`:
  - `balanced`
  - `rater_frontload`
  - `specialty_frontload`
  - `correlated_skew`
  - `dropout_only`
  - `onboard_only`
  - `dropout_plus_onboarding`
- `Specialty concentration`:
  - `0.4`
  - `0.8`
- `Contribution skew`:
  - `25/60/15`
  - `40/40/20`

This yields `3 x 3 x 7 x 2 x 2 = 252` environment cells.

### Why the added scenarios are included

`rater_frontload` is the main acute timing-distortion stress. It tests whether the selected policy remains acceptable when a meaningful share of the accrual stream arrives disproportionately early from a subset of contributors.

`specialty_frontload` is included because it stresses a different failure mode than `rater_frontload`. It tests whether the subset selector still preserves specialty balance when the early accrual stream is itself specialty-skewed. This makes it a useful sensitivity axis for estimating the Pareto frontier.

`correlated_skew` is included because it stresses structural imbalance rather than only marginal imbalance. It tests settings in environments where high-volume contributors are also more specialty-concentrated, so contribution skew and specialty concentration reinforce one another instead of acting independently.

The turnover families are included in the main grid rather than treated as a later sensitivity analysis because short 6-8 week studies can realistically experience contributor dropout, delayed OR availability, and delayed study starts during the actual operating window.

- `dropout_only`: contributor loss without replacement during the active study window
- `onboard_only`: delayed capacity recovery without preceding dropout
- `dropout_plus_onboarding`: combined composition shock with loss and delayed replacement/activation

### Turnover simplification

The turnover axis is intentionally simplified to three top-level scenario families rather than splitting every onboarding subtype into its own grid cell.

`onboard_only` and `dropout_plus_onboarding` may internally mix two onboarding submodes:

- delayed `Anes-A` activation, where a participant can contribute `Anes-B/C/D` work earlier but does not begin generating index `Anes-A` cases until week 2 or week 4
- delayed full-study join, where a participant is absent from `Anes-A/B/C/D` until week 2 or week 4

These onboarding submodes are treated as internal variants of the same robustness family because they represent delayed capacity entry through different operational pathways, but do not justify their own top-level grid cells unless later pilot runs show materially different optimizer rankings.

Operationally, turnover is modeled at the weekly block level through role-aware participant availability:

- per-block active study roster
- per-block `Anes-A` contribution eligibility
- per-block `Anes-B/C/D` reviewer availability
- permanent removal for dropout cases

This is more realistic than a static roster, but still aligned with the study's weekly block structure.

### What the two added environment axes mean

#### Specialty concentration

This is implemented through `specialist_preference_share`.

- `0.4`: lower concentration; more of each specialist's generated cases spill outside preferred specialties
- `0.8`: higher concentration; a larger share of generated cases remain inside preferred specialties

This axis is intentionally share-only: it changes within-rater specialty loyalty, not the specialist/generalist composition of the pool.

#### Contribution skew

This is implemented through the low/typical/prolific rater fractions plus fixed volume multipliers:

- `low = 0.5`
- `typical = 1.0`
- `prolific = 1.5`

- `25/60/15`: moderate skew
- `40/40/20`: stronger skew, with more low-volume and prolific raters and fewer middle contributors

This models the possibility that some raters contribute very few index cases while a smaller set contributes many more than average. The multiplier set is stronger than the historical defaults so the skew axis remains informative after the per-block case cap and on-service probability compression.

## Search design

### Initial broad search

The admissible search space is a latent 14-dimensional representation:

- `7` gate coordinates for dropout
- `7` bucket coordinates for log-ratio magnitude

Each candidate decodes as follows:

- if `active = 0`, the term weight is exactly `0.0`
- if `active = 1`, the term gets score `exp(tau * bucket)` with `tau = ln(2) / 2`
- decoded weights are then L1-normalized within the subset group and within the planner group

This yields exact dropout, smooth multiplicative tradeoffs, and relative-importance ratios up to roughly `64:1` among active terms.

Invalid settings where all subset terms are inactive or all planner terms are inactive are rejected before evaluation.

By default, the procedure starts with a `1024`-setting Sobol design over the 14-dimensional latent space and keeps the first `1024` accepted canonical settings. The completed manuscript-oriented run documented below used the stronger `2048`-setting expansion.

This approach gives:

- broad, deterministic coverage
- a simpler manuscript story than adaptive early-stopping schemes
- a practical way to estimate the Pareto frontier directly from a large first-pass search

The default search uses `base_seed=42`. The Sobol design is deterministic, and the accepted `1024` design is an exact prefix of the accepted `2048` design for the same seed and parameterization settings. This makes `1024 -> 2048` expansion a first-class workflow inside the artifact lineage.

For the current confirmed run, stronger coverage was used directly: `2048` accepted canonical Sobol settings with seed `42`.

### Environment alignment

Before evaluating candidate weights, each environment family defined by:

- `(R, weeks, specialty concentration, contribution skew)`

is aligned under the balanced scenario so that the expected study volume remains near:

- `N=250` finalized cases
- `N=60` subset-selected cases

Environment alignment adjusts:

- `on_service_probability`
- a multiplicative volume scale applied to low/typical/prolific volume multipliers

Alignment uses a joint normalized loss:

- `abs(mean_finalized - 250) / 250`
- `abs(mean_selected - 60) / 60`
- total loss is the sum of both terms

Implementation note: alignment uses a deterministic three-pass coordinate-descent heuristic rather than a full joint optimizer.

1. Search `on_service_probability` at `volume_scale = 1.0`
   - start from `_initial_on_service_probability(weeks, raters)` with baselines `{4: 1.00, 6: 0.61, 8: 0.46}` scaled by `30 / raters` and clipped to `[0.25, 1.0]`
   - probe `initial - 0.20`, `initial`, and `initial + 0.20`
   - run four additional refinements using midpoint bracketing when possible and directed `0.05 / (refine_index + 1)` steps otherwise
2. If that result misses the target tolerances, search `volume_scale` on a symmetric fixed grid from `0.5` to `1.5` in `0.1` increments at the chosen probability
3. Re-run the probability search at the chosen scale and keep the best `(probability, scale)` pair seen across the passes

The current tolerance band is:

- within `±5` finalized cases of `250`
- within `±2` selected cases of `60`

Environment alignment is evaluated with raw means across repetitions only. Bootstrap confidence intervals are not computed at this stage, because alignment depends only on matching the expected study volume. Compact alignment summaries are written to the shared cache and then reused by the search pipeline and by later compatible runs.

### Deterministic seed policy

The search uses a single deterministic seed policy throughout:

- initial Sobol search iteration seed: `42`
- refinement round `r` seed: `42 + r`
- final confirmation seed: `42 + executed_refinement_rounds + 1`

Environment-alignment probes derive seeds from the iteration seed plus the environment family key, the probe/refinement/scale phase, and the candidate alignment parameters.

Setting evaluation derives one shared family-level base seed per stage as `_derive_seed(iteration_seed, "setting-evaluation-shared-trajectory", family.key(), reps)`. This seed is intentionally shared across hyperparameter settings so candidates are compared on matched simulated trajectories within a stage.

Inside `run_anes_matching_study`, each `(scenario_kind, repetition)` then derives deterministic `trajectory` and `evaluation` RNG streams from that shared base seed. Scenario-summary bootstrap resampling uses a separate deterministic summary seed.

### Direct frontier estimation

All projected Sobol settings are evaluated across the full environment grid using the same first-pass fidelity:

- `10` repetitions per environment cell

The pipeline records:

- raw environment metrics
- aggregate robustness summaries per setting
- per-cell mean, SD, and SE across repetitions
- hard-filter pass/fail status
- Pareto membership
- regret summaries

During environment alignment, initial search, and refinement, search decisions use raw environment-cell means only. Bootstrap confidence intervals are intentionally skipped in those stages to reduce runtime. Bootstrap 95% CIs are computed only for final confirmation.

### Parallel execution

The search uses `ProcessPoolExecutor` with explicit weight injection rather than module-global monkeypatching. This keeps each worker isolated while preserving deterministic seeds and resumable artifacts.

Parallel work units are coarse-grained:

- environment alignment: one task per environment family
- initial search: one task per hyperparameter setting
- refinement: one task per new one-step gate/bucket neighbor setting in that round
- final confirmation: one task per shortlisted setting

Each worker evaluates all environments for its assigned setting serially inside the process. Progress is reported with `tqdm`, and each completed family/setting writes its own JSON artifact so interrupted runs can resume.

The search worker path uses an in-memory fast-summary mode:

- run-summary metrics are computed in memory
- final-block scenario summaries are computed in memory
- compact JSON summaries are persisted for cache/reuse
- per-setting CSV round-trips are not required during search
- decision/block trace rows are not constructed when traces are disabled

By default, worker count is auto-resolved from the host CPU core count, preferring physical cores when detectable and otherwise falling back to the host logical CPU count. The CLI can still override this explicitly.

## Run provenance and reusable cache

The search writes two kinds of artifacts:

- run-local artifacts for one concrete execution
- shared cache entries for reusable computation products

Run-local artifacts include:

- the run manifest
- frontier snapshots
- refinement-round summaries
- shortlist snapshots

Shared cache entries include:

- environment-alignment results keyed by the environment family, targets, reps, stable family seed policy, semantic fingerprint, and code/schema version
- setting evaluations keyed by the latent gate/bucket setting, aligned environment set, scenario list, reps, stage execution policy, `logratio_tau`, seed policy, semantic fingerprint, and code/schema version
- scenario trajectory caches keyed by scenario definition, simulation config, and trajectory seed only; trajectory caches are intentionally reusable across different hyperparameter settings that share the same environment/stage seed inputs

Setting-evaluation records are validated at the cache boundary using a layered contract:

- a core record contract for any cached/fresh setting evaluation
  - parseable latent setting payload
  - exact expected environment-cell set for the stage
  - required per-environment identity fields and metric payloads
  - required aggregated objective/report metrics
  - explicit feasibility flag and blocker-derived hard failures
  - semantic equivalence to the canonical record that `build_setting_record(...)` would produce from `setting + environments + tau + bootstrap flag`
- a scored record contract for stage summaries and final report/export consumers
  - frontier membership flag
  - lexicographic regret payload
  - composite regret payload

This split keeps shared setting-evaluation caches reusable as pre-frontier records while still enforcing a stricter contract on stage-local summaries and report-generation inputs.

Each run manifest records:

- run ID
- base seed
- Sobol sample count and sequence mode
- accepted-setting diagnostics
  - raw Sobol draws consumed
  - invalid all-off rejections
  - canonical duplicate rejections
- search-space parameterization metadata
  - gate threshold
  - bucket bounds
  - log-ratio `tau`
  - subset/planner group definitions
- stage execution policy
  - search fast path vs full-artifact mode
  - bootstrap on/off
  - trace construction on/off
- environment grid
- objective definitions
- cache semantic fingerprints
- seed-policy versions
- worker count
- code/schema version
- optional parent run for `1024 -> 2048` prefix expansion

The cache is content-addressed and written atomically with per-key lock files so interrupted runs can resume cleanly and concurrent runs do not corrupt shared entries.

These shared cache directories and lock files are intended for a single machine running local process pools. They are not a distributed locking system for cross-host shared filesystems. In practice, a shared `_cache` directory should be treated as same-host only.

Shared and local cache readers validate:

- cache lineage fields such as schema/code version, semantic fingerprint, and seed-policy version
- envelope shape
- identity fields such as cache key, family key, or setting key where applicable
- the relevant record contract for the artifact being loaded

Malformed or incompatible cached payloads are treated as cache misses and recomputed rather than being allowed to fail later in frontier, regret, or report code. Freshly computed records are validated before they are written back to shared cache or stage-local summaries.

Per-key lock files also include stale-lock recovery. Same-host dead owners are reclaimed immediately based on the recorded host and PID, malformed lock files are reclaimed only after a short minimum-age guard, foreign-host lock payloads are treated conservatively rather than aggressively reclaimed, and unlocks are owner-token checked so one process cannot accidentally delete a replacement lock after a reclaim race.

## Hard feasibility filters

A hyperparameter setting is rejected globally if any environment cell shows nonzero failure on final-block protocol metrics:

- cumulative cases missing `B`
- cumulative subset cases missing coupled `C/D`
- freshness violations
- illegal partial subset assignment states
- open final roles
- unassigned final roles

These filters are applied before Pareto-frontier analysis and before regret calculations.

## Objective hierarchy

The robustness analysis uses a hierarchical objective structure rather than a single weighted score. This was chosen to make the scientific priorities explicit while avoiding arbitrary tradeoff weights that would be difficult to defend in manuscript review.

### Objective-design principle

The outer search objective is designed to cover important study outcomes, not to mirror the inner scoring weights one-for-one.

In practice, this means:

- a tuned hyperparameter does not automatically require its own Pareto or minimax term
- an outcome dimension that would clearly influence scientific or operational preference should have at least one outer evaluation metric
- closely related `mean`, `max`, and `total` variants should not all be added by default, because that can double-count one phenomenon and make the frontier difficult to interpret

The recommended decision rule is:

1. identify the distinct outcome families that matter scientifically or operationally
2. ask whether each family is already adequately represented by an outer metric
3. if not, add the single most interpretable metric for that family
4. promote a metric to the Pareto frontier only if it represents a non-compensatory failure mode
5. otherwise place it in the minimax-regret ranking or keep it as a reported secondary summary

This keeps the outer objective defensible and interpretable while still preventing important blind spots.

### Primary Pareto-frontier objectives

The Pareto frontier is estimated using the following primary robustness objectives:

- worst-case `subset_specialty_l1_deviation`
- worst-case `subset_specialty_max_abs_deviation`
- worst-case `planner_load_deviation_max`
- average `planner_directed_dyad_repeat_count`

Rationale:

- `subset_specialty_l1_deviation` is the main scientific representativeness objective because it measures total deviation of the review subset from the target specialty composition
- `subset_specialty_max_abs_deviation` is retained because one specialty can be badly under- or overrepresented even when total imbalance remains modest
- `planner_load_deviation_max` captures the main operational bottleneck risk; a single highly overloaded downstream reviewer can threaten prospective execution even if average load looks acceptable
- `planner_directed_dyad_repeat_count` limits repeated `Anes-A -> downstream reviewer` pairings and helps preserve diverse matching structure

This frontier definition intentionally centers specialty representativeness and core operational feasibility. It does not include every plausible metric, because an over-expanded frontier becomes difficult to interpret and less defensible scientifically.

### Why `L1` deviation is used

`L1` deviation is the sum of absolute deviations from the target composition. For specialty balance, it measures total imbalance across all specialties. It is preferred here because:

- it is easy to interpret
- it reflects total imbalance, not just the single worst specialty
- it is less dominated by one extreme component than squared-error metrics

The paired `max_abs_deviation` metric is retained because it captures the worst single-specialty imbalance directly.

### Why `subset_anes_a_rater_l1_deviation` is not a primary Pareto axis

`subset_anes_a_rater_l1_deviation` measures how far each `Anes-A` contributor's share of subset-selected cases departs from that contributor's share of all finalized cases.

This metric remains important because:

- contributors may differ systematically in practice pattern, case mix, or specialty focus
- extreme overrepresentation of a few contributors can distort the subset even if the total subset size is correct

However, it is not used as a primary Pareto axis because:

- some contributors genuinely contribute more index cases than others
- those contributors may also be specialty-focused
- forcing close contributor proportionality can therefore work against the primary scientific goal of maintaining specialty-balanced subset composition

For that reason, contributor proportionality is treated as a secondary robustness criterion used in minimax-regret ranking rather than a co-equal frontier-defining objective.

### Current treatment of target-fraction trajectory

`target_subset_fraction_gap` measures how far the running subset fraction deviates from the intended `60/250` trajectory.

It is not used as a primary Pareto axis, but its absolute value is included at the end of the minimax-regret vector.

This reflects the current judgment that:

- specialty representativeness is the primary scientific endpoint for subset selection
- contributor proportionality is an important secondary robustness property
- staying close to the running `60/250` trajectory is useful process discipline and should influence final choice
- but it should not override the higher-priority representativeness and fairness objectives above it

For that reason, absolute target-fraction gap is used in minimax-regret ranking but kept out of the Pareto screen.

## Secondary summaries

The following are computed and reported, but they are not primary Pareto axes:

- worst-case `planner_specialty_deviation_max`
  - reviewer specialty-exposure imbalance
- average `planner_load_deviation_total`
- across-environment variability for key metrics
  - SD and IQR of environment-level means
- per-cell SD/SE summaries during search-stage evaluation
- in final confirmation only, bootstrap 95% CIs for every environment-cell mean; aggregated diagnostics additionally surface the maximum CI widths for the predefined difficult environments (`30` raters, `0.8` specialty concentration, `40-40-20` contribution skew, non-`balanced` scenarios)

These summaries help interpret the frontier and compare frontier settings that are close on the primary objectives.

### Why reciprocal dyad asymmetry is not a primary Pareto axis

`planner_reciprocal_dyad_penalty_max` measures the worst observed imbalance in pairwise exchange between raters.

This metric is important because the study aims to avoid persistent reciprocal pairing bias between `Anes-A` and downstream `B/C/D` reviewers. However, it is not used as a primary Pareto axis because:

- the Pareto frontier should stay limited to the smallest set of non-compensatory failure modes
- reciprocal asymmetry is better treated as a ranked robustness preference than a frontier-defining hard tradeoff in the first pass
- including too many closely related planner fairness metrics in the frontier would enlarge the non-dominated set and weaken interpretability

For that reason, reciprocal dyad asymmetry is included in minimax-regret ranking but not in the Pareto screen.

## Pareto-frontier estimation

Feasible settings are compared using standard non-dominated sorting on the primary frontier objective vector. A setting is Pareto-optimal if no other feasible setting is at least as good on every primary frontier objective and strictly better on at least one.

The resulting non-dominated set is the estimated Pareto frontier.

The Pareto frontier uses aggregated summaries across the environment grid, not per-environment worst-case regrets. For example, `avg_planner_directed_dyad_repeat_count` is the average of the environment-cell means across the robustness grid. This is intentional: the Pareto stage is a coarse screening step and therefore uses a small set of stable, interpretable aggregate objectives. The later minimax-regret stage then re-examines the shortlisted settings cell-by-cell to identify worst-case robustness failures that may be hidden by those aggregate summaries.

## Iterative local refinement

After the initial frontier is estimated, the search performs repeated local refinement around the frontier.

### Neighborhood definition

For each frontier point:

- flip one gate bit at a time, so long as the resulting subset group and planner group both remain non-empty
- move one active bucket by `+1` or `-1` at a time
- clip buckets to `[-6, 6]`
- when a gate flips off, its bucket is reset to `0`
- when a gate flips on, it starts at bucket `0`
- discard settings that were already evaluated

This produces the next candidate neighborhood.

### Why repeated one-step refinement is used

Repeated one-step refinement in gate/bucket space is preferred to a single wider jump because it:

- follows the frontier geometry more closely
- is more compute-efficient
- avoids wasting evaluations on distant points that are unlikely to matter
- provides a cleaner adaptive-local-search story in the manuscript

### Refinement loop

1. estimate frontier from the current evaluated set
2. generate all unique one-step gate/bucket neighbors of the current frontier
3. evaluate those neighbors across the full environment grid at the same first-pass fidelity
4. recompute feasibility, frontier, and regrets
5. repeat

At this recomputation boundary, the search validates the incoming evaluated records against the core setting-record contract before frontier/regret work begins. After `is_pareto_frontier`, `lexicographic_regret`, and `composite_regret` are assigned, the resulting stage summaries are validated against the scored contract before they are persisted.

### Stopping criteria

The refinement loop stops after at most `12` rounds, or earlier if all three of the following are true:

- frontier growth is small (`<5%` new frontier settings)
- best lexicographic regret improves by `<2%`
- best composite regret improves by `<2%`

## Regret methodology

Two regret summaries are computed on the feasible evaluated settings.

### Minimax lexicographic regret

This is the primary selection mechanism.

For each environment cell and each regret objective:

1. compute the best observed feasible value in that environment
2. normalize each setting's deviation from that best value using the feasible range in that environment
3. compute the worst-case normalized regret across environments for each regret objective

For signed metrics, the regret calculation first converts the metric into the form that reflects actual deviation from the desired target. `target_subset_fraction_gap` is the only default regret metric with this property: both overshooting and undershooting the intended subset trajectory are undesirable, so regret is computed on `abs(target_subset_fraction_gap)`. The other regret metrics are already nonnegative penalties or deviations, so no additional absolute-value transform is needed.

The resulting regret vector is ranked lexicographically by study priority:

1. subset specialty L1
2. subset specialty max
3. Anes-A proportionality L1
4. load max
5. directed dyad repeats
6. reciprocal dyad max
7. absolute target-fraction gap

This makes the final selection rule align directly with the scientific and operational priorities of the study. In particular, contributor proportionality is deliberately placed after the two specialty-balance metrics: it remains important, but it is not allowed to override the primary scientific goal of preserving specialty representativeness in the subset.

Reciprocal dyad asymmetry is included because the matching design aims to avoid systematic two-rater exchange bias across `Anes-A/B/C/D` work. Absolute target-fraction gap is included at lower priority because it represents useful subset-trajectory discipline, but it should not override the core representativeness and fairness objectives above it.

### Minimax composite regret

This is a secondary sanity check.

For each environment cell, the normalized regrets across the same regret objectives are averaged into a transparent unweighted composite. For each setting, the worst composite value across environments is recorded.

An unweighted mean is preferred because:

- all component regrets are already normalized to comparable scales within environment
- it avoids arbitrary weights that would be difficult to justify to reviewers
- it is not the primary selection rule, so it is used only to verify that a lexicographically preferred setting is not globally distorted across the joint objective set

## Final shortlist and final selection

### Shortlist construction

After the final refinement round:

- keep only feasible Pareto-frontier settings
- rank them by the full implemented rule:
  - worst-case lexicographic regret in the fixed priority order
  - worst-case composite regret
  - fewer active terms
  - smaller active-bucket norm
  - stable lexical order by `setting_key`
- keep the top `shortlist_size` settings; the current default is `10`

### High-fidelity confirmation

The shortlisted settings are rerun across the full environment grid at high fidelity:

- default: `100` reps per environment

This is the only stage that computes bootstrap confidence intervals for the environment-cell means. High fidelity here means more repetitions plus bootstrap CIs; it does not switch the worker path to full trace/artifact mode.

### Final choice

Select the final setting using:

1. minimax lexicographic regret
2. minimax composite regret
3. fewer active terms
4. smaller active-bucket norm
5. stable lexical order by `setting_key`

After final confirmation, Pareto membership and regret summaries are recomputed on the rerun shortlist only, and the same ranking rule is applied again. Final confirmation report generation also validates the scored setting-record contract before consuming frontier status, aggregated metrics, and regret payloads.

This yields a final setting that is:

- feasible across the full robustness grid
- Pareto-nondominated on the primary objectives
- conservative under worst-case regret
- still interpretable and defensible in the manuscript

## Selected setting

The search selected this setting, which the study application uses as its default:

`x1--3_y1-0_z0-0_a1--5_b1-6_c1-0_d1-3`

- subset selection: `X=0.2612038749637415`, `Y=0.7387961250362586`, `Z=0.0`
- planner scoring: `A=0.014725005751381429`, `B=0.666377690868014`, `C=0.08329721135850177`, `D=0.23560009202210283`

A summary of the search that produced this setting is in `simulation_results/` at the
repository root.

## Reproducibility and outputs

The search pipeline writes artifacts for:

- environment alignment outputs and chosen family-level parameters
- initial Sobol settings
- per-setting evaluation summaries
- frontier membership after each stage
- refinement-round summaries
- shortlist and final search summary
- manuscript-facing diagnostics
- engineering-facing diagnostics

Concrete artifacts written by the current implementation include:

- `manifest.json`
- `environment_alignment.json`
- `initial_settings.json`
- `initial_frontier.json`
- `refinement_round_{r}_frontier.json`
- `refinement_round_{r}_summary.json`
- `shortlist.json`
- `final_confirmation_frontier.json`
- `search_summary.json`
- per-stage `stage_manifest.json`
- per-stage `stage_progress.json`
- per-setting `setting_summary.json`
- `reports/final_confirmation_candidates.csv`
- `reports/final_confirmation_candidates.md`
- `reports/final_confirmation_report.md`
- `diagnostics/manuscript_diagnostics.json`
- `diagnostics/manuscript_diagnostics.md`
- `diagnostics/engineering_diagnostics.json`
- `diagnostics/engineering_diagnostics.md`

These artifacts are intended to make the search reproducible and auditable by another engineer or analyst.
