"""Canonical evidence predicates for task work and prior reviewer exposure."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlmodel import Session, select
from study_app.models import (
    AssignmentDecision,
    Case,
    Task,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
)
from study_app.services.task_work_artifact_read_policy import (
    PRESERVED_TASK_WORK_ARTIFACT_STATUSES,
)
from study_app.sqltypes import sql_attr

STARTED_TASK_STEPS = {
    TaskStep.UTILITY_QUESTIONNAIRE,
    TaskStep.EFFICIENCY_QUESTIONNAIRE,
}
TERMINAL_TASK_STEPS = {TaskStep.SUBMITTED}
TERMINAL_TASK_WORK_ARTIFACT_STATUSES = {
    TaskWorkArtifactStatus.SUBMITTED,
    TaskWorkArtifactStatus.LOCKED,
}
PriorReviewWorkExposureWorkState = Literal[
    "completed_locked",
    "started_incomplete",
    "assignment_only",
    "unknown",
]
COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON = "Completed locked reviewer work cannot be overridden."


@dataclass(frozen=True)
class PriorReviewWorkExposureEvidence:
    case_id: UUID
    exposed_user_id: UUID
    role: str
    task_key: str
    source: Literal["assignment", "artifact_owner"]
    assignment_decision_id: UUID | None = None
    task_id: UUID | None = None
    task_work_artifact_id: UUID | None = None
    task_work_artifact_status: str | None = None
    task_step: str | None = None
    started_at: datetime | None = None
    submitted_at: datetime | None = None
    locked_at: datetime | None = None
    updated_at: datetime | None = None
    work_state: PriorReviewWorkExposureWorkState = "unknown"
    work_state_label: str | None = None


def _coerced_value(value) -> object:
    return value.value if hasattr(value, "value") else value


def _enum_matches(value, candidates: set) -> bool:
    normalized = _coerced_value(value)
    return any(normalized == _coerced_value(candidate) for candidate in candidates)


def _positive_int(value) -> bool:
    try:
        return int(value or 0) > 0
    except (TypeError, ValueError):
        return False


def artifact_has_started_work(artifact: TaskWorkArtifact | None) -> bool:
    if artifact is None:
        return False
    return bool(
        getattr(artifact, "started_at", None)
        or getattr(artifact, "opened_at", None)
        or getattr(artifact, "plan_completed_at", None)
        or getattr(artifact, "questionnaire_started_at", None)
        or getattr(artifact, "submitted_at", None)
        or getattr(artifact, "locked_at", None)
        or _positive_int(getattr(artifact, "draft_version", 0))
        or _enum_matches(getattr(artifact, "task_step", None), STARTED_TASK_STEPS)
    )


def artifact_has_terminal_completion(artifact: TaskWorkArtifact | None) -> bool:
    if artifact is None:
        return False
    return bool(
        getattr(artifact, "submitted_at", None)
        or getattr(artifact, "locked_at", None)
        or _enum_matches(
            getattr(artifact, "status", None),
            TERMINAL_TASK_WORK_ARTIFACT_STATUSES,
        )
        or _enum_matches(getattr(artifact, "task_step", None), TERMINAL_TASK_STEPS)
    )


def exposure_evidence_has_terminal_completion(
    evidence: PriorReviewWorkExposureEvidence,
) -> bool:
    return bool(
        evidence.submitted_at
        or evidence.locked_at
        or _enum_matches(evidence.task_work_artifact_status, TERMINAL_TASK_WORK_ARTIFACT_STATUSES)
        or _enum_matches(evidence.task_step, TERMINAL_TASK_STEPS)
    )


def prior_review_work_exposure_work_state(
    evidence: PriorReviewWorkExposureEvidence,
) -> PriorReviewWorkExposureWorkState:
    if exposure_evidence_has_terminal_completion(evidence):
        return "completed_locked"
    if evidence.task_work_artifact_id is not None:
        return "started_incomplete"
    if evidence.assignment_decision_id is not None:
        return "assignment_only"
    return "unknown"


def prior_review_work_exposure_work_state_label(
    work_state: PriorReviewWorkExposureWorkState,
) -> str:
    if work_state == "completed_locked":
        return "Completed locked reviewer work"
    if work_state == "started_incomplete":
        return "Started incomplete reviewer work"
    if work_state == "assignment_only":
        return "Prior assignment without preserved work"
    return "Reviewer exposure state unknown"


def exposure_evidence_is_override_actionable(
    evidence: PriorReviewWorkExposureEvidence,
) -> bool:
    return prior_review_work_exposure_work_state(evidence) == "started_incomplete"


def task_has_preserved_work(
    session: Session | None,
    *,
    task: Task | None,
) -> bool:
    """Return true when work evidence exists on preserved artifacts."""
    return latest_started_preserved_work_artifact(session, task=task) is not None


def preserved_work_artifacts(
    session: Session | None,
    *,
    task: Task | None,
) -> list[TaskWorkArtifact]:
    task_id = getattr(task, "id", None)
    if task is None or task_id is None or session is None or not hasattr(session, "exec"):
        return []
    return list(
        session.exec(
            select(TaskWorkArtifact)
            .where(
                TaskWorkArtifact.task_id == task_id,
                TaskWorkArtifact.case_id == task.case_id,
                TaskWorkArtifact.role == task.role,
                sql_attr(TaskWorkArtifact.status).in_(PRESERVED_TASK_WORK_ARTIFACT_STATUSES),
            )
            .order_by(
                sql_attr(TaskWorkArtifact.updated_at).desc(),
                sql_attr(TaskWorkArtifact.created_at).desc(),
                sql_attr(TaskWorkArtifact.id).desc(),
            )
        ).all()
    )


def latest_started_preserved_work_artifact(
    session: Session | None,
    *,
    task: Task | None,
) -> TaskWorkArtifact | None:
    for artifact in preserved_work_artifacts(session, task=task):
        if artifact_has_started_work(artifact):
            return artifact
    return None


def _ids_match(left: UUID | None, right: UUID | None) -> bool:
    return left is not None and right is not None and left == right


def _role_value(role: object) -> str:
    return str(_coerced_value(role))


def _task_key_for_role(role: object) -> str:
    return f"anes_{_role_value(role).lower()}_evaluation"


def _evidence_role(*candidates: object) -> object:
    for candidate in candidates:
        role = getattr(candidate, "role", None)
        if role is not None:
            return role
    return "B"


def _evidence_sort_timestamp(row: PriorReviewWorkExposureEvidence) -> str:
    timestamp = row.updated_at or row.locked_at or row.submitted_at or row.started_at
    return timestamp.isoformat() if timestamp is not None else ""


def _artifact_evidence(
    *,
    case: Case,
    exposed_user_id: UUID,
    role: object,
    source: Literal["assignment", "artifact_owner"],
    assignment_decision_id: UUID | None,
    task_id: UUID | None,
    artifact: TaskWorkArtifact | None,
) -> PriorReviewWorkExposureEvidence:
    work_state = (
        "completed_locked"
        if artifact_has_terminal_completion(artifact)
        else "started_incomplete"
        if artifact is not None and artifact_has_started_work(artifact)
        else "assignment_only"
        if assignment_decision_id is not None
        else "unknown"
    )
    return PriorReviewWorkExposureEvidence(
        case_id=case.id,
        exposed_user_id=exposed_user_id,
        role=_role_value(role),
        task_key=_task_key_for_role(role),
        source=source,
        assignment_decision_id=assignment_decision_id,
        task_id=task_id,
        task_work_artifact_id=getattr(artifact, "id", None),
        task_work_artifact_status=(
            str(_coerced_value(getattr(artifact, "status", None)))
            if artifact is not None and getattr(artifact, "status", None) is not None
            else None
        ),
        task_step=(
            str(_coerced_value(getattr(artifact, "task_step", None)))
            if artifact is not None and getattr(artifact, "task_step", None) is not None
            else None
        ),
        started_at=getattr(artifact, "started_at", None),
        submitted_at=getattr(artifact, "submitted_at", None),
        locked_at=getattr(artifact, "locked_at", None),
        updated_at=getattr(artifact, "updated_at", None),
        work_state=work_state,
        work_state_label=prior_review_work_exposure_work_state_label(work_state),
    )


def assignment_has_prior_review_work(
    *,
    assignment: AssignmentDecision,
    task: Task | None,
    artifact: TaskWorkArtifact | None,
) -> bool:
    """Return true when an assignment's linked task or artifact contains work evidence."""

    if artifact is not None and _ids_match(
        assignment.task_work_artifact_id, getattr(artifact, "id", None)
    ):
        return artifact_has_started_work(artifact)
    _ = task
    return False


