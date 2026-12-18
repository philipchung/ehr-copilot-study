"""Anes-A workflow step transitions."""

from __future__ import annotations

from typing import Literal

from sqlmodel import Session, select
from study_app.config import Settings
from study_app.domain_errors import DomainConflictError, DomainInvariantError, DomainNotFoundError
from study_app.models import (
    Case,
    CaseArtifact,
    CaseEventType,
    CaseStatus,
    StudyRole,
    Task,
    TaskEventType,
    TaskStep,
    TaskTimerState,
    User,
)
from study_app.schemas_shared import DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD
from study_app.schemas_workflow import TaskEditLeaseIdentity, TaskTimerSnapshot
from study_app.services.events import log_case_event, log_task_event
from study_app.services.intake_lifecycle_lock import intake_lifecycle_lock
from study_app.services.parsing import parse_chat_ehr_markdown
from study_app.services.selection import decide_subset_for_case
from study_app.services.study_clock import now as study_now
from study_app.services.task_edit_leases import (
    require_admitted_task_work_context,
    require_lease_validated_task_work_context,
)
from study_app.services.task_timer_events import record_artifact_timing_event
from study_app.services.transitions.common import (
    auto_finalize_non_subset_task,
    record_milestone_snapshot,
)
from study_app.services.workflow_common import sync_case_state
from study_app.services.workflow_drafts import (
    ensure_task_draft,
    repaired_task_draft_payload,
    replace_task_draft,
    update_draft_plan,
    validate_expected_base_final_version,
    validate_expected_draft_version,
)
from study_app.services.workflow_payloads import (
    blocking_validation_messages,
    manual_chart_review_missing_section_keys,
    object_dict,
    validate_chat_ehr_chart_review_result,
    validate_manual_chart_review_result,
)

LeaseValidationMode = Literal["live", "admitted"]


def _require_task_work_context_for_lease(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    permission_message: str,
    locked_message: str,
    lease_validation_mode: LeaseValidationMode,
):
    if lease_validation_mode == "admitted":
        return require_admitted_task_work_context(
            session,
            task=task,
            actor=actor,
            identity=identity,
            permission_message=permission_message,
            locked_message=locked_message,
        )
    return require_lease_validated_task_work_context(
        session,
        task=task,
        actor=actor,
        identity=identity,
        permission_message=permission_message,
        locked_message=locked_message,
    )


def _manual_chart_review_error_message(
    form_json: dict[str, object], *, incomplete_prefix: str
) -> tuple[dict[str, object], str | None]:
    result = validate_manual_chart_review_result(form_json)
    malformed_messages = [
        issue.message for issue in result.issues if issue.code != "missing_section"
    ]
    if malformed_messages:
        return result.normalized.model_dump(), " ".join(malformed_messages)
    missing = manual_chart_review_missing_section_keys(result)
    if missing:
        return result.normalized.model_dump(), f"{incomplete_prefix}: {', '.join(missing)}"
    return result.normalized.model_dump(), None


def _validated_manual_chart_review_payload(
    form_json: dict[str, object], *, incomplete_prefix: str
) -> dict[str, object]:
    normalized_payload, error_message = _manual_chart_review_error_message(
        form_json,
        incomplete_prefix=incomplete_prefix,
    )
    if error_message:
        raise DomainConflictError(error_message)
    return normalized_payload


def _validated_chat_ehr_chart_review_payload(form_json: dict[str, object]) -> dict[str, object]:
    result = validate_chat_ehr_chart_review_result(form_json)
    malformed_messages = blocking_validation_messages(result.issues)
    if malformed_messages:
        raise DomainConflictError(" ".join(malformed_messages))

    completeness_messages = [
        issue.message
        for issue in result.issues
        if issue.code == "missing_required" and issue.path != ("raw_text",)
    ]
    missing_sections = [issue.message for issue in result.issues if issue.code == "missing_section"]
    if any(
        issue.path == ("raw_text",) for issue in result.issues if issue.code == "missing_required"
    ):
        completeness_messages.insert(0, "Raw ChatEHR output is required.")
    if missing_sections:
        completeness_messages.append(
            f"ChatEHR sections are incomplete: {', '.join(missing_sections)}"
        )
    if completeness_messages:
        raise DomainConflictError(" ".join(completeness_messages))
    return result.normalized.model_dump()


