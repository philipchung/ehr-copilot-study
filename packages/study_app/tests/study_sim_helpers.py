from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlmodel import select
from study_app.models import (
    BlockPlanningDraft,
    BlockPreviewSnapshot,
    BlockStatus,
    CaseStatus,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    StudyBlock,
    StudyRole,
    Task,
    TaskEventType,
    TaskStatus,
    User,
)
from study_app.services.block_planner import _planner_inputs_for_cases
from study_app.services.block_planner_context import _get_block_cases
from study_app.services.block_planner_shared import _planner_inputs_exclusions_json
from study_app.services.blocks import planning_source_updated_at
from study_app.services.public_ids import resolve_case_by_public_id, task_public_id
from study_app.services.study_clock import now as study_now
from study_app.services.study_sim_fixture import load_study_sim_fixture
from study_app.services.task_ownership import current_task_work_artifact
from study_app.services.workflow_common import get_active_assignment_for_task
from study_app.sqltypes import sql_attr

from .api_helpers import (
    _advance_study_clock,
    _anes_task,
    _case_create_payload,
    _case_uuid,
    _chat_ehr_payload,
    _login,
    _manual_chart_review_payload,
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command,
    _post_anes_a_initial_plan_complete_workflow_command,
    _post_anes_a_updated_plan_complete_workflow_command,
    _post_reviewer_eligibility_workflow_command,
    _post_secondary_plan_complete_workflow_command,
    _post_task_submit_workflow_command,
    _task_record,
    _utility_questionnaire_payload,
    _workflow_timer_event,
)

OPEN_ASSIGNMENT_CONCERN_STATUSES = {
    ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE.value,
    ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value,
}


@dataclass(frozen=True)
class SimCase:
    block_id: UUID
    case_id: str
    anes_a_workflow_task_id: str


@dataclass(frozen=True)
class CohortCasePlan:
    label: str
    creator_username: str
    mrn: str
    procedure_name: str
    reviewers_by_role: dict[StudyRole, str]


def _reviewers_by_study_role(raw_reviewers: dict[str, str]) -> dict[StudyRole, str]:
    return {StudyRole(role): username for role, username in raw_reviewers.items()}


def _cohort_case_plan(raw_plan: dict[str, object]) -> CohortCasePlan:
    reviewers_by_role = cast(dict[str, str], raw_plan["reviewers_by_role"])
    return CohortCasePlan(
        label=str(raw_plan["label"]),
        creator_username=str(raw_plan["creator_username"]),
        mrn=str(raw_plan["mrn"]),
        procedure_name=str(raw_plan["procedure_name"]),
        reviewers_by_role=_reviewers_by_study_role(reviewers_by_role),
    )


_STUDY_SIM_FIXTURE = load_study_sim_fixture()

PRIMARY_REVIEWERS_BY_ROLE: dict[StudyRole, str] = _reviewers_by_study_role(
    _STUDY_SIM_FIXTURE["primary_reviewers_by_role"]
)

COHORT_REVIEWER_USERNAMES = _STUDY_SIM_FIXTURE["cohort_raters"]

REPLACEMENT_REVIEWERS_BY_ROLE: dict[StudyRole, str] = _reviewers_by_study_role(
    _STUDY_SIM_FIXTURE["replacement_reviewers_by_role"]
)

COHORT_BLOCK_CASE_PLANS: dict[int, tuple[CohortCasePlan, ...]] = {
    int(block_number): tuple(_cohort_case_plan(plan) for plan in plans)
    for block_number, plans in _STUDY_SIM_FIXTURE["cohort_block_case_plans"].items()
}


def study_sim_password(username: str) -> str:
    return "admin-pass" if username == "admin" else f"{username}-pass"


def login_study_sim_user(client, username: str) -> None:
    _login(client, username=username, password=study_sim_password(username))


def _efficiency_questionnaire_payload(case_id: str, *, role: StudyRole) -> dict[str, object]:
    return {
        "additional_manual_chart_review": True,
        "reason": {
            "value": f"Additional chart review was needed for {role.value} on {case_id}.",
            "explicit_blank": False,
        },
    }