def prior_review_work_exposure_evidence(
    session: Session,
    *,
    case: Case,
) -> list[PriorReviewWorkExposureEvidence]:
    """Return canonical evidence rows that make reviewers prior-work exposed."""

    tasks = session.exec(select(Task).where(Task.case_id == case.id)).all()
    tasks_by_id = {task.id: task for task in tasks}
    artifacts_by_id = {
        artifact.id: artifact
        for artifact in session.exec(
            select(TaskWorkArtifact).where(TaskWorkArtifact.case_id == case.id)
        ).all()
    }
    evidence: list[PriorReviewWorkExposureEvidence] = []
    prior_assignments = session.exec(
        select(AssignmentDecision).where(AssignmentDecision.case_id == case.id)
    ).all()
    seen_keys: set[tuple[UUID, str, UUID | None, UUID | None, str]] = set()
    for assignment in prior_assignments:
        artifact = artifacts_by_id.get(assignment.task_work_artifact_id)
        task = tasks_by_id.get(assignment.task_id) if assignment.task_id is not None else None
        if not assignment_has_prior_review_work(
            assignment=assignment,
            artifact=artifact,
            task=task,
        ):
            continue
        row = _artifact_evidence(
            case=case,
            exposed_user_id=assignment.assigned_user_id,
            role=_evidence_role(assignment, artifact, task),
            source="assignment",
            assignment_decision_id=getattr(assignment, "id", None),
            task_id=assignment.task_id,
            artifact=artifact,
        )
        key = (
            row.exposed_user_id,
            row.task_key,
            row.assignment_decision_id,
            row.task_work_artifact_id,
            row.source,
        )
        if key not in seen_keys:
            seen_keys.add(key)
            evidence.append(row)
    for artifact in artifacts_by_id.values():
        owner_user_id = getattr(artifact, "owner_user_id", None)
        if owner_user_id is None or not artifact_has_started_work(artifact):
            continue
        row = _artifact_evidence(
            case=case,
            exposed_user_id=owner_user_id,
            role=_evidence_role(artifact, tasks_by_id.get(getattr(artifact, "task_id", None))),
            source="artifact_owner",
            assignment_decision_id=getattr(artifact, "current_assignment_id", None),
            task_id=artifact.task_id,
            artifact=artifact,
        )
        key = (
            row.exposed_user_id,
            row.task_key,
            row.assignment_decision_id,
            row.task_work_artifact_id,
            row.source,
        )
        if key not in seen_keys:
            seen_keys.add(key)
            evidence.append(row)
    return sorted(
        evidence,
        key=lambda row: (
            str(row.exposed_user_id),
            row.task_key,
            _evidence_sort_timestamp(row),
            str(row.task_work_artifact_id or ""),
        ),
    )


def prior_review_work_exposed_user_ids(session: Session, *, case: Case) -> set[UUID]:
    """Return reviewers exposed by prior work on this case."""

    return {row.exposed_user_id for row in prior_review_work_exposure_evidence(session, case=case)}