def _build_chat_ehr_artifact_payload(
    normalized_payload: dict[str, object],
    *,
    parsed,
) -> dict[str, object]:
    return {
        "lookback": normalized_payload["lookback"],
        "sections": normalized_payload["sections"],
        "parsed_headers": list(parsed.parsed_headers),
        "auto_parsed_sections": parsed.sections,
        "missing_keys": list(parsed.missing_keys),
    }


def _resolve_initial_plan_manual_chart_review_payload(
    *,
    request_form_json: dict[str, object],
    draft_form_json: dict[str, object],
    artifact_form_json: dict[str, object] | None,
    require_request_payload: bool = False,
) -> dict[str, object]:
    request_candidate = request_form_json.get("manual_chart_review")
    if request_candidate is not None:
        request_payload = object_dict(request_candidate)
        if request_payload is None:
            raise DomainConflictError("Manual Chart Review payload must be an object.")
        return _validated_manual_chart_review_payload(
            request_payload,
            incomplete_prefix="Manual Chart Review is incomplete",
        )
    if require_request_payload:
        raise DomainConflictError("Manual Chart Review payload is required.")

    for candidate in (draft_form_json.get("manual_chart_review"), artifact_form_json):
        if candidate is None:
            continue
        candidate_payload = object_dict(candidate)
        if candidate_payload is None:
            raise DomainConflictError("Manual Chart Review payload must be an object.")
        return _validated_manual_chart_review_payload(
            candidate_payload,
            incomplete_prefix="Manual Chart Review is incomplete",
        )
    return _validated_manual_chart_review_payload(
        {},
        incomplete_prefix="Manual Chart Review is incomplete",
    )


