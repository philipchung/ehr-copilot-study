from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlmodel import select
from study_app.models import (
    BlockStatus,
    Case,
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskWorkKind,
    User,
)
from study_app.services.exports import (
    _rater_role_block_report_artifact,
    _rater_role_cumulative_report_artifact,
    _rater_role_weekly_report_artifact,
    _task_rows,
)


def _add_report_block(
    session,
    *,
    block_id: str,
    start_at: datetime,
    duration_days: int,
) -> StudyBlock:
    block = StudyBlock(
        block_id=block_id,
        display_label=block_id,
        start_at=start_at,
        end_at=start_at + timedelta(days=duration_days),
        intake_enabled=False,
        phase=BlockStatus.COMPLETE,
    )
    session.add(block)
    session.flush()
    return block


def _add_completed_task_artifact(
    session,
    *,
    task: Task,
    owner: User,
    completed_at: datetime,
    attribution_block_id: UUID | None = None,
    work_kind: TaskWorkKind = TaskWorkKind.STANDARD,
) -> None:
    if attribution_block_id is None:
        case = session.get(Case, task.case_id)
        assert case is not None
        attribution_block_id = case.accrual_block_id or case.block_id
        if attribution_block_id is None:
            block = session.exec(select(StudyBlock)).first()
            assert block is not None
            attribution_block_id = block.id
            case.block_id = block.id
            case.accrual_block_id = block.id
            session.add(case)
            session.flush()
        assert attribution_block_id is not None
    artifact = TaskWorkArtifact(
        task_id=task.id,
        case_id=task.case_id,
        role=task.role,
        owner_user_id=owner.id,
        status=TaskWorkArtifactStatus.LOCKED,
        work_kind=work_kind,
        attribution_block_id=attribution_block_id,
        started_at=completed_at,
        submitted_at=completed_at,
        locked_at=completed_at,
    )
    session.add(artifact)
    session.flush()
    task.current_work_artifact_id = artifact.id
    session.add(task)