def _replayable_timer_events(
    *,
    prefix: str,
    raw_elapsed_seconds: int,
    system_active_seconds: int,
) -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    active_window_seconds = min(raw_elapsed_seconds, system_active_seconds)
    start_at = now - timedelta(seconds=raw_elapsed_seconds)
    event_offsets = [0]
    if active_window_seconds > 0:
        event_offsets.extend(range(30, active_window_seconds + 1, 30))
        if event_offsets[-1] != active_window_seconds:
            event_offsets.append(active_window_seconds)
    events: list[dict[str, Any]] = []
    for index, offset in enumerate(event_offsets):
        event_type = TaskEventType.TASK_STARTED if index == 0 else TaskEventType.TASK_HEARTBEAT
        events.append(
            _workflow_timer_event(
                event_type,
                raw_elapsed_seconds=offset,
                system_active_seconds=min(offset, system_active_seconds),
                metadata={"source": "study_sim"},
                client_event_id=f"{prefix}-{index}",
                client_sequence=index,
                client_occurred_at=start_at + timedelta(seconds=offset),
                client_sent_at=now,
            )
        )
    if system_active_seconds < raw_elapsed_seconds:
        pause_sequence = len(events)
        events.append(
            _workflow_timer_event(
                TaskEventType.TASK_PAUSED,
                raw_elapsed_seconds=system_active_seconds,
                system_active_seconds=system_active_seconds,
                metadata={"source": "study_sim", "reason": "simulated_idle_before_submit"},
                client_event_id=f"{prefix}-{pause_sequence}",
                client_sequence=pause_sequence,
                client_occurred_at=start_at + timedelta(seconds=system_active_seconds),
                client_sent_at=now,
            )
        )
    return events


def _effective_study_time(client) -> datetime:
    login_study_sim_user(client, "admin")
    response = client.get("/api/admin/operations/study-clock")
    assert response.status_code == 200, response.text
    return datetime.fromisoformat(
        response.json()["clock"]["effective_now_utc"].replace("Z", "+00:00")
    )


def _set_study_clock_for_study_sim(client, *, override_utc: datetime, reason: str) -> None:
    login_study_sim_user(client, "admin")
    response = client.put(
        "/api/admin/operations/study-clock",
        json={
            "override_utc": override_utc.isoformat().replace("+00:00", "Z"),
            "reason": reason,
        },
    )
    assert response.status_code == 200, response.text


def _block_record(app, block_id: UUID) -> StudyBlock:
    with app.state.session_factory() as session:
        block = session.get(StudyBlock, block_id)
        assert block is not None
        return block


def _user_by_username(app, username: str) -> User:
    with app.state.session_factory() as session:
        user = session.exec(select(User).where(User.username == username)).one()
        return user


def active_phase_1_block(app) -> StudyBlock:
    with app.state.session_factory() as session:
        block = session.exec(
            select(StudyBlock)
            .where(StudyBlock.phase == BlockStatus.PHASE_1_ACTIVE)
            .order_by(sql_attr(StudyBlock.start_at).desc())
        ).first()
        assert block is not None
        return block


def study_blocks_by_label(app) -> dict[str, StudyBlock]:
    with app.state.session_factory() as session:
        blocks = session.exec(select(StudyBlock)).all()
        return {block.display_label: block for block in blocks}


def anchor_clock_within_block(
    client,
    app,
    *,
    block_id: UUID,
    hours_after_start: int = 12,
    reason: str = "study_sim_anchor",
) -> None:
    block = _block_record(app, block_id)
    target_utc = block.start_at + timedelta(hours=hours_after_start)
    current_effective = _effective_study_time(client)
    if target_utc <= current_effective:
        target_utc = current_effective + timedelta(minutes=1)
    _set_study_clock_for_study_sim(client, override_utc=target_utc, reason=reason)