def complete_manual_chart_review(
    session: Session,
    *,
    task: Task,
    actor: User,
    payload: dict[str, object],
    lease_identity: TaskEditLeaseIdentity,
    expected_base_final_version: int,
    expected_draft_version: int | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
) -> bool:
    now = study_now(session)
    if task.role != StudyRole.A:
        raise DomainConflictError("Manual Chart Review completion is only valid for Anes-A tasks.")
    work = require_lease_validated_task_work_context(
        session,
        task=task,
        actor=actor,
        identity=lease_identity,
        permission_message="Only the assignee may complete the Manual Chart Review step.",
        locked_message="Completed tasks may not be edited.",
    )
    work.require_edit_lease_identity(lease_identity)
    work_artifact = work.artifact
    validate_expected_draft_version(
        work=work,
        expected_draft_version=expected_draft_version,
    )
    validate_expected_base_final_version(
        work=work,
        expected_base_final_version=expected_base_final_version,
    )
    normalized_payload = _validated_manual_chart_review_payload(
        payload,
        incomplete_prefix="Manual Chart Review is incomplete",
    )
    with work.mutation(session, require_active=True):
        if work_artifact.task_step not in {TaskStep.MANUAL_CHART_REVIEW, TaskStep.INITIAL_PLAN}:
            raise DomainConflictError(
                "Manual Chart Review can only be completed from the "
                "Manual Chart Review or Initial Plan step."
            )
        case = session.get(Case, task.case_id)
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).first()
        if case is None or artifact is None:
            raise DomainInvariantError("Case artifact missing.")
        artifact.manual_chart_review_json = normalized_payload
        if work_artifact.task_step == TaskStep.INITIAL_PLAN:
            draft = ensure_task_draft(session, work=work)
            next_form_json, _draft_questionnaire_json = repaired_task_draft_payload(
                work=work,
                draft=draft,
            )
            next_form_json["manual_chart_review"] = normalized_payload
            next_form_json["chat_ehr_chart_review"] = (
                DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump()
            )
            next_form_json.pop("initial_plan_snapshot", None)
            next_form_json.pop("updated_plan_snapshot", None)
            replace_task_draft(
                session,
                work=work,
                plan_text="",
                form_json=next_form_json,
                questionnaire_json={},
            )
            work_artifact.task_step = TaskStep.INITIAL_PLAN
            work_artifact.updated_at = now
            work.project(session, occurred_at=now)
            case.status = CaseStatus.CASE_PHASE_1_ACTIVE
            session.add_all([artifact, task, case])
            log_task_event(
                session,
                task_id=task.id,
                event_type=TaskEventType.TASK_REOPENED,
                actor_user_id=actor.id,
                payload={
                    "step": TaskStep.MANUAL_CHART_REVIEW.value,
                    "from_step": TaskStep.INITIAL_PLAN.value,
                    "draft_reset": True,
                },
                occurred_at=now,
            )
            return True
        draft = ensure_task_draft(session, work=work)
        next_form_json, draft_questionnaire_json = repaired_task_draft_payload(
            work=work,
            draft=draft,
        )
        next_form_json["manual_chart_review"] = normalized_payload
        if next_form_json.get("chat_ehr_chart_review") is None:
            next_form_json["chat_ehr_chart_review"] = (
                DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump()
            )
        replace_task_draft(
            session,
            work=work,
            plan_text=draft.plan_text or "",
            form_json=next_form_json,
            questionnaire_json=draft_questionnaire_json,
        )
        work_artifact.manual_chart_review_completed_at = now
        record_milestone_snapshot(
            work_artifact,
            milestone_key="manual_chart_review_completed",
            occurred_at=work_artifact.manual_chart_review_completed_at,
            snapshot=timer_snapshot,
        )
        work_artifact.task_step = TaskStep.INITIAL_PLAN
        case.status = CaseStatus.CASE_PHASE_1_ACTIVE
        work_artifact.updated_at = now
        work.project(session, occurred_at=now)
        case.updated_at = now
        artifact.updated_at = now
        session.add_all([artifact, task, case])
        log_case_event(
            session,
            case_id=case.id,
            event_type=CaseEventType.MANUAL_CHART_REVIEW_COMPLETED,
            actor_user_id=actor.id,
            occurred_at=now,
        )
        return False


