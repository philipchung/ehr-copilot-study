"""Public case/task/workflow identity helpers."""

from __future__ import annotations

from typing import TypedDict

from sqlmodel import Session, select
from study_app.domain_errors import DomainInvariantError
from study_app.models import Case, StudyRole, Task, TaskStep
from study_app.services.task_state_helpers import task_step_for_task_read

PUBLIC_ID_HEX_LENGTH = 8
PUBLIC_ID_ROOT_HEX_LENGTH = 6
PUBLIC_ID_ROOT_MAX = 0xFFFFFF

CASE_SUFFIX = 0x00
TASK_SUFFIX_BY_ROLE: dict[StudyRole, int] = {
    StudyRole.A: 0x01,
    StudyRole.B: 0x02,
    StudyRole.C: 0x03,
    StudyRole.D: 0x04,
}
ROLE_BY_TASK_SUFFIX = {suffix: role for role, suffix in TASK_SUFFIX_BY_ROLE.items()}

WORKSTREAM_SUFFIX_BY_KEY = {
    "anes_a_workflow": 0x10,
    "anes_a_eval": 0x11,
    "anes_b_eval": 0x12,
    "anes_c_eval": 0x13,
    "anes_d_eval": 0x14,
}

WORKFLOW_STEP_SUFFIX_BY_KEY = {
    "anes_a_manual_chart_review": 0x30,
    "anes_a_initial_plan": 0x31,
    "anes_a_chat_ehr_chart_review": 0x32,
    "anes_a_updated_plan": 0x33,
    "anes_a_utility_questionnaire": 0x34,
    "anes_a_submitted": 0x35,
    "anes_b_plan": 0x40,
    "anes_b_utility_questionnaire": 0x41,
    "anes_b_submitted": 0x42,
    "anes_c_plan": 0x50,
    "anes_c_utility_questionnaire": 0x51,
    "anes_c_submitted": 0x52,
    "anes_d_plan": 0x60,
    "anes_d_efficiency_questionnaire": 0x61,
    "anes_d_submitted": 0x62,
}


class PublicIdParseError(ValueError):
    """Raised when a public ID string does not match the supported format."""


class CaseIdentityFields(TypedDict):
    case_id: str
    case_display_name: str


class TaskIdentityFields(CaseIdentityFields):
    task_id: str
    workstream_id: str
    workflow_step_id: str


def _coerce_role(role: StudyRole | str) -> StudyRole:
    return role if isinstance(role, StudyRole) else StudyRole(str(role))


def _normalize_step_key(step_key: str) -> str:
    return step_key.strip().lower()


def _format_public_id(*, root: int, suffix: int) -> str:
    if root < 0 or root > PUBLIC_ID_ROOT_MAX:
        raise DomainInvariantError("Public case root exceeds the supported 6-hex range.")
    if suffix < 0 or suffix > 0xFF:
        raise DomainInvariantError("Public ID suffix must fit in one byte.")
    return f"{(root << 8) | suffix:08X}"


def parse_public_id(value: str) -> tuple[int, int]:
    normalized = value.strip()
    if len(normalized) != PUBLIC_ID_HEX_LENGTH:
        raise PublicIdParseError("Public IDs must be 8 hexadecimal characters.")
    try:
        raw = int(normalized, 16)
    except ValueError as exc:
        raise PublicIdParseError("Public IDs must be hexadecimal.") from exc
    root = raw >> 8
    suffix = raw & 0xFF
    if root > PUBLIC_ID_ROOT_MAX:
        raise PublicIdParseError("Public ID root exceeds the supported 6-hex range.")
    return root, suffix


def case_public_id_from_root(root: int) -> str:
    return _format_public_id(root=root, suffix=CASE_SUFFIX)


def task_public_id_from_root(root: int, *, role: StudyRole | str) -> str:
    return _format_public_id(root=root, suffix=TASK_SUFFIX_BY_ROLE[_coerce_role(role)])


def workstream_public_id_from_root(root: int, *, key: str) -> str:
    return _format_public_id(root=root, suffix=WORKSTREAM_SUFFIX_BY_KEY[key])


def workflow_step_public_id_from_root(root: int, *, key: str) -> str:
    return _format_public_id(root=root, suffix=WORKFLOW_STEP_SUFFIX_BY_KEY[key])


def require_case_public_root(case: Case) -> int:
    if case.public_id_root is None:
        raise DomainInvariantError("Case public ID root has not been allocated yet.")
    return case.public_id_root


def case_public_id(case: Case) -> str:
    return case_public_id_from_root(require_case_public_root(case))


def task_public_id(task: Task, *, case_root: int) -> str:
    return task_public_id_from_root(case_root, role=task.role)


def task_key_for_role(role: StudyRole | str) -> str:
    return {
        StudyRole.A: "anes_a",
        StudyRole.B: "anes_b",
        StudyRole.C: "anes_c",
        StudyRole.D: "anes_d",
    }[_coerce_role(role)]


