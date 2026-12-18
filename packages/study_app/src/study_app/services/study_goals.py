"""Canonical study-goal snapshots derived from study progress."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlmodel import Session
from study_app.config import Settings
from study_app.models import StudyRole
from study_app.services.study_progress import build_study_goal_progress_rows

if TYPE_CHECKING:
    from study_app.services.study_goal_emails import StudyGoalReconciliationResult


@dataclass(frozen=True, slots=True)
class StudyGoalSnapshot:
    key: str
    label: str
    study_component: int | None
    role: StudyRole
    completed_count: int
    goal_count: int


def build_study_goal_snapshots(
    session: Session,
    settings: Settings | None = None,
) -> tuple[StudyGoalSnapshot, ...]:
    """Project canonical goals from the same rows used by study progress."""

    anes_a_row, progress_component_rows = build_study_goal_progress_rows(
        session,
        settings=settings,
    )
    component_rows = {row.key: row for row in progress_component_rows}
    row_specs = (
        (
            "anes_a_accrual",
            "Anes-A accrual",
            None,
            StudyRole.A,
            anes_a_row,
        ),
        (
            "component_1_anes_b",
            "Component 1: Anes-B evaluation",
            1,
            StudyRole.B,
            component_rows["study_component_1"],
        ),
        (
            "component_2_anes_a",
            "Component 2: Anes-A evaluation",
            2,
            StudyRole.A,
            component_rows["study_component_2"],
        ),
        (
            "component_3_anes_c",
            "Component 3: Anes-C evaluation",
            3,
            StudyRole.C,
            component_rows["study_component_3"],
        ),
        (
            "component_4_anes_d",
            "Component 4: Anes-D evaluation",
            4,
            StudyRole.D,
            component_rows["study_component_4"],
        ),
    )
    return tuple(
        StudyGoalSnapshot(
            key=key,
            label=label,
            study_component=study_component,
            role=role,
            completed_count=row.completed_case_count,
            goal_count=row.goal_case_count,
        )
        for key, label, study_component, role, row in row_specs
    )


def serialize_study_goal_snapshots(
    snapshots: tuple[StudyGoalSnapshot, ...],
) -> dict[str, Any]:
    return {
        "goals": [
            {
                **asdict(snapshot),
                "role": snapshot.role.value,
            }
            for snapshot in snapshots
        ]
    }


def anes_a_accrual_snapshot(
    session: Session,
    settings: Settings | None = None,
) -> StudyGoalSnapshot:
    return next(
        snapshot
        for snapshot in build_study_goal_snapshots(session, settings=settings)
        if snapshot.key == "anes_a_accrual"
    )


def reconcile_study_goal_milestones(
    session: Session,
    settings: Settings | None = None,
    *,
    source: str,
    actor_user_id: UUID | None = None,
) -> StudyGoalReconciliationResult:
    from study_app.services.study_goal_emails import (
        reconcile_study_goal_milestones as reconcile,
    )

    return reconcile(
        session,
        settings=settings,
        source=source,
        actor_user_id=actor_user_id,
    )


def reconcile_study_goals_at_startup(
    session_factory: Callable[[], Session],
    *,
    settings: Settings,
) -> None:
    """Detect preexisting milestones before the API begins serving writes."""

    with session_factory() as session:
        reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="api_startup",
        )
        session.commit()


__all__ = [
    "StudyGoalSnapshot",
    "anes_a_accrual_snapshot",
    "build_study_goal_snapshots",
    "reconcile_study_goal_milestones",
    "reconcile_study_goals_at_startup",
    "serialize_study_goal_snapshots",
]
