"""Candidate preparation and suggestion helpers for block planner."""

from __future__ import annotations

from collections import Counter
from uuid import UUID

from sqlmodel import Session
from study_app.config import Settings
from study_app.models import AssignmentDecision, Case, StudyRole, Task, TaskStatus, User
from study_app.schemas_admin import AssignmentPreviewCandidateUser
from study_app.services.assignment_exposure import (
    patient_care_exposure_excluded_user_ids,
)
from study_app.services.assignments import (
    _eligible_users,
    _planner_dyad_counts,
    _planner_specialty_counts,
    _planner_workload_counts,
)
from study_app.services.block_planner_context import (
    _case_allows_secondary_assignment,
)
from study_app.services.block_planner_engine import (
    PlannerPreparedCase,
    choose_planned_assignments,
    planner_scoring_weights_from_settings,
)
from study_app.services.block_planner_shared import (
    TASK_KEY_TO_ROLE,
    _as_uuid,
    _coerce_utc,
    case_role_slots,
)
from study_app.services.planner_exclusions import (
    planner_exclusions_for_case_role,
    reduced_prior_review_work_user_ids_for_planner,
)
from study_app.services.public_ids import case_public_id
from study_app.services.task_restrictions import active_task_restriction_map
from study_app.services.task_state_helpers import task_is_locked_or_submitted
from study_app.services.task_work_evidence import prior_review_work_exposed_user_ids


def _baseline_counters(
    session: Session,
) -> tuple[
    dict[StudyRole, Counter[UUID]],
    dict[StudyRole, Counter[tuple[UUID, UUID]]],
    dict[StudyRole, Counter[tuple[UUID, str]]],
]:
    return (
        {role: _planner_workload_counts(session, role) for role in TASK_KEY_TO_ROLE.values()},
        {role: _planner_dyad_counts(session, role) for role in TASK_KEY_TO_ROLE.values()},
        {role: _planner_specialty_counts(session, role) for role in TASK_KEY_TO_ROLE.values()},
    )


def _current_assignee_user_id(
    *,
    task: Task | None,
    active_assignment: AssignmentDecision | None,
) -> UUID | None:
    if task is not None and task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT:
        if task.assignee_user_id is not None:
            return task.assignee_user_id
    if active_assignment is not None:
        return active_assignment.assigned_user_id
    if task is None or task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT:
        return None
    return task.assignee_user_id


def _build_candidate_users(
    session: Session,
    *,
    role: StudyRole,
    current_user_id: UUID | None,
    hard_excluded_ids: set[UUID],
    explicit_exclusions: set[UUID],
    restriction_exclusions: set[UUID],
) -> tuple[list[User], list[AssignmentPreviewCandidateUser]]:
    candidate_by_id: dict[UUID, User] = {
        user.id: user
        for user in _eligible_users(session, role, excluded_user_ids=hard_excluded_ids)
    }
    if current_user_id is not None and current_user_id not in candidate_by_id:
        current_user = session.get(User, current_user_id)
        if current_user is not None:
            candidate_by_id[current_user.id] = current_user
    ordered_candidates = sorted(
        candidate_by_id.values(),
        key=lambda user: (user.display_name or user.username, user.username),
    )
    return ordered_candidates, [
        AssignmentPreviewCandidateUser(
            user_id=user.id,
            username=user.username,
            display_name=user.display_name,
            excluded=user.id in explicit_exclusions or user.id in restriction_exclusions,
        )
        for user in ordered_candidates
    ]


def _active_pool_user_ids(session: Session) -> dict[StudyRole, set[UUID]]:
    return {
        role: {user.id for user in _eligible_users(session, role, excluded_user_ids=set())}
        for role in TASK_KEY_TO_ROLE.values()
    }


def _settings_from_session(session: Session) -> Settings:
    settings = session.info.get("settings")
    return settings if isinstance(settings, Settings) else Settings()


