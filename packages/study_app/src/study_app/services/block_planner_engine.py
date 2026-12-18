"""Pure planning engine for secondary-task assignment suggestions."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from math import inf
from typing import Generic, Protocol, TypeVar
from uuid import UUID

from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix
from study_app.config import Settings
from study_app.models import StudyRole
from study_app.study_algorithm_defaults import (
    ASSIGNMENT_DIRECTED_DYAD_WEIGHT,
    ASSIGNMENT_LOAD_WEIGHT,
    ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT,
    ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT,
)

ASSIGNMENT_SPECIALTY_WEIGHT = ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT
HYBRID_LOCAL_SEARCH_MAX_PASSES = 8


@dataclass(frozen=True)
class PlannerScoringWeights:
    load_balance_weight: float = ASSIGNMENT_LOAD_WEIGHT
    directed_dyad_weight: float = ASSIGNMENT_DIRECTED_DYAD_WEIGHT
    reciprocal_dyad_weight: float = ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT
    specialty_exposure_weight: float = ASSIGNMENT_SPECIALTY_WEIGHT


DEFAULT_PLANNER_SCORING_WEIGHTS = PlannerScoringWeights()


def planner_scoring_weights_from_settings(settings: Settings) -> PlannerScoringWeights:
    return PlannerScoringWeights(
        load_balance_weight=settings.assignment_load_balance_weight,
        directed_dyad_weight=settings.assignment_directed_dyad_weight,
        reciprocal_dyad_weight=settings.assignment_reciprocal_dyad_weight,
        specialty_exposure_weight=settings.assignment_specialty_exposure_weight,
    )


def planner_scoring_weights_json(weights: PlannerScoringWeights) -> dict[str, float]:
    return {
        "load_balance_weight": weights.load_balance_weight,
        "directed_dyad_weight": weights.directed_dyad_weight,
        "reciprocal_dyad_weight": weights.reciprocal_dyad_weight,
        "specialty_exposure_weight": weights.specialty_exposure_weight,
    }


class PlannerCaseLike(Protocol):
    id: UUID
    anes_a_user_id: UUID
    surgical_specialty: str
    subset_selected: bool | None
    procedure_date: date


class PlannerUserLike(Protocol):
    id: UUID
    username: str


TPlannerCase = TypeVar("TPlannerCase", bound=PlannerCaseLike)
TPlannerUser = TypeVar("TPlannerUser", bound=PlannerUserLike)


@dataclass(frozen=True)
class PlannerPreparedCase(Generic[TPlannerCase, TPlannerUser]):
    case: TPlannerCase
    fixed_assignments: dict[StudyRole, UUID]
    role_candidates: dict[StudyRole, list[TPlannerUser]]
    unresolved_roles: list[StudyRole]
    carry_forward_sort_at: datetime
    case_sort_id: str


@dataclass(frozen=True)
class PlannedRoleTrace:
    role: StudyRole
    user_id: UUID
    username: str
    score: float
    load_target: float
    load_deviation: float
    specialty_target: float
    specialty_deviation: float
    directed_dyad_penalty: float
    reciprocal_dyad_penalty: float


@dataclass(frozen=True)
class PlannedCaseTrace:
    case_id: UUID
    total_score: float
    role_traces: dict[StudyRole, PlannedRoleTrace]


@dataclass(frozen=True)
class PlannedAssignmentTrace:
    case_traces: dict[UUID, PlannedCaseTrace]
    total_score: float
    load_deviation_total: float
    directed_dyad_penalty_total: float
    reciprocal_dyad_penalty_total: float
    specialty_deviation_total: float
    load_deviation_max: float = 0.0
    reciprocal_dyad_penalty_max: float = 0.0
    specialty_deviation_max: float = 0.0


@dataclass(frozen=True)
class _AssignmentVariable:
    index: int
    planning_index: int
    role: StudyRole
    user: PlannerUserLike


@dataclass(frozen=True)
class _AbsDeviationVariable:
    x_indices: tuple[int, ...]
    base_count: float
    target: float


@dataclass(frozen=True)
class _DirectedIncrementGroup:
    x_indices: tuple[int, ...]
    base_count: int


@dataclass(frozen=True)
class _ReciprocalDeviationVariable:
    forward_x_indices: tuple[int, ...]
    reverse_x_indices: tuple[int, ...]
    forward_base_count: int
    reverse_base_count: int


def _adjust_role_counters(
    *,
    role: StudyRole,
    case: PlannerCaseLike,
    user_id: UUID | None,
    workload_counts: dict[StudyRole, Counter[UUID]],
    dyad_counts: dict[StudyRole, Counter[tuple[UUID, UUID]]],
    specialty_counts: dict[StudyRole, Counter[tuple[UUID, str]]],
    delta: int,
) -> None:
    if user_id is None or delta == 0:
        return

    workload_counts[role][user_id] += delta
    if workload_counts[role][user_id] <= 0:
        workload_counts[role].pop(user_id, None)

    dyad_key = (case.anes_a_user_id, user_id)
    dyad_counts[role][dyad_key] += delta
    if dyad_counts[role][dyad_key] <= 0:
        dyad_counts[role].pop(dyad_key, None)

    specialty_key = (user_id, case.surgical_specialty)
    specialty_counts[role][specialty_key] += delta
    if specialty_counts[role][specialty_key] <= 0:
        specialty_counts[role].pop(specialty_key, None)


def _build_role_trace(
    *,
    role: StudyRole,
    user: PlannerUserLike,
    score: float,
    score_json: dict[str, float],
) -> PlannedRoleTrace:
    return PlannedRoleTrace(
        role=role,
        user_id=user.id,
        username=user.username,
        score=score,
        load_target=score_json["load_target"],
        load_deviation=score_json["load_deviation"],
        specialty_target=score_json["specialty_target"],
        specialty_deviation=score_json["specialty_deviation"],
        directed_dyad_penalty=score_json["directed_dyad_penalty"],
        reciprocal_dyad_penalty=score_json["reciprocal_dyad_penalty"],
    )


def choose_planned_assignments_with_trace(
    *,
    planning_cases: list[PlannerPreparedCase[TPlannerCase, TPlannerUser]],
    workload_counts: dict[StudyRole, Counter[UUID]],
    dyad_counts: dict[StudyRole, Counter[tuple[UUID, UUID]]],
    specialty_counts: dict[StudyRole, Counter[tuple[UUID, str]]],
    role_targets: dict[StudyRole, float],
    specialty_targets: dict[tuple[StudyRole, str], float],
    scoring_weights: PlannerScoringWeights | None = None,
) -> tuple[dict[UUID, dict[StudyRole, UUID]], PlannedAssignmentTrace]:
    resolved_scoring_weights = scoring_weights or DEFAULT_PLANNER_SCORING_WEIGHTS
    chosen_by_case: dict[UUID, dict[StudyRole, UUID]] = {
        entry.case.id: {} for entry in planning_cases
    }

    variable_count = 0
    lower_bounds: list[float] = []
    upper_bounds: list[float] = []
    integrality: list[int] = []
    assignment_variables: list[_AssignmentVariable] = []
    assignment_variable_by_index: list[_AssignmentVariable] = []
    x_indices_by_case_role: dict[tuple[int, StudyRole], list[int]] = {}
    x_indices_by_case_user: dict[tuple[int, int], list[int]] = {}
    x_indices_by_load_group: dict[tuple[StudyRole, int], list[int]] = {}
    x_indices_by_specialty_group: dict[tuple[StudyRole, int, str], list[int]] = {}
    x_indices_by_dyad_group: dict[tuple[StudyRole, int, int], list[int]] = {}
    dense_user_key_by_uuid: dict[UUID, int] = {}
    uuid_by_dense_user_key: list[UUID] = []
    anes_a_user_key_by_planning_index: list[int] = []
    fixed_user_keys_by_planning_index: list[set[int]] = []
    variable_role_by_index: list[StudyRole] = []
    variable_user_key_by_index: list[int] = []
    variable_dyad_key_by_index: list[tuple[int, int]] = []
    variable_reverse_dyad_key_by_index: list[tuple[int, int]] = []
    variable_specialty_key_by_index: list[tuple[int, str]] = []
    variable_load_target_by_index: list[float] = []
    variable_specialty_target_by_index: list[float] = []
    variable_username_by_index: list[str] = []
    variable_user_id_sort_key_by_index: list[str] = []

    def dense_user_key(user_id: UUID) -> int:
        user_key = dense_user_key_by_uuid.get(user_id)
        if user_key is None:
            user_key = len(uuid_by_dense_user_key)
            dense_user_key_by_uuid[user_id] = user_key
            uuid_by_dense_user_key.append(user_id)
        return user_key

    def add_variable(*, lb: float = 0.0, ub: float = 1.0, integer: bool = True) -> int:
        nonlocal variable_count
        variable_index = variable_count
        variable_count += 1
        lower_bounds.append(lb)
        upper_bounds.append(ub)
        integrality.append(1 if integer else 0)
        return variable_index

    for planning_index, entry in enumerate(planning_cases):
        anes_a_user_key = dense_user_key(entry.case.anes_a_user_id)
        fixed_user_keys = {
            dense_user_key(fixed_user_id) for fixed_user_id in entry.fixed_assignments.values()
        }
        anes_a_user_key_by_planning_index.append(anes_a_user_key)
        fixed_user_keys_by_planning_index.append(fixed_user_keys)
        for role in (StudyRole.B, StudyRole.C, StudyRole.D):
            if role not in entry.unresolved_roles or role in entry.fixed_assignments:
                continue
            if role in (StudyRole.C, StudyRole.D) and not entry.case.subset_selected:
                continue
            users_by_id: dict[UUID, TPlannerUser] = {}
            for user in sorted(
                entry.role_candidates.get(role, []),
                key=lambda candidate: (candidate.username, str(candidate.id)),
            ):
                user_key = dense_user_key(user.id)
                if user_key == anes_a_user_key or user_key in fixed_user_keys:
                    continue
                users_by_id.setdefault(user.id, user)
            for user in users_by_id.values():
                user_key = dense_user_key_by_uuid[user.id]
                variable_index = add_variable()
                variable = _AssignmentVariable(
                    index=variable_index,
                    planning_index=planning_index,
                    role=role,
                    user=user,
                )
                assignment_variables.append(variable)
                assignment_variable_by_index.append(variable)
                x_indices_by_case_role.setdefault((planning_index, role), []).append(variable_index)
                x_indices_by_case_user.setdefault((planning_index, user_key), []).append(
                    variable_index
                )
                x_indices_by_load_group.setdefault((role, user_key), []).append(variable_index)
                x_indices_by_specialty_group.setdefault(
                    (role, user_key, entry.case.surgical_specialty),
                    [],
                ).append(variable_index)
                x_indices_by_dyad_group.setdefault(
                    (role, anes_a_user_key, user_key),
                    [],
                ).append(variable_index)
                variable_role_by_index.append(role)
                variable_user_key_by_index.append(user_key)
                variable_dyad_key_by_index.append((anes_a_user_key, user_key))
                variable_reverse_dyad_key_by_index.append(
                    (
                        user_key,
                        anes_a_user_key,
                    )
                )
                variable_specialty_key_by_index.append(
                    (
                        user_key,
                        entry.case.surgical_specialty,
                    )
                )
                variable_load_target_by_index.append(float(role_targets[role]))
                variable_specialty_target_by_index.append(
                    float(specialty_targets[(role, entry.case.surgical_specialty)])
                )
                variable_username_by_index.append(user.username)
                variable_user_id_sort_key_by_index.append(str(user.id))

    if not assignment_variables:
        return chosen_by_case, PlannedAssignmentTrace(
            case_traces={},
            total_score=0.0,
            load_deviation_total=0.0,
            directed_dyad_penalty_total=0.0,
            reciprocal_dyad_penalty_total=0.0,
            specialty_deviation_total=0.0,
        )

    constraint_rows: list[dict[int, float]] = []
    constraint_lower_bounds: list[float] = []
    constraint_upper_bounds: list[float] = []

    def add_constraint(
        coefficients: dict[int, float],
        *,
        lb: float = -inf,
        ub: float = inf,
    ) -> None:
        constraint_rows.append({index: value for index, value in coefficients.items() if value})
        constraint_lower_bounds.append(lb)
        constraint_upper_bounds.append(ub)

    def case_role_sum(planning_index: int, role: StudyRole) -> dict[int, float]:
        return {index: 1.0 for index in x_indices_by_case_role.get((planning_index, role), [])}

    for x_indices in x_indices_by_case_role.values():
        add_constraint({index: 1.0 for index in x_indices}, ub=1.0)

    for x_indices in x_indices_by_case_user.values():
        add_constraint({index: 1.0 for index in x_indices}, ub=1.0)

    for planning_index, entry in enumerate(planning_cases):
        b_sum = case_role_sum(planning_index, StudyRole.B)
        b_is_fixed = StudyRole.B in entry.fixed_assignments
        for role in (StudyRole.C, StudyRole.D):
            role_sum = case_role_sum(planning_index, role)
            if not role_sum:
                continue
            if b_is_fixed:
                continue
            coefficients = dict(role_sum)
            for index, value in b_sum.items():
                coefficients[index] = coefficients.get(index, 0.0) - value
            add_constraint(coefficients, ub=0.0)

        c_sum = case_role_sum(planning_index, StudyRole.C)
        d_sum = case_role_sum(planning_index, StudyRole.D)
        c_is_mutable = (
            StudyRole.C in entry.unresolved_roles and StudyRole.C not in entry.fixed_assignments
        )
        d_is_mutable = (
            StudyRole.D in entry.unresolved_roles and StudyRole.D not in entry.fixed_assignments
        )
        if c_is_mutable and d_is_mutable:
            coefficients = dict(c_sum)
            for index, value in d_sum.items():
                coefficients[index] = coefficients.get(index, 0.0) - value
            add_constraint(coefficients, lb=0.0, ub=0.0)

    load_deviation_variables: dict[tuple[StudyRole, int], _AbsDeviationVariable] = {}
    for group_key, x_indices in x_indices_by_load_group.items():
        role, user_key = group_key
        user_id = uuid_by_dense_user_key[user_key]
        deviation_variable = _AbsDeviationVariable(
            x_indices=tuple(x_indices),
            base_count=float(workload_counts[role][user_id]),
            target=float(role_targets[role]),
        )
        load_deviation_variables[group_key] = deviation_variable

    specialty_deviation_variables: dict[tuple[StudyRole, int, str], _AbsDeviationVariable] = {}
    for group_key, x_indices in x_indices_by_specialty_group.items():
        role, user_key, specialty = group_key
        user_id = uuid_by_dense_user_key[user_key]
        deviation_variable = _AbsDeviationVariable(
            x_indices=tuple(x_indices),
            base_count=float(specialty_counts[role][(user_id, specialty)]),
            target=float(specialty_targets[(role, specialty)]),
        )
        specialty_deviation_variables[group_key] = deviation_variable

    directed_increment_groups: dict[tuple[StudyRole, int, int], _DirectedIncrementGroup] = {}
    for group_key, x_indices in x_indices_by_dyad_group.items():
        role, anes_a_user_key, user_key = group_key
        anes_a_user_id = uuid_by_dense_user_key[anes_a_user_key]
        user_id = uuid_by_dense_user_key[user_key]
        directed_increment_groups[group_key] = _DirectedIncrementGroup(
            x_indices=tuple(x_indices),
            base_count=dyad_counts[role][(anes_a_user_id, user_id)],
        )

    reciprocal_deviation_variables: dict[
        tuple[StudyRole, int, int], _ReciprocalDeviationVariable
    ] = {}
    dyad_pair_keys: set[tuple[StudyRole, int, int]] = set()
    for role, first_user_key, second_user_key in x_indices_by_dyad_group:
        first_user_id = uuid_by_dense_user_key[first_user_key]
        second_user_id = uuid_by_dense_user_key[second_user_key]
        if str(first_user_id) <= str(second_user_id):
            ordered_first_user_key = first_user_key
            ordered_second_user_key = second_user_key
        else:
            ordered_first_user_key = second_user_key
            ordered_second_user_key = first_user_key
        dyad_pair_keys.add((role, ordered_first_user_key, ordered_second_user_key))
    for role, first_user_key, second_user_key in sorted(
        dyad_pair_keys,
        key=lambda key: (
            key[0].value,
            str(uuid_by_dense_user_key[key[1]]),
            str(uuid_by_dense_user_key[key[2]]),
        ),
    ):
        first_user_id = uuid_by_dense_user_key[first_user_key]
        second_user_id = uuid_by_dense_user_key[second_user_key]
        forward_key = (role, first_user_key, second_user_key)
        reverse_key = (role, second_user_key, first_user_key)
        forward_x_indices = tuple(x_indices_by_dyad_group.get(forward_key, ()))
        reverse_x_indices = tuple(x_indices_by_dyad_group.get(reverse_key, ()))
        deviation_variable = _ReciprocalDeviationVariable(
            forward_x_indices=forward_x_indices,
            reverse_x_indices=reverse_x_indices,
            forward_base_count=dyad_counts[role][(first_user_id, second_user_id)],
            reverse_base_count=dyad_counts[role][(second_user_id, first_user_id)],
        )
        reciprocal_deviation_variables[(role, first_user_key, second_user_key)] = deviation_variable

    def build_constraint_matrix(
        rows: list[dict[int, float]],
    ) -> coo_matrix:
        row_indices: list[int] = []
        column_indices: list[int] = []
        values: list[float] = []
        for row_index, row in enumerate(rows):
            for column_index, value in row.items():
                row_indices.append(row_index)
                column_indices.append(column_index)
                values.append(value)
        return coo_matrix(
            (values, (row_indices, column_indices)),
            shape=(len(rows), variable_count),
        )

    def solve(
        *,
        objective: list[float],
        phase: str,
        time_limit_seconds: float = 60.0,
    ) -> list[float]:
        result = milp(
            c=objective,
            integrality=integrality,
            bounds=Bounds(
                lower_bounds,
                upper_bounds,
            ),
            constraints=LinearConstraint(
                build_constraint_matrix(constraint_rows),
                constraint_lower_bounds,
                constraint_upper_bounds,
            ),
            options={"mip_rel_gap": 0.0, "time_limit": time_limit_seconds},
        )
        if result.success and result.x is not None:
            return [float(value) for value in result.x]
        if not result.success or result.x is None:
            raise RuntimeError(
                f"Block planner MILP failed during {phase}: "
                f"status={result.status}, message={result.message}"
            )
        return [float(value) for value in result.x]

    roles_with_variables = {variable.role for variable in assignment_variables}
    local_workload_counts: dict[StudyRole, Counter[int]] = {
        role: Counter() for role in roles_with_variables
    }
    local_dyad_counts: dict[StudyRole, Counter[tuple[int, int]]] = {
        role: Counter() for role in roles_with_variables
    }
    local_specialty_counts: dict[StudyRole, Counter[tuple[int, str]]] = {
        role: Counter() for role in roles_with_variables
    }
    for role, user_key in x_indices_by_load_group:
        user_id = uuid_by_dense_user_key[user_key]
        base_count = workload_counts[role][user_id]
        if base_count:
            local_workload_counts[role][user_key] = base_count
    for role, anes_a_user_key, user_key in x_indices_by_dyad_group:
        anes_a_user_id = uuid_by_dense_user_key[anes_a_user_key]
        user_id = uuid_by_dense_user_key[user_key]
        forward_base_count = dyad_counts[role][(anes_a_user_id, user_id)]
        reverse_base_count = dyad_counts[role][(user_id, anes_a_user_id)]
        if forward_base_count:
            local_dyad_counts[role][(anes_a_user_key, user_key)] = forward_base_count
        if reverse_base_count:
            local_dyad_counts[role][(user_key, anes_a_user_key)] = reverse_base_count
    for role, user_key, specialty in x_indices_by_specialty_group:
        user_id = uuid_by_dense_user_key[user_key]
        base_count = specialty_counts[role][(user_id, specialty)]
        if base_count:
            local_specialty_counts[role][(user_key, specialty)] = base_count

    assignment_proxy_scores: dict[int, float] = {}
    for variable in assignment_variables:
        variable_index = variable.index
        role = variable_role_by_index[variable_index]
        user_key = variable_user_key_by_index[variable.index]
        dyad_key = variable_dyad_key_by_index[variable.index]
        reverse_dyad_key = variable_reverse_dyad_key_by_index[variable.index]
        specialty_key = variable_specialty_key_by_index[variable.index]
        next_load = local_workload_counts[role][user_key] + 1
        next_dyad = local_dyad_counts[role][dyad_key] + 1
        reverse_dyad = local_dyad_counts[role][reverse_dyad_key]
        next_specialty = local_specialty_counts[role][specialty_key] + 1
        assignment_proxy_scores[variable.index] = (
            resolved_scoring_weights.load_balance_weight
            * abs(next_load - variable_load_target_by_index[variable_index])
            + resolved_scoring_weights.directed_dyad_weight * float(next_dyad)
            + resolved_scoring_weights.reciprocal_dyad_weight * float(abs(next_dyad - reverse_dyad))
            + resolved_scoring_weights.specialty_exposure_weight
            * abs(next_specialty - variable_specialty_target_by_index[variable_index])
        )
    max_proxy_score = max(assignment_proxy_scores.values(), default=0.0)
    proxy_epsilon = (
        0.25 / (max_proxy_score * len(assignment_variables)) if max_proxy_score > 0.0 else 0.0
    )

    assignment_objective = [0.0] * variable_count
    for variable in assignment_variables:
        assignment_objective[variable.index] = (
            -1.0 + assignment_proxy_scores[variable.index] * proxy_epsilon
        )
    assignment_solution = solve(
        objective=assignment_objective,
        phase="assignment maximization",
    )
    selected_indices = {
        variable.index
        for variable in assignment_variables
        if assignment_solution[variable.index] >= 0.5
    }
    selected_index_by_case_role: dict[tuple[int, StudyRole], int] = {
        (
            assignment_variable_by_index[index].planning_index,
            assignment_variable_by_index[index].role,
        ): index
        for index in selected_indices
    }

    def adjust_local_counts(variable_index: int, delta: int) -> None:
        role = variable_role_by_index[variable_index]
        user_key = variable_user_key_by_index[variable_index]
        dyad_key = variable_dyad_key_by_index[variable_index]
        specialty_key = variable_specialty_key_by_index[variable_index]

        local_workload_counts[role][user_key] += delta
        if local_workload_counts[role][user_key] <= 0:
            local_workload_counts[role].pop(user_key, None)

        local_dyad_counts[role][dyad_key] += delta
        if local_dyad_counts[role][dyad_key] <= 0:
            local_dyad_counts[role].pop(dyad_key, None)

        local_specialty_counts[role][specialty_key] += delta
        if local_specialty_counts[role][specialty_key] <= 0:
            local_specialty_counts[role].pop(specialty_key, None)

    for selected_index in selected_indices:
        adjust_local_counts(selected_index, 1)

    def local_proxy_score(variable_index: int) -> tuple[float, str, str]:
        role = variable_role_by_index[variable_index]
        user_key = variable_user_key_by_index[variable_index]
        dyad_key = variable_dyad_key_by_index[variable_index]
        reverse_dyad_key = variable_reverse_dyad_key_by_index[variable_index]
        specialty_key = variable_specialty_key_by_index[variable_index]
        next_load = local_workload_counts[role][user_key] + 1
        next_dyad = local_dyad_counts[role][dyad_key] + 1
        reverse_dyad = local_dyad_counts[role][reverse_dyad_key]
        next_specialty = local_specialty_counts[role][specialty_key] + 1
        score = (
            resolved_scoring_weights.load_balance_weight
            * abs(next_load - variable_load_target_by_index[variable_index])
            + resolved_scoring_weights.directed_dyad_weight * float(next_dyad)
            + resolved_scoring_weights.reciprocal_dyad_weight * float(abs(next_dyad - reverse_dyad))
            + resolved_scoring_weights.specialty_exposure_weight
            * abs(next_specialty - variable_specialty_target_by_index[variable_index])
        )
        return (
            score,
            variable_username_by_index[variable_index],
            variable_user_id_sort_key_by_index[variable_index],
        )

    sorted_planning_indices = sorted(
        range(len(planning_cases)),
        key=lambda planning_index: (
            planning_cases[planning_index].carry_forward_sort_at,
            planning_cases[planning_index].case.procedure_date,
            planning_cases[planning_index].case_sort_id,
        ),
    )
    for _pass_index in range(HYBRID_LOCAL_SEARCH_MAX_PASSES):
        changed = False
        for planning_index in sorted_planning_indices:
            entry = planning_cases[planning_index]
            for role in (StudyRole.B, StudyRole.C, StudyRole.D):
                current_index = selected_index_by_case_role.get((planning_index, role))
                if current_index is None:
                    continue
                adjust_local_counts(current_index, -1)
                selected_indices.remove(current_index)
                selected_index_by_case_role.pop((planning_index, role), None)

                used_user_keys = {
                    anes_a_user_key_by_planning_index[planning_index],
                    *fixed_user_keys_by_planning_index[planning_index],
                }
                for other_role in (StudyRole.B, StudyRole.C, StudyRole.D):
                    other_index = selected_index_by_case_role.get((planning_index, other_role))
                    if other_index is not None:
                        used_user_keys.add(variable_user_key_by_index[other_index])

                candidate_indices = (
                    index
                    for index in x_indices_by_case_role.get((planning_index, role), [])
                    if variable_user_key_by_index[index] not in used_user_keys
                )
                best_index = min(
                    candidate_indices,
                    key=local_proxy_score,
                    default=current_index,
                )
                selected_indices.add(best_index)
                selected_index_by_case_role[(planning_index, role)] = best_index
                adjust_local_counts(best_index, 1)
                if best_index != current_index:
                    changed = True
        if not changed:
            break
    selected_count_by_load_group = {
        group_key: sum(1 for index in deviation_variable.x_indices if index in selected_indices)
        for group_key, deviation_variable in load_deviation_variables.items()
    }
    selected_count_by_specialty_group = {
        group_key: sum(1 for index in deviation_variable.x_indices if index in selected_indices)
        for group_key, deviation_variable in specialty_deviation_variables.items()
    }
    selected_count_by_dyad_group = {
        group_key: sum(1 for index in increment_group.x_indices if index in selected_indices)
        for group_key, increment_group in directed_increment_groups.items()
    }
    selected_count_by_reciprocal_group = {
        group_key: (
            sum(1 for index in deviation_variable.forward_x_indices if index in selected_indices)
            + sum(1 for index in deviation_variable.reverse_x_indices if index in selected_indices)
        )
        for group_key, deviation_variable in reciprocal_deviation_variables.items()
    }

    load_group_deviations = {
        group_key: abs(
            deviation_variable.base_count
            + selected_count_by_load_group[group_key]
            - deviation_variable.target
        )
        for group_key, deviation_variable in load_deviation_variables.items()
    }
    specialty_group_deviations = {
        group_key: abs(
            deviation_variable.base_count
            + selected_count_by_specialty_group[group_key]
            - deviation_variable.target
        )
        for group_key, deviation_variable in specialty_deviation_variables.items()
    }
    reciprocal_group_deviations: dict[tuple[StudyRole, int, int], float] = {}
    for group_key, deviation_variable in reciprocal_deviation_variables.items():
        forward_selected_count = sum(
            1 for index in deviation_variable.forward_x_indices if index in selected_indices
        )
        reverse_selected_count = sum(
            1 for index in deviation_variable.reverse_x_indices if index in selected_indices
        )
        reciprocal_group_deviations[group_key] = float(
            abs(
                (deviation_variable.forward_base_count + forward_selected_count)
                - (deviation_variable.reverse_base_count + reverse_selected_count)
            )
        )

    load_trace_contribution: dict[int, float] = {}
    for group_key, deviation_variable in load_deviation_variables.items():
        selected_count = selected_count_by_load_group[group_key]
        if selected_count == 0:
            continue
        final_deviation = load_group_deviations[group_key]
        per_assignment_deviation = final_deviation / selected_count
        for index in deviation_variable.x_indices:
            if index in selected_indices:
                load_trace_contribution[index] = per_assignment_deviation

    specialty_trace_contribution: dict[int, float] = {}
    for group_key, deviation_variable in specialty_deviation_variables.items():
        selected_count = selected_count_by_specialty_group[group_key]
        if selected_count == 0:
            continue
        final_deviation = specialty_group_deviations[group_key]
        per_assignment_deviation = final_deviation / selected_count
        for index in deviation_variable.x_indices:
            if index in selected_indices:
                specialty_trace_contribution[index] = per_assignment_deviation

    directed_trace_contribution: dict[int, float] = {}
    for group_key, increment_group in directed_increment_groups.items():
        selected_count = selected_count_by_dyad_group[group_key]
        if selected_count == 0:
            continue
        selected_group_indices = sorted(
            index for index in increment_group.x_indices if index in selected_indices
        )
        for offset, index in enumerate(selected_group_indices, start=1):
            directed_trace_contribution[index] = float(increment_group.base_count + offset)

    reciprocal_trace_contribution: dict[int, float] = {}
    for group_key, deviation_variable in reciprocal_deviation_variables.items():
        selected_count = selected_count_by_reciprocal_group[group_key]
        if selected_count == 0:
            continue
        final_deviation = reciprocal_group_deviations[group_key]
        per_assignment_deviation = final_deviation / selected_count
        for index in (*deviation_variable.forward_x_indices, *deviation_variable.reverse_x_indices):
            if index in selected_indices:
                reciprocal_trace_contribution[index] = per_assignment_deviation

    case_trace_roles: dict[UUID, dict[StudyRole, PlannedRoleTrace]] = {}
    case_trace_scores: Counter[UUID] = Counter()
    trace_totals: dict[str, float] = {
        "score": 0.0,
        "load_deviation": sum(load_trace_contribution.values()),
        "directed_dyad_penalty": sum(directed_trace_contribution.values()),
        "reciprocal_dyad_penalty": sum(reciprocal_trace_contribution.values()),
        "specialty_deviation": sum(specialty_trace_contribution.values()),
    }
    trace_totals["score"] = (
        resolved_scoring_weights.load_balance_weight * trace_totals["load_deviation"]
        + resolved_scoring_weights.directed_dyad_weight * trace_totals["directed_dyad_penalty"]
        + resolved_scoring_weights.reciprocal_dyad_weight * trace_totals["reciprocal_dyad_penalty"]
        + resolved_scoring_weights.specialty_exposure_weight * trace_totals["specialty_deviation"]
    )
    for variable in sorted(
        (assignment_variable_by_index[index] for index in selected_indices),
        key=lambda item: (
            planning_cases[item.planning_index].carry_forward_sort_at,
            planning_cases[item.planning_index].case.procedure_date,
            planning_cases[item.planning_index].case_sort_id,
            item.role.value,
            item.user.username,
            str(item.user.id),
        ),
    ):
        entry = planning_cases[variable.planning_index]
        case = entry.case
        load_deviation = load_trace_contribution.get(variable.index, 0.0)
        directed_dyad_penalty = directed_trace_contribution.get(variable.index, 0.0)
        reciprocal_dyad_penalty = reciprocal_trace_contribution.get(variable.index, 0.0)
        specialty_deviation = specialty_trace_contribution.get(variable.index, 0.0)
        score = (
            resolved_scoring_weights.load_balance_weight * load_deviation
            + resolved_scoring_weights.directed_dyad_weight * directed_dyad_penalty
            + resolved_scoring_weights.reciprocal_dyad_weight * reciprocal_dyad_penalty
            + resolved_scoring_weights.specialty_exposure_weight * specialty_deviation
        )
        role_trace = _build_role_trace(
            role=variable.role,
            user=variable.user,
            score=score,
            score_json={
                "load_target": float(role_targets[variable.role]),
                "load_deviation": load_deviation,
                "specialty_target": float(
                    specialty_targets[(variable.role, case.surgical_specialty)]
                ),
                "specialty_deviation": specialty_deviation,
                "directed_dyad_penalty": directed_dyad_penalty,
                "reciprocal_dyad_penalty": reciprocal_dyad_penalty,
            },
        )
        chosen_by_case[case.id][variable.role] = variable.user.id
        case_trace_roles.setdefault(case.id, {})[variable.role] = role_trace
        case_trace_scores[case.id] += score
        _adjust_role_counters(
            role=variable.role,
            case=case,
            user_id=variable.user.id,
            workload_counts=workload_counts,
            dyad_counts=dyad_counts,
            specialty_counts=specialty_counts,
            delta=1,
        )

    case_traces = {
        case_id: PlannedCaseTrace(
            case_id=case_id,
            total_score=case_trace_scores[case_id],
            role_traces=trace_by_role,
        )
        for case_id, trace_by_role in case_trace_roles.items()
    }

    return chosen_by_case, PlannedAssignmentTrace(
        case_traces=case_traces,
        total_score=trace_totals["score"],
        load_deviation_total=trace_totals["load_deviation"],
        directed_dyad_penalty_total=trace_totals["directed_dyad_penalty"],
        reciprocal_dyad_penalty_total=trace_totals["reciprocal_dyad_penalty"],
        specialty_deviation_total=trace_totals["specialty_deviation"],
        load_deviation_max=max(load_group_deviations.values(), default=0.0),
        reciprocal_dyad_penalty_max=max(reciprocal_group_deviations.values(), default=0.0),
        specialty_deviation_max=max(specialty_group_deviations.values(), default=0.0),
    )


def choose_planned_assignments(
    *,
    planning_cases: list[PlannerPreparedCase[TPlannerCase, TPlannerUser]],
    workload_counts: dict[StudyRole, Counter[UUID]],
    dyad_counts: dict[StudyRole, Counter[tuple[UUID, UUID]]],
    specialty_counts: dict[StudyRole, Counter[tuple[UUID, str]]],
    role_targets: dict[StudyRole, float],
    specialty_targets: dict[tuple[StudyRole, str], float],
    scoring_weights: PlannerScoringWeights | None = None,
) -> dict[UUID, dict[StudyRole, UUID]]:
    chosen_by_case, _trace = choose_planned_assignments_with_trace(
        planning_cases=planning_cases,
        workload_counts=workload_counts,
        dyad_counts=dyad_counts,
        specialty_counts=specialty_counts,
        role_targets=role_targets,
        specialty_targets=specialty_targets,
        scoring_weights=scoring_weights,
    )
    return chosen_by_case