def advance_to_block_close(
    client,
    app,
    *,
    block_id: UUID,
    reason: str = "study_sim_close_block",
    minutes_after_close: int = 5,
) -> None:
    block = _block_record(app, block_id)
    target_utc = block.end_at + timedelta(minutes=block.close_grace_minutes + minutes_after_close)
    current_effective = _effective_study_time(client)
    delta = max(int((target_utc - current_effective).total_seconds() // 60), 1)
    _advance_study_clock(client, minutes=delta, reason=reason)


def advance_study_clock_as_admin(client, *, minutes: int, reason: str) -> None:
    login_study_sim_user(client, "admin")
    _advance_study_clock(client, minutes=minutes, reason=reason)


def advance_task_to_due_state(
    client,
    app,
    *,
    task_id: str,
    days_after_due: int,
    reason: str,
) -> None:
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assert task.due_at is not None
        target_utc = task.due_at + timedelta(days=days_after_due, minutes=1)
    current_effective = _effective_study_time(client)
    delta = max(int((target_utc - current_effective).total_seconds() // 60), 1)
    _advance_study_clock(client, minutes=delta, reason=reason)


def advance_task_assignment_concern_to_escalation(
    client,
    app,
    *,
    task_id: str,
    reason: str = "study_sim_assignment_concern_escalation",
) -> None:
    with app.state.session_factory() as session:
        challenge = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_record(session, task_id).id
            )
        ).one()
        target_utc = challenge.response_due_at + timedelta(minutes=1)
    current_effective = _effective_study_time(client)
    delta = max(int((target_utc - current_effective).total_seconds() // 60), 1)
    _advance_study_clock(client, minutes=delta, reason=reason)


def create_case_as_anes_a(
    client,
    app,
    *,
    mrn: str,
    procedure_name: str,
    surgical_specialty: str = "Cardiothoracic & Vascular Surgery",
    patient_first_name: str = "Sim",
    patient_last_name: str = "Patient",
    owner_username: str = "rater-a",
) -> str:
    block = active_phase_1_block(app)
    current_effective = _effective_study_time(client)
    procedure_date = min(
        max(current_effective + timedelta(hours=4), block.start_at + timedelta(days=1)),
        block.end_at - timedelta(hours=2),
    )
    login_study_sim_user(client, owner_username)
    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn=mrn,
            patient_first_name=patient_first_name,
            patient_last_name=patient_last_name,
            procedure_date=procedure_date.date().isoformat(),
            surgical_specialty=surgical_specialty,
            procedure_name=procedure_name,
        ),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def complete_anes_a_case(
    client,
    app,
    *,
    case_id: str,
    owner_username: str = "rater-a",
    initial_plan_text: str | None = None,
    updated_plan_text: str | None = None,
) -> str:
    login_study_sim_user(client, owner_username)
    initial_plan_text = initial_plan_text or f"Initial plan for {case_id}"
    updated_plan_text = updated_plan_text or f"Updated plan for {case_id}"
    _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text=initial_plan_text,
        timer_events=_replayable_timer_events(
            prefix=f"anes-a-{case_id}-initial-plan",
            raw_elapsed_seconds=120,
            system_active_seconds=100,
        ),
        timer_snapshot={
            "raw_elapsed_seconds": 120,
            "system_active_seconds": 100,
        },
    )
    chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
        timer_snapshot={
            "raw_elapsed_seconds": 240,
            "system_active_seconds": 200,
        },
    )
    subset_selected = bool(chat_response.json()["result_json"]["subset_selected"])

    if subset_selected:
        _post_anes_a_updated_plan_complete_workflow_command(
            client,
            app,
            case_id=case_id,
            plan_text=updated_plan_text,
            timer_snapshot={
                "raw_elapsed_seconds": 300,
                "system_active_seconds": 250,
            },
        )

    with app.state.session_factory() as session:
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        task = _anes_task(session, case_id, StudyRole.A)
        task_id = task_public_id(task, case_root=case.public_id_root)

        if not subset_selected:
            assert task.status == TaskStatus.TASK_LOCKED
            return task_id

    _post_task_submit_workflow_command(
        client,
        app,
        task_id,
        plan_text=updated_plan_text,
        form_json={},
        questionnaire_json=_utility_questionnaire_payload(),
        self_reported_inactive_seconds=0,
        timer_snapshot={
            "raw_elapsed_seconds": 360,
            "system_active_seconds": 300,
        },
    )
    return task_id


def create_and_complete_anes_a_case(
    client,
    app,
    *,
    block_id: UUID,
    mrn: str,
    procedure_name: str,
    surgical_specialty: str = "Cardiothoracic & Vascular Surgery",
    owner_username: str = "rater-a",
) -> SimCase:
    active_block = active_phase_1_block(app)
    assert active_block.id == block_id
    case_id = create_case_as_anes_a(
        client,
        app,
        mrn=mrn,
        procedure_name=procedure_name,
        surgical_specialty=surgical_specialty,
        owner_username=owner_username,
    )
    anes_a_workflow_task_id = complete_anes_a_case(
        client,
        app,
        case_id=case_id,
        owner_username=owner_username,
    )
    return SimCase(
        block_id=block_id,
        case_id=case_id,
        anes_a_workflow_task_id=anes_a_workflow_task_id,
    )


def _task_public_id_for_case_role(app, *, case_id: str, role: StudyRole) -> str:
    with app.state.session_factory() as session:
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        task = _anes_task(session, case_id, role)
        return task_public_id(task, case_root=case.public_id_root)


def _task_draft_version_for_case_role(app, *, case_id: str, role: StudyRole) -> int:
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, role)
        artifact = current_task_work_artifact(session, task=task)
        return artifact.draft_version if artifact is not None else 0