def _compute_suggested_plan(
    session: Session,
    *,
    block_cases: list[Case],
    tasks_by_case_role: dict[tuple[UUID, str], Task],
    assignments_by_case_role: dict[tuple[UUID, str], list[AssignmentDecision]],
    active_assignments: dict[tuple[UUID, str], AssignmentDecision],
    exclusions_json: dict[str, dict[str, list[str]]],
) -> tuple[
    dict[str, dict[str, str | None]],
    dict[tuple[UUID, str], list[AssignmentPreviewCandidateUser]],
]:
    workload_counts, dyad_counts, specialty_counts = _baseline_counters(session)
    active_pool_ids = _active_pool_user_ids(session)
    planned: dict[str, dict[str, str | None]] = {}
    candidate_map: dict[tuple[UUID, str], list[AssignmentPreviewCandidateUser]] = {}
    restriction_map = active_task_restriction_map(
        session,
        case_ids={case.id for case in block_cases},
    )

    planning_cases: list[PlannerPreparedCase[Case, User]] = []
    fixed_assignments_by_case: dict[UUID, dict[StudyRole, UUID]] = {}
    open_queue_role_counts: Counter[StudyRole] = Counter()
    open_queue_specialty_counts: Counter[tuple[StudyRole, str]] = Counter()

    for case in block_cases:
        planned_case = planned.setdefault(str(case.id), {})
        if not _case_allows_secondary_assignment(case, tasks_by_case_role=tasks_by_case_role):
            for slot in case_role_slots(case):
                planned_case.setdefault(slot.task_key, None)
                candidate_map[(case.id, slot.task_key)] = []
            continue

        role_candidates: dict[StudyRole, list[User]] = {}
        fixed_assignments: dict[StudyRole, UUID] = {}
        fixed_assignments_by_case[case.id] = fixed_assignments
        unresolved_roles: list[StudyRole] = []
        carry_forward_sort_at = _coerce_utc(case.index_accrued_at)

        for slot in case_role_slots(case):
            role = slot.role
            task_key = slot.task_key
            task = tasks_by_case_role.get((case.id, role.value))
            active_assignment = active_assignments.get((case.id, role.value))
            current_user_id = _current_assignee_user_id(
                task=task,
                active_assignment=active_assignment,
            )
            if case.block_id is not None and case.block_id != case.accrual_block_id:
                carry_forward_sort_at = min(
                    carry_forward_sort_at,
                    _coerce_utc(case.updated_at),
                )
            if task_is_locked_or_submitted(task):
                planned_case[task_key] = str(current_user_id) if current_user_id else None
                if current_user_id is not None:
                    fixed_assignments[role] = current_user_id
                candidate_map[(case.id, task_key)] = []
                continue

            explicit_exclusions = {
                candidate
                for candidate in (
                    _as_uuid(value)
                    for value in exclusions_json.get(str(case.id), {}).get(task_key, [])
                )
                if candidate is not None
            }
            restriction_exclusions = {
                restriction.restricted_user_id
                for restriction in restriction_map.get((case.id, task_key), [])
            }
            patient_care_excluded_ids = patient_care_exposure_excluded_user_ids(
                session,
                case=case,
            )
            prior_review_exposed_ids = prior_review_work_exposed_user_ids(session, case=case)
            prior_review_exposed_ids = reduced_prior_review_work_user_ids_for_planner(
                session,
                case=case,
                task_key=task_key,
                prior_review_work_user_ids=prior_review_exposed_ids,
            )
            hard_excluded_ids = patient_care_excluded_ids | prior_review_exposed_ids
            planner_exclusions = planner_exclusions_for_case_role(
                session,
                case=case,
                task_key=task_key,
                patient_care_exposure_user_ids=patient_care_excluded_ids,
                prior_review_work_user_ids=prior_review_exposed_ids,
                active_restriction_user_ids=restriction_exclusions,
            )
            planner_exclusion_ids = {
                user_id
                for user_id, exclusion in planner_exclusions.items()
                if exclusion.blocks_assignment(current_user_id=current_user_id)
            }
            candidate_users, candidate_descriptors = _build_candidate_users(
                session,
                role=role,
                current_user_id=current_user_id,
                hard_excluded_ids=hard_excluded_ids,
                explicit_exclusions=explicit_exclusions,
                restriction_exclusions=restriction_exclusions | planner_exclusion_ids,
            )
            candidate_map[(case.id, task_key)] = candidate_descriptors

            if (
                current_user_id is not None
                and current_user_id not in explicit_exclusions
                and current_user_id not in restriction_exclusions
                and current_user_id not in planner_exclusion_ids
            ):
                planned_case[task_key] = str(current_user_id)
                fixed_assignments[role] = current_user_id
                continue

            available_candidates = [
                user
                for user in candidate_users
                if user.id not in explicit_exclusions
                and user.id not in restriction_exclusions
                and user.id not in planner_exclusion_ids
            ]
            role_candidates[role] = available_candidates
            unresolved_roles.append(role)
            open_queue_role_counts[role] += 1
            open_queue_specialty_counts[(role, case.surgical_specialty)] += 1
            planned_case[task_key] = None

        if unresolved_roles:
            planning_cases.append(
                PlannerPreparedCase(
                    case=case,
                    fixed_assignments=fixed_assignments,
                    role_candidates=role_candidates,
                    unresolved_roles=unresolved_roles,
                    carry_forward_sort_at=carry_forward_sort_at,
                    case_sort_id=case_public_id(case),
                )
            )

    role_targets = {
        role: (
            (
                sum(workload_counts[role][user_id] for user_id in active_pool_ids[role])
                + open_queue_role_counts[role]
            )
            / max(len(active_pool_ids[role]), 1)
        )
        for role in TASK_KEY_TO_ROLE.values()
    }
    specialty_targets = {
        (role, specialty): (
            (
                sum(
                    specialty_counts[role][(user_id, specialty)]
                    for user_id in active_pool_ids[role]
                )
                + open_queue_specialty_counts[(role, specialty)]
            )
            / max(len(active_pool_ids[role]), 1)
        )
        for role in TASK_KEY_TO_ROLE.values()
        for specialty in {case.surgical_specialty for case in block_cases}
    }

    chosen_assignments = choose_planned_assignments(
        planning_cases=planning_cases,
        workload_counts=workload_counts,
        dyad_counts=dyad_counts,
        specialty_counts=specialty_counts,
        role_targets=role_targets,
        specialty_targets=specialty_targets,
        scoring_weights=planner_scoring_weights_from_settings(_settings_from_session(session)),
    )

    for entry in planning_cases:
        case = entry.case
        unresolved_roles = entry.unresolved_roles
        planned_case = planned.setdefault(str(case.id), {})
        chosen_user_ids = chosen_assignments.get(case.id, {})

        for role in unresolved_roles:
            task_key = f"anes_{role.value.lower()}_evaluation"
            chosen_user_id = chosen_user_ids.get(role)
            planned_case[task_key] = str(chosen_user_id) if chosen_user_id is not None else None

    for case in block_cases:
        fixed_assignments = fixed_assignments_by_case.get(case.id, {})
        chosen_user_ids = chosen_assignments.get(case.id, {})
        effective_assignments = {**fixed_assignments, **chosen_user_ids}
        for slot in case_role_slots(case):
            own_user_id = effective_assignments.get(slot.role)
            conflict_user_ids = {
                case.anes_a_user_id,
                *(user_id for role, user_id in effective_assignments.items() if role != slot.role),
            }
            candidate_map[(case.id, slot.task_key)] = [
                candidate.model_copy(
                    update={
                        "excluded": candidate.excluded
                        or (
                            candidate.user_id in conflict_user_ids
                            and candidate.user_id != own_user_id
                        )
                    }
                )
                for candidate in candidate_map.get((case.id, slot.task_key), [])
            ]
    return planned, candidate_map
