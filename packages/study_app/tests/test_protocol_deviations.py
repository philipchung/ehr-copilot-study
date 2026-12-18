from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlmodel import select
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    BlockStatus,
    Case,
    CaseStatus,
    StudyBlock,
    StudyRole,
    SystemEvent,
    SystemEventType,
    Task,
    TaskStatus,
    User,
)
from study_app.services.admin.timeline import build_admin_case_timeline
from study_app.services.protocol_deviations import (
    protocol_deviation_scope_for_cases,
    protocol_deviation_task_ids_for_tasks,
    protocol_deviation_task_ids_subquery,
    record_protocol_deviation,
)
from study_app.services.public_ids import case_public_id, persist_case_with_public_root
from study_app.sqltypes import sql_attr

from .api_helpers import _ensure_current_assignment_artifact_for_task, _login


def _user_id(session, username: str) -> UUID:
    return session.exec(select(User.id).where(sql_attr(User.username) == username)).one()


def _create_block(session, *, label: str, occurred_at: datetime) -> StudyBlock:
    block = StudyBlock(
        block_id=label,
        display_label=label,
        start_at=occurred_at - timedelta(days=1),
        end_at=occurred_at + timedelta(days=6),
        phase=BlockStatus.PHASE_2_ACTIVE,
        intake_enabled=False,
    )
    session.add(block)
    session.flush()
    return block


def _create_case(
    session,
    *,
    block: StudyBlock,
    anes_a_user_id: UUID,
    mrn: str,
    procedure_name: str,
    occurred_at: datetime,
) -> Case:
    case = Case(
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=anes_a_user_id,
        rater_service="OR",
        patient_mrn=mrn,
        patient_first_name="Protocol",
        patient_last_name="Deviation",
        index_accrued_at=occurred_at,
        procedure_date=occurred_at.date(),
        case_classification="outpatient_elective",
        surgical_specialty="General Surgery",
        procedure_name=procedure_name,
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
        subset_selected=True,
    )
    persist_case_with_public_root(session, case=case)
    return case


def _create_task(
    session,
    *,
    case: Case,
    assignee_user_id: UUID,
    occurred_at: datetime,
) -> Task:
    task = Task(
        case_id=case.id,
        role=StudyRole.B,
        assignee_user_id=assignee_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        created_at=occurred_at,
        updated_at=occurred_at,
    )
    session.add(task)
    session.flush()
    _ensure_current_assignment_artifact_for_task(
        session,
        task=task,
        assigned_user_id=assignee_user_id,
        decided_at=occurred_at,
    )
    return task


def test_record_protocol_deviation_rejects_task_case_mismatch(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 4, 7, 11, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(session, label="protocol-write-mismatch", occurred_at=occurred_at)
        case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="PROTOCOL-WRITE-MISMATCH-CASE",
            procedure_name="Protocol mismatch case",
            occurred_at=occurred_at,
        )
        task_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="PROTOCOL-WRITE-MISMATCH-TASK",
            procedure_name="Protocol mismatch task case",
            occurred_at=occurred_at,
        )
        task = _create_task(
            session,
            case=task_case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )

        with pytest.raises(DomainConflictError, match="must belong to the case"):
            record_protocol_deviation(
                session,
                case=case,
                task=task,
                actor_user_id=None,
                reason="mismatched write",
                occurred_at=occurred_at,
            )

        protocol_event_count = len(
            session.exec(
                select(SystemEvent).where(
                    sql_attr(SystemEvent.event_type) == SystemEventType.PROTOCOL_DEVIATION_RECORDED
                )
            ).all()
        )

    assert protocol_event_count == 0


def test_protocol_deviation_readers_separate_task_and_case_level_scope(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 4, 7, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(session, label="protocol-reader-scope", occurred_at=occurred_at)
        task_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="PROTOCOL-READER-TASK",
            procedure_name="Task protocol deviation",
            occurred_at=occurred_at,
        )
        case_only_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="PROTOCOL-READER-CASE",
            procedure_name="Case protocol deviation",
            occurred_at=occurred_at,
        )
        legacy_task_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="PROTOCOL-READER-LEGACY",
            procedure_name="Legacy task-only protocol deviation",
            occurred_at=occurred_at,
        )
        mismatched_event_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="PROTOCOL-READER-MISMATCH",
            procedure_name="Mismatched task protocol deviation",
            occurred_at=occurred_at,
        )
        task = _create_task(
            session,
            case=task_case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )
        case_only_task = _create_task(
            session,
            case=case_only_case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )
        legacy_task = _create_task(
            session,
            case=legacy_task_case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )
        mismatched_task = _create_task(
            session,
            case=mismatched_event_case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )
        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=task_case.id,
                    task_id=task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "task_level"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case_only_case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "case_level"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=legacy_task_case.id,
                    task_id=legacy_task.id,
                    block_id=None,
                    occurred_at=occurred_at,
                    payload_json={"reason": "backfilled_task_level"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=None,
                    task_id=case_only_task.id,
                    block_id=None,
                    occurred_at=occurred_at,
                    payload_json={"reason": "unbackfilled_task_only"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=task_case.id,
                    task_id=mismatched_task.id,
                    block_id=None,
                    occurred_at=occurred_at,
                    payload_json={"reason": "mismatched_task_case"},
                ),
            ]
        )
        session.commit()

        task_ids = {task.id, case_only_task.id, legacy_task.id, mismatched_task.id}
        task_protocol_ids = protocol_deviation_task_ids_for_tasks(session, task_ids=task_ids)
        task_protocol_subquery = protocol_deviation_task_ids_subquery()
        task_protocol_subquery_ids = {
            task_id
            for task_id in session.exec(
                select(task_protocol_subquery.c.task_id).where(
                    sql_attr(task_protocol_subquery.c.task_id).in_(task_ids)
                )
            ).all()
            if task_id is not None
        }
        scope = protocol_deviation_scope_for_cases(
            session,
            case_ids={
                task_case.id,
                case_only_case.id,
                legacy_task_case.id,
                mismatched_event_case.id,
            },
            task_ids=task_ids,
        )
        expected_task_protocol_ids = {task.id, legacy_task.id}
        expected_case_protocol_ids = {task_case.id, case_only_case.id, legacy_task_case.id}
        expected_case_level_case_ids = {case_only_case.id}

    assert task_protocol_ids == expected_task_protocol_ids
    assert task_protocol_subquery_ids == expected_task_protocol_ids
    assert scope.task_ids == expected_task_protocol_ids
    assert scope.case_ids == expected_case_protocol_ids
    assert scope.case_level_case_ids == expected_case_level_case_ids