def complete_initial_plan(
    session: Session,
    *,
    task: Task,
    actor: User,
    plan_text: str,
    lease_identity: TaskEditLeaseIdentity,
    expected_base_final_version: int,
    expected_draft_version: int | None = None,
    form_json: dict[str, object] | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
    require_request_manual_chart_review: bool = False,
    lease_validation_mode: LeaseValidationMode = "live",
) -> None:
    now = study_now(session)
    if task.role != StudyRole.A:
        raise DomainConflictError("Initial plan completion is only valid for Anes-A tasks.")
    if not plan_text.strip():
        raise DomainConflictError("Anesthetic plan is required.")
    work = _require_task_work_context_for_lease(
        session,
        task=task,
        actor=actor,
        identity=lease_identity,
        permission_message="Only the assignee may complete the initial plan step.",
        locked_message="Completed tasks may not be edited.",
        lease_validation_mode=lease_validation_mode,
    )
    work.require_edit_lease_identity(lease_identity)
    work_artifact = work.artifact
    validate_expected_draft_version(
        work=work,
        expected_draft_version=expected_draft_version,
    )
    validate_expected_base_final_version(
        work=work,
        expected_base_final_version=expected_base_final_version,
    )
    with work.mutation(session, require_active=True):
        if work_artifact.task_step not in {TaskStep.MANUAL_CHART_REVIEW, TaskStep.INITIAL_PLAN}:
            raise DomainConflictError(
                "Initial plan can only be completed after the Manual Chart Review step."
            )
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).first()
        case = session.get(Case, task.case_id)
        if artifact is None or case is None:
            raise DomainInvariantError("Case artifact missing.")
        draft = ensure_task_draft(session, work=work)
        draft_form_json, draft_questionnaire_json = repaired_task_draft_payload(
            work=work,
            draft=draft,
        )
        requested_form_json = dict(form_json or {})
        resolved_manual_chart_review = _resolve_initial_plan_manual_chart_review_payload(
            request_form_json=requested_form_json,
            draft_form_json=draft_form_json,
            artifact_form_json=object_dict(artifact.manual_chart_review_json),
            require_request_payload=require_request_manual_chart_review,
        )
        artifact.manual_chart_review_json = resolved_manual_chart_review
        next_form_json = dict(draft_form_json)
        next_form_json["manual_chart_review"] = resolved_manual_chart_review
        next_form_json["initial_plan_snapshot"] = plan_text
        if next_form_json.get("chat_ehr_chart_review") is None:
            next_form_json["chat_ehr_chart_review"] = (
                DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump()
            )
        replace_task_draft(
            session,
            work=work,
            plan_text=plan_text,
            form_json=next_form_json,
            questionnaire_json=draft_questionnaire_json,
        )
        if work_artifact.manual_chart_review_completed_at is None:
            work_artifact.manual_chart_review_completed_at = now
            record_milestone_snapshot(
                work_artifact,
                milestone_key="manual_chart_review_completed",
                occurred_at=work_artifact.manual_chart_review_completed_at,
                snapshot=timer_snapshot,
            )
        work_artifact.initial_plan_completed_at = now
        # Snapshot values are exported as client corroboration. Canonical timing
        # is updated below by recording and replaying the PLAN_COMPLETED event.
        record_milestone_snapshot(
            work_artifact,
            milestone_key="initial_plan_completed",
            occurred_at=work_artifact.initial_plan_completed_at,
            snapshot=timer_snapshot,
        )
        work_artifact.plan_completed_at = work_artifact.initial_plan_completed_at
        work_artifact.task_step = TaskStep.CHAT_EHR_CHART_REVIEW
        work_artifact.timer_state = TaskTimerState.PAUSED
        work_artifact.updated_at = now
        work.project(session, occurred_at=now)
        case.status = CaseStatus.CASE_PHASE_1_ACTIVE
        case.updated_at = now
        artifact.updated_at = now
        session.add_all([artifact, task, case])
        log_case_event(
            session,
            case_id=task.case_id,
            event_type=CaseEventType.INITIAL_PLAN_COMPLETED,
            actor_user_id=actor.id,
            occurred_at=now,
        )
        record_artifact_timing_event(
            session,
            task_id=task.id,
            work_item=work_artifact,
            event_type=TaskEventType.PLAN_COMPLETED,
            actor_user_id=actor.id,
            payload={"phase": "initial_plan"},
            occurred_at=now,
        )