def case_task_summary(app, *, case_id: str) -> dict[StudyRole, tuple[str, Task]]:
    with app.state.session_factory() as session:
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        result: dict[StudyRole, tuple[str, Task]] = {}
        for role in (StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D):
            task = session.exec(
                select(Task).where(Task.case_id == case.id, Task.role == role)
            ).first()
            if task is None:
                continue
            result[role] = (task_public_id(task, case_root=case.public_id_root), task)
        return result


def assigned_secondary_reviewers_for_case(app, *, case_id: str) -> dict[StudyRole, str]:
    with app.state.session_factory() as session:
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        assignments: dict[StudyRole, str] = {}
        for role in (StudyRole.B, StudyRole.C, StudyRole.D):
            task = session.exec(
                select(Task).where(Task.case_id == case.id, Task.role == role)
            ).one()
            active_assignment = get_active_assignment_for_task(session, task=task)
            active_user_id = (
                active_assignment.assigned_user_id
                if active_assignment is not None
                else task.assignee_user_id
            )
            assert active_user_id is not None
            user = session.get(User, active_user_id)
            assert user is not None
            assignments[role] = user.username
    return assignments


def get_task_workspace_preview(
    client,
    *,
    block_id: UUID,
) -> dict[str, Any]:
    login_study_sim_user(client, "admin")
    response = client.put(f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft")
    assert response.status_code == 200, response.text
    return response.json()["assignment_plan"]


def select_balanced_cohort_assignments(
    preview: dict[str, Any],
    *,
    case_ids: list[str],
    secondary_counts: dict[str, int],
    usernames: tuple[str, ...] = COHORT_REVIEWER_USERNAMES,
) -> dict[str, dict[StudyRole, str]]:
    assignments_by_case: dict[str, dict[StudyRole, str]] = {}
    used_reviewers_by_case: dict[str, set[str]] = {}
    relevant_rows = [
        row
        for row in preview["task_rows"]
        if row["case_id"] in case_ids and row.get("role") in {"B", "C", "D"}
    ]
    for row in sorted(relevant_rows, key=lambda value: (value["case_id"], value["role"])):
        eligible_usernames = [
            candidate["username"]
            for candidate in row.get("candidate_users", [])
            if candidate.get("username") in usernames and not candidate.get("excluded")
        ]
        assert eligible_usernames, (
            f"No cohort reviewers were eligible for {row['case_id']} {row['role']}."
        )
        case_used_reviewers = used_reviewers_by_case.setdefault(row["case_id"], set())
        available_usernames = [
            username for username in eligible_usernames if username not in case_used_reviewers
        ]
        pool = available_usernames or eligible_usernames
        selected_username = min(pool, key=lambda username: (secondary_counts[username], username))
        assignments_by_case.setdefault(row["case_id"], {})[StudyRole(row["role"])] = (
            selected_username
        )
        secondary_counts[selected_username] += 1
        case_used_reviewers.add(selected_username)

    for case_id in case_ids:
        case_assignments = assignments_by_case.get(case_id, {})
        assert {StudyRole.B, StudyRole.C, StudyRole.D} <= set(case_assignments), (
            f"Preview assignments for {case_id} were incomplete: {case_assignments!r}"
        )
    return assignments_by_case


def recompute_task_workspace_preview(
    client,
    *,
    block_id: UUID,
) -> dict[str, Any]:
    login_study_sim_user(client, "admin")
    response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/recompute",
    )
    assert response.status_code == 200, response.text
    return response.json()["assignment_plan"]