def workflow_step_key_for_task_step(role: StudyRole | str, step_key: str) -> str:
    normalized_role = _coerce_role(role)
    normalized_step = _normalize_step_key(step_key)
    if normalized_step == "task_started":
        normalized_step = "manual_chart_review" if normalized_role == StudyRole.A else "plan"
    role_prefix = f"anes_{normalized_role.value.lower()}"
    return f"{role_prefix}_{normalized_step}"


def workstream_key_for_task_step(
    role: StudyRole | str,
    *,
    step_key: str,
    uses_subset_path: bool = False,
) -> str:
    normalized_role = _coerce_role(role)
    normalized_step = _normalize_step_key(step_key)
    if normalized_step == "task_started":
        normalized_step = "manual_chart_review" if normalized_role == StudyRole.A else "plan"
    if normalized_role == StudyRole.A:
        if normalized_step in {"manual_chart_review", "initial_plan", "chat_ehr_chart_review"}:
            return "anes_a_workflow"
        if normalized_step in {"updated_plan", "utility_questionnaire"}:
            return "anes_a_eval"
        if normalized_step == "submitted":
            return "anes_a_eval" if uses_subset_path else "anes_a_workflow"
        raise DomainInvariantError(f"Unsupported Anes-A workflow step: {step_key}")
    return {
        StudyRole.B: "anes_b_eval",
        StudyRole.C: "anes_c_eval",
        StudyRole.D: "anes_d_eval",
    }[normalized_role]


def case_display_name(session: Session, *, case: Case) -> str:
    first_initial = (case.patient_first_name[:1] or "?").upper()
    last_initial = (case.patient_last_name[:1] or "?").upper()
    specialty = case.surgical_specialty.strip() or "Unknown specialty"
    return f"{first_initial}{last_initial} · {case.procedure_date.isoformat()} · {specialty}"


def case_identity_fields(session: Session, *, case: Case) -> CaseIdentityFields:
    return CaseIdentityFields(
        case_id=case_public_id(case),
        case_display_name=case_display_name(session, case=case),
    )


def task_identity_fields(
    session: Session,
    *,
    case: Case,
    task: Task,
) -> TaskIdentityFields:
    case_root = require_case_public_root(case)
    case_fields = case_identity_fields(session, case=case)
    return TaskIdentityFields(
        case_id=case_fields["case_id"],
        case_display_name=case_fields["case_display_name"],
        task_id=task_public_id(task, case_root=case_root),
        workstream_id=workstream_public_id_for_task(task, case=case, session=session),
        workflow_step_id=workflow_step_public_id_for_task(task, case=case, session=session),
    )


def persist_case_with_public_root(session: Session, *, case: Case) -> Case:
    session.add(case)
    session.flush()
    if case.public_id_root is None:
        session.refresh(case, attribute_names=["public_id_root"])
    require_case_public_root(case)
    return case


def resolve_case_by_public_id(session: Session, public_case_id: str) -> Case | None:
    try:
        root, suffix = parse_public_id(public_case_id)
    except ValueError:
        return None
    if suffix != CASE_SUFFIX:
        return None
    return session.exec(select(Case).where(Case.public_id_root == root)).first()


def resolve_task_by_public_id(session: Session, public_task_id: str) -> Task | None:
    try:
        root, suffix = parse_public_id(public_task_id)
    except ValueError:
        return None
    role = ROLE_BY_TASK_SUFFIX.get(suffix)
    if role is None:
        return None
    case = session.exec(select(Case).where(Case.public_id_root == root)).first()
    if case is None:
        return None
    return session.exec(select(Task).where(Task.case_id == case.id, Task.role == role)).first()


def public_task_id_matches_role(public_task_id: str, role: StudyRole | str) -> bool:
    try:
        _, suffix = parse_public_id(public_task_id)
    except ValueError:
        return False
    return suffix == TASK_SUFFIX_BY_ROLE[_coerce_role(role)]


def workstream_public_id_for_task(
    task: Task,
    *,
    case: Case,
    session: Session | None = None,
    task_step: TaskStep | str | None = None,
) -> str:
    root = require_case_public_root(case)
    current_step = task_step_for_task_read(session, task=task, task_step=task_step)
    return workstream_public_id_from_root(
        root,
        key=workstream_key_for_task_step(
            task.role,
            step_key=str(current_step),
            uses_subset_path=case.subset_selected is True,
        ),
    )


def workflow_step_public_id_for_task(
    task: Task,
    *,
    case: Case,
    session: Session | None = None,
    task_step: TaskStep | str | None = None,
) -> str:
    root = require_case_public_root(case)
    current_step = task_step_for_task_read(session, task=task, task_step=task_step)
    return workflow_step_public_id_from_root(
        root,
        key=workflow_step_key_for_task_step(task.role, str(current_step)),
    )