def complete_chat_ehr_chart_review(
    session: Session,
    *,
    settings: Settings,
    task: Task,
    actor: User,
    form_payload: dict[str, object],
    lease_identity: TaskEditLeaseIdentity,
    expected_base_final_version: int,
    expected_draft_version: int | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
    lease_validation_mode: LeaseValidationMode = "live",
) -> tuple[bool, bool]:
    if task.role != StudyRole.A:
        raise DomainConflictError("ChatEHR completion is only valid for Anes-A tasks.")
    with intake_lifecycle_lock(session):
        task_id = getattr(task, "id", None)
        if task_id is not None:
            locked_task = session.exec(
                select(Task)
                .where(Task.id == task_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).first()
            if locked_task is None:
                raise DomainNotFoundError("Task not found.")
            task = locked_task
        return _complete_chat_ehr_chart_review(
            session,
            settings=settings,
            task=task,
            actor=actor,
            form_payload=form_payload,
            lease_identity=lease_identity,
            expected_draft_version=expected_draft_version,
            expected_base_final_version=expected_base_final_version,
            timer_snapshot=timer_snapshot,
            lease_validation_mode=lease_validation_mode,
        )


def _complete_chat_ehr_chart_review(
    session: Session,
    *,
    settings: Settings,
    task: Task,
    actor: User,
    form_payload: dict[str, object],
    lease_identity: TaskEditLeaseIdentity,
    expected_base_final_version: int,
    expected_draft_version: int | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
    lease_validation_mode: LeaseValidationMode = "live",
) -> tuple[bool, bool]:
    now = study_now(session, settings=settings)
    work = _require_task_work_context_for_lease(
        session,
        task=task,
        actor=actor,
        identity=lease_identity,
        permission_message="Only the assignee may complete the ChatEHR step.",
        locked_message="Completed tasks may not be edited.",
        lease_validation_mode=lease_validation_mode,
    )
    work.require_edit_lease_identity(lease_identity)
    work_artifact = work.artifact
    validate_expected_draft_version(
        work=work,
        expected_draft_version=expected_draft_version,
    )
    validate_expected_base_final_version(
        work=work,
        expected_base_final_version=expected_base_final_version,
    )
    normalized_chat_payload = _validated_chat_ehr_chart_review_payload(form_payload)
    raw_text = str(normalized_chat_payload["raw_text"])
    parsed = parse_chat_ehr_markdown(raw_text)
    chat_form_json = normalized_chat_payload
    with work.mutation(session, require_active=True):
        if work_artifact.task_step not in {TaskStep.CHAT_EHR_CHART_REVIEW, TaskStep.UPDATED_PLAN}:
            raise DomainConflictError(
                "ChatEHR can only be completed from the ChatEHR or updated plan step."
            )
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).first()
        case = session.exec(
            select(Case)
            .where(Case.id == task.case_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()
        if artifact is None or case is None:
            raise DomainInvariantError("Case artifact missing.")

        artifact.chat_ehr_chart_review_raw_text = raw_text
        artifact.chat_ehr_chart_review_structured_json = _build_chat_ehr_artifact_payload(
            normalized_chat_payload,
            parsed=parsed,
        )
        artifact.updated_at = now
        if work_artifact.task_step == TaskStep.UPDATED_PLAN:
            draft = ensure_task_draft(session, work=work)
            next_form_json, _draft_questionnaire_json = repaired_task_draft_payload(
                work=work,
                draft=draft,
            )
            current_plan_text = str(draft.plan_text or "")
            initial_plan_snapshot = str(next_form_json.get("initial_plan_snapshot", "") or "")
            preserved_plan_text = (
                current_plan_text if current_plan_text.strip() else initial_plan_snapshot
            )
            next_form_json["chat_ehr_chart_review"] = chat_form_json
            next_form_json.pop("updated_plan_snapshot", None)
            replace_task_draft(
                session,
                work=work,
                plan_text=preserved_plan_text,
                form_json=next_form_json,
                questionnaire_json={},
            )
            work_artifact.task_step = TaskStep.UPDATED_PLAN
            work_artifact.updated_at = now
            work.project(session, occurred_at=now)
            case.status = CaseStatus.CASE_PHASE_1_ACTIVE
            case.updated_at = now
            session.add_all([artifact, task, case])
            log_task_event(
                session,
                task_id=task.id,
                event_type=TaskEventType.TASK_REOPENED,
                actor_user_id=actor.id,
                payload={
                    "step": TaskStep.CHAT_EHR_CHART_REVIEW.value,
                    "from_step": TaskStep.UPDATED_PLAN.value,
                    "draft_reset": True,
                    "subset_locked": True,
                },
                occurred_at=now,
            )
            decision = decide_subset_for_case(
                session,
                settings=settings,
                case_id=case.id,
                actor_user_id=actor.id,
                create_if_missing=False,
            )
            sync_case_state(session, case=case)
            return (decision.selected, True)
        draft = ensure_task_draft(session, work=work)
        next_form_json, draft_questionnaire_json = repaired_task_draft_payload(
            work=work,
            draft=draft,
        )
        next_form_json["chat_ehr_chart_review"] = chat_form_json
        replace_task_draft(
            session,
            work=work,
            plan_text=draft.plan_text or "",
            form_json=next_form_json,
            questionnaire_json=draft_questionnaire_json,
        )
        work_artifact.chat_ehr_chart_review_completed_at = now
        record_milestone_snapshot(
            work_artifact,
            milestone_key="chat_ehr_chart_review_completed",
            occurred_at=work_artifact.chat_ehr_chart_review_completed_at,
            snapshot=timer_snapshot,
        )
        case.status = CaseStatus.CASE_PHASE_1_ACTIVE
        case.updated_at = now
        session.add_all([artifact, task, case])
        log_case_event(
            session,
            case_id=case.id,
            event_type=CaseEventType.CHAT_EHR_CHART_REVIEW_COMPLETED,
            actor_user_id=actor.id,
            occurred_at=now,
        )
        decision = decide_subset_for_case(
            session,
            settings=settings,
            case_id=case.id,
            actor_user_id=actor.id,
        )
        log_case_event(
            session,
            case_id=case.id,
            event_type=CaseEventType.SUBSET_DECIDED,
            actor_user_id=actor.id,
            payload={"selected": decision.selected},
            occurred_at=decision.decided_at,
        )
        work_artifact.task_step = TaskStep.UPDATED_PLAN if decision.selected else TaskStep.SUBMITTED
        work_artifact.updated_at = now
        work.project(session, occurred_at=now)
        session.add(task)
        if not decision.selected:
            auto_finalize_non_subset_task(
                session,
                work=work,
                timer_snapshot=timer_snapshot,
            )
            sync_case_state(session, case=case)
        return (decision.selected, False)


def complete_updated_plan(
    session: Session,
    *,
    task: Task,
    actor: User,
    plan_text: str,
    lease_identity: TaskEditLeaseIdentity,
    expected_base_final_version: int,
    expected_draft_version: int | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
    lease_validation_mode: LeaseValidationMode = "live",
) -> None:
    now = study_now(session)
    if task.role != StudyRole.A:
        raise DomainConflictError("Updated plan completion is only valid for Anes-A tasks.")
    if not plan_text.strip():
        raise DomainConflictError("Updated anesthetic plan is required.")
    work = _require_task_work_context_for_lease(
        session,
        task=task,
        actor=actor,
        identity=lease_identity,
        permission_message="Only the assignee may complete the updated plan step.",
        locked_message="Completed tasks may not be edited.",
        lease_validation_mode=lease_validation_mode,
    )
    work.require_edit_lease_identity(lease_identity)
    work_artifact = work.artifact
    validate_expected_draft_version(
        work=work,
        expected_draft_version=expected_draft_version,
    )
    validate_expected_base_final_version(
        work=work,
        expected_base_final_version=expected_base_final_version,
    )
    with work.mutation(session, require_active=True):
        if work_artifact.task_step != TaskStep.UPDATED_PLAN:
            raise DomainConflictError("Updated plan can only be completed after subset selection.")
        update_draft_plan(
            session,
            work=work,
            plan_text=plan_text,
            snapshot_key="updated_plan_snapshot",
        )
        work_artifact.updated_plan_completed_at = now
        # Snapshot values are exported as client corroboration. Canonical timing
        # is updated below by recording and replaying the PLAN_COMPLETED event.
        record_milestone_snapshot(
            work_artifact,
            milestone_key="updated_plan_completed",
            occurred_at=work_artifact.updated_plan_completed_at,
            snapshot=timer_snapshot,
        )
        work_artifact.plan_completed_at = work_artifact.updated_plan_completed_at
        work_artifact.task_step = TaskStep.UTILITY_QUESTIONNAIRE
        work_artifact.timer_state = TaskTimerState.PAUSED
        work_artifact.updated_at = now
        work.project(session, occurred_at=now)
        session.add(task)
        record_artifact_timing_event(
            session,
            task_id=task.id,
            work_item=work_artifact,
            event_type=TaskEventType.PLAN_COMPLETED,
            actor_user_id=actor.id,
            payload={"phase": "updated_plan"},
            occurred_at=now,
        )
