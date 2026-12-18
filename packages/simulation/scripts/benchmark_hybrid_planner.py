"""Benchmark the hybrid secondary-task planner on a deterministic synthetic workload."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

try:
    from study_app.models import StudyRole
    from study_app.services.block_planner_engine import (
        PlannerPreparedCase,
        PlannerScoringWeights,
        choose_planned_assignments_with_trace,
    )
    from study_app.specialties import SURGICAL_SPECIALTY_VALUES
except ModuleNotFoundError:
    repo_root = Path(__file__).resolve().parents[3]
    for src_path in (
        repo_root / "packages" / "study_app" / "src",
        repo_root / "packages" / "simulation" / "src",
        repo_root / "packages" / "utils" / "src",
    ):
        sys.path.insert(0, str(src_path))
    from study_app.models import StudyRole
    from study_app.services.block_planner_engine import (
        PlannerPreparedCase,
        PlannerScoringWeights,
        choose_planned_assignments_with_trace,
    )
    from study_app.specialties import SURGICAL_SPECIALTY_VALUES


ROLES = (StudyRole.B, StudyRole.C, StudyRole.D)
DEFAULT_CASE_COUNT = 48
DEFAULT_USER_COUNT = 30
DEFAULT_ITERATIONS = 20
DEFAULT_WARMUP = 3
BENCHMARK_NAMESPACE = uuid5(NAMESPACE_URL, "chatehr-preop/hybrid-planner-benchmark")


@dataclass(frozen=True)
class BenchmarkUser:
    id: UUID
    username: str


@dataclass(frozen=True)
class BenchmarkCase:
    id: UUID
    anes_a_user_id: UUID
    surgical_specialty: str
    subset_selected: bool
    procedure_date: date


@dataclass(frozen=True)
class BenchmarkWorkload:
    planning_cases: list[PlannerPreparedCase[BenchmarkCase, BenchmarkUser]]
    workload_counts: dict[StudyRole, Counter[UUID]]
    dyad_counts: dict[StudyRole, Counter[tuple[UUID, UUID]]]
    specialty_counts: dict[StudyRole, Counter[tuple[UUID, str]]]
    role_targets: dict[StudyRole, float]
    specialty_targets: dict[tuple[StudyRole, str], float]
    user_count: int
    case_count: int
    candidate_count: int


def _stable_uuid(label: str) -> UUID:
    return uuid5(BENCHMARK_NAMESPACE, label)


def _build_users(user_count: int) -> list[BenchmarkUser]:
    return [
        BenchmarkUser(
            id=_stable_uuid(f"user-{index:02d}"),
            username=f"benchmark-user-{index:02d}",
        )
        for index in range(user_count)
    ]


def _candidate_window(
    *,
    users: Sequence[BenchmarkUser],
    start: int,
    size: int,
    excluded_user_id: UUID,
) -> list[BenchmarkUser]:
    candidates: list[BenchmarkUser] = []
    offset = 0
    while len(candidates) < size and offset < len(users) * 2:
        user = users[(start + offset) % len(users)]
        if user.id != excluded_user_id and user not in candidates:
            candidates.append(user)
        offset += 1
    return candidates


def _build_planning_cases(
    *,
    users: Sequence[BenchmarkUser],
    case_count: int,
    candidate_count: int,
) -> list[PlannerPreparedCase[BenchmarkCase, BenchmarkUser]]:
    specialties = tuple(SURGICAL_SPECIALTY_VALUES)
    base_date = date(2026, 1, 5)
    base_datetime = datetime(2026, 1, 5, 8, 0, 0)
    planning_cases: list[PlannerPreparedCase[BenchmarkCase, BenchmarkUser]] = []

    for index in range(case_count):
        anes_a_user = users[(index * 7 + index // 3) % len(users)]
        subset_selected = index % 3 != 0
        case = BenchmarkCase(
            id=_stable_uuid(f"case-{index:03d}"),
            anes_a_user_id=anes_a_user.id,
            surgical_specialty=specialties[(index * 5 + index // 4) % len(specialties)],
            subset_selected=subset_selected,
            procedure_date=base_date + timedelta(days=index),
        )
        role_candidates = {
            role: _candidate_window(
                users=users,
                start=index * (role_index + 3) + role_index * 5,
                size=candidate_count,
                excluded_user_id=case.anes_a_user_id,
            )
            for role_index, role in enumerate(ROLES)
        }
        unresolved_roles = [StudyRole.B]
        if subset_selected:
            unresolved_roles.extend((StudyRole.C, StudyRole.D))
        planning_cases.append(
            PlannerPreparedCase(
                case=case,
                fixed_assignments={},
                role_candidates=role_candidates,
                unresolved_roles=unresolved_roles,
                carry_forward_sort_at=base_datetime + timedelta(minutes=index),
                case_sort_id=f"benchmark-case-{index:03d}",
            )
        )

    return planning_cases


def _prepopulate_counters(
    *,
    users: Sequence[BenchmarkUser],
    specialties: Sequence[str],
) -> tuple[
    dict[StudyRole, Counter[UUID]],
    dict[StudyRole, Counter[tuple[UUID, UUID]]],
    dict[StudyRole, Counter[tuple[UUID, str]]],
]:
    workload_counts: dict[StudyRole, Counter[UUID]] = {role: Counter() for role in ROLES}
    dyad_counts: dict[StudyRole, Counter[tuple[UUID, UUID]]] = {role: Counter() for role in ROLES}
    specialty_counts: dict[StudyRole, Counter[tuple[UUID, str]]] = {
        role: Counter() for role in ROLES
    }

    for role_index, role in enumerate(ROLES):
        for user_index, user in enumerate(users):
            workload_counts[role][user.id] = (user_index * (role_index + 2)) % 5
            for specialty_index, specialty in enumerate(specialties):
                exposure = (user_index + specialty_index * 2 + role_index) % 4
                if exposure:
                    specialty_counts[role][(user.id, specialty)] = exposure
            for repeat_offset in range(1, 4):
                anes_a_user = users[(user_index + repeat_offset + role_index) % len(users)]
                if anes_a_user.id != user.id:
                    dyad_counts[role][(anes_a_user.id, user.id)] = (
                        user_index + repeat_offset + role_index
                    ) % 3

    return workload_counts, dyad_counts, specialty_counts


def _counter_copies(
    counters: dict[StudyRole, Counter[Any]],
) -> dict[StudyRole, Counter[Any]]:
    return {role: counter.copy() for role, counter in counters.items()}


def build_workload(
    *,
    case_count: int = DEFAULT_CASE_COUNT,
    user_count: int = DEFAULT_USER_COUNT,
    candidate_count: int = 12,
) -> BenchmarkWorkload:
    if case_count <= 0:
        raise ValueError("case_count must be positive.")
    if user_count < 4:
        raise ValueError("user_count must be at least 4.")
    if candidate_count <= 0:
        raise ValueError("candidate_count must be positive.")

    users = _build_users(user_count)
    candidate_count = min(candidate_count, user_count - 1)
    planning_cases = _build_planning_cases(
        users=users,
        case_count=case_count,
        candidate_count=candidate_count,
    )
    specialty_keys = sorted({entry.case.surgical_specialty for entry in planning_cases})
    workload_counts, dyad_counts, specialty_counts = _prepopulate_counters(
        users=users,
        specialties=specialty_keys,
    )

    open_queue_role_counts = Counter()
    open_queue_specialty_counts = Counter()
    for entry in planning_cases:
        for role in entry.unresolved_roles:
            open_queue_role_counts[role] += 1
            open_queue_specialty_counts[(role, entry.case.surgical_specialty)] += 1

    user_ids = {user.id for user in users}
    role_targets = {
        role: (sum(workload_counts[role][user_id] for user_id in user_ids) + open_count)
        / user_count
        for role, open_count in open_queue_role_counts.items()
    }
    specialty_targets = {
        (role, specialty): (
            sum(specialty_counts[role][(user_id, specialty)] for user_id in user_ids)
            + open_queue_specialty_counts[(role, specialty)]
        )
        / user_count
        for role in ROLES
        for specialty in specialty_keys
    }

    return BenchmarkWorkload(
        planning_cases=planning_cases,
        workload_counts=workload_counts,
        dyad_counts=dyad_counts,
        specialty_counts=specialty_counts,
        role_targets=role_targets,
        specialty_targets=specialty_targets,
        user_count=user_count,
        case_count=case_count,
        candidate_count=candidate_count,
    )


def _run_once(workload: BenchmarkWorkload) -> tuple[dict[UUID, dict[StudyRole, UUID]], float]:
    chosen_assignments, trace = choose_planned_assignments_with_trace(
        planning_cases=workload.planning_cases,
        workload_counts=_counter_copies(workload.workload_counts),
        dyad_counts=_counter_copies(workload.dyad_counts),
        specialty_counts=_counter_copies(workload.specialty_counts),
        role_targets=workload.role_targets,
        specialty_targets=workload.specialty_targets,
        scoring_weights=PlannerScoringWeights(),
    )
    return chosen_assignments, trace.total_score


def _summarize_result(
    chosen_assignments: dict[UUID, dict[StudyRole, UUID]],
    *,
    total_score: float,
) -> dict[str, Any]:
    role_counts = Counter(
        role.value for assignments in chosen_assignments.values() for role in assignments
    )
    return {
        "assigned_case_count": sum(1 for assignments in chosen_assignments.values() if assignments),
        "assigned_role_count": sum(role_counts.values()),
        "role_counts": dict(sorted(role_counts.items())),
        "total_score": total_score,
    }


def _assignment_fingerprint(chosen_assignments: dict[UUID, dict[StudyRole, UUID]]) -> str:
    digest = hashlib.sha256()
    for case_id, assignments in sorted(chosen_assignments.items(), key=lambda item: str(item[0])):
        digest.update(str(case_id).encode())
        for role, user_id in sorted(assignments.items(), key=lambda item: item[0].value):
            digest.update(role.value.encode())
            digest.update(str(user_id).encode())
    return digest.hexdigest()


def run_benchmark(
    *,
    case_count: int,
    user_count: int,
    iterations: int,
    warmup: int,
    candidate_count: int,
) -> dict[str, Any]:
    if iterations <= 0:
        raise ValueError("iterations must be positive.")
    if warmup < 0:
        raise ValueError("warmup must be non-negative.")

    workload = build_workload(
        case_count=case_count,
        user_count=user_count,
        candidate_count=candidate_count,
    )
    last_assignments: dict[UUID, dict[StudyRole, UUID]] = {}
    last_score = 0.0

    for _ in range(warmup):
        last_assignments, last_score = _run_once(workload)

    iteration_times: list[float] = []
    for _ in range(iterations):
        start = time.perf_counter()
        last_assignments, last_score = _run_once(workload)
        iteration_times.append(time.perf_counter() - start)

    return {
        "result": _summarize_result(last_assignments, total_score=last_score),
        "assignment_fingerprint": _assignment_fingerprint(last_assignments),
        "iteration_times": iteration_times,
        "median": statistics.median(iteration_times),
        "best": min(iteration_times),
        "case_count": workload.case_count,
        "candidate_count": workload.candidate_count,
        "iterations": iterations,
        "warmup": warmup,
        "user_count": workload.user_count,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Benchmark choose_planned_assignments_with_trace on a synthetic workload.",
    )
    parser.add_argument("--case-count", type=int, default=DEFAULT_CASE_COUNT)
    parser.add_argument("--user-count", type=int, default=DEFAULT_USER_COUNT)
    parser.add_argument("--iterations", type=int, default=DEFAULT_ITERATIONS)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    parser.add_argument("--candidate-count", type=int, default=12)
    parser.add_argument("--indent", type=int, default=None)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    payload = run_benchmark(
        case_count=args.case_count,
        user_count=args.user_count,
        iterations=args.iterations,
        warmup=args.warmup,
        candidate_count=args.candidate_count,
    )
    print(json.dumps(payload, indent=args.indent, sort_keys=True))


if __name__ == "__main__":
    main()