def test_rater_role_reports_include_cumulative_weekly_and_block_counts(app_client) -> None:
    app, _client, settings = app_client
    with app.state.session_factory() as session:
        users = {
            user.username: user
            for user in session.exec(select(User).where(User.username != "admin")).all()
        }
        rater_one = users["rater1"]
        rater_two = users["rater2"]
        first_block = _add_report_block(
            session,
            block_id="rater-role-report-2030-03-31",
            start_at=datetime(2030, 3, 31, 7, 0, tzinfo=UTC),
            duration_days=7,
        )
        second_block = _add_report_block(
            session,
            block_id="rater-role-report-2030-04-07",
            start_at=datetime(2030, 4, 7, 7, 0, tzinfo=UTC),
            duration_days=7,
        )
        completion_times = [
            datetime(2030, 4, 1, 18, 0, tzinfo=UTC),
            datetime(2030, 4, 3, 18, 0, tzinfo=UTC),
            datetime(2030, 4, 8, 18, 0, tzinfo=UTC),
            datetime(2030, 4, 10, 18, 0, tzinfo=UTC),
        ]
        for index, completed_at in enumerate(completion_times, start=1):
            owner = rater_one if index < 4 else rater_two
            role = StudyRole.B if index != 2 else StudyRole.C
            case = Case(
                anes_a_user_id=rater_one.id,
                rater_service="OR",
                patient_mrn=f"MRN-{index}",
                patient_first_name="Test",
                patient_last_name=f"Case {index}",
                index_accrued_at=completed_at,
                procedure_date=completed_at.date(),
                case_classification="outpatient_elective",
                surgical_specialty="General Surgery",
                procedure_name=f"Procedure {index}",
            )
            session.add(case)
            session.flush()
            task = Task(
                case_id=case.id,
                role=role,
                assignee_user_id=owner.id,
                status=TaskStatus.TASK_LOCKED,
            )
            session.add(task)
            session.flush()
            _add_completed_task_artifact(
                session,
                task=task,
                owner=owner,
                completed_at=completed_at,
                attribution_block_id=(
                    first_block.id
                    if completed_at < datetime(2030, 4, 7, 7, 0, tzinfo=UTC)
                    else second_block.id
                ),
            )
        session.commit()

        cumulative_rows = list(
            csv.DictReader(
                _rater_role_cumulative_report_artifact(session).content.decode("utf-8").splitlines()
            )
        )
        block_rows = list(
            csv.DictReader(
                _rater_role_block_report_artifact(session, settings=settings)
                .content.decode("utf-8")
                .splitlines()
            )
        )
        weekly_rows = list(
            csv.DictReader(
                _rater_role_weekly_report_artifact(session, settings=settings)
                .content.decode("utf-8")
                .splitlines()
            )
        )

    cumulative_by_rater_role = {(row["username"], row["role"]): row for row in cumulative_rows}
    assert cumulative_by_rater_role[("rater1", "A")]["completed_case_count"] == "0"
    assert cumulative_by_rater_role[("rater1", "B")]["completed_case_count"] == "2"
    assert cumulative_by_rater_role[("rater1", "C")]["completed_case_count"] == "1"
    assert cumulative_by_rater_role[("rater2", "B")]["completed_case_count"] == "1"

    block_by_period_rater_role = {
        (row["block_start_local"], row["username"], row["role"]): row for row in block_rows
    }
    assert block_by_period_rater_role[("2030-03-31", "rater1", "A")] == {
        "block_start_local": "2030-03-31",
        "block_end_local_exclusive": "2030-04-07",
        "timezone": settings.default_timezone,
        "user_id": str(rater_one.id),
        "username": "rater1",
        "display_name": "Rater One",
        "role": "A",
        "completed_case_count": "0",
        "cumulative_completed_case_count": "0",
        "correction_count": "0",
        "cumulative_correction_count": "0",
    }
    assert block_by_period_rater_role[("2030-03-31", "rater1", "B")]["completed_case_count"] == "1"
    assert block_by_period_rater_role[("2030-03-31", "rater1", "C")]["completed_case_count"] == "1"
    assert block_by_period_rater_role[("2030-04-07", "rater1", "B")] == {
        "block_start_local": "2030-04-07",
        "block_end_local_exclusive": "2030-04-14",
        "timezone": settings.default_timezone,
        "user_id": str(rater_one.id),
        "username": "rater1",
        "display_name": "Rater One",
        "role": "B",
        "completed_case_count": "1",
        "cumulative_completed_case_count": "2",
        "correction_count": "0",
        "cumulative_correction_count": "0",
    }
    assert block_by_period_rater_role[("2030-04-07", "rater2", "B")]["completed_case_count"] == "1"

    weekly_by_period_rater_role = {
        (row["week_start_local"], row["username"], row["role"]): row for row in weekly_rows
    }
    assert weekly_by_period_rater_role[("2030-03-31", "rater1", "A")] == {
        "week_start_local": "2030-03-31",
        "week_end_local_exclusive": "2030-04-07",
        "timezone": settings.default_timezone,
        "user_id": str(rater_one.id),
        "username": "rater1",
        "display_name": "Rater One",
        "role": "A",
        "completed_case_count": "0",
        "cumulative_completed_case_count": "0",
        "correction_count": "0",
        "cumulative_correction_count": "0",
    }
    assert weekly_by_period_rater_role[("2030-03-31", "rater1", "B")]["completed_case_count"] == "1"
    assert weekly_by_period_rater_role[("2030-03-31", "rater1", "C")]["completed_case_count"] == "1"
    assert weekly_by_period_rater_role[("2030-04-07", "rater1", "B")] == {
        "week_start_local": "2030-04-07",
        "week_end_local_exclusive": "2030-04-14",
        "timezone": settings.default_timezone,
        "user_id": str(rater_one.id),
        "username": "rater1",
        "display_name": "Rater One",
        "role": "B",
        "completed_case_count": "1",
        "cumulative_completed_case_count": "2",
        "correction_count": "0",
        "cumulative_correction_count": "0",
    }
    assert weekly_by_period_rater_role[("2030-04-07", "rater2", "B")]["completed_case_count"] == "1"