def reset_task_workspace_preview(
    client,
    *,
    block_id: UUID,
) -> dict[str, Any]:
    login_study_sim_user(client, "admin")
    response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/reset"
    )
    assert response.status_code == 200, response.text
    return response.json()["assignment_plan"]


def publish_task_workspace_preview(
    client,
    *,
    block_id: UUID,
    preview_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    login_study_sim_user(client, "admin")
    if preview_payload is None:
        preview_payload = get_task_workspace_preview(client, block_id=block_id)
    accept_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions",
        json={
            "reviewed_working_draft_id": preview_payload["working_draft"]["id"],
            "reviewed_working_draft_token": preview_payload["working_draft"]["review_token"],
        },
    )
    assert accept_response.status_code == 200, accept_response.text
    accepted_plan = accept_response.json()["assignment_plan"]
    accepted_version_id = accepted_plan["selected_accepted_version"]["id"]
    force_release_required_confirmation_keys = (
        (accepted_plan.get("publish_preview") or {}).get("force_release_required_confirmation_keys")
        or (preview_payload.get("publish_preview") or {}).get(
            "force_release_required_confirmation_keys"
        )
        or []
    )
    response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": (force_release_required_confirmation_keys),
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def configure_preview_assignments(
    client,
    app,
    *,
    block_id: UUID,
    case_id: str,
    reviewers_by_role: dict[StudyRole, str],
) -> dict[str, Any]:
    return configure_preview_constraints_for_cases(
        client,
        app,
        block_id=block_id,
        forced_reviewers_by_case_id={case_id: reviewers_by_role},
    )


def configure_preview_assignments_for_cases(
    client,
    app,
    *,
    block_id: UUID,
    reviewers_by_case_id: dict[str, dict[StudyRole, str]],
) -> dict[str, Any]:
    return configure_preview_constraints_for_cases(
        client,
        app,
        block_id=block_id,
        forced_reviewers_by_case_id=reviewers_by_case_id,
    )


