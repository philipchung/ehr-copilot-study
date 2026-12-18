from __future__ import annotations

from uuid import uuid4

import pytest
from study_app.models import AssignmentDecision, StudyRole, TaskWorkArtifact


def test_task_work_artifact_requires_attribution_block_id_on_construction() -> None:
    with pytest.raises(ValueError, match="TaskWorkArtifact.attribution_block_id is required"):
        TaskWorkArtifact(
            task_id=uuid4(),
            case_id=uuid4(),
            role=StudyRole.B,
            owner_user_id=uuid4(),
        )
    with pytest.raises(ValueError, match="TaskWorkArtifact.attribution_block_id is required"):
        TaskWorkArtifact(
            task_id=uuid4(),
            case_id=uuid4(),
            role=StudyRole.B,
            owner_user_id=uuid4(),
            attribution_block_id=None,
        )


def test_assignment_decision_requires_assignment_block_id_on_construction() -> None:
    with pytest.raises(ValueError, match="AssignmentDecision.assignment_block_id is required"):
        AssignmentDecision(
            case_id=uuid4(),
            role=StudyRole.B,
            assigned_user_id=uuid4(),
            task_id=uuid4(),
            task_work_artifact_id=uuid4(),
        )
    with pytest.raises(ValueError, match="AssignmentDecision.assignment_block_id is required"):
        AssignmentDecision(
            case_id=uuid4(),
            role=StudyRole.B,
            assigned_user_id=uuid4(),
            task_id=uuid4(),
            task_work_artifact_id=uuid4(),
            assignment_block_id=None,
        )
