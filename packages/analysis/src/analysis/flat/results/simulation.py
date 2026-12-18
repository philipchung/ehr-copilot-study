"""Reconstruct the search tables and environment grid from aggregate diagnostics."""

import ast
from itertools import product

from ..schema import require

WEIGHTS = dict(
    x="SUBSET_TARGET_FRACTION_WEIGHT",
    y="SUBSET_SPECIALTY_BALANCE_WEIGHT",
    z="SUBSET_ANES_A_PROPORTIONALITY_WEIGHT",
    a="ASSIGNMENT_LOAD_WEIGHT",
    b="ASSIGNMENT_DIRECTED_DYAD_WEIGHT",
    c="ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT",
    d="ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT",
)
SCENARIOS = {
    "balanced": ("Balanced accrual", "No added disruption; full roster"),
    "rater_frontload": ("Early clinician accrual", "25% contribute at 1.8× in weeks 1–2"),
    "specialty_frontload": (
        "Early specialty accrual",
        "Two specialties emphasized early,\nthen reduced toward the usual mix",
    ),
    "correlated_skew": (
        "Correlated volume and specialty",
        "High-volume contributors also have\nmore concentrated specialty practice",
    ),
    "dropout_only": ("Clinician withdrawal", "15% withdraw during the study"),
    "onboard_only": ("Late participation", "20% begin case contribution or\nall study roles later"),
    "dropout_plus_onboarding": (
        "Withdrawal and late participation",
        "15% withdraw; 15% begin later",
    ),
}


def environments(search):
    grid = search["grid"]
    levels = grid["specialty_concentration_levels"]

    def fractions(skew):
        return tuple(skew[k + "_fraction"] for k in ("low", "typical", "prolific"))

    profiles = [fractions(x) for x in grid["contribution_skews"]]
    require(
        grid["volume_multipliers"] == dict(low=0.5, typical=1, prolific=1.5)
        and grid["scenario_kinds"] == list(SCENARIOS)
        and levels == [0.4, 0.8],
        "Unexpected simulation grid",
    )

    def key(f):
        return (
            f["raters"],
            f["weeks"],
            f["specialty_concentration"],
            fractions(f["contribution_skew"]),
        )

    lookup = {key(r["family"]): r for r in search["alignments"]}
    require(
        len(lookup) == len(search["alignments"]) == grid["family_count"] == 36
        and len(lookup) * len(SCENARIOS) == grid["cell_count"] == 252,
        "Incomplete environments",
    )
    cells = []
    for n, w, c, s in product(grid["raters"], grid["study_weeks"], levels, profiles):
        row = lookup.pop((n, w, c, s))
        cells.append(
            dict(
                raters=n,
                weeks=w,
                concentration=c,
                skew=list(s),
                skew_label="/".join(map(str, s)),
                on_service_probability=round(row["on_service_probability"], 4),
                volume_scale=row["volume_scale"],
                mean_finalized_cases=row["mean_finalized_cases"],
                mean_selected_cases=row["mean_selected_cases"],
                alignment_loss=row["alignment_loss"],
            )
        )
    require(not lookup, "Unmatched environments")
    return dict(
        panel_a=dict(cells=cells),
        panel_b=dict(scenario_rows=[[k, *v] for k, v in SCENARIOS.items()]),
        panel_c=dict(profile_fractions_percent=profiles),
        panel_d=dict(
            base_concentration=levels,
            one_preferred_specialty=levels,
            two_preferred_specialties_each=[c / 2 for c in levels],
        ),
    )


def protocol_objectives():
    # The three open, partial and unassigned slot checks share one displayed definition.
    blockers = [
        "cumulative_cases_missing_b",
        "cumulative_subset_cases_missing_cd",
        "planner_freshness_violation_count_total",
        "current_subset_cases_with_partial_assignments",
        "planner_open_role_count_total",
        "planner_unassigned_role_count_total",
    ]
    ranking = [
        "subset_specialty_l1_deviation",
        "subset_specialty_max_abs_deviation",
        "subset_anes_a_rater_l1_deviation",
        "planner_load_deviation_max",
        "planner_directed_dyad_repeat_count",
        "planner_reciprocal_dyad_penalty_max",
        "target_subset_fraction_gap",
    ]
    screening = [
        "worst_" + ranking[0],
        "worst_" + ranking[1],
        "worst_" + ranking[3],
        "avg_" + ranking[4],
    ]
    return dict(blockers=blockers, primary_pareto=screening, minimax_regret=ranking)


def criteria(objectives):
    require(
        objectives == protocol_objectives(),
        "Table 8 criteria changed",
    )


def tables(search, defaults, labels):
    criteria(search["objectives"])
    require(
        set(labels) == {"7", "8", "9"} and [len(labels[k]) for k in ("7", "8", "9")] == [10, 19, 9],
        "Unexpected simulation table labels",
    )
    constants = {
        r.targets[0].id: ast.literal_eval(r.value)
        for r in ast.parse(defaults).body
        if isinstance(r, ast.Assign) and isinstance(r.targets[0], ast.Name)
    }
    best = search["selected"]
    weights = {k: constants[name] for k, name in WEIGHTS.items()}
    require(
        best["weights"] == weights
        and best["key"] == constants["PRODUCTION_HYPERPARAMETER_SETTING_KEY"],
        "Deployed weights differ from selected setting",
    )
    values = {}
    out = {k: [row.copy() for row in rows] for k, rows in labels.items()}
    for i, k in zip([3, 4, 5, 7, 8, 9, 10], WEIGHTS, strict=True):
        require(out["7"][i - 1][0].startswith(k + ":"), "Table 7 label mismatch")
        out["7"][i - 1].append(f"{weights[k]:.2f}")
        values[f"Supplementary Table 7 block 10 row {i}"] = [round(weights[k], 2)]
    stages = search["stages"]
    total = sum(r["evaluated"] for r in stages)
    require(
        len(stages) - 1 == search["refinements"] == 6 and total == search["evaluated"],
        "Inconsistent stage counts",
    )
    for i, r in enumerate(stages, 2):
        require(
            r["new"] + r["retained"] == r["size"] and len(r["changes"]) == (0 if i == 2 else 3),
            "Invalid frontier",
        )
        changes = [round(100 * x) for x in r["changes"]]
        values[f"Supplementary Table 9 block 12 row {i}"] = [
            r["evaluated"],
            r["size"],
            r["new"],
            r["retained"],
            *changes,
        ]
        out["9"][i - 1].extend(
            [
                f"{r['evaluated']:,}",
                str(r["size"]),
                f"{r['new']}/{r['retained']}",
                *(list(map(str, changes)) or ["—"] * 3),
            ]
        )
    final = search["final"]
    values["Supplementary Table 9 block 12 row 9"] = [len(final), search["frontier"]]
    out["9"][-1].extend([f"{len(final)} reevaluated", str(search["frontier"]), *(["—"] * 4)])
    distinct = {tuple(round(r["weights"][k], 10) for k in WEIGHTS): r for r in final}
    tied = sorted(round(r["worst"], 2) for r in distinct.values() if r["regret"] == best["regret"])
    require(len(tied) == 2 and best in final, "Unexpected final selection")
    values["S paragraph 56 number 1"] = [len(stages) - 1, total]
    values["S paragraph 56 number 5"] = [*tied, *(round(weights[k], 2) for k in "yxzbdc")]
    for key in ("S paragraph 56 number 13", "S paragraph 59 number 1"):
        values[key] = [round(weights["a"], 2)]
    return out, values
