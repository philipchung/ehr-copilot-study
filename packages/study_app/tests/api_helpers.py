# ruff: noqa: F401,F403

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlmodel import Session, select
from study_app.constants import CHART_REVIEW_SECTIONS, DEFAULT_BLOCK_CLOSE_GRACE_MINUTES
from study_app.models import (
    AdminNotification,
    AssignmentDecision,
    BackgroundJob,
    BlockPlanningDraft,
    BlockPreviewSnapshot,
    BlockStatus,
    Case,
    CaseArtifact,
    CaseEvent,
    CaseEventType,
    CaseParticipant,
    CaseStatus,
    ExportRun,
    ExportRunStatus,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    ReviewerEligibilityStatus,
    RuntimeSettings,
    StudyBlock,
    StudyRole,
    SubsetDecision,
    SystemEvent,
    SystemEventType,
    Task,
    TaskDraft,
    TaskEvent,
    TaskEventType,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskTimerState,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskWorkEditLease,
    User,
)
from study_app.schemas_shared import (
    DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD,
    DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD,
    DEFAULT_UTILITY_QUESTIONNAIRE,
)
from study_app.services.block_planner import _planner_inputs_for_cases
from study_app.services.block_planner_context import _get_block_cases
from study_app.services.block_planner_shared import _planner_inputs_exclusions_json
from study_app.services.blocks import planning_source_updated_at
from study_app.services.case_duplicates import sync_case_identity_key
from study_app.services.public_ids import (
    resolve_case_by_public_id,
    resolve_task_by_public_id,
    task_public_id,
)
from study_app.services.runtime_settings import (
    JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
    get_or_create_runtime_settings,
)
from study_app.services.study_clock import (
    _reconcile,
    _update_runtime_audit_fields,
    real_now_utc,
    settings_for_session,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_ownership import current_task_work_artifact
from study_app.sqltypes import sql_attr

from .helpers.auth import *
from .helpers.blocks import *
from .helpers.cases import *
from .helpers.clock import *
from .helpers.planner import *
from .helpers.tasks import *
from .helpers.workflow_commands import *


def _runtime_settings_state(app) -> list[dict[str, Any]]:
    with app.state.session_factory() as session:
        runtime_settings = session.exec(
            select(RuntimeSettings).order_by(RuntimeSettings.settings_key)
        ).all()
    return [runtime.model_dump(mode="json") for runtime in runtime_settings]


__all__ = [name for name in globals() if not name.startswith("__")]