def configure_preview_constraints_for_cases(
    client,
    app,
    *,
    block_id: UUID,
    forced_reviewers_by_case_id: dict[str, dict[StudyRole, str]] | None = None,
    allowed_reviewers_by_case_id: (
        dict[str, dict[StudyRole, tuple[str, ...] | list[str] | set[str]]] | None
    ) = None,
) -> dict[str, Any]:
    preview = recompute_task_workspace_preview(client, block_id=block_id)
    working_draft = preview.get("working_draft") or preview.get("draft") or {}
    planned_assignments = {
        str(case_id): dict(task_map)
        for case_id, task_map in dict(working_draft.get("planned_assignments_json", {})).items()
    }
    user_id_cache: dict[str, str] = {}

    def allowed_user_ids(usernames: tuple[str, ...] | list[str] | set[str]) -> set[str]:
        ids: set[str] = set()
        for username in usernames:
            cached = user_id_cache.get(username)
            if cached is None:
                cached = str(_user_by_username(app, username).id)
                user_id_cache[username] = cached
            ids.add(cached)
        return ids

    case_ids = set(forced_reviewers_by_case_id or {}) | set(allowed_reviewers_by_case_id or {})
    for row in preview["task_rows"]:
        if row["case_id"] not in case_ids or row.get("role") not in {"B", "C", "D"}:
            continue
        role = StudyRole(row["role"])
        allowed_ids: set[str] | None = None
        forced_reviewers = (forced_reviewers_by_case_id or {}).get(row["case_id"], {})
        if role in forced_reviewers:
            allowed_ids = allowed_user_ids((forced_reviewers[role],))
        else:
            allowed_reviewers = (allowed_reviewers_by_case_id or {}).get(row["case_id"], {})
            if role in allowed_reviewers:
                allowed_ids = allowed_user_ids(allowed_reviewers[role])
        if allowed_ids is None:
            continue
        planned_user_id = row.get("planned_assignee_user_id")
        if planned_user_id not in allowed_ids:
            planned_user_id = sorted(allowed_ids)[0] if allowed_ids else None
        case_bucket = planned_assignments.setdefault(row["case_uuid"], {})
        case_bucket[row["task_key"]] = planned_user_id
    with app.state.session_factory() as session:
        draft = session.exec(
            select(BlockPlanningDraft).where(BlockPlanningDraft.block_id == block_id)
        ).first()
        assert draft is not None
        block = session.get(StudyBlock, block_id)
        assert block is not None
        preview_snapshot = session.exec(
            select(BlockPreviewSnapshot).where(BlockPreviewSnapshot.block_id == block_id)
        ).first()
        now = study_now(session)
        planner_inputs_json = _planner_inputs_for_cases(
            session,
            block=block,
            cases=_get_block_cases(session, block_id=block.id),
        )
        draft.source_preview_snapshot_id = preview_snapshot.id if preview_snapshot else None
        draft.source_preview_generated_at = (
            preview_snapshot.generated_at if preview_snapshot else None
        )
        draft.source_block_updated_at = planning_source_updated_at(session, block=block)
        draft.exclusions_json = _planner_inputs_exclusions_json(planner_inputs_json)
        draft.planner_inputs_json = planner_inputs_json
        draft.planned_assignments_json = planned_assignments
        draft.generated_at = now
        draft.updated_at = now
        session.add(draft)
        session.commit()
    return get_task_workspace_preview(client, block_id=block_id)


def configure_preview_allowed_reviewers_for_cases(
    client,
    app,
    *,
    block_id: UUID,
    allowed_reviewers_by_case_id: (
        dict[str, dict[StudyRole, tuple[str, ...] | list[str] | set[str]]]
    ),
) -> dict[str, Any]:
    return configure_preview_constraints_for_cases(
        client,
        app,
        block_id=block_id,
        allowed_reviewers_by_case_id=allowed_reviewers_by_case_id,
    )


def select_cohort_coverage_constraints(
    preview: dict[str, Any],
    *,
    case_ids: list[str],
    remaining_usernames: set[str],
    usernames: tuple[str, ...] = COHORT_REVIEWER_USERNAMES,
) -> dict[str, dict[StudyRole, str]]:
    forced_reviewers_by_case: dict[str, dict[StudyRole, str]] = {}
    used_reviewers: set[str] = set()
    relevant_rows = [
        row
        for row in preview["task_rows"]
        if row["case_id"] in case_ids and row.get("role") in {"B", "C", "D"}
    ]
    for username in sorted(remaining_usernames):
        for row in sorted(relevant_rows, key=lambda value: (value["case_id"], value["role"])):
            if username in used_reviewers:
                break
            case_reviewers = forced_reviewers_by_case.setdefault(row["case_id"], {})
            role = StudyRole(row["role"])
            if role in case_reviewers:
                continue
            candidate_usernames = {
                candidate["username"]
                for candidate in row.get("candidate_users", [])
                if candidate.get("username") in usernames and not candidate.get("excluded")
            }
            if username not in candidate_usernames:
                continue
            case_reviewers[role] = username
            used_reviewers.add(username)
            break
    return forced_reviewers_by_case


