"""Task-scoped admin overrides for prior-review-work exposure blocks."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.domain_errors import DomainBadRequestError, DomainConflictError, DomainNotFoundError
from study_app.models import (
    Case,
    StudyRole,
    Task,
    TaskAssignmentExposureOverride,
    TaskAssignmentExposureOverrideMode,
    TaskAssignmentExposureOverrideSource,
    TaskAssignmentExposureOverrideStatus,
    User,
)
from study_app.schemas_admin_workspace import AdminTaskAssignmentExposureOverrideSummary
from study_app.services.block_planner_shared import _user_display_map, mutable_task_keys_for_case
from study_app.services.study_clock import now as study_now
from study_app.services.task_restrictions import (
    normalize_restriction_task_key,
    restriction_role_for_task_key,
)
from study_app.services.task_work_evidence import (
    COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON,
    PriorReviewWorkExposureEvidence,
    exposure_evidence_is_override_actionable,
    prior_review_work_exposure_evidence,
)
from study_app.sqltypes import sql_attr

UNRESOLVED_EXPOSURE_OVERRIDE_STATUSES = (
    TaskAssignmentExposureOverrideStatus.ACTIVE,
    TaskAssignmentExposureOverrideStatus.APPLIED,
)


def normalize_exposure_override_task_key(
    *,
    task_key: str | None = None,
    role: StudyRole | str | None = None,
) -> str:
    normalized_task_key = normalize_restriction_task_key(task_key=task_key, role=role)
    normalized_role = restriction_role_for_task_key(normalized_task_key)
    if normalized_role not in {StudyRole.B, StudyRole.C, StudyRole.D}:
        raise DomainBadRequestError("Exposure overrides are only available for B/C/D tasks.")
    return normalized_task_key


def list_task_assignment_exposure_overrides(
    session: Session,
    *,
    case_uuid: UUID | None = None,
    task_key: str | None = None,
    role: StudyRole | str | None = None,
    evaluator_user_id: UUID | None = None,
    status: TaskAssignmentExposureOverrideStatus | None = None,
) -> list[TaskAssignmentExposureOverride]:
    statement = select(TaskAssignmentExposureOverride).where(
        sql_attr(TaskAssignmentExposureOverride.exposure_source)
        == TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK
    )
    if case_uuid is not None:
        statement = statement.where(sql_attr(TaskAssignmentExposureOverride.case_id) == case_uuid)
    normalized_task_key = (
        normalize_exposure_override_task_key(task_key=task_key, role=role)
        if (task_key is not None or role is not None)
        else None
    )
    if normalized_task_key is not None:
        statement = statement.where(
            sql_attr(TaskAssignmentExposureOverride.task_key) == normalized_task_key
        )
    if evaluator_user_id is not None:
        statement = statement.where(
            sql_attr(TaskAssignmentExposureOverride.evaluator_user_id) == evaluator_user_id
        )
    if status is not None:
        statement = statement.where(sql_attr(TaskAssignmentExposureOverride.status) == status)
    return list(
        session.exec(
            statement.order_by(sql_attr(TaskAssignmentExposureOverride.created_at).desc())
        ).all()
    )


def active_task_assignment_exposure_override_map(
    session: Session,
    *,
    case_ids: set[UUID],
) -> dict[tuple[UUID, str], list[TaskAssignmentExposureOverride]]:
    if not case_ids:
        return {}
    overrides = session.exec(
        select(TaskAssignmentExposureOverride)
        .where(sql_attr(TaskAssignmentExposureOverride.case_id).in_(case_ids))
        .where(
            sql_attr(TaskAssignmentExposureOverride.exposure_source)
            == TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK
        )
        .where(
            sql_attr(TaskAssignmentExposureOverride.status)
            == TaskAssignmentExposureOverrideStatus.ACTIVE
        )
    ).all()
    grouped: dict[tuple[UUID, str], list[TaskAssignmentExposureOverride]] = {}
    for override in overrides:
        grouped.setdefault((override.case_id, override.task_key), []).append(override)
    return grouped


def active_prior_review_work_override_user_ids(
    session: Session,
    *,
    case: Case,
    task_key: str | None = None,
    role: StudyRole | str | None = None,
) -> set[UUID]:
    normalized_task_key = normalize_exposure_override_task_key(task_key=task_key, role=role)
    return {
        override.evaluator_user_id
        for override in active_task_assignment_exposure_override_map(
            session,
            case_ids={case.id},
        ).get((case.id, normalized_task_key), [])
    }


def active_prior_review_exposure_override(
    session: Session,
    *,
    case: Case,
    task_key: str,
    evaluator_user_id: UUID,
) -> TaskAssignmentExposureOverride | None:
    normalized_task_key = normalize_exposure_override_task_key(task_key=task_key)
    return session.exec(
        select(TaskAssignmentExposureOverride).where(
            sql_attr(TaskAssignmentExposureOverride.case_id) == case.id,
            sql_attr(TaskAssignmentExposureOverride.task_key) == normalized_task_key,
            sql_attr(TaskAssignmentExposureOverride.evaluator_user_id) == evaluator_user_id,
            sql_attr(TaskAssignmentExposureOverride.exposure_source)
            == TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK,
            sql_attr(TaskAssignmentExposureOverride.status)
            == TaskAssignmentExposureOverrideStatus.ACTIVE,
        )
    ).first()


def active_prior_review_exposure_override_user_ids(
    session: Session,
    *,
    case: Case,
    task_key: str | None = None,
    role: StudyRole | str | None = None,
) -> set[UUID]:
    return active_prior_review_work_override_user_ids(
        session,
        case=case,
        task_key=task_key,
        role=role,
    )


def build_task_assignment_exposure_override_summaries(
    session: Session,
    *,
    overrides: list[TaskAssignmentExposureOverride],
) -> list[AdminTaskAssignmentExposureOverrideSummary]:
    if not overrides:
        return []
    user_ids = {
        user_id
        for user_id in {
            *(override.evaluator_user_id for override in overrides),
            *(
                override.created_by_user_id
                for override in overrides
                if override.created_by_user_id is not None
            ),
            *(
                override.applied_by_user_id
                for override in overrides
                if override.applied_by_user_id is not None
            ),
            *(
                override.resolved_by_user_id
                for override in overrides
                if override.resolved_by_user_id is not None
            ),
        }
        if user_id is not None
    }
    user_by_id = _user_display_map(session, user_ids)
    summaries: list[AdminTaskAssignmentExposureOverrideSummary] = []
    for override in overrides:
        evaluator = user_by_id.get(override.evaluator_user_id)
        created_by = (
            user_by_id.get(override.created_by_user_id)
            if override.created_by_user_id is not None
            else None
        )
        applied_by = (
            user_by_id.get(override.applied_by_user_id)
            if override.applied_by_user_id is not None
            else None
        )
        resolved_by = (
            user_by_id.get(override.resolved_by_user_id)
            if override.resolved_by_user_id is not None
            else None
        )
        summaries.append(
            AdminTaskAssignmentExposureOverrideSummary(
                id=override.id,
                case_uuid=override.case_id,
                block_id=override.block_id,
                role=override.role,
                task_key=override.task_key,
                evaluator_user_id=override.evaluator_user_id,
                evaluator_display_name=evaluator.display_name if evaluator else None,
                evaluator_username=evaluator.username if evaluator else None,
                exposure_source=override.exposure_source,
                mode=override.mode,
                status=override.status,
                reason=override.reason,
                created_by_user_id=override.created_by_user_id,
                created_by_display_name=created_by.display_name if created_by else None,
                created_at=override.created_at,
                applied_by_user_id=override.applied_by_user_id,
                applied_by_display_name=applied_by.display_name if applied_by else None,
                applied_at=override.applied_at,
                resolved_by_user_id=override.resolved_by_user_id,
                resolved_by_display_name=resolved_by.display_name if resolved_by else None,
                resolved_at=override.resolved_at,
                resolution_note=override.resolution_note,
                target_task_id=override.target_task_id,
                target_assignment_decision_id=override.target_assignment_decision_id,
                source_assignment_decision_id=override.source_assignment_decision_id,
                source_task_work_artifact_id=override.source_task_work_artifact_id,
                metadata_json=dict(override.metadata_json or {}),
            )
        )
    return summaries


def _require_reason(reason: str | None) -> str:
    normalized = (reason or "").strip()
    if not normalized:
        raise DomainBadRequestError("Exposure override reason is required.")
    return normalized


def _source_evidence_for_override(
    evidence_rows: list[PriorReviewWorkExposureEvidence],
    *,
    evaluator_user_id: UUID,
    role: StudyRole,
    mode: TaskAssignmentExposureOverrideMode,
) -> PriorReviewWorkExposureEvidence:
    evaluator_evidence = [row for row in evidence_rows if row.exposed_user_id == evaluator_user_id]
    if not evaluator_evidence:
        raise DomainConflictError("Evaluator is not blocked by prior-review-work exposure.")
    actionable_evidence = [
        row for row in evaluator_evidence if exposure_evidence_is_override_actionable(row)
    ]
    if not actionable_evidence:
        raise DomainConflictError(COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON)
    if mode == TaskAssignmentExposureOverrideMode.REINSTATE_PRIOR_ASSIGNMENT:
        same_role_assignment_evidence = [
            row
            for row in actionable_evidence
            if row.role == role.value and row.assignment_decision_id is not None
        ]
        if not same_role_assignment_evidence:
            raise DomainConflictError(
                "Reinstate-prior-assignment overrides require prior assignment work "
                "for this evaluator and task role."
            )
        return same_role_assignment_evidence[0]
    same_role_evidence = [row for row in actionable_evidence if row.role == role.value]
    return (same_role_evidence or actionable_evidence)[0]


def create_task_assignment_exposure_override(
    session: Session,
    *,
    case: Case,
    evaluator_user_id: UUID,
    actor_user_id: UUID | None,
    mode: TaskAssignmentExposureOverrideMode,
    reason: str,
    task_key: str | None = None,
    role: StudyRole | str | None = None,
    target_task: Task | None = None,
) -> TaskAssignmentExposureOverride:
    if target_task is not None:
        role = target_task.role
    normalized_task_key = normalize_exposure_override_task_key(task_key=task_key, role=role)
    normalized_role = restriction_role_for_task_key(normalized_task_key)
    has_existing_task = (
        session.exec(
            select(Task.id).where(
                sql_attr(Task.case_id) == case.id,
                sql_attr(Task.role) == normalized_role,
            )
        ).first()
        is not None
    )
    if normalized_task_key not in mutable_task_keys_for_case(case) and not has_existing_task:
        raise DomainConflictError("Exposure override is not applicable for this case.")
    evaluator = session.get(User, evaluator_user_id)
    if evaluator is None:
        raise DomainNotFoundError("Evaluator user not found.")
    normalized_reason = _require_reason(reason)
    evidence_rows = prior_review_work_exposure_evidence(session, case=case)
    source_evidence = _source_evidence_for_override(
        evidence_rows,
        evaluator_user_id=evaluator_user_id,
        role=normalized_role,
        mode=mode,
    )
    existing = session.exec(
        select(TaskAssignmentExposureOverride).where(
            sql_attr(TaskAssignmentExposureOverride.case_id) == case.id,
            sql_attr(TaskAssignmentExposureOverride.task_key) == normalized_task_key,
            sql_attr(TaskAssignmentExposureOverride.evaluator_user_id) == evaluator_user_id,
            sql_attr(TaskAssignmentExposureOverride.exposure_source)
            == TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK,
            sql_attr(TaskAssignmentExposureOverride.status)
            == TaskAssignmentExposureOverrideStatus.ACTIVE,
        )
    ).first()
    if existing is not None:
        return existing
    override = TaskAssignmentExposureOverride(
        case_id=case.id,
        block_id=case.block_id,
        role=normalized_role,
        task_key=normalized_task_key,
        evaluator_user_id=evaluator.id,
        exposure_source=TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK,
        mode=mode,
        status=TaskAssignmentExposureOverrideStatus.ACTIVE,
        reason=normalized_reason,
        created_by_user_id=actor_user_id,
        target_task_id=target_task.id if target_task is not None else None,
        target_assignment_decision_id=(
            target_task.current_assignment_decision_id if target_task is not None else None
        ),
        source_assignment_decision_id=source_evidence.assignment_decision_id,
        source_task_work_artifact_id=source_evidence.task_work_artifact_id,
        metadata_json={
            "evidence_count": len(
                [row for row in evidence_rows if row.exposed_user_id == evaluator_user_id]
            ),
            "source_task_key": source_evidence.task_key,
            "source_role": source_evidence.role,
            "source": source_evidence.source,
        },
    )
    try:
        with session.begin_nested():
            session.add(override)
            session.flush()
    except IntegrityError:
        existing = session.exec(
            select(TaskAssignmentExposureOverride).where(
                sql_attr(TaskAssignmentExposureOverride.case_id) == case.id,
                sql_attr(TaskAssignmentExposureOverride.task_key) == normalized_task_key,
                sql_attr(TaskAssignmentExposureOverride.evaluator_user_id) == evaluator_user_id,
                sql_attr(TaskAssignmentExposureOverride.exposure_source)
                == TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK,
                sql_attr(TaskAssignmentExposureOverride.status)
                == TaskAssignmentExposureOverrideStatus.ACTIVE,
            )
        ).first()
        if existing is None:
            raise
        return existing
    return override


def apply_task_assignment_exposure_override(
    session: Session,
    *,
    override_id: UUID,
    actor_user_id: UUID | None,
    target_assignment_decision_id: UUID | None = None,
) -> TaskAssignmentExposureOverride:
    override = session.get(TaskAssignmentExposureOverride, override_id)
    if override is None:
        raise DomainNotFoundError("Exposure override not found.")
    if override.status != TaskAssignmentExposureOverrideStatus.ACTIVE:
        raise DomainConflictError("Only active exposure overrides may be applied.")
    applied_at = study_now(session)
    override.status = TaskAssignmentExposureOverrideStatus.APPLIED
    override.applied_by_user_id = actor_user_id
    override.applied_at = applied_at
    override.updated_at = applied_at
    override.target_assignment_decision_id = target_assignment_decision_id
    session.add(override)
    session.flush()
    return override


def mark_prior_review_exposure_override_applied(
    session: Session,
    *,
    case: Case,
    task_key: str,
    user_id: UUID,
    assignment_decision_id: UUID | None = None,
    actor_user_id: UUID | None,
    applied_at=None,
) -> None:
    override = active_prior_review_exposure_override(
        session,
        case=case,
        task_key=task_key,
        evaluator_user_id=user_id,
    )
    if override is None:
        return
    if applied_at is not None:
        override.status = TaskAssignmentExposureOverrideStatus.APPLIED
        override.applied_by_user_id = actor_user_id
        override.applied_at = applied_at
        override.updated_at = applied_at
        override.target_assignment_decision_id = assignment_decision_id
        session.add(override)
        session.flush()
        return
    apply_task_assignment_exposure_override(
        session,
        override_id=override.id,
        actor_user_id=actor_user_id,
        target_assignment_decision_id=assignment_decision_id,
    )


def resolve_task_assignment_exposure_override(
    session: Session,
    *,
    override_id: UUID,
    actor_user_id: UUID | None,
    resolution_note: str = "",
) -> TaskAssignmentExposureOverride:
    override = session.get(TaskAssignmentExposureOverride, override_id)
    if override is None:
        raise DomainNotFoundError("Exposure override not found.")
    if override.status not in UNRESOLVED_EXPOSURE_OVERRIDE_STATUSES:
        raise DomainConflictError("Only unresolved exposure overrides may be resolved.")
    resolved_at = study_now(session)
    override.status = TaskAssignmentExposureOverrideStatus.RESOLVED
    override.resolved_by_user_id = actor_user_id
    override.resolved_at = resolved_at
    override.resolution_note = resolution_note
    override.updated_at = resolved_at
    session.add(override)
    session.flush()
    return override


__all__ = [
    "UNRESOLVED_EXPOSURE_OVERRIDE_STATUSES",
    "active_prior_review_exposure_override",
    "active_prior_review_exposure_override_user_ids",
    "active_prior_review_work_override_user_ids",
    "active_task_assignment_exposure_override_map",
    "apply_task_assignment_exposure_override",
    "build_task_assignment_exposure_override_summaries",
    "create_task_assignment_exposure_override",
    "list_task_assignment_exposure_overrides",
    "mark_prior_review_exposure_override_applied",
    "normalize_exposure_override_task_key",
    "resolve_task_assignment_exposure_override",
]