def test_rater_role_reports_count_corrections_separately(app_client) -> None:
    app, _client, settings = app_client
    completed_at = datetime(2030, 4, 1, 18, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = _add_report_block(
            session,
            block_id="rater-correction-report-2030-03-31",
            start_at=datetime(2030, 3, 31, 7, 0, tzinfo=UTC),
            duration_days=7,
        )
        case = Case(
            block_id=block.id,
            accrual_block_id=block.id,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="MRN-CORR",
            patient_first_name="Correction",
            patient_last_name="Case",
            index_accrued_at=completed_at,
            procedure_date=completed_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Correction report procedure",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(task)
        session.flush()
        _add_completed_task_artifact(
            session,
            task=task,
            owner=rater,
            completed_at=completed_at,
            attribution_block_id=block.id,
        )
        _add_completed_task_artifact(
            session,
            task=task,
            owner=rater,
            completed_at=completed_at + timedelta(hours=2),
            attribution_block_id=block.id,
            work_kind=TaskWorkKind.RATER_CORRECTION,
        )
        session.commit()

        cumulative_rows = list(
            csv.DictReader(
                _rater_role_cumulative_report_artifact(session).content.decode("utf-8").splitlines()
            )
        )
        block_rows = list(
            csv.DictReader(
                _rater_role_block_report_artifact(session, settings=settings)
                .content.decode("utf-8")
                .splitlines()
            )
        )

    cumulative_by_rater_role = {(row["username"], row["role"]): row for row in cumulative_rows}
    assert cumulative_by_rater_role[("rater1", "B")]["completed_case_count"] == "1"
    assert cumulative_by_rater_role[("rater1", "B")]["correction_count"] == "1"

    block_by_period_rater_role = {
        (row["block_start_local"], row["username"], row["role"]): row for row in block_rows
    }
    row = block_by_period_rater_role[("2030-03-31", "rater1", "B")]
    assert row["completed_case_count"] == "1"
    assert row["cumulative_completed_case_count"] == "1"
    assert row["correction_count"] == "1"
    assert row["cumulative_correction_count"] == "1"


def test_rater_block_report_uses_artifact_attribution_block(app_client) -> None:
    app, _client, settings = app_client
    source_start = datetime(2030, 4, 1, 12, 0, tzinfo=UTC)
    target_start = datetime(2030, 4, 8, 12, 0, tzinfo=UTC)
    completed_at = target_start + timedelta(days=1, hours=12)

    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        source_block = StudyBlock(
            block_id="immutable-attribution-source",
            display_label="Immutable Attribution Source",
            start_at=source_start,
            end_at=target_start,
        )
        target_block = StudyBlock(
            block_id="immutable-attribution-target",
            display_label="Immutable Attribution Target",
            start_at=target_start,
            end_at=target_start + timedelta(days=7),
        )
        session.add_all([source_block, target_block])
        session.flush()
        case = Case(
            block_id=target_block.id,
            accrual_block_id=source_block.id,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="ATTR-BLOCK-RATER",
            patient_first_name="Attribution",
            patient_last_name="Block",
            index_accrued_at=source_start,
            procedure_date=completed_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Immutable rater block report",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(task)
        session.flush()
        _add_completed_task_artifact(
            session,
            task=task,
            owner=rater,
            completed_at=completed_at,
            attribution_block_id=source_block.id,
        )
        session.commit()

        block_rows = list(
            csv.DictReader(
                _rater_role_block_report_artifact(session, settings=settings)
                .content.decode("utf-8")
                .splitlines()
            )
        )
        task_rows = _task_rows(session)
        case_uuid = str(case.id)
        source_block_id = source_block.id

    block_by_period_rater_role = {
        (row["block_start_local"], row["username"], row["role"]): row for row in block_rows
    }
    assert block_by_period_rater_role[("2030-04-01", "rater1", "B")]["completed_case_count"] == "1"
    assert block_by_period_rater_role[("2030-04-08", "rater1", "B")]["completed_case_count"] == "0"
    exported_task = next(row for row in task_rows if row["case_uuid"] == case_uuid)
    assert exported_task["attribution_block_id"] == str(source_block_id)


def test_rater_role_block_report_uses_configured_block_duration(app_client) -> None:
    app, _client, settings = app_client
    settings.block_start_weekday = "sunday"
    settings.block_duration_days = 2
    with app.state.session_factory() as session:
        users = {
            user.username: user
            for user in session.exec(select(User).where(User.username != "admin")).all()
        }
        rater_one = users["rater1"]
        first_block = _add_report_block(
            session,
            block_id="rater-role-block-duration-2030-04-01",
            start_at=datetime(2030, 4, 1, 7, 0, tzinfo=UTC),
            duration_days=2,
        )
        second_block = _add_report_block(
            session,
            block_id="rater-role-block-duration-2030-04-03",
            start_at=datetime(2030, 4, 3, 7, 0, tzinfo=UTC),
            duration_days=2,
        )
        completion_times = [
            datetime(2030, 4, 1, 18, 0, tzinfo=UTC),
            datetime(2030, 4, 2, 18, 0, tzinfo=UTC),
            datetime(2030, 4, 3, 18, 0, tzinfo=UTC),
        ]
        for index, completed_at in enumerate(completion_times, start=1):
            case = Case(
                anes_a_user_id=rater_one.id,
                rater_service="OR",
                patient_mrn=f"BLOCK-{index}",
                patient_first_name="Test",
                patient_last_name=f"Block {index}",
                index_accrued_at=completed_at,
                procedure_date=completed_at.date(),
                case_classification="outpatient_elective",
                surgical_specialty="General Surgery",
                procedure_name=f"Procedure {index}",
            )
            session.add(case)
            session.flush()
            task = Task(
                case_id=case.id,
                role=StudyRole.B,
                assignee_user_id=rater_one.id,
                status=TaskStatus.TASK_LOCKED,
            )
            session.add(task)
            session.flush()
            _add_completed_task_artifact(
                session,
                task=task,
                owner=rater_one,
                completed_at=completed_at,
                attribution_block_id=(
                    first_block.id
                    if completed_at < datetime(2030, 4, 3, 7, 0, tzinfo=UTC)
                    else second_block.id
                ),
            )
        session.commit()

        block_rows = list(
            csv.DictReader(
                _rater_role_block_report_artifact(session, settings=settings)
                .content.decode("utf-8")
                .splitlines()
            )
        )

    block_by_period_rater_role = {
        (row["block_start_local"], row["username"], row["role"]): row for row in block_rows
    }
    assert block_by_period_rater_role[("2030-04-01", "rater1", "B")] == {
        "block_start_local": "2030-04-01",
        "block_end_local_exclusive": "2030-04-03",
        "timezone": settings.default_timezone,
        "user_id": str(rater_one.id),
        "username": "rater1",
        "display_name": "Rater One",
        "role": "B",
        "completed_case_count": "2",
        "cumulative_completed_case_count": "2",
        "correction_count": "0",
        "cumulative_correction_count": "0",
    }
    assert block_by_period_rater_role[("2030-04-03", "rater1", "B")] == {
        "block_start_local": "2030-04-03",
        "block_end_local_exclusive": "2030-04-05",
        "timezone": settings.default_timezone,
        "user_id": str(rater_one.id),
        "username": "rater1",
        "display_name": "Rater One",
        "role": "B",
        "completed_case_count": "1",
        "cumulative_completed_case_count": "3",
        "correction_count": "0",
        "cumulative_correction_count": "0",
    }
    assert block_by_period_rater_role[("2030-04-01", "rater1", "A")]["completed_case_count"] == "0"


def test_rater_role_weekly_report_uses_fixed_calendar_weeks(app_client) -> None:
    app, _client, settings = app_client
    settings.block_start_weekday = "sunday"
    settings.block_duration_days = 2
    with app.state.session_factory() as session:
        users = {
            user.username: user
            for user in session.exec(select(User).where(User.username != "admin")).all()
        }
        rater_one = users["rater1"]
        completion_times = [
            datetime(2030, 4, 1, 18, 0, tzinfo=UTC),
            datetime(2030, 4, 2, 18, 0, tzinfo=UTC),
            datetime(2030, 4, 3, 18, 0, tzinfo=UTC),
        ]
        for index, completed_at in enumerate(completion_times, start=1):
            case = Case(
                anes_a_user_id=rater_one.id,
                rater_service="OR",
                patient_mrn=f"WEEK-{index}",
                patient_first_name="Test",
                patient_last_name=f"Week {index}",
                index_accrued_at=completed_at,
                procedure_date=completed_at.date(),
                case_classification="outpatient_elective",
                surgical_specialty="General Surgery",
                procedure_name=f"Procedure {index}",
            )
            session.add(case)
            session.flush()
            task = Task(
                case_id=case.id,
                role=StudyRole.B,
                assignee_user_id=rater_one.id,
                status=TaskStatus.TASK_LOCKED,
            )
            session.add(task)
            session.flush()
            _add_completed_task_artifact(
                session,
                task=task,
                owner=rater_one,
                completed_at=completed_at,
            )
        session.commit()

        weekly_rows = list(
            csv.DictReader(
                _rater_role_weekly_report_artifact(session, settings=settings)
                .content.decode("utf-8")
                .splitlines()
            )
        )

    weekly_by_period_rater_role = {
        (row["week_start_local"], row["username"], row["role"]): row for row in weekly_rows
    }
    assert weekly_by_period_rater_role[("2030-03-31", "rater1", "B")] == {
        "week_start_local": "2030-03-31",
        "week_end_local_exclusive": "2030-04-07",
        "timezone": settings.default_timezone,
        "user_id": str(rater_one.id),
        "username": "rater1",
        "display_name": "Rater One",
        "role": "B",
        "completed_case_count": "3",
        "cumulative_completed_case_count": "3",
        "correction_count": "0",
        "cumulative_correction_count": "0",
    }
    assert weekly_by_period_rater_role[("2030-03-31", "rater1", "A")]["completed_case_count"] == "0"