def publish_assignments_for_case(
    client,
    app,
    *,
    block_id: UUID,
    case_id: str,
    reviewers_by_role: dict[StudyRole, str],
) -> dict[str, Any]:
    recompute_task_workspace_preview(client, block_id=block_id)
    preview_payload = configure_preview_assignments(
        client,
        app,
        block_id=block_id,
        case_id=case_id,
        reviewers_by_role=reviewers_by_role,
    )
    return publish_task_workspace_preview(
        client,
        block_id=block_id,
        preview_payload=preview_payload,
    )


def complete_secondary_task(
    client,
    app,
    *,
    case_id: str,
    role: StudyRole,
    reviewer_username: str,
    plan_text: str | None = None,
) -> str:
    task_id = _task_public_id_for_case_role(app, case_id=case_id, role=role)
    login_study_sim_user(client, reviewer_username)
    _post_reviewer_eligibility_workflow_command(
        client,
        app,
        task_id,
        role=role,
        decision="attested_eligible",
        timer_events=[
            _workflow_timer_event(
                TaskEventType.TASK_STARTED,
                raw_elapsed_seconds=15,
                system_active_seconds=15,
                metadata={"source": "study_sim"},
            )
        ],
    )
    plan_text = plan_text or f"{role.value} plan for {case_id}"
    _post_secondary_plan_complete_workflow_command(
        client,
        app,
        task_id,
        plan_text=plan_text,
        timer_events=_replayable_timer_events(
            prefix=f"anes-{role.value}-{case_id}-plan",
            raw_elapsed_seconds=120,
            system_active_seconds=90,
        ),
        timer_snapshot={
            "raw_elapsed_seconds": 120,
            "system_active_seconds": 90,
        },
    )
    questionnaire_json = (
        _efficiency_questionnaire_payload(case_id, role=role)
        if role == StudyRole.D
        else _utility_questionnaire_payload()
    )
    _post_task_submit_workflow_command(
        client,
        app,
        task_id,
        plan_text=plan_text,
        form_json={},
        questionnaire_json=questionnaire_json,
        self_reported_inactive_seconds=0,
        timer_snapshot={
            "raw_elapsed_seconds": 240,
            "system_active_seconds": 240,
        },
    )
    return task_id


def complete_case_reviewers(
    client,
    app,
    *,
    case_id: str,
    reviewers_by_role: dict[StudyRole, str],
) -> dict[StudyRole, str]:
    completed: dict[StudyRole, str] = {}
    for role in (StudyRole.B, StudyRole.C, StudyRole.D):
        reviewer = reviewers_by_role.get(role)
        if reviewer is None:
            continue
        completed[role] = complete_secondary_task(
            client,
            app,
            case_id=case_id,
            role=role,
            reviewer_username=reviewer,
        )
    return completed


def add_case_participant_as_admin(client, app, *, case_id: str, username: str) -> dict[str, Any]:
    login_study_sim_user(client, "admin")
    user = _user_by_username(app, username)
    response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(user.id)},
    )
    assert response.status_code == 200, response.text
    return response.json()["case_detail"]["participants"]


def release_task_as_admin(client, *, task_id: str, reason: str) -> dict[str, Any]:
    login_study_sim_user(client, "admin")
    detail_response = client.get(f"/api/admin/task-workspace/live/tasks/{task_id}/detail")
    assert detail_response.status_code == 200, detail_response.text
    detail_release_action = detail_response.json()["lifecycle"]["release_action"]
    target = {
        "task_id": detail_release_action["task_id"],
        "task_uuid": detail_release_action["task_uuid"],
        "role": detail_release_action["role"],
        "assignment_decision_id": detail_release_action["assignment_decision_id"],
        "task_work_artifact_id": detail_release_action["task_work_artifact_id"],
        "assignee_user_id": detail_release_action["assignee_user_id"],
    }
    preview_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release/preview",
        json={"target": target},
    )
    assert preview_response.status_code == 200, preview_response.text
    command_target = preview_response.json()["preview"]["command_target"]
    response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release",
        json={
            "target": command_target,
            "reason": reason,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def resolve_assignment_concern_as_admin(
    client,
    *,
    task_id: str,
    decision: str,
    reason: str,
) -> dict[str, Any]:
    login_study_sim_user(client, "admin")
    response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/assignment-concerns/current/resolve",
        json={"decision": decision, "reason": reason},
    )
    assert response.status_code == 200, response.text
    return response.json()


