"""Devtools helpers for seeding demo blocks, cases, tasks, and assignments."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlmodel import Session, select
from study_app.config import Settings
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    Case,
    CaseStatus,
    RaterService,
    ReviewerAssignmentConcern,
    ReviewerEligibilityStatus,
    StudyBlock,
    StudyRole,
    SubsetDecision,
    Task,
    TaskStatus,
    TaskStep,
    User,
)
from study_app.services.assignment_exposure import (
    add_case_participant,
    ensure_case_creator_participant,
    escalate_stale_assignment_concerns,
)
from study_app.services.block_timing import reviewer_task_due_at
from study_app.services.devtools_core import (
    anes_a_plan_text,
    chat_payload,
    efficiency_payload,
    make_case,
    manual_payload,
    materialize_seed_task_ownership,
    reviewer_plan_text,
    upsert_assignment,
    upsert_task,
    upsert_task_draft,
    upsert_task_final,
    utility_payload,
)
from study_app.services.public_ids import case_public_id
from study_app.services.runtime_settings import get_or_create_runtime_settings
from study_app.services.selection import (
    _default_total_study_specialties,
    compute_subset_decision,
    reconcile_case_subset_decision,
    subset_selection_weights_from_settings,
)
from study_app.services.workflow_common import sync_case_state
from study_app.specialties import (
    CARDIOTHORACIC_VASCULAR_SURGERY,
    CUTANEOUS_RECONSTRUCTIVE_SURGERY,
    GENERAL_SURGERY,
    HEAD_NECK_SURGERY,
    NEUROSURGERY,
    ORTHOPEDIC_SURGERY_PODIATRY,
    PROCEDURAL_SERVICES_NORA,
    UROLOGIC_GYNECOLOGIC_SURGERY,
)
from study_app.sqltypes import sql_attr

DEMO_RATER_KEYS: tuple[str, ...] = (
    "rater_a",
    "rater_b",
    "rater_c",
    "rater_d",
    "rater_e",
    "rater_f",
    "rater_g",
    "rater_h",
    "rater_i",
    "rater_j",
    "dual",
)
TARGET_CASES_PER_RATER_PER_BLOCK = 3
TARGET_READY_CASES_PER_RATER_IN_PHASE_1 = 2
TARGET_ACTIVE_CASES_PER_RATER_IN_PHASE_1 = 1
PROCEDURE_CATALOG: tuple[tuple[str, str], ...] = (
    (GENERAL_SURGERY, "Laparoscopic Cholecystectomy"),
    (GENERAL_SURGERY, "Robotic Low Anterior Resection"),
    (ORTHOPEDIC_SURGERY_PODIATRY, "Total Knee Arthroplasty"),
    (ORTHOPEDIC_SURGERY_PODIATRY, "Open Reduction Internal Fixation"),
    (NEUROSURGERY, "Posterior Cervical Fusion"),
    (NEUROSURGERY, "Endoscopic Transsphenoidal Resection"),
    (CARDIOTHORACIC_VASCULAR_SURGERY, "Video-Assisted Thoracoscopic Lobectomy"),
    (CARDIOTHORACIC_VASCULAR_SURGERY, "TEVAR"),
    (UROLOGIC_GYNECOLOGIC_SURGERY, "Robotic Prostatectomy"),
    (UROLOGIC_GYNECOLOGIC_SURGERY, "Robotic Hysterectomy"),
    (HEAD_NECK_SURGERY, "Parathyroidectomy"),
    (HEAD_NECK_SURGERY, "Cochlear Implant"),
    (CUTANEOUS_RECONSTRUCTIVE_SURGERY, "Microvascular Free Flap Reconstruction"),
    (CUTANEOUS_RECONSTRUCTIVE_SURGERY, "Complex Scar Revision"),
    (PROCEDURAL_SERVICES_NORA, "ERCP"),
    (PROCEDURAL_SERVICES_NORA, "Mechanical Thrombectomy"),
)


def _demo_rater_keys(users: dict[str, User]) -> tuple[str, ...]:
    return tuple(key for key in DEMO_RATER_KEYS if key in users)


def _seed_case_created_at(*timestamps: datetime | None) -> datetime | None:
    anchors = [timestamp for timestamp in timestamps if timestamp is not None]
    if not anchors:
        return None
    return min(anchors) - timedelta(minutes=5)


def _owner_stats(
    session: Session,
    *,
    block: StudyBlock,
    users: dict[str, User],
) -> dict[str, dict[str, int]]:
    owner_by_user_id = {user.id: key for key, user in users.items()}
    stats = {
        key: {"total": 0, "subset": 0, "ready": 0, "active": 0} for key in _demo_rater_keys(users)
    }
    cases = list(session.exec(select(Case).where(Case.block_id == block.id)).all())
    case_ids = [case.id for case in cases]
    tasks_by_case_id: dict[UUID, Task] = {}
    if case_ids:
        tasks_by_case_id = {
            task.case_id: task
            for task in session.exec(
                select(Task).where(
                    sql_attr(Task.case_id).in_(case_ids),
                    Task.role == StudyRole.A,
                )
            ).all()
        }
    for case in cases:
        owner_key = owner_by_user_id.get(case.anes_a_user_id)
        if owner_key is None or owner_key not in stats:
            continue
        stats[owner_key]["total"] += 1
        if case.subset_selected:
            stats[owner_key]["subset"] += 1
        a_task = tasks_by_case_id.get(case.id)
        if a_task is not None and a_task.status == TaskStatus.TASK_LOCKED:
            stats[owner_key]["ready"] += 1
        else:
            stats[owner_key]["active"] += 1
    return stats


def _procedure_case_spec(seed_index: int) -> tuple[str, str]:
    return PROCEDURE_CATALOG[seed_index % len(PROCEDURE_CATALOG)]


def _block_case_datetime(
    block: StudyBlock,
    *,
    owner_index: int,
    slot_index: int,
) -> datetime:
    block_day_count = max(round((block.end_at - block.start_at).total_seconds() / 86_400), 1)
    candidate = block.start_at + timedelta(
        days=(owner_index * 2 + slot_index) % block_day_count,
        hours=7 + ((owner_index + slot_index) % 6) * 2,
        minutes=(owner_index * 11 + slot_index * 17) % 60,
    )
    latest = block.end_at - timedelta(hours=1)
    return candidate if candidate < latest else latest


def _published_at_for_block(block: StudyBlock) -> datetime:
    return block.end_at + timedelta(hours=8)


def _select_reviewer_key(
    reviewer_keys: tuple[str, ...],
    *,
    start_index: int,
    excluded_keys: set[str],
) -> str:
    for offset in range(len(reviewer_keys)):
        reviewer_key = reviewer_keys[(start_index + offset) % len(reviewer_keys)]
        if reviewer_key not in excluded_keys:
            return reviewer_key
    raise ValueError("No eligible reviewer available for seeded assignment.")


def _seed_in_progress_anes_a_case(
    session: Session,
    *,
    seed_label: str,
    block: StudyBlock,
    anes_a_user: User,
    patient_mrn: str,
    procedure_at: datetime,
    specialty: str,
    procedure_name: str,
    task_step: TaskStep | str,
    prefix: str,
    raw_elapsed_seconds: int,
) -> Case:
    task_step = TaskStep(task_step)
    raw_chat, structured_chat = chat_payload(
        prefix,
        procedure_name=procedure_name,
        specialty=specialty,
    )
    manual_chart_review = manual_payload(
        prefix,
        procedure_name=procedure_name,
        specialty=specialty,
    )
    opened_at = procedure_at - timedelta(hours=1)
    created_at = _seed_case_created_at(opened_at)
    case, _ = make_case(
        session,
        seed_label=seed_label,
        block=block,
        anes_a_user_id=anes_a_user.id,
        rater_service=RaterService.OR,
        patient_mrn=patient_mrn,
        procedure_at=procedure_at,
        specialty=specialty,
        procedure_name=procedure_name,
        status=CaseStatus.CASE_PHASE_1_ACTIVE,
        subset_selected=None,
        subset_locked_at=None,
        created_at=created_at,
        index_accrued_at=created_at,
        manual_chart_review_json=manual_chart_review,
        chat_ehr_chart_review_raw_text=raw_chat,
        chat_ehr_chart_review_structured_json=structured_chat,
    )
    ensure_case_creator_participant(
        session,
        case=case,
        actor_user_id=anes_a_user.id,
    )
    manual_chart_review_completed_at = (
        opened_at + timedelta(minutes=10)
        if task_step in (TaskStep.INITIAL_PLAN, TaskStep.CHAT_EHR_CHART_REVIEW)
        else None
    )
    initial_plan_completed_at = (
        opened_at + timedelta(minutes=20) if task_step == TaskStep.CHAT_EHR_CHART_REVIEW else None
    )
    a_task = upsert_task(
        session,
        case_id=case.id,
        role=StudyRole.A,
        assignee_user_id=anes_a_user.id,
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=task_step,
        due_at=block.end_at,
        opened_at=opened_at,
        started_at=opened_at,
        manual_chart_review_completed_at=manual_chart_review_completed_at,
        initial_plan_completed_at=initial_plan_completed_at,
        draft_version=1,
        raw_elapsed_seconds=raw_elapsed_seconds,
        system_active_seconds=max(raw_elapsed_seconds - 60, 0),
        adjusted_active_seconds=max(raw_elapsed_seconds - 90, 0),
    )
    materialize_seed_task_ownership(
        session,
        task=a_task,
        decided_by_user_id=anes_a_user.id,
        decided_at=opened_at,
    )
    upsert_task_draft(
        session,
        task_id=a_task.id,
        draft_version=1,
        base_final_version=0,
        plan_text=anes_a_plan_text(prefix, procedure_name=procedure_name, final=False),
        form_json={
            "manual_chart_review": manual_chart_review,
            "chat_ehr_chart_review": structured_chat,
        },
        questionnaire_json=utility_payload(
            prefix,
            partial=True,
            procedure_name=procedure_name,
            specialty=specialty,
        ),
        editor_user_id=anes_a_user.id,
    )
    sync_case_state(session, case=case)
    return case


def _seed_bulk_phase_1_active_cases(
    session: Session,
    *,
    block: StudyBlock,
    users: dict[str, User],
    sequence_start: int,
) -> None:
    stats = _owner_stats(session, block=block, users=users)
    next_sequence = sequence_start
    for owner_index, owner_key in enumerate(_demo_rater_keys(users)):
        owner = users[owner_key]
        while stats[owner_key]["ready"] < TARGET_READY_CASES_PER_RATER_IN_PHASE_1:
            specialty, procedure_name = _procedure_case_spec(next_sequence)
            subset_selected = stats[owner_key]["subset"] < 1
            case = _seed_locked_anes_a_case(
                session,
                seed_label=f"DEMO-OPEN-{next_sequence:03d}",
                block=block,
                anes_a_user=owner,
                patient_mrn=f"DEMO-OPEN{next_sequence:04d}",
                procedure_at=_block_case_datetime(
                    block,
                    owner_index=owner_index,
                    slot_index=stats[owner_key]["total"],
                ),
                specialty=specialty,
                procedure_name=procedure_name,
                status=CaseStatus.CASE_PHASE_1_READY,
                subset_selected=subset_selected,
                subset_locked_at=block.start_at + timedelta(days=1, hours=owner_index),
                prefix=f"Phase 1 Active {owner.display_name}",
                raw_elapsed_seconds=1200 + next_sequence,
            )
            sync_case_state(session, case=case)
            stats[owner_key]["total"] += 1
            stats[owner_key]["ready"] += 1
            if case.subset_selected:
                stats[owner_key]["subset"] += 1
            next_sequence += 1
        while (
            stats[owner_key]["active"] < TARGET_ACTIVE_CASES_PER_RATER_IN_PHASE_1
            or stats[owner_key]["total"] < TARGET_CASES_PER_RATER_PER_BLOCK
        ):
            specialty, procedure_name = _procedure_case_spec(next_sequence)
            _seed_in_progress_anes_a_case(
                session,
                seed_label=f"DEMO-OPEN-{next_sequence:03d}",
                block=block,
                anes_a_user=owner,
                patient_mrn=f"DEMO-OPEN{next_sequence:04d}",
                procedure_at=_block_case_datetime(
                    block,
                    owner_index=owner_index,
                    slot_index=stats[owner_key]["total"],
                ),
                specialty=specialty,
                procedure_name=procedure_name,
                task_step=(
                    TaskStep.CHAT_EHR_CHART_REVIEW if owner_index % 2 else TaskStep.INITIAL_PLAN
                ),
                prefix=f"Phase 1 Active Pending {owner.display_name}",
                raw_elapsed_seconds=540 + next_sequence,
            )
            stats[owner_key]["total"] += 1
            stats[owner_key]["active"] += 1
            next_sequence += 1


def _seed_bulk_phase_2_queue_cases(
    session: Session,
    *,
    block: StudyBlock,
    users: dict[str, User],
    sequence_start: int,
) -> None:
    stats = _owner_stats(session, block=block, users=users)
    next_sequence = sequence_start
    for owner_index, owner_key in enumerate(_demo_rater_keys(users)):
        owner = users[owner_key]
        while stats[owner_key]["total"] < TARGET_CASES_PER_RATER_PER_BLOCK:
            specialty, procedure_name = _procedure_case_spec(next_sequence)
            subset_selected = stats[owner_key]["subset"] < 1
            case = _seed_locked_anes_a_case(
                session,
                seed_label=f"DEMO-CLS-{next_sequence:03d}",
                block=block,
                anes_a_user=owner,
                patient_mrn=f"DEMO-CLS{next_sequence:04d}",
                procedure_at=_block_case_datetime(
                    block,
                    owner_index=owner_index,
                    slot_index=stats[owner_key]["total"],
                ),
                specialty=specialty,
                procedure_name=procedure_name,
                status=CaseStatus.CASE_PHASE_1_READY,
                subset_selected=subset_selected,
                subset_locked_at=block.end_at - timedelta(days=1, hours=owner_index),
                prefix=f"Phase 2 Queue {owner.display_name}",
                raw_elapsed_seconds=1180 + next_sequence,
            )
            sync_case_state(session, case=case)
            stats[owner_key]["total"] += 1
            stats[owner_key]["ready"] += 1
            if case.subset_selected:
                stats[owner_key]["subset"] += 1
            next_sequence += 1


def _seed_bulk_complete_cases(
    session: Session,
    *,
    block: StudyBlock,
    users: dict[str, User],
    sequence_start: int,
) -> None:
    stats = _owner_stats(session, block=block, users=users)
    reviewer_keys = _demo_rater_keys(users)
    next_sequence = sequence_start
    for owner_index, owner_key in enumerate(reviewer_keys):
        owner = users[owner_key]
        while stats[owner_key]["total"] < TARGET_CASES_PER_RATER_PER_BLOCK:
            specialty, procedure_name = _procedure_case_spec(next_sequence)
            subset_selected = stats[owner_key]["subset"] < 1
            procedure_at = _block_case_datetime(
                block,
                owner_index=owner_index,
                slot_index=stats[owner_key]["total"],
            )
            case = _seed_locked_anes_a_case(
                session,
                seed_label=f"DEMO-DONE-{next_sequence:03d}",
                block=block,
                anes_a_user=owner,
                patient_mrn=f"DEMO-DONE{next_sequence:04d}",
                procedure_at=procedure_at,
                specialty=specialty,
                procedure_name=procedure_name,
                status=CaseStatus.CASE_PHASE_1_READY,
                subset_selected=subset_selected,
                subset_locked_at=procedure_at - timedelta(minutes=20),
                prefix=f"Complete Block {owner.display_name}",
                raw_elapsed_seconds=1320 + next_sequence,
            )
            published_at = _published_at_for_block(block)
            b_key = _select_reviewer_key(
                reviewer_keys,
                start_index=owner_index + next_sequence,
                excluded_keys={owner_key},
            )
            _seed_assignment_task(
                session,
                case=case,
                role=StudyRole.B,
                assignee=users[b_key],
                decided_by=users["admin"],
                status=TaskStatus.TASK_LOCKED,
                task_step=TaskStep.SUBMITTED,
                opened_at=published_at + timedelta(hours=2),
                due_at=reviewer_task_due_at(published_at),
                plan_text=reviewer_plan_text(
                    f"{case_public_id(case)} Anes-B",
                    procedure_name=case.procedure_name,
                    role=StudyRole.B,
                ),
                questionnaire_json=utility_payload(
                    f"{case_public_id(case)} Anes-B",
                    procedure_name=case.procedure_name,
                    specialty=case.surgical_specialty,
                ),
                published_at=published_at,
                final_version=1,
                submitted_at=published_at + timedelta(hours=20),
                locked_at=published_at + timedelta(hours=20),
                questionnaire_started_at=published_at + timedelta(hours=18),
                plan_completed_at=published_at + timedelta(hours=16),
                raw_elapsed_seconds=780,
            )
            if case.subset_selected:
                c_key = _select_reviewer_key(
                    reviewer_keys,
                    start_index=owner_index + next_sequence + 3,
                    excluded_keys={owner_key, b_key},
                )
                d_key = _select_reviewer_key(
                    reviewer_keys,
                    start_index=owner_index + next_sequence + 6,
                    excluded_keys={owner_key, b_key, c_key},
                )
                _seed_assignment_task(
                    session,
                    case=case,
                    role=StudyRole.C,
                    assignee=users[c_key],
                    decided_by=users["admin"],
                    status=TaskStatus.TASK_LOCKED,
                    task_step=TaskStep.SUBMITTED,
                    opened_at=published_at + timedelta(hours=3),
                    due_at=reviewer_task_due_at(published_at),
                    plan_text=reviewer_plan_text(
                        f"{case_public_id(case)} Anes-C",
                        procedure_name=case.procedure_name,
                        role=StudyRole.C,
                    ),
                    questionnaire_json=utility_payload(
                        f"{case_public_id(case)} Anes-C",
                        procedure_name=case.procedure_name,
                        specialty=case.surgical_specialty,
                    ),
                    published_at=published_at,
                    final_version=1,
                    submitted_at=published_at + timedelta(hours=21),
                    locked_at=published_at + timedelta(hours=21),
                    questionnaire_started_at=published_at + timedelta(hours=18, minutes=30),
                    plan_completed_at=published_at + timedelta(hours=16, minutes=30),
                    raw_elapsed_seconds=760,
                )
                _seed_assignment_task(
                    session,
                    case=case,
                    role=StudyRole.D,
                    assignee=users[d_key],
                    decided_by=users["admin"],
                    status=TaskStatus.TASK_LOCKED,
                    task_step=TaskStep.SUBMITTED,
                    opened_at=published_at + timedelta(hours=4),
                    due_at=reviewer_task_due_at(published_at),
                    plan_text=reviewer_plan_text(
                        f"{case_public_id(case)} Anes-D",
                        procedure_name=case.procedure_name,
                        role=StudyRole.D,
                    ),
                    questionnaire_json=efficiency_payload(
                        f"{case_public_id(case)} Anes-D",
                        procedure_name=case.procedure_name,
                    ),
                    published_at=published_at,
                    final_version=1,
                    submitted_at=published_at + timedelta(hours=22),
                    locked_at=published_at + timedelta(hours=22),
                    questionnaire_started_at=published_at + timedelta(hours=19),
                    plan_completed_at=published_at + timedelta(hours=17),
                    raw_elapsed_seconds=740,
                )
            sync_case_state(session, case=case)
            stats[owner_key]["total"] += 1
            stats[owner_key]["ready"] += 1
            if case.subset_selected:
                stats[owner_key]["subset"] += 1
            next_sequence += 1


def _seed_bulk_phase_2_active_cases(
    session: Session,
    *,
    block: StudyBlock,
    users: dict[str, User],
    sequence_start: int,
) -> None:
    stats = _owner_stats(session, block=block, users=users)
    reviewer_keys = _demo_rater_keys(users)
    now = datetime.now(UTC)
    next_sequence = sequence_start
    for owner_index, owner_key in enumerate(reviewer_keys):
        owner = users[owner_key]
        while stats[owner_key]["total"] < TARGET_CASES_PER_RATER_PER_BLOCK:
            specialty, procedure_name = _procedure_case_spec(next_sequence)
            subset_selected = stats[owner_key]["subset"] < 1
            procedure_at = _block_case_datetime(
                block,
                owner_index=owner_index,
                slot_index=stats[owner_key]["total"],
            )
            case = _seed_locked_anes_a_case(
                session,
                seed_label=f"DEMO-PUB-{next_sequence:03d}",
                block=block,
                anes_a_user=owner,
                patient_mrn=f"DEMO-PUB{next_sequence:04d}",
                procedure_at=procedure_at,
                specialty=specialty,
                procedure_name=procedure_name,
                status=CaseStatus.CASE_PHASE_1_READY,
                subset_selected=subset_selected,
                subset_locked_at=procedure_at - timedelta(minutes=20),
                prefix=f"Phase 2 Active {owner.display_name}",
                raw_elapsed_seconds=1260 + next_sequence,
            )
            published_at = block.end_at + timedelta(hours=8)
            b_key = _select_reviewer_key(
                reviewer_keys,
                start_index=owner_index + next_sequence,
                excluded_keys={owner_key},
            )
            case_pattern = next_sequence % 6
            b_status = (
                TaskStatus.TASK_LOCKED
                if case_pattern in {0, 1}
                else TaskStatus.TASK_ASSIGNED
                if case_pattern == 2
                else TaskStatus.TASK_IN_PROGRESS
                if case_pattern == 3
                else TaskStatus.TASK_OVERDUE_WARNING
                if case_pattern == 4
                else TaskStatus.TASK_OVERDUE_ESCALATED
            )
            b_due_at = (
                reviewer_task_due_at(published_at)
                if b_status
                in {
                    TaskStatus.TASK_LOCKED,
                    TaskStatus.TASK_ASSIGNED,
                    TaskStatus.TASK_IN_PROGRESS,
                }
                else now - timedelta(days=1)
                if b_status == TaskStatus.TASK_OVERDUE_WARNING
                else now - timedelta(days=3)
            )
            b_opened_at = (
                published_at + timedelta(hours=2)
                if b_status
                in {
                    TaskStatus.TASK_LOCKED,
                    TaskStatus.TASK_ASSIGNED,
                    TaskStatus.TASK_IN_PROGRESS,
                }
                else published_at + timedelta(hours=1)
            )
            _seed_assignment_task(
                session,
                case=case,
                role=StudyRole.B,
                assignee=users[b_key],
                decided_by=users["admin"],
                status=b_status,
                task_step=(
                    TaskStep.SUBMITTED if b_status == TaskStatus.TASK_LOCKED else TaskStep.PLAN
                ),
                opened_at=b_opened_at,
                due_at=b_due_at,
                plan_text=reviewer_plan_text(
                    f"{case_public_id(case)} Anes-B",
                    procedure_name=case.procedure_name,
                    role=StudyRole.B,
                    final=b_status == TaskStatus.TASK_LOCKED,
                ),
                questionnaire_json=utility_payload(
                    f"{case_public_id(case)} Anes-B",
                    procedure_name=case.procedure_name,
                    specialty=case.surgical_specialty,
                ),
                published_at=published_at,
                final_version=1 if b_status == TaskStatus.TASK_LOCKED else 0,
                submitted_at=published_at + timedelta(days=1)
                if b_status == TaskStatus.TASK_LOCKED
                else None,
                locked_at=published_at + timedelta(days=1)
                if b_status == TaskStatus.TASK_LOCKED
                else None,
                questionnaire_started_at=published_at + timedelta(hours=18)
                if b_status == TaskStatus.TASK_LOCKED
                else None,
                plan_completed_at=published_at + timedelta(hours=16)
                if b_status == TaskStatus.TASK_LOCKED
                else published_at + timedelta(hours=6)
                if b_status
                in {
                    TaskStatus.TASK_IN_PROGRESS,
                    TaskStatus.TASK_OVERDUE_WARNING,
                    TaskStatus.TASK_OVERDUE_ESCALATED,
                }
                else None,
                raw_elapsed_seconds=720,
            )
            if case.subset_selected:
                c_key = _select_reviewer_key(
                    reviewer_keys,
                    start_index=owner_index + next_sequence + 3,
                    excluded_keys={owner_key, b_key},
                )
                d_key = _select_reviewer_key(
                    reviewer_keys,
                    start_index=owner_index + next_sequence + 6,
                    excluded_keys={owner_key, b_key, c_key},
                )
                c_status = (
                    TaskStatus.TASK_LOCKED
                    if case_pattern in {0, 4}
                    else TaskStatus.TASK_IN_PROGRESS
                    if case_pattern in {1, 5}
                    else TaskStatus.TASK_ASSIGNED
                )
                d_status = (
                    TaskStatus.TASK_LOCKED
                    if case_pattern in {0, 3}
                    else TaskStatus.TASK_ASSIGNED
                    if case_pattern in {1, 4}
                    else TaskStatus.TASK_IN_PROGRESS
                )
                _seed_assignment_task(
                    session,
                    case=case,
                    role=StudyRole.C,
                    assignee=users[c_key],
                    decided_by=users["admin"],
                    status=c_status,
                    task_step=(
                        TaskStep.SUBMITTED if c_status == TaskStatus.TASK_LOCKED else TaskStep.PLAN
                    ),
                    opened_at=published_at + timedelta(hours=3),
                    due_at=reviewer_task_due_at(published_at)
                    if c_status != TaskStatus.TASK_IN_PROGRESS
                    else now + timedelta(days=2),
                    plan_text=reviewer_plan_text(
                        f"{case_public_id(case)} Anes-C",
                        procedure_name=case.procedure_name,
                        role=StudyRole.C,
                        final=c_status == TaskStatus.TASK_LOCKED,
                    ),
                    questionnaire_json=utility_payload(
                        f"{case_public_id(case)} Anes-C",
                        procedure_name=case.procedure_name,
                        specialty=case.surgical_specialty,
                    ),
                    published_at=published_at,
                    final_version=1 if c_status == TaskStatus.TASK_LOCKED else 0,
                    submitted_at=published_at + timedelta(days=1, hours=1)
                    if c_status == TaskStatus.TASK_LOCKED
                    else None,
                    locked_at=published_at + timedelta(days=1, hours=1)
                    if c_status == TaskStatus.TASK_LOCKED
                    else None,
                    questionnaire_started_at=published_at + timedelta(hours=20)
                    if c_status == TaskStatus.TASK_LOCKED
                    else None,
                    plan_completed_at=published_at + timedelta(hours=17)
                    if c_status == TaskStatus.TASK_LOCKED
                    else published_at + timedelta(hours=7)
                    if c_status == TaskStatus.TASK_IN_PROGRESS
                    else None,
                    raw_elapsed_seconds=680,
                )
                _seed_assignment_task(
                    session,
                    case=case,
                    role=StudyRole.D,
                    assignee=users[d_key],
                    decided_by=users["admin"],
                    status=d_status,
                    task_step=(
                        TaskStep.SUBMITTED if d_status == TaskStatus.TASK_LOCKED else TaskStep.PLAN
                    ),
                    opened_at=published_at + timedelta(hours=4),
                    due_at=reviewer_task_due_at(published_at)
                    if d_status != TaskStatus.TASK_IN_PROGRESS
                    else now + timedelta(days=3),
                    plan_text=reviewer_plan_text(
                        f"{case_public_id(case)} Anes-D",
                        procedure_name=case.procedure_name,
                        role=StudyRole.D,
                        final=d_status == TaskStatus.TASK_LOCKED,
                    ),
                    questionnaire_json=efficiency_payload(
                        f"{case_public_id(case)} Anes-D",
                        procedure_name=case.procedure_name,
                    ),
                    published_at=published_at,
                    final_version=1 if d_status == TaskStatus.TASK_LOCKED else 0,
                    submitted_at=published_at + timedelta(days=1, hours=2)
                    if d_status == TaskStatus.TASK_LOCKED
                    else None,
                    locked_at=published_at + timedelta(days=1, hours=2)
                    if d_status == TaskStatus.TASK_LOCKED
                    else None,
                    questionnaire_started_at=published_at + timedelta(hours=21)
                    if d_status == TaskStatus.TASK_LOCKED
                    else None,
                    plan_completed_at=published_at + timedelta(hours=18)
                    if d_status == TaskStatus.TASK_LOCKED
                    else published_at + timedelta(hours=8)
                    if d_status == TaskStatus.TASK_IN_PROGRESS
                    else None,
                    raw_elapsed_seconds=700,
                )
            sync_case_state(session, case=case)
            stats[owner_key]["total"] += 1
            stats[owner_key]["ready"] += 1
            if case.subset_selected:
                stats[owner_key]["subset"] += 1
            next_sequence += 1


def _mark_assignment_attested_eligible(
    session: Session,
    *,
    case_id: UUID,
    role: StudyRole,
    reviewer: User,
    recorded_at: datetime,
) -> None:
    assignment = session.exec(
        select(AssignmentDecision).where(
            AssignmentDecision.case_id == case_id,
            AssignmentDecision.role == role,
            sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
        )
    ).first()
    if assignment is None:
        return
    assignment.reviewer_eligibility_status = ReviewerEligibilityStatus.ATTESTED_ELIGIBLE
    assignment.reviewer_eligibility_recorded_at = recorded_at
    assignment.reviewer_eligibility_recorded_by_user_id = reviewer.id
    assignment.reviewer_eligibility_note = (
        "Seeded reviewer attestation for reviewer exposure examples."
    )
    session.add(assignment)


def _settings_from_session(session: Session) -> Settings:
    settings = session.info.get("settings")
    return settings if isinstance(settings, Settings) else Settings()


def _seed_subset_decision(
    session: Session,
    *,
    case: Case,
    decided_at: datetime | None,
    selected_tie_hint: bool | None,
) -> bool | None:
    if decided_at is None:
        case.subset_selected = None
        case.subset_locked_at = None
        session.add(case)
        return None

    settings = _settings_from_session(session)
    runtime = get_or_create_runtime_settings(session, settings=settings)
    prior_decisions = list(
        session.exec(
            select(SubsetDecision)
            .where(SubsetDecision.case_id != case.id)
            .where(sql_attr(SubsetDecision.decided_at) <= decided_at)
            .order_by(
                sql_attr(SubsetDecision.decided_at),
                sql_attr(SubsetDecision.created_at),
                sql_attr(SubsetDecision.id),
            )
        ).all()
    )
    prior_case_ids = [decision.case_id for decision in prior_decisions]
    prior_cases_by_id = (
        {
            prior_case.id: prior_case
            for prior_case in session.exec(
                select(Case).where(sql_attr(Case.id).in_(prior_case_ids))
            ).all()
        }
        if prior_case_ids
        else {}
    )
    decision_cohort_cases: list[Case] = []
    selected_case_ids = {
        decision.case_id
        for decision in prior_decisions
        if decision.selected and decision.case_id != case.id
    }
    for decision in prior_decisions:
        prior_case = prior_cases_by_id.get(decision.case_id)
        if prior_case is None:
            continue
        reconcile_case_subset_decision(
            session,
            case=prior_case,
            decision=decision,
            updated_at=decided_at,
        )
        decision_cohort_cases.append(prior_case)

    selected, snapshot = compute_subset_decision(
        decision_cohort_cases=decision_cohort_cases,
        selected_case_ids=selected_case_ids,
        candidate_case=case,
        component_1_goal_cases=runtime.component_1_goal_cases,
        component_4_goal_cases=runtime.component_4_goal_cases,
        total_study_specialties=_default_total_study_specialties(),
        tie_breaker=lambda: bool(selected_tie_hint),
        weights=subset_selection_weights_from_settings(settings),
    )
    decision = SubsetDecision(
        created_at=decided_at,
        updated_at=decided_at,
        case_id=case.id,
        selected=selected,
        algorithm_snapshot_json=snapshot,
        decided_by_user_id=None,
        decided_at=decided_at,
    )
    session.add(decision)
    case.subset_selected = selected
    case.subset_locked_at = decided_at
    case.status = CaseStatus.CASE_PHASE_1_ACTIVE if selected else CaseStatus.CASE_PHASE_1_READY
    case.updated_at = decided_at
    session.add(case)
    session.flush()
    return selected


def _seed_fixed_subset_decision(
    session: Session,
    *,
    case: Case,
    decided_at: datetime,
    selected: bool,
) -> bool:
    decision = session.exec(select(SubsetDecision).where(SubsetDecision.case_id == case.id)).first()
    if decision is None:
        decision = SubsetDecision(
            created_at=decided_at,
            updated_at=decided_at,
            case_id=case.id,
            selected=selected,
            algorithm_snapshot_json={
                "source": "devtools_seed_fixture",
                "selected": selected,
            },
            decided_by_user_id=None,
            decided_at=decided_at,
        )
    else:
        decision.updated_at = decided_at
        decision.selected = selected
        decision.algorithm_snapshot_json = {
            "source": "devtools_seed_fixture",
            "selected": selected,
        }
        decision.decided_at = decided_at
    session.add(decision)
    reconcile_case_subset_decision(
        session,
        case=case,
        decision=decision,
        updated_at=decided_at,
    )
    session.flush()
    return selected


def _seed_locked_anes_a_case(
    session: Session,
    *,
    seed_label: str,
    block: StudyBlock,
    anes_a_user: User,
    patient_mrn: str,
    procedure_at: datetime,
    specialty: str,
    procedure_name: str,
    status: CaseStatus,
    subset_selected: bool | None,
    subset_locked_at: datetime | None,
    prefix: str,
    raw_elapsed_seconds: int,
) -> Case:
    raw_chat, structured_chat = chat_payload(
        prefix,
        procedure_name=procedure_name,
        specialty=specialty,
    )
    manual_chart_review = manual_payload(
        prefix,
        procedure_name=procedure_name,
        specialty=specialty,
    )
    opened_at = procedure_at - timedelta(hours=1)
    created_at = _seed_case_created_at(subset_locked_at, opened_at)
    chat_ehr_chart_review_completed_at = subset_locked_at or (procedure_at - timedelta(minutes=30))
    case, _ = make_case(
        session,
        seed_label=seed_label,
        block=block,
        anes_a_user_id=anes_a_user.id,
        rater_service=RaterService.OR,
        patient_mrn=patient_mrn,
        procedure_at=procedure_at,
        specialty=specialty,
        procedure_name=procedure_name,
        status=status,
        subset_selected=None,
        subset_locked_at=None,
        created_at=created_at,
        index_accrued_at=created_at,
        manual_chart_review_json=manual_chart_review,
        chat_ehr_chart_review_raw_text=raw_chat,
        chat_ehr_chart_review_structured_json=structured_chat,
    )
    ensure_case_creator_participant(
        session,
        case=case,
        actor_user_id=anes_a_user.id,
    )
    computed_subset_selected = _seed_subset_decision(
        session,
        case=case,
        decided_at=subset_locked_at,
        selected_tie_hint=subset_selected,
    )
    updated_plan_completed_at = (
        chat_ehr_chart_review_completed_at + timedelta(minutes=10)
        if computed_subset_selected
        else None
    )
    questionnaire_started_at = (
        updated_plan_completed_at + timedelta(minutes=2)
        if updated_plan_completed_at is not None
        else chat_ehr_chart_review_completed_at
    )
    submitted_at = (
        updated_plan_completed_at + timedelta(minutes=10)
        if updated_plan_completed_at is not None
        else chat_ehr_chart_review_completed_at
    )
    plan_completed_at = (
        updated_plan_completed_at
        if updated_plan_completed_at is not None
        else chat_ehr_chart_review_completed_at - timedelta(minutes=10)
    )
    a_task = upsert_task(
        session,
        case_id=case.id,
        role=StudyRole.A,
        assignee_user_id=anes_a_user.id,
        status=TaskStatus.TASK_LOCKED,
        task_step=TaskStep.SUBMITTED,
        opened_at=opened_at,
        started_at=opened_at,
        manual_chart_review_completed_at=chat_ehr_chart_review_completed_at - timedelta(minutes=20),
        initial_plan_completed_at=chat_ehr_chart_review_completed_at - timedelta(minutes=10),
        chat_ehr_chart_review_completed_at=chat_ehr_chart_review_completed_at,
        updated_plan_completed_at=updated_plan_completed_at,
        questionnaire_started_at=questionnaire_started_at,
        submitted_at=submitted_at,
        locked_at=submitted_at,
        plan_completed_at=plan_completed_at,
        draft_version=1,
        final_version=1,
        raw_elapsed_seconds=raw_elapsed_seconds,
        system_active_seconds=max(raw_elapsed_seconds - 90, 0),
        adjusted_active_seconds=max(raw_elapsed_seconds - 120, 0),
    )
    materialize_seed_task_ownership(
        session,
        task=a_task,
        decided_by_user_id=anes_a_user.id,
        decided_at=opened_at,
    )
    upsert_task_final(
        session,
        task_id=a_task.id,
        final_version=1,
        submitted_by_user_id=anes_a_user.id,
        plan_text=anes_a_plan_text(prefix, procedure_name=procedure_name),
        form_json={
            "manual_chart_review": manual_chart_review,
            "chat_ehr_chart_review": structured_chat,
        },
        questionnaire_json=utility_payload(
            prefix,
            procedure_name=procedure_name,
            specialty=specialty,
        ),
        submitted_at=submitted_at,
    )
    return case


def _seed_assignment_task(
    session: Session,
    *,
    case: Case,
    role: StudyRole,
    assignee: User | None,
    decided_by: User,
    status: TaskStatus,
    task_step: TaskStep | str,
    opened_at: datetime,
    due_at: datetime | None,
    plan_text: str,
    questionnaire_json: dict[str, object],
    published_at: datetime | None = None,
    released_at: datetime | None = None,
    final_version: int = 0,
    submitted_at: datetime | None = None,
    locked_at: datetime | None = None,
    questionnaire_started_at: datetime | None = None,
    plan_completed_at: datetime | None = None,
    draft_version: int = 1,
    replaces_assignment_id: UUID | None = None,
    override_reason: str | None = None,
    raw_elapsed_seconds: int = 600,
) -> tuple[Task, AssignmentDecision | None]:
    task_step = TaskStep(task_step)
    task = upsert_task(
        session,
        case_id=case.id,
        role=role,
        assignee_user_id=assignee.id if assignee is not None else None,
        status=status,
        task_step=task_step,
        due_at=due_at,
        opened_at=opened_at,
        started_at=opened_at,
        plan_completed_at=plan_completed_at,
        questionnaire_started_at=questionnaire_started_at,
        submitted_at=submitted_at,
        locked_at=locked_at,
        draft_version=draft_version if final_version == 0 else max(draft_version, 1),
        final_version=final_version,
        raw_elapsed_seconds=raw_elapsed_seconds,
        system_active_seconds=max(raw_elapsed_seconds - 60, 0),
        adjusted_active_seconds=max(raw_elapsed_seconds - 80, 0),
    )
    assignment: AssignmentDecision | None = None
    if assignee is not None and role != StudyRole.A:
        assignment = upsert_assignment(
            session,
            case_id=case.id,
            role=role,
            assigned_user_id=assignee.id,
            decided_by_user_id=decided_by.id,
            decided_at=published_at or opened_at,
            published_at=published_at,
            released_at=released_at,
            ownership_ended_at=released_at or locked_at or submitted_at,
            ownership_end_reason=(
                AssignmentOwnershipEndReason.RELEASED
                if released_at is not None
                else (
                    AssignmentOwnershipEndReason.LOCKED
                    if locked_at is not None
                    else (
                        AssignmentOwnershipEndReason.SUBMITTED if submitted_at is not None else None
                    )
                )
            ),
            score_json={"seed": raw_elapsed_seconds},
            replaces_assignment_id=replaces_assignment_id,
            override_reason=override_reason,
            task=task,
        )
    if final_version > 0 and assignee is not None:
        upsert_task_final(
            session,
            task_id=task.id,
            final_version=final_version,
            submitted_by_user_id=assignee.id,
            plan_text=plan_text,
            form_json={},
            questionnaire_json=questionnaire_json,
            submitted_at=submitted_at,
            task_work_artifact_id=(
                assignment.task_work_artifact_id if assignment is not None else None
            ),
        )
        return task, assignment
    if assignee is not None:
        upsert_task_draft(
            session,
            task_id=task.id,
            draft_version=max(draft_version, 1),
            base_final_version=0,
            plan_text=plan_text,
            form_json={},
            questionnaire_json=questionnaire_json,
            editor_user_id=assignee.id,
            task_work_artifact_id=(
                assignment.task_work_artifact_id if assignment is not None else None
            ),
        )
    return task, assignment


def seed_phase_1_active_block_cases(
    session: Session,
    *,
    phase_1_active_block: StudyBlock,
    users: dict[str, User],
    include_subset_only: bool,
    extra_density: bool = False,
) -> None:
    now = datetime.now(UTC)
    raw_chat, structured_chat = chat_payload(
        "Demo Open",
        procedure_name="Total Hip Arthroplasty",
        specialty=ORTHOPEDIC_SURGERY_PODIATRY,
    )
    manual_chart_review = manual_payload(
        "Demo Open",
        procedure_name="Total Hip Arthroplasty",
        specialty=ORTHOPEDIC_SURGERY_PODIATRY,
    )
    non_subset_subset_locked_at = now - timedelta(days=1, minutes=20)
    non_subset_opened_at = now - timedelta(days=1, hours=1)
    non_subset_created_at = _seed_case_created_at(
        non_subset_subset_locked_at,
        non_subset_opened_at,
    )

    case_non_subset, _ = make_case(
        session,
        seed_label="DEMO-OPEN-001",
        block=phase_1_active_block,
        anes_a_user_id=users["rater_a"].id,
        rater_service=RaterService.OR,
        patient_mrn="DEMO0001",
        procedure_at=now - timedelta(days=1),
        specialty=ORTHOPEDIC_SURGERY_PODIATRY,
        procedure_name="Total Hip Arthroplasty",
        status=CaseStatus.CASE_PHASE_1_READY,
        subset_selected=None,
        subset_locked_at=None,
        created_at=non_subset_created_at,
        index_accrued_at=non_subset_created_at,
        manual_chart_review_json=manual_chart_review,
        chat_ehr_chart_review_raw_text=raw_chat,
        chat_ehr_chart_review_structured_json=structured_chat,
    )
    ensure_case_creator_participant(
        session,
        case=case_non_subset,
        actor_user_id=users["rater_a"].id,
    )
    _seed_fixed_subset_decision(
        session,
        case=case_non_subset,
        decided_at=non_subset_subset_locked_at,
        selected=False,
    )
    non_subset_task = upsert_task(
        session,
        case_id=case_non_subset.id,
        role=StudyRole.A,
        assignee_user_id=users["rater_a"].id,
        status=TaskStatus.TASK_LOCKED,
        task_step=TaskStep.SUBMITTED,
        opened_at=non_subset_opened_at,
        started_at=non_subset_opened_at,
        manual_chart_review_completed_at=now - timedelta(days=1, minutes=40),
        initial_plan_completed_at=now - timedelta(days=1, minutes=30),
        chat_ehr_chart_review_completed_at=now - timedelta(days=1, minutes=20),
        submitted_at=now - timedelta(days=1, minutes=20),
        locked_at=now - timedelta(days=1, minutes=20),
        plan_completed_at=now - timedelta(days=1, minutes=30),
        draft_version=1,
        final_version=1,
        raw_elapsed_seconds=900,
        system_active_seconds=840,
        adjusted_active_seconds=820,
    )
    materialize_seed_task_ownership(
        session,
        task=non_subset_task,
        decided_by_user_id=users["rater_a"].id,
        decided_at=non_subset_opened_at,
    )
    if include_subset_only:
        return

    subset_chat_raw, subset_chat_structured = chat_payload(
        "Demo Subset Open",
        procedure_name="Mechanical Thrombectomy",
        specialty=PROCEDURAL_SERVICES_NORA,
    )
    subset_manual = manual_payload(
        "Demo Subset Open",
        procedure_name="Mechanical Thrombectomy",
        specialty=PROCEDURAL_SERVICES_NORA,
    )
    subset_locked_at = now - timedelta(hours=3, minutes=30)
    subset_opened_at = now - timedelta(hours=4)
    subset_created_at = _seed_case_created_at(
        subset_locked_at,
        subset_opened_at,
    )
    case_subset, _ = make_case(
        session,
        seed_label="DEMO-OPEN-002",
        block=phase_1_active_block,
        anes_a_user_id=users["rater_b"].id,
        rater_service=RaterService.OR,
        patient_mrn="DEMO0002",
        procedure_at=now - timedelta(hours=4),
        specialty=PROCEDURAL_SERVICES_NORA,
        procedure_name="Mechanical Thrombectomy",
        status=CaseStatus.CASE_PHASE_1_READY,
        subset_selected=None,
        subset_locked_at=None,
        created_at=subset_created_at,
        index_accrued_at=subset_created_at,
        manual_chart_review_json=subset_manual,
        chat_ehr_chart_review_raw_text=subset_chat_raw,
        chat_ehr_chart_review_structured_json=subset_chat_structured,
    )
    ensure_case_creator_participant(
        session,
        case=case_subset,
        actor_user_id=users["rater_b"].id,
    )
    _seed_fixed_subset_decision(
        session,
        case=case_subset,
        decided_at=subset_locked_at,
        selected=True,
    )
    a_task = upsert_task(
        session,
        case_id=case_subset.id,
        role=StudyRole.A,
        assignee_user_id=users["rater_b"].id,
        status=TaskStatus.TASK_LOCKED,
        task_step=TaskStep.SUBMITTED,
        opened_at=subset_opened_at,
        started_at=subset_opened_at,
        manual_chart_review_completed_at=now - timedelta(hours=3, minutes=50),
        initial_plan_completed_at=now - timedelta(hours=3, minutes=40),
        chat_ehr_chart_review_completed_at=subset_locked_at,
        updated_plan_completed_at=now - timedelta(hours=3, minutes=20),
        questionnaire_started_at=now - timedelta(hours=3, minutes=18),
        submitted_at=now - timedelta(hours=3, minutes=10),
        locked_at=now - timedelta(hours=3, minutes=10),
        plan_completed_at=now - timedelta(hours=3, minutes=20),
        draft_version=1,
        final_version=1,
        raw_elapsed_seconds=1200,
        system_active_seconds=1140,
        adjusted_active_seconds=1110,
    )
    materialize_seed_task_ownership(
        session,
        task=a_task,
        decided_by_user_id=users["rater_b"].id,
        decided_at=subset_opened_at,
    )
    upsert_task_final(
        session,
        task_id=a_task.id,
        final_version=1,
        submitted_by_user_id=users["rater_b"].id,
        plan_text=anes_a_plan_text(
            "Demo subset open",
            procedure_name="Mechanical Thrombectomy",
        ),
        form_json={
            "manual_chart_review": subset_manual,
            "chat_ehr_chart_review": subset_chat_structured,
        },
        questionnaire_json=utility_payload(
            "Demo subset open",
            procedure_name="Mechanical Thrombectomy",
            specialty=PROCEDURAL_SERVICES_NORA,
        ),
        submitted_at=now - timedelta(hours=3, minutes=10),
    )
    if not extra_density:
        return

    _seed_locked_anes_a_case(
        session,
        seed_label="DEMO-OPEN-003",
        block=phase_1_active_block,
        anes_a_user=users["dual"],
        patient_mrn="DEMO0003",
        procedure_at=now + timedelta(hours=6),
        specialty=UROLOGIC_GYNECOLOGIC_SURGERY,
        procedure_name="Ureteroscopy",
        status=CaseStatus.CASE_PHASE_1_READY,
        subset_selected=True,
        subset_locked_at=now - timedelta(hours=2),
        prefix="Demo Dense Open 3",
        raw_elapsed_seconds=1320,
    )

    raw_chat, structured_chat = chat_payload(
        "Demo Dense Open 4",
        procedure_name="Video-Assisted Thoracoscopic Lobectomy",
        specialty=CARDIOTHORACIC_VASCULAR_SURGERY,
    )
    manual_chart_review = manual_payload(
        "Demo Dense Open 4",
        procedure_name="Video-Assisted Thoracoscopic Lobectomy",
        specialty=CARDIOTHORACIC_VASCULAR_SURGERY,
    )
    pending_subset_locked_at = now - timedelta(minutes=25)
    pending_opened_at = now - timedelta(minutes=40)
    pending_created_at = _seed_case_created_at(
        pending_subset_locked_at,
        pending_opened_at,
    )
    case_pending, _ = make_case(
        session,
        seed_label="DEMO-OPEN-004",
        block=phase_1_active_block,
        anes_a_user_id=users["rater_c"].id,
        rater_service=RaterService.OR,
        patient_mrn="DEMO0004",
        procedure_at=now + timedelta(days=1, hours=3),
        specialty=CARDIOTHORACIC_VASCULAR_SURGERY,
        procedure_name="Video-Assisted Thoracoscopic Lobectomy",
        status=CaseStatus.CASE_PHASE_1_ACTIVE,
        subset_selected=None,
        subset_locked_at=None,
        created_at=pending_created_at,
        index_accrued_at=pending_created_at,
        manual_chart_review_json=manual_chart_review,
        chat_ehr_chart_review_raw_text=raw_chat,
        chat_ehr_chart_review_structured_json=structured_chat,
    )
    ensure_case_creator_participant(
        session,
        case=case_pending,
        actor_user_id=users["rater_c"].id,
    )
    _seed_fixed_subset_decision(
        session,
        case=case_pending,
        decided_at=pending_subset_locked_at,
        selected=True,
    )
    a_pending = upsert_task(
        session,
        case_id=case_pending.id,
        role=StudyRole.A,
        assignee_user_id=users["rater_c"].id,
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        opened_at=pending_opened_at,
        started_at=pending_opened_at,
        manual_chart_review_completed_at=now - timedelta(minutes=35),
        initial_plan_completed_at=now - timedelta(minutes=30),
        chat_ehr_chart_review_completed_at=pending_subset_locked_at,
        updated_plan_completed_at=now - timedelta(minutes=20),
        questionnaire_started_at=now - timedelta(minutes=10),
        due_at=now + timedelta(days=1),
        draft_version=1,
        raw_elapsed_seconds=480,
        system_active_seconds=430,
        adjusted_active_seconds=410,
    )
    materialize_seed_task_ownership(
        session,
        task=a_pending,
        decided_by_user_id=users["rater_c"].id,
        decided_at=pending_opened_at,
    )
    upsert_task_draft(
        session,
        task_id=a_pending.id,
        draft_version=1,
        base_final_version=0,
        plan_text=anes_a_plan_text(
            "Demo Dense Open 4",
            procedure_name="Video-Assisted Thoracoscopic Lobectomy",
            final=False,
        ),
        form_json={
            "manual_chart_review": manual_chart_review,
            "chat_ehr_chart_review": structured_chat,
        },
        questionnaire_json=utility_payload(
            "Demo Dense Open 4",
            procedure_name="Video-Assisted Thoracoscopic Lobectomy",
            specialty=CARDIOTHORACIC_VASCULAR_SURGERY,
        ),
        editor_user_id=users["rater_c"].id,
    )
    _seed_bulk_phase_1_active_cases(
        session,
        block=phase_1_active_block,
        users=users,
        sequence_start=11,
    )


def seed_phase_2_active_block_cases(
    session: Session,
    *,
    phase_2_active_block: StudyBlock,
    users: dict[str, User],
    extra_density: bool = False,
) -> None:
    now = datetime.now(UTC)
    case_specs = [
        (
            "DEMO-PUB-001",
            users["rater_a"],
            "DEMO1001",
            NEUROSURGERY,
            "Craniotomy",
        ),
        (
            "DEMO-PUB-002",
            users["rater_b"],
            "DEMO1002",
            GENERAL_SURGERY,
            "Cholecystectomy",
        ),
        (
            "DEMO-PUB-003",
            users["rater_c"],
            "DEMO1003",
            HEAD_NECK_SURGERY,
            "Microlaryngoscopy",
        ),
        (
            "DEMO-PUB-004",
            users["dual"],
            "DEMO1004",
            CARDIOTHORACIC_VASCULAR_SURGERY,
            "Open Thoracoabdominal Aortic Repair",
        ),
    ]
    published_cases: list[Case] = []
    for index, (seed_label, anes_a_user, mrn, specialty, procedure_name) in enumerate(
        case_specs, start=1
    ):
        raw_chat, structured_chat = chat_payload(
            f"Published {index}",
            procedure_name=procedure_name,
            specialty=specialty,
        )
        manual_chart_review = manual_payload(
            f"Published {index}",
            procedure_name=procedure_name,
            specialty=specialty,
        )
        published_opened_at = now - timedelta(days=16 + index, hours=1)
        published_created_at = _seed_case_created_at(
            now - timedelta(days=16 + index, minutes=30),
            published_opened_at,
        )
        case, _ = make_case(
            session,
            seed_label=seed_label,
            block=phase_2_active_block,
            anes_a_user_id=anes_a_user.id,
            rater_service=RaterService.OR,
            patient_mrn=mrn,
            procedure_at=now - timedelta(days=16 + index),
            specialty=specialty,
            procedure_name=procedure_name,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
            subset_selected=None,
            subset_locked_at=None,
            created_at=published_created_at,
            index_accrued_at=published_created_at,
            manual_chart_review_json=manual_chart_review,
            chat_ehr_chart_review_raw_text=raw_chat,
            chat_ehr_chart_review_structured_json=structured_chat,
        )
        ensure_case_creator_participant(
            session,
            case=case,
            actor_user_id=anes_a_user.id,
        )
        published_subset_locked_at = now - timedelta(days=16 + index, minutes=30)
        _seed_fixed_subset_decision(
            session,
            case=case,
            decided_at=published_subset_locked_at,
            selected=True,
        )
        a_task = upsert_task(
            session,
            case_id=case.id,
            role=StudyRole.A,
            assignee_user_id=anes_a_user.id,
            status=TaskStatus.TASK_LOCKED,
            task_step=TaskStep.SUBMITTED,
            opened_at=published_opened_at,
            started_at=published_opened_at,
            manual_chart_review_completed_at=now - timedelta(days=16 + index, minutes=50),
            initial_plan_completed_at=now - timedelta(days=16 + index, minutes=40),
            chat_ehr_chart_review_completed_at=now - timedelta(days=16 + index, minutes=30),
            updated_plan_completed_at=now - timedelta(days=16 + index, minutes=20),
            questionnaire_started_at=now - timedelta(days=16 + index, minutes=18),
            submitted_at=now - timedelta(days=16 + index, minutes=10),
            locked_at=now - timedelta(days=16 + index, minutes=10),
            plan_completed_at=now - timedelta(days=16 + index, minutes=20),
            draft_version=1,
            final_version=1,
            raw_elapsed_seconds=1500,
            system_active_seconds=1410,
            adjusted_active_seconds=1380,
        )
        upsert_task_final(
            session,
            task_id=a_task.id,
            final_version=1,
            submitted_by_user_id=anes_a_user.id,
            plan_text=anes_a_plan_text(
                f"Published case {index}",
                procedure_name=procedure_name,
            ),
            form_json={
                "manual_chart_review": manual_chart_review,
                "chat_ehr_chart_review": structured_chat,
            },
            questionnaire_json=utility_payload(
                f"Published case {index}",
                procedure_name=procedure_name,
                specialty=specialty,
            ),
        )
        published_cases.append(case)

    case_in_progress = published_cases[0]
    b_task = upsert_task(
        session,
        case_id=case_in_progress.id,
        role=StudyRole.B,
        assignee_user_id=users["rater_b"].id,
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=TaskStep.PLAN,
        due_at=now + timedelta(days=5),
        opened_at=now - timedelta(hours=2),
        started_at=now - timedelta(hours=2),
        draft_version=1,
        raw_elapsed_seconds=300,
        system_active_seconds=240,
        adjusted_active_seconds=240,
    )
    upsert_assignment(
        session,
        case_id=case_in_progress.id,
        role=StudyRole.B,
        assigned_user_id=users["rater_b"].id,
        decided_by_user_id=users["admin"].id,
        decided_at=now - timedelta(days=8),
        published_at=now - timedelta(days=8),
        score_json={"seed": 1},
        task=b_task,
    )
    upsert_task_draft(
        session,
        task_id=b_task.id,
        draft_version=1,
        base_final_version=0,
        plan_text=reviewer_plan_text(
            "Published dense B draft",
            procedure_name=case_in_progress.procedure_name,
            role=StudyRole.B,
            final=False,
        ),
        form_json={},
        questionnaire_json=utility_payload(
            "Published dense B draft",
            partial=True,
            procedure_name=case_in_progress.procedure_name,
            specialty=case_in_progress.surgical_specialty,
        ),
        editor_user_id=users["rater_b"].id,
    )
    c_task = upsert_task(
        session,
        case_id=case_in_progress.id,
        role=StudyRole.C,
        assignee_user_id=users["dual"].id,
        status=TaskStatus.TASK_OVERDUE_WARNING,
        task_step=TaskStep.PLAN,
        due_at=now - timedelta(days=8),
        opened_at=now - timedelta(days=9),
        started_at=now - timedelta(days=9),
        draft_version=1,
        raw_elapsed_seconds=1800,
        system_active_seconds=1500,
        adjusted_active_seconds=1440,
    )
    upsert_assignment(
        session,
        case_id=case_in_progress.id,
        role=StudyRole.C,
        assigned_user_id=users["dual"].id,
        decided_by_user_id=users["admin"].id,
        decided_at=now - timedelta(days=8),
        published_at=now - timedelta(days=8),
        score_json={"seed": 2},
        task=c_task,
    )
    upsert_task_draft(
        session,
        task_id=c_task.id,
        draft_version=1,
        base_final_version=0,
        plan_text=reviewer_plan_text(
            "Published dense C draft",
            procedure_name=case_in_progress.procedure_name,
            role=StudyRole.C,
            final=False,
        ),
        form_json={},
        questionnaire_json=utility_payload(
            "Published dense C draft",
            procedure_name=case_in_progress.procedure_name,
            specialty=case_in_progress.surgical_specialty,
        ),
        editor_user_id=users["dual"].id,
    )
    d_task = upsert_task(
        session,
        case_id=case_in_progress.id,
        role=StudyRole.D,
        assignee_user_id=users["rater_d"].id,
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=TaskStep.PLAN,
        due_at=now - timedelta(days=8),
        opened_at=now - timedelta(days=10),
        started_at=now - timedelta(days=10),
        draft_version=1,
        raw_elapsed_seconds=1700,
        system_active_seconds=1620,
        adjusted_active_seconds=1600,
    )
    upsert_assignment(
        session,
        case_id=case_in_progress.id,
        role=StudyRole.D,
        assigned_user_id=users["rater_d"].id,
        decided_by_user_id=users["admin"].id,
        decided_at=now - timedelta(days=8),
        published_at=now - timedelta(days=8),
        score_json={"seed": 3},
        task=d_task,
    )
    upsert_task_draft(
        session,
        task_id=d_task.id,
        draft_version=1,
        base_final_version=0,
        plan_text=reviewer_plan_text(
            "Published dense D draft",
            procedure_name=case_in_progress.procedure_name,
            role=StudyRole.D,
            final=False,
        ),
        form_json={},
        questionnaire_json=efficiency_payload(
            "Published D task",
            procedure_name=case_in_progress.procedure_name,
        ),
        editor_user_id=users["rater_d"].id,
    )

    case_reassigned = published_cases[1]
    _reassigned_prior_task, prior_assignment = _seed_assignment_task(
        session,
        case=case_reassigned,
        role=StudyRole.B,
        assignee=users["rater_b"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=TaskStep.PLAN,
        opened_at=now - timedelta(days=12),
        due_at=now - timedelta(days=9),
        plan_text=reviewer_plan_text(
            "Released reviewer B artifact",
            procedure_name=case_reassigned.procedure_name,
            role=StudyRole.B,
            final=False,
        ),
        questionnaire_json=utility_payload(
            "Released reviewer B artifact",
            procedure_name=case_reassigned.procedure_name,
            specialty=case_reassigned.surgical_specialty,
        ),
        published_at=now - timedelta(days=12),
        released_at=now - timedelta(days=10),
        override_reason="seed_release",
        raw_elapsed_seconds=720,
    )
    _seed_assignment_task(
        session,
        case=case_reassigned,
        role=StudyRole.B,
        assignee=users["dual"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        opened_at=now - timedelta(days=9),
        due_at=now + timedelta(days=2),
        plan_text=reviewer_plan_text(
            "Replacement reviewer B draft",
            procedure_name=case_reassigned.procedure_name,
            role=StudyRole.B,
            final=False,
        ),
        questionnaire_json=utility_payload(
            "Replacement reviewer B draft",
            procedure_name=case_reassigned.procedure_name,
            specialty=case_reassigned.surgical_specialty,
        ),
        published_at=now - timedelta(days=9),
        questionnaire_started_at=now - timedelta(days=9, minutes=10),
        plan_completed_at=now - timedelta(days=9, minutes=15),
        replaces_assignment_id=prior_assignment.id if prior_assignment is not None else None,
        raw_elapsed_seconds=600,
    )

    case_resumed = published_cases[2]
    _resumed_prior_task, prior_resumed_assignment = _seed_assignment_task(
        session,
        case=case_resumed,
        role=StudyRole.B,
        assignee=users["rater_b"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=TaskStep.PLAN,
        opened_at=now - timedelta(days=11),
        due_at=now - timedelta(days=8),
        plan_text=reviewer_plan_text(
            "Resumable reviewer B draft",
            procedure_name=case_resumed.procedure_name,
            role=StudyRole.B,
            final=False,
        ),
        questionnaire_json=utility_payload(
            "Resumable reviewer B draft",
            procedure_name=case_resumed.procedure_name,
            specialty=case_resumed.surgical_specialty,
        ),
        published_at=now - timedelta(days=11),
        released_at=now - timedelta(days=10),
        override_reason="seed_release_resume",
        raw_elapsed_seconds=540,
    )
    _seed_assignment_task(
        session,
        case=case_resumed,
        role=StudyRole.B,
        assignee=users["rater_b"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=TaskStep.PLAN,
        opened_at=now - timedelta(days=9),
        due_at=now + timedelta(days=2),
        plan_text=reviewer_plan_text(
            "Resumed reviewer B draft",
            procedure_name=case_resumed.procedure_name,
            role=StudyRole.B,
            final=False,
        ),
        questionnaire_json=utility_payload(
            "Resumed reviewer B draft",
            procedure_name=case_resumed.procedure_name,
            specialty=case_resumed.surgical_specialty,
        ),
        published_at=now - timedelta(days=9),
        replaces_assignment_id=(
            prior_resumed_assignment.id if prior_resumed_assignment is not None else None
        ),
        raw_elapsed_seconds=540,
    )

    case_corrected = published_cases[3]
    corrected_locked_at = now - timedelta(days=13, minutes=10)
    corrected_task = upsert_task(
        session,
        case_id=case_corrected.id,
        role=StudyRole.B,
        assignee_user_id=users["rater_b"].id,
        status=TaskStatus.TASK_LOCKED,
        task_step=TaskStep.SUBMITTED,
        due_at=now - timedelta(days=7),
        opened_at=now - timedelta(days=13),
        started_at=now - timedelta(days=13),
        plan_completed_at=now - timedelta(days=13, minutes=20),
        questionnaire_started_at=now - timedelta(days=13, minutes=15),
        submitted_at=corrected_locked_at,
        locked_at=corrected_locked_at,
        draft_version=1,
        final_version=2,
        raw_elapsed_seconds=1100,
        system_active_seconds=980,
        adjusted_active_seconds=960,
    )
    upsert_assignment(
        session,
        case_id=case_corrected.id,
        role=StudyRole.B,
        assigned_user_id=users["rater_b"].id,
        decided_by_user_id=users["admin"].id,
        decided_at=now - timedelta(days=12),
        published_at=now - timedelta(days=12),
        ownership_ended_at=corrected_locked_at,
        ownership_end_reason=AssignmentOwnershipEndReason.LOCKED,
        score_json={"seed": 6},
        task=corrected_task,
    )
    original_final = upsert_task_final(
        session,
        task_id=corrected_task.id,
        final_version=1,
        submitted_by_user_id=users["rater_b"].id,
        plan_text=reviewer_plan_text(
            "Correction original",
            procedure_name=case_corrected.procedure_name,
            role=StudyRole.B,
        ),
        form_json={},
        questionnaire_json=utility_payload(
            "Correction original",
            procedure_name=case_corrected.procedure_name,
            specialty=case_corrected.surgical_specialty,
        ),
        submitted_at=now - timedelta(days=13, minutes=10),
    )
    upsert_task_final(
        session,
        task_id=corrected_task.id,
        final_version=2,
        supersedes_final_id=original_final.id,
        submitted_by_user_id=users["admin"].id,
        plan_text=reviewer_plan_text(
            "Correction revised",
            procedure_name=case_corrected.procedure_name,
            role=StudyRole.B,
        ),
        form_json={},
        questionnaire_json=utility_payload(
            "Correction revised",
            procedure_name=case_corrected.procedure_name,
            specialty=case_corrected.surgical_specialty,
        ),
        lock_reason="admin_correction",
        submitted_at=now - timedelta(days=13, minutes=10),
    )

    case_pending_concern = _seed_locked_anes_a_case(
        session,
        seed_label="DEMO-PUB-101",
        block=phase_2_active_block,
        anes_a_user=users["dual"],
        patient_mrn="DEMO1101",
        procedure_at=now - timedelta(days=7),
        specialty=ORTHOPEDIC_SURGERY_PODIATRY,
        procedure_name="Open Reduction Internal Fixation",
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
        subset_selected=True,
        subset_locked_at=now - timedelta(days=7, minutes=30),
        prefix="Published Reviewer Exposure Pending",
        raw_elapsed_seconds=1420,
    )
    _seed_assignment_task(
        session,
        case=case_pending_concern,
        role=StudyRole.C,
        assignee=users["rater_c"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=TaskStep.PLAN,
        opened_at=now - timedelta(days=2),
        due_at=now + timedelta(days=2),
        plan_text=reviewer_plan_text(
            "Published reviewer exposure pending",
            procedure_name=case_pending_concern.procedure_name,
            role=StudyRole.C,
            final=False,
        ),
        questionnaire_json=utility_payload(
            "Published reviewer exposure pending",
            procedure_name=case_pending_concern.procedure_name,
            specialty=case_pending_concern.surgical_specialty,
        ),
        published_at=now - timedelta(days=4),
        raw_elapsed_seconds=720,
    )
    _mark_assignment_attested_eligible(
        session,
        case_id=case_pending_concern.id,
        role=StudyRole.C,
        reviewer=users["rater_c"],
        recorded_at=now - timedelta(days=2),
    )
    add_case_participant(
        session,
        case=case_pending_concern,
        participant_user=users["rater_c"],
        actor=users["admin"],
    )

    case_escalated_concern = _seed_locked_anes_a_case(
        session,
        seed_label="DEMO-PUB-102",
        block=phase_2_active_block,
        anes_a_user=users["rater_d"],
        patient_mrn="DEMO1102",
        procedure_at=now - timedelta(days=6),
        specialty=ORTHOPEDIC_SURGERY_PODIATRY,
        procedure_name="Lumbar Fusion",
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
        subset_selected=True,
        subset_locked_at=now - timedelta(days=6, minutes=30),
        prefix="Published Reviewer Exposure Escalated",
        raw_elapsed_seconds=1450,
    )
    _seed_assignment_task(
        session,
        case=case_escalated_concern,
        role=StudyRole.D,
        assignee=users["rater_b"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=TaskStep.PLAN,
        opened_at=now - timedelta(days=3),
        due_at=now + timedelta(days=1),
        plan_text=reviewer_plan_text(
            "Published assignment concern escalated",
            procedure_name=case_escalated_concern.procedure_name,
            role=StudyRole.D,
            final=False,
        ),
        questionnaire_json=efficiency_payload(
            "Published assignment concern escalated",
            procedure_name=case_escalated_concern.procedure_name,
        ),
        published_at=now - timedelta(days=5),
        raw_elapsed_seconds=880,
    )
    _mark_assignment_attested_eligible(
        session,
        case_id=case_escalated_concern.id,
        role=StudyRole.D,
        reviewer=users["rater_b"],
        recorded_at=now - timedelta(days=3),
    )
    add_case_participant(
        session,
        case=case_escalated_concern,
        participant_user=users["rater_b"],
        actor=users["admin"],
    )
    for concern in session.exec(
        select(ReviewerAssignmentConcern).where(
            ReviewerAssignmentConcern.case_id == case_escalated_concern.id
        )
    ).all():
        concern.response_due_at = now - timedelta(days=3)
        session.add(concern)
    escalate_stale_assignment_concerns(session)

    case_protocol_deviation = _seed_locked_anes_a_case(
        session,
        seed_label="DEMO-PUB-103",
        block=phase_2_active_block,
        anes_a_user=users["rater_b"],
        patient_mrn="DEMO1103",
        procedure_at=now - timedelta(days=5),
        specialty=GENERAL_SURGERY,
        procedure_name="Whipple Procedure",
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
        subset_selected=True,
        subset_locked_at=now - timedelta(days=5, minutes=30),
        prefix="Published Reviewer Exposure Protocol",
        raw_elapsed_seconds=1490,
    )
    _seed_assignment_task(
        session,
        case=case_protocol_deviation,
        role=StudyRole.D,
        assignee=users["dual"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_LOCKED,
        task_step=TaskStep.SUBMITTED,
        opened_at=now - timedelta(days=4),
        due_at=now - timedelta(days=2),
        plan_text=reviewer_plan_text(
            "Published reviewer exposure protocol",
            procedure_name=case_protocol_deviation.procedure_name,
            role=StudyRole.D,
        ),
        questionnaire_json=efficiency_payload(
            "Published reviewer exposure protocol",
            procedure_name=case_protocol_deviation.procedure_name,
        ),
        published_at=now - timedelta(days=4),
        final_version=1,
        submitted_at=now - timedelta(days=4, minutes=10),
        locked_at=now - timedelta(days=4, minutes=10),
        questionnaire_started_at=now - timedelta(days=4, minutes=15),
        plan_completed_at=now - timedelta(days=4, minutes=20),
        raw_elapsed_seconds=910,
    )
    add_case_participant(
        session,
        case=case_protocol_deviation,
        participant_user=users["dual"],
        actor=users["admin"],
    )
    if not extra_density:
        return

    extra_published_specs = [
        (
            "DEMO-PUB-004",
            users["rater_d"],
            "DEMO1004",
            CARDIOTHORACIC_VASCULAR_SURGERY,
            "Coronary Artery Bypass",
            now - timedelta(days=12),
            "Published Dense 4",
        ),
        (
            "DEMO-PUB-005",
            users["rater_a"],
            "DEMO1005",
            CARDIOTHORACIC_VASCULAR_SURGERY,
            "Femoral Endarterectomy",
            now - timedelta(days=11),
            "Published Dense 5",
        ),
        (
            "DEMO-PUB-006",
            users["dual"],
            "DEMO1006",
            UROLOGIC_GYNECOLOGIC_SURGERY,
            "Laparoscopic Hysterectomy",
            now - timedelta(days=10),
            "Published Dense 6",
        ),
    ]
    extra_cases: list[Case] = []
    for (
        seed_label,
        anes_a_user,
        mrn,
        specialty,
        procedure_name,
        procedure_at,
        prefix,
    ) in extra_published_specs:
        case_status = (
            CaseStatus.CASE_COMPLETE
            if seed_label == "DEMO-PUB-006"
            else CaseStatus.CASE_PHASE_2_ACTIVE
        )
        extra_cases.append(
            _seed_locked_anes_a_case(
                session,
                seed_label=seed_label,
                block=phase_2_active_block,
                anes_a_user=anes_a_user,
                patient_mrn=mrn,
                procedure_at=procedure_at,
                specialty=specialty,
                procedure_name=procedure_name,
                status=case_status,
                subset_selected=True,
                subset_locked_at=procedure_at - timedelta(minutes=30),
                prefix=prefix,
                raw_elapsed_seconds=1600,
            )
        )

    case_locked_c = extra_cases[0]
    _seed_assignment_task(
        session,
        case=case_locked_c,
        role=StudyRole.B,
        assignee=users["rater_b"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_LOCKED,
        task_step=TaskStep.SUBMITTED,
        opened_at=now - timedelta(days=12, hours=2),
        due_at=now - timedelta(days=10),
        plan_text=reviewer_plan_text(
            "Published dense 4 B",
            procedure_name=case_locked_c.procedure_name,
            role=StudyRole.B,
        ),
        questionnaire_json=utility_payload(
            "Published dense 4 B",
            procedure_name=case_locked_c.procedure_name,
            specialty=case_locked_c.surgical_specialty,
        ),
        published_at=now - timedelta(days=12),
        final_version=1,
        submitted_at=now - timedelta(days=12, minutes=25),
        locked_at=now - timedelta(days=12, minutes=25),
        questionnaire_started_at=now - timedelta(days=12, minutes=30),
        plan_completed_at=now - timedelta(days=12, minutes=35),
        raw_elapsed_seconds=840,
    )
    _seed_assignment_task(
        session,
        case=case_locked_c,
        role=StudyRole.C,
        assignee=users["dual"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_ASSIGNED,
        task_step=TaskStep.PLAN,
        opened_at=now - timedelta(days=2),
        due_at=now + timedelta(days=3),
        plan_text=reviewer_plan_text(
            "Published dense 4 C",
            procedure_name=case_locked_c.procedure_name,
            role=StudyRole.C,
            final=False,
        ),
        questionnaire_json=utility_payload(
            "Published dense 4 C",
            procedure_name=case_locked_c.procedure_name,
            specialty=case_locked_c.surgical_specialty,
        ),
        published_at=now - timedelta(days=2),
        raw_elapsed_seconds=510,
    )
    upsert_task(
        session,
        case_id=case_locked_c.id,
        role=StudyRole.D,
        assignee_user_id=None,
        status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        task_step=TaskStep.PLAN,
        due_at=now + timedelta(days=3),
        draft_version=0,
    )

    case_escalated = extra_cases[1]
    _seed_assignment_task(
        session,
        case=case_escalated,
        role=StudyRole.B,
        assignee=users["dual"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_OVERDUE_ESCALATED,
        task_step=TaskStep.PLAN,
        opened_at=now - timedelta(days=9),
        due_at=now - timedelta(days=2),
        plan_text=reviewer_plan_text(
            "Escalated B evaluation",
            procedure_name=case_escalated.procedure_name,
            role=StudyRole.B,
            final=False,
        ),
        questionnaire_json=utility_payload(
            "Escalated B evaluation",
            procedure_name=case_escalated.procedure_name,
            specialty=case_escalated.surgical_specialty,
        ),
        published_at=now - timedelta(days=9),
        raw_elapsed_seconds=980,
    )
    _seed_assignment_task(
        session,
        case=case_escalated,
        role=StudyRole.C,
        assignee=users["rater_c"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_ASSIGNED,
        task_step=TaskStep.PLAN,
        opened_at=now - timedelta(days=1, hours=8),
        due_at=now + timedelta(days=4),
        plan_text=reviewer_plan_text(
            "Assigned C evaluation",
            procedure_name=case_escalated.procedure_name,
            role=StudyRole.C,
            final=False,
        ),
        questionnaire_json=utility_payload(
            "Assigned C evaluation",
            procedure_name=case_escalated.procedure_name,
            specialty=case_escalated.surgical_specialty,
        ),
        published_at=now - timedelta(days=1),
        raw_elapsed_seconds=560,
    )
    _released_d_task, prior_d_assignment = _seed_assignment_task(
        session,
        case=case_escalated,
        role=StudyRole.D,
        assignee=users["rater_d"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step=TaskStep.PLAN,
        opened_at=now - timedelta(days=6),
        due_at=now - timedelta(days=1),
        plan_text=reviewer_plan_text(
            "Released D evaluation artifact",
            procedure_name=case_escalated.procedure_name,
            role=StudyRole.D,
            final=False,
        ),
        questionnaire_json=efficiency_payload(
            "Released D evaluation artifact",
            procedure_name=case_escalated.procedure_name,
        ),
        published_at=now - timedelta(days=6),
        released_at=now - timedelta(days=4),
        override_reason="seed_release",
        raw_elapsed_seconds=420,
    )
    assert prior_d_assignment is not None
    upsert_task(
        session,
        case_id=case_escalated.id,
        role=StudyRole.D,
        assignee_user_id=None,
        status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        task_step=TaskStep.PLAN,
        due_at=now + timedelta(days=2),
        opened_at=now - timedelta(days=6),
        started_at=now - timedelta(days=6),
        draft_version=0,
        raw_elapsed_seconds=420,
        system_active_seconds=360,
        adjusted_active_seconds=340,
    )
    upsert_assignment(
        session,
        case_id=case_escalated.id,
        role=StudyRole.D,
        assigned_user_id=users["rater_d"].id,
        decided_by_user_id=users["admin"].id,
        decided_at=now - timedelta(days=5),
        published_at=now - timedelta(days=5),
        released_at=now - timedelta(days=4),
        ownership_ended_at=now - timedelta(days=4),
        ownership_end_reason=AssignmentOwnershipEndReason.RELEASED,
        score_json={"seed": 8},
        replaces_assignment_id=prior_d_assignment.id,
        override_reason="seed_release",
        task=session.exec(
            select(Task).where(Task.case_id == case_escalated.id, Task.role == StudyRole.D)
        ).one(),
    )

    case_complete = extra_cases[2]
    _seed_assignment_task(
        session,
        case=case_complete,
        role=StudyRole.B,
        assignee=users["rater_b"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_LOCKED,
        task_step=TaskStep.SUBMITTED,
        opened_at=now - timedelta(days=10, hours=2),
        due_at=now - timedelta(days=9),
        plan_text=reviewer_plan_text(
            "Published dense 6 B",
            procedure_name=case_complete.procedure_name,
            role=StudyRole.B,
        ),
        questionnaire_json=utility_payload(
            "Published dense 6 B",
            procedure_name=case_complete.procedure_name,
            specialty=case_complete.surgical_specialty,
        ),
        published_at=now - timedelta(days=10),
        final_version=1,
        submitted_at=now - timedelta(days=10, minutes=20),
        locked_at=now - timedelta(days=10, minutes=20),
        questionnaire_started_at=now - timedelta(days=10, minutes=25),
        plan_completed_at=now - timedelta(days=10, minutes=30),
        raw_elapsed_seconds=760,
    )
    _seed_assignment_task(
        session,
        case=case_complete,
        role=StudyRole.C,
        assignee=users["rater_c"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_LOCKED,
        task_step=TaskStep.SUBMITTED,
        opened_at=now - timedelta(days=10, hours=2),
        due_at=now - timedelta(days=9),
        plan_text=reviewer_plan_text(
            "Published dense 6 C",
            procedure_name=case_complete.procedure_name,
            role=StudyRole.C,
        ),
        questionnaire_json=utility_payload(
            "Published dense 6 C",
            procedure_name=case_complete.procedure_name,
            specialty=case_complete.surgical_specialty,
        ),
        published_at=now - timedelta(days=10),
        final_version=1,
        submitted_at=now - timedelta(days=10, minutes=18),
        locked_at=now - timedelta(days=10, minutes=18),
        questionnaire_started_at=now - timedelta(days=10, minutes=24),
        plan_completed_at=now - timedelta(days=10, minutes=28),
        raw_elapsed_seconds=780,
    )
    _seed_assignment_task(
        session,
        case=case_complete,
        role=StudyRole.D,
        assignee=users["rater_d"],
        decided_by=users["admin"],
        status=TaskStatus.TASK_LOCKED,
        task_step=TaskStep.SUBMITTED,
        opened_at=now - timedelta(days=10, hours=2),
        due_at=now - timedelta(days=9),
        plan_text=reviewer_plan_text(
            "Published dense 6 D",
            procedure_name=case_complete.procedure_name,
            role=StudyRole.D,
        ),
        questionnaire_json=efficiency_payload(
            "Published dense 6 D",
            procedure_name=case_complete.procedure_name,
        ),
        published_at=now - timedelta(days=10),
        final_version=1,
        submitted_at=now - timedelta(days=10, minutes=15),
        locked_at=now - timedelta(days=10, minutes=15),
        questionnaire_started_at=now - timedelta(days=10, minutes=22),
        plan_completed_at=now - timedelta(days=10, minutes=26),
        raw_elapsed_seconds=800,
    )
    _seed_bulk_phase_2_active_cases(
        session,
        block=phase_2_active_block,
        users=users,
        sequence_start=11,
    )


def seed_complete_block_cases(
    session: Session,
    *,
    complete_block: StudyBlock,
    users: dict[str, User],
    extra_density: bool = False,
) -> None:
    now = datetime.now(UTC)
    completed_specs = [
        (
            "DEMO-DONE-001",
            users["rater_d"],
            "DEMO3001",
            CARDIOTHORACIC_VASCULAR_SURGERY,
            "TEVAR",
            now - timedelta(days=27),
            "Completed Published 1",
            True,
        ),
        (
            "DEMO-DONE-002",
            users["dual"],
            "DEMO3002",
            ORTHOPEDIC_SURGERY_PODIATRY,
            "Tibial Plateau ORIF",
            now - timedelta(days=26),
            "Completed Published 2",
            True,
        ),
        (
            "DEMO-DONE-003",
            users["rater_b"],
            "DEMO3003",
            UROLOGIC_GYNECOLOGIC_SURGERY,
            "Robotic Hysterectomy",
            now - timedelta(days=25),
            "Completed Published 3",
            False,
        ),
    ]
    for (
        seed_label,
        anes_a_user,
        mrn,
        specialty,
        procedure_name,
        procedure_at,
        prefix,
        subset_selected,
    ) in completed_specs:
        case = _seed_locked_anes_a_case(
            session,
            seed_label=seed_label,
            block=complete_block,
            anes_a_user=anes_a_user,
            patient_mrn=mrn,
            procedure_at=procedure_at,
            specialty=specialty,
            procedure_name=procedure_name,
            status=CaseStatus.CASE_COMPLETE,
            subset_selected=subset_selected,
            subset_locked_at=procedure_at - timedelta(minutes=30),
            prefix=prefix,
            raw_elapsed_seconds=1380,
        )
        published_at = _published_at_for_block(complete_block)
        _seed_assignment_task(
            session,
            case=case,
            role=StudyRole.B,
            assignee=users["rater_a"] if anes_a_user.id != users["rater_a"].id else users["dual"],
            decided_by=users["admin"],
            status=TaskStatus.TASK_LOCKED,
            task_step=TaskStep.SUBMITTED,
            opened_at=published_at + timedelta(days=1),
            due_at=reviewer_task_due_at(published_at),
            plan_text=reviewer_plan_text(
                f"{prefix} B",
                procedure_name=case.procedure_name,
                role=StudyRole.B,
            ),
            questionnaire_json=utility_payload(
                f"{prefix} B",
                procedure_name=case.procedure_name,
                specialty=case.surgical_specialty,
            ),
            published_at=published_at,
            final_version=1,
            submitted_at=published_at + timedelta(days=1, minutes=20),
            locked_at=published_at + timedelta(days=1, minutes=20),
            questionnaire_started_at=published_at + timedelta(days=1, minutes=25),
            plan_completed_at=published_at + timedelta(days=1, minutes=30),
            raw_elapsed_seconds=760,
        )
        if not case.subset_selected:
            continue
        _seed_assignment_task(
            session,
            case=case,
            role=StudyRole.C,
            assignee=(
                users["rater_b"] if anes_a_user.id != users["rater_b"].id else users["rater_c"]
            ),
            decided_by=users["admin"],
            status=TaskStatus.TASK_LOCKED,
            task_step=TaskStep.SUBMITTED,
            opened_at=published_at + timedelta(days=1),
            due_at=reviewer_task_due_at(published_at),
            plan_text=reviewer_plan_text(
                f"{prefix} C",
                procedure_name=case.procedure_name,
                role=StudyRole.C,
            ),
            questionnaire_json=utility_payload(
                f"{prefix} C",
                procedure_name=case.procedure_name,
                specialty=case.surgical_specialty,
            ),
            published_at=published_at,
            final_version=1,
            submitted_at=published_at + timedelta(days=1, minutes=18),
            locked_at=published_at + timedelta(days=1, minutes=18),
            questionnaire_started_at=published_at + timedelta(days=1, minutes=22),
            plan_completed_at=published_at + timedelta(days=1, minutes=28),
            raw_elapsed_seconds=740,
        )
        _seed_assignment_task(
            session,
            case=case,
            role=StudyRole.D,
            assignee=users["dual"] if anes_a_user.id != users["dual"].id else users["rater_d"],
            decided_by=users["admin"],
            status=TaskStatus.TASK_LOCKED,
            task_step=TaskStep.SUBMITTED,
            opened_at=published_at + timedelta(days=1),
            due_at=reviewer_task_due_at(published_at),
            plan_text=reviewer_plan_text(
                f"{prefix} D",
                procedure_name=case.procedure_name,
                role=StudyRole.D,
            ),
            questionnaire_json=efficiency_payload(
                f"{prefix} D",
                procedure_name=case.procedure_name,
            ),
            published_at=published_at,
            final_version=1,
            submitted_at=published_at + timedelta(days=1, minutes=15),
            locked_at=published_at + timedelta(days=1, minutes=15),
            questionnaire_started_at=published_at + timedelta(days=1, minutes=20),
            plan_completed_at=published_at + timedelta(days=1, minutes=24),
            raw_elapsed_seconds=720,
        )
    if extra_density:
        _seed_bulk_complete_cases(
            session,
            block=complete_block,
            users=users,
            sequence_start=11,
        )


def seed_phase_2_queue_block_cases(
    session: Session,
    *,
    phase_2_queue_block: StudyBlock,
    users: dict[str, User],
    extra_density: bool = False,
) -> None:
    now = datetime.now(UTC)
    closed_cases = [
        _seed_locked_anes_a_case(
            session,
            seed_label="DEMO-CLS-001",
            block=phase_2_queue_block,
            anes_a_user=users["dual"],
            patient_mrn="DEMO2001",
            procedure_at=now - timedelta(days=13, hours=5),
            specialty=GENERAL_SURGERY,
            procedure_name="Low Anterior Resection",
            status=CaseStatus.CASE_PHASE_1_READY,
            subset_selected=True,
            subset_locked_at=now - timedelta(days=1),
            prefix="Closed Block 1",
            raw_elapsed_seconds=1460,
        ),
        _seed_locked_anes_a_case(
            session,
            seed_label="DEMO-CLS-002",
            block=phase_2_queue_block,
            anes_a_user=users["rater_c"],
            patient_mrn="DEMO2002",
            procedure_at=now - timedelta(days=12, hours=4),
            specialty=HEAD_NECK_SURGERY,
            procedure_name="Parotidectomy",
            status=CaseStatus.CASE_PHASE_1_READY,
            subset_selected=True,
            subset_locked_at=now - timedelta(days=1),
            prefix="Closed Block 2",
            raw_elapsed_seconds=1380,
        ),
        _seed_locked_anes_a_case(
            session,
            seed_label="DEMO-CLS-003",
            block=phase_2_queue_block,
            anes_a_user=users["rater_d"],
            patient_mrn="DEMO2003",
            procedure_at=now - timedelta(days=11, hours=6),
            specialty=CUTANEOUS_RECONSTRUCTIVE_SURGERY,
            procedure_name="Free Flap Reconstruction",
            status=CaseStatus.CASE_PHASE_1_READY,
            subset_selected=False,
            subset_locked_at=now - timedelta(hours=6),
            prefix="Closed Block 3",
            raw_elapsed_seconds=1240,
        ),
    ]
    for case in closed_cases:
        case.status = CaseStatus.CASE_PHASE_1_READY
        session.add(case)
    if extra_density:
        _seed_bulk_phase_2_queue_cases(
            session,
            block=phase_2_queue_block,
            users=users,
            sequence_start=11,
        )