def test_case_only_protocol_deviation_is_case_signal_not_slot_lifecycle(app_client) -> None:
    app, client, _settings = app_client
    occurred_at = datetime(2031, 4, 8, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(session, label="protocol-case-only-scope", occurred_at=occurred_at)
        case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="PROTOCOL-CASE-ONLY",
            procedure_name="Case-only protocol deviation",
            occurred_at=occurred_at,
        )
        _create_task(
            session,
            case=case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=case.id,
                task_id=None,
                block_id=block.id,
                occurred_at=occurred_at,
                payload_json={"reason": "case_level"},
            )
        )
        session.commit()
        block_id = block.id
        case_id = case.id

    _login(client, username="admin", password="admin-password")
    cases_response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}&admin_action=protocol_deviation"
    )
    assert cases_response.status_code == 200, cases_response.text
    case_row = next(
        row for row in cases_response.json()["items"] if row["case_uuid"] == str(case_id)
    )
    assert "admin_action_status" not in case_row
    assert "needs_admin_action" not in case_row
    assert "admin_action_reasons" not in case_row
    assert case_row["lifecycle_summary"]["public_action_status"] == "protocol_deviation"
    assert case_row["lifecycle_summary"]["public_action_bucket"] == "action_required"
    assert case_row["lifecycle_summary"]["visible_reasons"] == ["Case: Protocol deviation"]
    assert case_row["lifecycle_summary"]["finding_summary"] == {
        "status": "action_required",
        "primary_code": "protocol_deviation_recorded",
        "categories": ["protocol"],
    }
    assert case_row["lifecycle_summary"]["has_visible_protocol_deviation"] is True

    live_protocol_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&role=B&assignment_attention_state=protocol_deviation"
    )
    assert live_protocol_response.status_code == 200, live_protocol_response.text
    assert live_protocol_response.json()["items"] == []

    live_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&role=B"
    )
    assert live_response.status_code == 200, live_response.text
    live_row = live_response.json()["items"][0]
    assert live_row["has_protocol_deviation"] is False
    assert {finding["code"] for finding in live_row["lifecycle"]["findings"]}.isdisjoint(
        {"protocol_deviation_recorded"}
    )


def test_admin_timeline_excludes_legacy_task_only_protocol_deviation_events(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 4, 9, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="protocol-timeline-canonical-scope",
            occurred_at=occurred_at,
        )
        case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="PROTOCOL-TIMELINE",
            procedure_name="Timeline protocol deviation",
            occurred_at=occurred_at,
        )
        task = _create_task(
            session,
            case=case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )
        other_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="PROTOCOL-TIMELINE-OTHER",
            procedure_name="Timeline protocol deviation other case",
            occurred_at=occurred_at,
        )
        other_task = _create_task(
            session,
            case=other_case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )
        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case.id,
                    task_id=task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "canonical_task_protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=occurred_at + timedelta(minutes=2),
                    payload_json={"reason": "case_level_protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=None,
                    task_id=task.id,
                    block_id=None,
                    occurred_at=occurred_at + timedelta(minutes=1),
                    payload_json={"reason": "legacy_task_only_protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case.id,
                    task_id=other_task.id,
                    block_id=block.id,
                    occurred_at=occurred_at + timedelta(minutes=3),
                    payload_json={"reason": "mismatched_task_protocol"},
                ),
            ]
        )
        session.commit()

        timeline = build_admin_case_timeline(session, case_id=case_public_id(case))

    protocol_timeline_entries = [
        (event.title, event.details)
        for event in timeline.events
        if event.event_type == SystemEventType.PROTOCOL_DEVIATION_RECORDED.value
    ]
    assert protocol_timeline_entries == [
        ("Case protocol deviation recorded", ["case_level_protocol"]),
        ("Reviewer exposure protocol deviation recorded", ["canonical_task_protocol"]),
    ]