def live_workspace_items(
    client,
    *,
    block_id: UUID | None = None,
    case_id: str | None = None,
    role: StudyRole | None = None,
    status: str | None = None,
    assignment_attention_state: str | None = None,
    admin_action: str | None = None,
) -> list[dict[str, Any]]:
    login_study_sim_user(client, "admin")
    params = ["page=1", "page_size=50"]
    if block_id is not None:
        params.append(f"block_id={block_id}")
    if case_id is not None:
        params.append(f"case_id={case_id}")
    if role is not None:
        params.append(f"role={role.value}")
    if status is not None:
        params.append(f"live_task_status={status}")
    if assignment_attention_state is not None:
        params.append(f"assignment_attention_state={assignment_attention_state}")
    if admin_action is not None:
        params.append(f"admin_action={admin_action}")
    response = client.get(f"/api/admin/task-workspace/live/tasks?{'&'.join(params)}")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def assert_case_has_no_open_assignment_concerns(app, *, case_id: str) -> None:
    with app.state.session_factory() as session:
        case_uuid = _case_uuid(session, case_id)
        open_challenges = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.case_id == case_uuid,
                sql_attr(ReviewerAssignmentConcern.status).in_(
                    sorted(OPEN_ASSIGNMENT_CONCERN_STATUSES)
                ),
            )
        ).all()
    assert open_challenges == []


def assert_no_remaining_admin_action_tasks(app) -> None:
    with app.state.session_factory() as session:
        unresolved = session.exec(
            select(Task).where(
                sql_attr(Task.status).in_(
                    [
                        TaskStatus.TASK_NEEDS_REASSIGNMENT.value,
                        TaskStatus.TASK_OVERDUE_ESCALATED.value,
                    ]
                )
            )
        ).all()
        open_challenges = session.exec(
            select(ReviewerAssignmentConcern).where(
                sql_attr(ReviewerAssignmentConcern.status).in_(
                    sorted(OPEN_ASSIGNMENT_CONCERN_STATUSES)
                )
            )
        ).all()
    assert unresolved == []
    assert open_challenges == []


def completed_task_counts_by_username(
    app,
    *,
    usernames: list[str],
) -> dict[str, dict[str, int]]:
    with app.state.session_factory() as session:
        users = session.exec(select(User).where(sql_attr(User.username).in_(usernames))).all()
        username_by_user_id = {user.id: user.username for user in users}
        counts = {
            username: {"A": 0, "B": 0, "C": 0, "D": 0, "secondary": 0} for username in usernames
        }
        tasks = session.exec(
            select(Task).where(
                Task.status == TaskStatus.TASK_LOCKED,
                sql_attr(Task.assignee_user_id).in_(tuple(username_by_user_id)),
            )
        ).all()
        for task in tasks:
            if task.assignee_user_id is None:
                continue
            username = username_by_user_id.get(task.assignee_user_id)
            if username is None:
                continue
            role_key = task.role.value if isinstance(task.role, StudyRole) else str(task.role)
            counts[username][role_key] += 1
            if role_key in {StudyRole.B.value, StudyRole.C.value, StudyRole.D.value}:
                counts[username]["secondary"] += 1
    return counts


def completed_case_statuses(
    app,
    *,
    case_ids: list[str],
) -> dict[str, CaseStatus]:
    with app.state.session_factory() as session:
        statuses: dict[str, CaseStatus] = {}
        for case_id in case_ids:
            case = resolve_case_by_public_id(session, case_id)
            assert case is not None
            statuses[case_id] = case.status
    return statuses
