"""Devtools seed/bootstrap orchestration."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlmodel import select
from study_app.config import Settings
from study_app.db import create_engine_for_settings, create_session_factory
from study_app.models import BlockStatus, Case, UserRoleEligibility
from study_app.services.block_timing import shift_study_block_window, study_block_window
from study_app.services.devtools_core import upsert_block
from study_app.services.devtools_seed_cases import (
    seed_complete_block_cases,
    seed_phase_1_active_block_cases,
    seed_phase_2_active_block_cases,
    seed_phase_2_queue_block_cases,
)
from study_app.services.devtools_seed_operations import seed_operations_artifacts
from study_app.services.devtools_seed_users import (
    create_or_update_admin_user,
    demo_login_credentials,
    demo_usernames,
    seed_default_users,
    seed_demo_users,
    seed_users_from_file,
)
from study_app.services.runtime_settings import get_or_create_runtime_settings
from study_app.services.secondary_workflow_lifecycle import (
    rebuild_secondary_workflow_query_summary,
)
from study_app.services.study_sim_fixture import load_study_sim_fixture
from study_app.sqltypes import sql_attr

__all__ = [
    "create_or_update_admin_user",
    "get_demo_login_credentials",
    "get_demo_usernames",
    "seed_demo_data",
    "seed_demo_users",
    "seed_users_from_file",
]


def _configure_study_sim_review_pool(
    session,
    *,
    users,
    active_secondary_pool_usernames: tuple[str, ...],
) -> None:
    users_by_username = {user.username: user for user in users.values()}
    missing_usernames = set(active_secondary_pool_usernames) - set(users_by_username)
    if missing_usernames:
        missing = ", ".join(sorted(missing_usernames))
        raise ValueError(f"study_sim fixture references unknown active pool users: {missing}")

    active_pool_usernames = set(active_secondary_pool_usernames)
    for user in users.values():
        eligibility = session.exec(
            select(UserRoleEligibility).where(sql_attr(UserRoleEligibility.user_id) == user.id)
        ).first()
        if eligibility is None:
            continue
        eligibility.active_secondary_review_pool = user.username in active_pool_usernames
        session.add(eligibility)


def _seed_study_sim_data(session, *, settings: Settings) -> None:
    fixture = load_study_sim_fixture()
    users = seed_default_users(session, settings=settings)
    _configure_study_sim_review_pool(
        session,
        users=users,
        active_secondary_pool_usernames=fixture["active_secondary_review_pool"],
    )
    now = datetime.now(UTC)
    current_block_start, current_block_end = study_block_window(now, settings=settings)
    upsert_block(
        session,
        block_id="BLOCK-1",
        display_label="Block 1",
        start_at=current_block_start,
        end_at=current_block_end,
        phase=BlockStatus.PHASE_1_ACTIVE,
    )
    runtime = get_or_create_runtime_settings(session, settings=settings)
    runtime_defaults = fixture["runtime_defaults"]
    runtime.component_1_goal_cases = runtime_defaults["component_1_goal_cases"]
    runtime.component_4_goal_cases = runtime_defaults["component_4_goal_cases"]
    # Study-sim scenarios intentionally roll forward across multiple blocks.
    # Keep intake open on auto-created future blocks so the seeded workflow
    # continues to behave like the interactive simulation exercises expect.
    runtime.future_auto_created_blocks_intake_enabled = runtime_defaults[
        "future_auto_created_blocks_intake_enabled"
    ]
    session.add(runtime)


def seed_demo_data(*, settings: Settings, scenario: str) -> None:
    if scenario not in {"dev", "e2e", "study_sim"}:
        raise ValueError(f"Unsupported seed scenario: {scenario}")
    engine = create_engine_for_settings(settings)
    try:
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            session.info["settings"] = settings
            if session.exec(select(Case)).first() is not None:
                raise ValueError(
                    "Database already contains cases. Run reset-dev before seeding demo data."
                )

            if scenario == "study_sim":
                _seed_study_sim_data(session, settings=settings)
                rebuild_secondary_workflow_query_summary(session)
                session.commit()
                return

            users = seed_default_users(session, settings=settings)
            now = datetime.now(UTC)
            current_block_start, current_block_end = study_block_window(now, settings=settings)
            block_windows = [
                shift_study_block_window(
                    current_block_start,
                    block_count=-3,
                    settings=settings,
                ),
                shift_study_block_window(
                    current_block_start,
                    block_count=-2,
                    settings=settings,
                ),
                shift_study_block_window(
                    current_block_start,
                    block_count=-1,
                    settings=settings,
                ),
                (current_block_start, current_block_end),
            ]
            complete_block = upsert_block(
                session,
                block_id="BLOCK-1",
                display_label="Block 1",
                start_at=block_windows[0][0],
                end_at=block_windows[0][1],
                phase=BlockStatus.COMPLETE,
                intake_enabled=False,
            )
            phase_2_active_block = upsert_block(
                session,
                block_id="BLOCK-2",
                display_label="Block 2",
                start_at=block_windows[1][0],
                end_at=block_windows[1][1],
                phase=BlockStatus.PHASE_2_ACTIVE,
                intake_enabled=False,
            )
            phase_2_queue_block = upsert_block(
                session,
                block_id="BLOCK-3",
                display_label="Block 3",
                start_at=block_windows[2][0],
                end_at=block_windows[2][1],
                phase=BlockStatus.PHASE_2_QUEUE,
                intake_enabled=False,
            )
            phase_1_active_block = upsert_block(
                session,
                block_id="BLOCK-4",
                display_label="Block 4",
                start_at=block_windows[3][0],
                end_at=block_windows[3][1],
                phase=BlockStatus.PHASE_1_ACTIVE,
                intake_enabled=True,
            )

            seed_complete_block_cases(
                session,
                complete_block=complete_block,
                users=users,
                extra_density=scenario == "dev",
            )
            seed_phase_2_active_block_cases(
                session,
                phase_2_active_block=phase_2_active_block,
                users=users,
                extra_density=scenario == "dev",
            )
            seed_phase_2_queue_block_cases(
                session,
                phase_2_queue_block=phase_2_queue_block,
                users=users,
                extra_density=scenario == "dev",
            )
            seed_phase_1_active_block_cases(
                session,
                phase_1_active_block=phase_1_active_block,
                users=users,
                include_subset_only=False,
                extra_density=scenario == "dev",
            )
            seed_operations_artifacts(session, settings=settings)
            rebuild_secondary_workflow_query_summary(session)
            session.commit()
    finally:
        engine.dispose()


def get_demo_login_credentials() -> tuple[tuple[str, str], ...]:
    return demo_login_credentials()


def get_demo_usernames() -> tuple[str, ...]:
    return demo_usernames()
