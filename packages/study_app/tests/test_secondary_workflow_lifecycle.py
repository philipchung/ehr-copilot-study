from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, event, text
from sqlmodel import select
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    Case,
    CaseClassification,
    CaseStatus,
    RaterService,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    StudyBlock,
    StudyRole,
    SystemEvent,
    SystemEventType,
    Task,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.services import admin_workspace_projections
from study_app.services import secondary_workflow_lifecycle as lifecycle_api
from study_app.services.secondary_workflow_lifecycle import (
    QUERY_PROJECTION_MATERIALIZED_FIELDS,
    ConcernState,
    LifecycleSurface,
    OwnershipState,
    ProjectionContext,
    ProtocolDeviationAdapterResult,
    ReleasePolicyContext,
    ReleasePolicyName,
    SecondaryRoleSlotFacts,
    SecondaryRoleSlotFinding,
    SecondaryRoleSlotKey,
    SecondaryWorkflowFindingCategory,
    SecondaryWorkflowFindingCode,
    SecondaryWorkflowFindingOwner,
    SecondaryWorkflowFindingRepairability,
    SecondaryWorkflowFindingSeverity,
    SecondaryWorkflowInternalAdminActionStatus,
    SecondaryWorkflowPublicAdminActionStatus,
    SecondaryWorkflowReleaseKind,
    SecondaryWorkflowReleaseReasonCode,
    SecondaryWorkflowRestrictionEffects,
    WorkState,
    map_ownership_issue_to_finding,
    project_slot,
    protocol_deviation_findings_for_facts,
    query_case_matches_admin_action,
    query_projection_from_facts,
    query_projection_from_slot_projection,
    query_projection_matches_slot_admin_action,
    query_provider,
    release_action_for_slot,
    release_context_for_admin_surface,
    release_context_for_reviewer_release,
    release_surface_includes_restriction_effects,
    resolve_admin_query_projections_for_keys,
    resolve_slot,
    resolve_slots,
    summarize_findings,
)
from study_app.services.secondary_workflow_lifecycle import resolver as lifecycle_resolver

from .api_helpers import (
    _add_task_with_current_artifact,
    _ensure_current_assignment_artifact_for_task,
)


def _user(session, username: str) -> User:
    user = session.exec(select(User).where(User.username == username)).one()
    assert user is not None
    return user


def _default_block(session) -> StudyBlock:
    block = session.exec(select(StudyBlock)).first()
    assert block is not None
    return block


def _query_projection_public_action_matches(query_projection, admin_action: str) -> bool:
    if admin_action in {"none", "no_action"}:
        return query_projection.public_admin_action_status == "none"
    if admin_action == "action_required":
        return query_projection.public_admin_action_status != "none"
    if admin_action == "lifecycle_issue":
        return query_projection.has_visible_lifecycle_issue
    return query_projection.public_admin_action_status == admin_action


def _case(session, *, anes_a_user: User, block: StudyBlock, mrn: str = "LIFE-001") -> Case:
    case = Case(
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=anes_a_user.id,
        rater_service=RaterService.OR,
        patient_mrn=mrn,
        patient_first_name="Lifecycle",
        patient_last_name="Patient",
        procedure_date=datetime.now(UTC).date(),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="General Surgery",
        procedure_name="Lifecycle Test",
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
    )
    session.add(case)
    session.flush()
    session.refresh(case)
    return case


def _assigned_task(session, *, case: Case, reviewer: User, role: StudyRole = StudyRole.B) -> Task:
    task = _add_task_with_current_artifact(
        session,
        case_id=case.id,
        role=role,
        assignee_user_id=reviewer.id,
        status=TaskStatus.TASK_ASSIGNED,
    )
    _ensure_current_assignment_artifact_for_task(session, task=task, assigned_user_id=reviewer.id)
    session.flush()
    return task


def _concern(
    session,
    *,
    task: Task,
    reviewer: User,
    participant: User,
    status: ReviewerAssignmentConcernStatus,
) -> ReviewerAssignmentConcern:
    concern = ReviewerAssignmentConcern(
        task_id=task.id,
        case_id=task.case_id,
        assignment_decision_id=task.current_assignment_decision_id,
        task_work_artifact_id=task.current_work_artifact_id,
        reviewer_user_id=reviewer.id,
        participant_user_id=participant.id,
        status=status,
        opened_at=datetime.now(UTC),
        response_due_at=datetime.now(UTC) + timedelta(days=2),
    )
    session.add(concern)
    session.flush()
    return concern


def _admin_context() -> ProjectionContext:
    return ProjectionContext(actor_user_id=None, actor_role="admin", surface="detail")


def _reviewer_context(reviewer: User) -> ProjectionContext:
    return ProjectionContext(
        actor_user_id=reviewer.id,
        actor_role="reviewer",
        surface="detail",
    )


def _assignment_decision(
    session,
    *,
    task: Task,
    role: StudyRole,
    reviewer: User,
    artifact_id,
) -> AssignmentDecision:
    decision = AssignmentDecision(
        case_id=task.case_id,
        role=role,
        assigned_user_id=reviewer.id,
        task_id=task.id,
        task_work_artifact_id=artifact_id,
        assignment_block_id=_default_block(session).id,
        decided_at=datetime.now(UTC),
    )
    session.add(decision)
    session.flush()
    return decision


def _clear_assigned_facts(
    *,
    assignee_user_id=None,
    concern_state: ConcernState = ConcernState.NONE,
) -> SecondaryRoleSlotFacts:
    return SecondaryRoleSlotFacts(
        case_id=uuid4(),
        role=StudyRole.B,
        task_uuid=uuid4(),
        public_task_id="LIFE-TASK",
        assignee_user_id=assignee_user_id or uuid4(),
        current_assignment_id=uuid4(),
        current_artifact_id=uuid4(),
        ownership_state=OwnershipState.ASSIGNED,
        work_state=WorkState.NOT_STARTED,
        concern_state=concern_state,
        findings=(),
    )


EXPECTED_QUERY_PROJECTION_MATERIALIZED_FIELDS = (
    "case_id",
    "role",
    "task_uuid",
    "visible_finding_status",
    "visible_primary_finding_code",
    "visible_finding_categories",
    "public_admin_action_status",
    "public_lifecycle_issue_status",
    "has_visible_lifecycle_finding",
    "has_visible_lifecycle_action",
    "has_visible_needs_reassignment",
    "has_visible_assignment_concern_escalated",
    "has_visible_protocol_deviation",
    "has_visible_blocking_integrity",
    "has_visible_lifecycle_issue",
    "internal_finding_status",
    "internal_primary_finding_code",
    "internal_finding_categories",
    "internal_admin_action_status",
    "internal_lifecycle_issue_status",
    "has_internal_lifecycle_finding",
    "has_internal_lifecycle_action",
    "has_internal_needs_reassignment",
    "has_internal_assignment_concern_escalated",
    "has_internal_protocol_deviation",
    "has_internal_blocking_integrity",
    "has_internal_pending_reviewer_concern",
    "has_internal_lifecycle_issue",
    "visible_admin_action_sort_priority",
)
LEGACY_QUERY_PROJECTION_FIELD_NAMES = {
    "finding_status",
    "primary_finding_code",
    "admin_action_status",
    "has_any_lifecycle_finding",
    "all_categories",
    "has_reassignment",
    "has_escalated_concern",
    "has_protocol_deviation",
    "has_blocking_integrity",
    "has_pending_reviewer_concern",
    "has_lifecycle_issue",
    "sort_priority",
}


def _finding(
    *,
    code: SecondaryWorkflowFindingCode,
    category: SecondaryWorkflowFindingCategory,
    severity: SecondaryWorkflowFindingSeverity,
    owner: SecondaryWorkflowFindingOwner,
) -> SecondaryRoleSlotFinding:
    return SecondaryRoleSlotFinding(
        code=code,
        category=category,
        severity=severity,
        owner=owner,
    )


def test_release_policy_unknown_policy_fails_closed() -> None:
    action = release_action_for_slot(
        _clear_assigned_facts(),
        context=ReleasePolicyContext(
            actor_user_id=None,
            actor_role="admin",
            policy="unknown_release_policy",  # type: ignore[arg-type]
            surface="detail",
        ),
    )

    assert action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert action.reason_code == SecondaryWorkflowReleaseReasonCode.BAD_REQUEST


def test_projection_unknown_actor_role_fails_closed_release_action() -> None:
    projection = project_slot(
        _clear_assigned_facts(),
        context=ProjectionContext(
            actor_user_id=None,
            actor_role="workflow_owner",  # type: ignore[arg-type]
            surface="detail",
        ),
    )

    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert projection.release_action.reason_code == SecondaryWorkflowReleaseReasonCode.BAD_REQUEST


def test_query_projection_contract_uses_explicit_visible_and_internal_field_names() -> None:
    query_projection = query_projection_from_facts(
        _clear_assigned_facts(),
        context=_admin_context(),
    )

    assert QUERY_PROJECTION_MATERIALIZED_FIELDS == (EXPECTED_QUERY_PROJECTION_MATERIALIZED_FIELDS)
    assert set(EXPECTED_QUERY_PROJECTION_MATERIALIZED_FIELDS) <= set(
        query_projection.__dataclass_fields__
    )
    assert LEGACY_QUERY_PROJECTION_FIELD_NAMES.isdisjoint(query_projection.__dataclass_fields__)


@pytest.mark.parametrize(
    ("finding", "expected_status", "expected_admin_action", "expected_flags"),
    [
        (None, "none", "none", set()),
        (
            SecondaryRoleSlotFinding(
                code=SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT,
                category=SecondaryWorkflowFindingCategory.REASSIGNMENT,
                severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                owner=SecondaryWorkflowFindingOwner.ADMIN,
            ),
            "action_required",
            "needs_reassignment",
            {"has_visible_needs_reassignment"},
        ),
        (
            SecondaryRoleSlotFinding(
                code=SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED,
                category=SecondaryWorkflowFindingCategory.CONCERN,
                severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                owner=SecondaryWorkflowFindingOwner.ADMIN,
            ),
            "action_required",
            "assignment_concern_escalated",
            {"has_visible_assignment_concern_escalated"},
        ),
        (
            SecondaryRoleSlotFinding(
                code=SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED,
                category=SecondaryWorkflowFindingCategory.PROTOCOL,
                severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                owner=SecondaryWorkflowFindingOwner.ADMIN,
            ),
            "action_required",
            "protocol_deviation",
            {"has_visible_protocol_deviation"},
        ),
        (
            SecondaryRoleSlotFinding(
                code=SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
                category=SecondaryWorkflowFindingCategory.INTEGRITY,
                severity=SecondaryWorkflowFindingSeverity.BLOCKED,
                owner=SecondaryWorkflowFindingOwner.SYSTEM,
            ),
            "blocked",
            "lifecycle_issue",
            {"has_visible_blocking_integrity", "has_visible_lifecycle_issue"},
        ),
    ],
)
def test_query_projection_contract_maps_filter_relevant_projection_fields(
    finding,
    expected_status,
    expected_admin_action,
    expected_flags,
) -> None:
    facts = _clear_assigned_facts(
        concern_state=(
            ConcernState.ESCALATED_TO_ADMIN
            if finding and finding.code == SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED
            else ConcernState.NONE
        )
    )
    if finding is not None:
        facts = replace(facts, findings=(finding,))

    projection = project_slot(facts, context=_admin_context())
    query_projection = query_projection_from_slot_projection(
        projection,
        context=_admin_context(),
    )

    assert query_projection.case_id == facts.case_id
    assert query_projection.role == facts.role
    assert query_projection.task_uuid == facts.task_uuid
    assert query_projection.visible_finding_status == expected_status
    assert query_projection.visible_finding_status == projection.finding_summary.status
    assert query_projection.visible_primary_finding_code == projection.finding_summary.primary_code
    assert query_projection.visible_finding_categories == projection.finding_summary.categories
    assert query_projection.has_visible_lifecycle_finding is (expected_status != "none")
    assert query_projection.has_visible_lifecycle_action is (expected_status != "none")
    assert query_projection.has_internal_lifecycle_finding is (finding is not None)
    assert query_projection.has_internal_lifecycle_action is (expected_status != "none")
    assert query_projection.internal_admin_action_status == expected_admin_action
    assert query_projection.has_visible_needs_reassignment is (
        "has_visible_needs_reassignment" in expected_flags
    )
    assert query_projection.has_visible_assignment_concern_escalated is (
        "has_visible_assignment_concern_escalated" in expected_flags
    )
    assert query_projection.has_visible_protocol_deviation is (
        "has_visible_protocol_deviation" in expected_flags
    )
    assert query_projection.has_visible_blocking_integrity is (
        "has_visible_blocking_integrity" in expected_flags
    )
    assert query_projection.has_visible_lifecycle_issue is (
        "has_visible_lifecycle_issue" in expected_flags
    )
    assert query_projection.visible_admin_action_sort_priority >= 0


def test_query_projection_filter_matcher_uses_lifecycle_finding_status() -> None:
    blocked_finding = SecondaryRoleSlotFinding(
        code=SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        category=SecondaryWorkflowFindingCategory.INTEGRITY,
        severity=SecondaryWorkflowFindingSeverity.BLOCKED,
        owner=SecondaryWorkflowFindingOwner.SYSTEM,
    )
    projection = query_projection_from_facts(
        replace(_clear_assigned_facts(), findings=(blocked_finding,)),
        context=_admin_context(),
    )

    assert query_projection_matches_slot_admin_action(projection, None) is True
    assert query_projection_matches_slot_admin_action(projection, "action_required") is False
    assert query_projection_matches_slot_admin_action(projection, "lifecycle_issue") is True
    assert query_projection_matches_slot_admin_action(projection, "no_action") is True
    assert query_projection_matches_slot_admin_action(projection, "needs_reassignment") is False


def test_query_projection_admin_context_keeps_pending_reviewer_concern_non_actionable() -> None:
    pending_finding = SecondaryRoleSlotFinding(
        code=SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_PENDING,
        category=SecondaryWorkflowFindingCategory.CONCERN,
        severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
        owner=SecondaryWorkflowFindingOwner.REVIEWER,
    )
    facts = replace(
        _clear_assigned_facts(concern_state=ConcernState.PENDING_REVIEWER_RESPONSE),
        findings=(pending_finding,),
    )

    project_slot(facts, context=_admin_context())
    project_slot(
        facts,
        context=ProjectionContext(
            actor_user_id=facts.assignee_user_id,
            actor_role="reviewer",
            surface="detail",
        ),
    )

    admin_query_projection = query_projection_from_facts(
        facts,
        context=_admin_context(),
    )
    assert admin_query_projection.visible_finding_status == "none"
    assert admin_query_projection.public_admin_action_status == "none"
    assert admin_query_projection.internal_admin_action_status == "lifecycle_issue"
    assert admin_query_projection.public_lifecycle_issue_status == "none"
    assert admin_query_projection.internal_lifecycle_issue_status == "hidden"
    assert admin_query_projection.has_visible_lifecycle_finding is False
    assert admin_query_projection.has_visible_lifecycle_action is False
    assert admin_query_projection.has_internal_lifecycle_finding is True
    assert admin_query_projection.has_internal_pending_reviewer_concern is True
    assert admin_query_projection.has_internal_lifecycle_issue is True
    assert admin_query_projection.has_visible_lifecycle_issue is False
    assert (
        query_projection_matches_slot_admin_action(
            admin_query_projection,
            "action_required",
        )
        is False
    )
    assert (
        query_projection_matches_slot_admin_action(
            admin_query_projection,
            "lifecycle_issue",
        )
        is False
    )
    assert query_projection_matches_slot_admin_action(admin_query_projection, "no_action") is True
    with pytest.raises(ValueError, match="admin-query/public-bucket only"):
        query_projection_from_facts(
            facts,
            context=ProjectionContext(
                actor_user_id=facts.assignee_user_id,
                actor_role="reviewer",
                surface="detail",
            ),
        )


def test_query_projection_rejects_diagnostic_contexts() -> None:
    pending_finding = _finding(
        code=SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_PENDING,
        category=SecondaryWorkflowFindingCategory.CONCERN,
        severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
        owner=SecondaryWorkflowFindingOwner.REVIEWER,
    )
    facts = replace(
        _clear_assigned_facts(concern_state=ConcernState.PENDING_REVIEWER_RESPONSE),
        findings=(pending_finding,),
    )

    projection = query_projection_from_facts(
        facts,
        context=_admin_context(),
    )

    assert projection.visible_finding_status == "none"
    assert projection.internal_lifecycle_issue_status == "hidden"
    assert query_projection_matches_slot_admin_action(projection, "no_action") is True
    with pytest.raises(ValueError, match="does not accept diagnostic contexts"):
        query_projection_from_facts(
            facts,
            context=ProjectionContext(
                actor_user_id=None,
                actor_role="admin",
                surface="detail",
                include_diagnostics=True,
            ),
        )


def test_query_projection_case_matcher_uses_visible_public_buckets() -> None:
    hidden_pending_projection = query_projection_from_facts(
        replace(
            _clear_assigned_facts(concern_state=ConcernState.PENDING_REVIEWER_RESPONSE),
            findings=(
                _finding(
                    code=SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_PENDING,
                    category=SecondaryWorkflowFindingCategory.CONCERN,
                    severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                    owner=SecondaryWorkflowFindingOwner.REVIEWER,
                ),
            ),
        ),
        context=_admin_context(),
    )
    clear_projection = query_projection_from_facts(
        _clear_assigned_facts(),
        context=_admin_context(),
    )
    reassignment_projection = query_projection_from_facts(
        replace(
            _clear_assigned_facts(),
            findings=(
                _finding(
                    code=SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT,
                    category=SecondaryWorkflowFindingCategory.REASSIGNMENT,
                    severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                    owner=SecondaryWorkflowFindingOwner.ADMIN,
                ),
            ),
        ),
        context=_admin_context(),
    )
    protocol_projection = query_projection_from_facts(
        _clear_assigned_facts(),
        context=_admin_context(),
        adapter_findings=(
            _finding(
                code=SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED,
                category=SecondaryWorkflowFindingCategory.PROTOCOL,
                severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                owner=SecondaryWorkflowFindingOwner.ADMIN,
            ),
        ),
    )

    no_visible_action_case = (hidden_pending_projection, clear_projection)
    multiple_visible_action_case = (reassignment_projection, protocol_projection)

    assert (
        query_case_matches_admin_action(
            no_visible_action_case,
            admin_action="no_action",
        )
        is True
    )
    assert (
        query_case_matches_admin_action(
            no_visible_action_case,
            admin_action="action_required",
        )
        is False
    )
    assert (
        query_case_matches_admin_action(
            no_visible_action_case,
            admin_action="lifecycle_issue",
        )
        is False
    )
    assert (
        query_case_matches_admin_action(
            multiple_visible_action_case,
            admin_action="multiple",
        )
        is True
    )
    assert (
        query_case_matches_admin_action(
            multiple_visible_action_case,
            admin_action="needs_reassignment",
        )
        is True
    )
    assert (
        query_case_matches_admin_action(
            multiple_visible_action_case,
            admin_action="protocol_deviation",
        )
        is True
    )
    assert (
        query_case_matches_admin_action(
            multiple_visible_action_case,
            admin_action="no_action",
        )
        is False
    )


def test_query_projection_from_facts_does_not_call_release_policy(monkeypatch) -> None:
    def fail_release_policy(*_args, **_kwargs):
        raise AssertionError("query projection must not call release policy")

    monkeypatch.setattr(
        "study_app.services.secondary_workflow_lifecycle.projection.release_action_for_slot",
        fail_release_policy,
    )

    projection = query_projection_from_facts(
        _clear_assigned_facts(),
        context=_admin_context(),
    )

    assert projection.public_admin_action_status == "none"
    assert projection.has_visible_lifecycle_finding is False


def test_query_projection_adapter_findings_obey_admin_bucket_visibility() -> None:
    protocol_finding = SecondaryRoleSlotFinding(
        code=SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED,
        category=SecondaryWorkflowFindingCategory.PROTOCOL,
        severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
        owner=SecondaryWorkflowFindingOwner.ADMIN,
        repairability=SecondaryWorkflowFindingRepairability.NOT_REPAIRABLE,
    )
    facts = _clear_assigned_facts()

    admin_projection = query_projection_from_facts(
        facts,
        context=_admin_context(),
        adapter_findings=(protocol_finding,),
    )
    assert admin_projection.public_admin_action_status == "protocol_deviation"
    assert admin_projection.has_visible_lifecycle_finding is True
    assert admin_projection.has_visible_protocol_deviation is True
    assert admin_projection.has_internal_protocol_deviation is True
    with pytest.raises(ValueError, match="admin-query/public-bucket only"):
        query_projection_from_facts(
            facts,
            context=ProjectionContext(
                actor_user_id=facts.assignee_user_id,
                actor_role="reviewer",
                surface="detail",
            ),
            adapter_findings=(protocol_finding,),
        )


@pytest.mark.parametrize(
    (
        "canonical_finding",
        "expected_primary_code",
        "expected_public_admin_action",
        "expected_lifecycle_issue_visible",
    ),
    [
        (
            _finding(
                code=SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT,
                category=SecondaryWorkflowFindingCategory.REASSIGNMENT,
                severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                owner=SecondaryWorkflowFindingOwner.ADMIN,
            ),
            SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT,
            "needs_reassignment",
            False,
        ),
        (
            _finding(
                code=SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED,
                category=SecondaryWorkflowFindingCategory.CONCERN,
                severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                owner=SecondaryWorkflowFindingOwner.ADMIN,
            ),
            SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED,
            "assignment_concern_escalated",
            False,
        ),
        (
            _finding(
                code=SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
                category=SecondaryWorkflowFindingCategory.INTEGRITY,
                severity=SecondaryWorkflowFindingSeverity.BLOCKED,
                owner=SecondaryWorkflowFindingOwner.SYSTEM,
            ),
            SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
            "none",
            True,
        ),
    ],
)
def test_query_projection_adapter_findings_preserve_canonical_summary_priority(
    canonical_finding: SecondaryRoleSlotFinding,
    expected_primary_code: SecondaryWorkflowFindingCode,
    expected_public_admin_action: str,
    expected_lifecycle_issue_visible: bool,
) -> None:
    protocol_finding = _finding(
        code=SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED,
        category=SecondaryWorkflowFindingCategory.PROTOCOL,
        severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
        owner=SecondaryWorkflowFindingOwner.ADMIN,
    )

    projection = query_projection_from_facts(
        replace(_clear_assigned_facts(), findings=(canonical_finding,)),
        context=_admin_context(),
        adapter_findings=(protocol_finding,),
    )

    assert projection.visible_primary_finding_code == expected_primary_code
    assert projection.public_admin_action_status == expected_public_admin_action
    assert projection.has_visible_protocol_deviation is True
    assert projection.has_visible_lifecycle_issue is expected_lifecycle_issue_visible
    assert query_projection_matches_slot_admin_action(
        projection,
        "protocol_deviation",
    )


def test_query_projection_ignores_diagnostic_projection_visibility() -> None:
    pending_finding = SecondaryRoleSlotFinding(
        code=SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_PENDING,
        category=SecondaryWorkflowFindingCategory.CONCERN,
        severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
        owner=SecondaryWorkflowFindingOwner.REVIEWER,
    )
    facts = replace(
        _clear_assigned_facts(concern_state=ConcernState.PENDING_REVIEWER_RESPONSE),
        findings=(pending_finding,),
    )
    diagnostic_projection = project_slot(
        facts,
        context=ProjectionContext(
            actor_user_id=None,
            actor_role="admin",
            surface="detail",
            include_diagnostics=True,
        ),
    )

    query_projection = query_projection_from_slot_projection(
        diagnostic_projection,
        context=_admin_context(),
    )

    assert diagnostic_projection.finding_summary.status == "action_required"
    assert query_projection.visible_finding_status == "none"
    assert query_projection.public_admin_action_status == "none"
    assert query_projection.internal_lifecycle_issue_status == "hidden"


def test_query_projection_slot_filter_uses_bucket_membership_not_primary_status() -> None:
    reassignment_finding = SecondaryRoleSlotFinding(
        code=SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT,
        category=SecondaryWorkflowFindingCategory.REASSIGNMENT,
        severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
        owner=SecondaryWorkflowFindingOwner.ADMIN,
    )
    blocked_finding = SecondaryRoleSlotFinding(
        code=SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        category=SecondaryWorkflowFindingCategory.INTEGRITY,
        severity=SecondaryWorkflowFindingSeverity.BLOCKED,
        owner=SecondaryWorkflowFindingOwner.SYSTEM,
    )
    projection = query_projection_from_facts(
        replace(_clear_assigned_facts(), findings=(reassignment_finding, blocked_finding)),
        context=_admin_context(),
    )

    assert projection.internal_admin_action_status == "lifecycle_issue"
    assert projection.public_admin_action_status == "none"
    assert query_projection_matches_slot_admin_action(
        projection,
        "needs_reassignment",
    )
    assert query_projection_matches_slot_admin_action(projection, "lifecycle_issue")


def test_query_projection_case_matcher_uses_case_level_semantics() -> None:
    clear_slot = query_projection_from_facts(
        replace(_clear_assigned_facts(), role=StudyRole.C),
        context=_admin_context(),
    )
    reassignment_slot = query_projection_from_facts(
        replace(
            _clear_assigned_facts(),
            role=StudyRole.B,
            findings=(
                SecondaryRoleSlotFinding(
                    code=SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT,
                    category=SecondaryWorkflowFindingCategory.REASSIGNMENT,
                    severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                    owner=SecondaryWorkflowFindingOwner.ADMIN,
                ),
            ),
        ),
        context=_admin_context(),
    )

    assert query_projection_matches_slot_admin_action(clear_slot, "no_action")
    assert not query_case_matches_admin_action(
        (clear_slot, reassignment_slot),
        has_case_level_protocol_deviation=False,
        admin_action="no_action",
    )
    assert query_case_matches_admin_action(
        (clear_slot,),
        has_case_level_protocol_deviation=True,
        admin_action="protocol_deviation",
    )
    assert not query_projection_matches_slot_admin_action(
        clear_slot,
        "protocol_deviation",
    )


def test_release_policy_unknown_surface_fails_closed() -> None:
    action = release_action_for_slot(
        _clear_assigned_facts(),
        context=ReleasePolicyContext(
            actor_user_id=None,
            actor_role="admin",
            policy="admin_generic_release",
            surface="summary",  # type: ignore[arg-type]
        ),
    )

    assert action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert action.reason_code == SecondaryWorkflowReleaseReasonCode.BAD_REQUEST


def test_release_policy_actor_policy_mismatch_fails_closed() -> None:
    action = release_action_for_slot(
        _clear_assigned_facts(concern_state=ConcernState.PENDING_REVIEWER_RESPONSE),
        context=ReleasePolicyContext(
            actor_user_id=uuid4(),
            actor_role="admin",
            policy="reviewer_initiated_release",
            surface="detail",
        ),
    )

    assert action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert action.reason_code == SecondaryWorkflowReleaseReasonCode.BAD_REQUEST


def test_release_context_for_reviewer_release_uses_reviewer_policy() -> None:
    reviewer_id = uuid4()
    context = ProjectionContext(
        actor_user_id=reviewer_id,
        actor_role="reviewer",
        surface="detail",
    )

    release_context = release_context_for_reviewer_release(context)
    projection = project_slot(
        _clear_assigned_facts(
            assignee_user_id=reviewer_id,
            concern_state=ConcernState.PENDING_REVIEWER_RESPONSE,
        ),
        context=context,
        release_context=release_context,
    )

    assert release_context.actor_user_id == reviewer_id
    assert release_context.actor_role == "reviewer"
    assert release_context.policy == "reviewer_initiated_release"
    assert release_context.surface == "detail"
    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.ENABLED


def test_project_slot_rejects_mismatched_release_context() -> None:
    reviewer_id = uuid4()
    projection = project_slot(
        _clear_assigned_facts(assignee_user_id=reviewer_id),
        context=ProjectionContext(
            actor_user_id=reviewer_id,
            actor_role="reviewer",
            surface="detail",
        ),
        release_context=ReleasePolicyContext(
            actor_user_id=None,
            actor_role="admin",
            policy="admin_generic_release",
            surface="bulk_preview",
            include_restriction_effects=True,
            restriction_effects=SecondaryWorkflowRestrictionEffects(
                will_ensure_restrictions=True,
                ensure_count=1,
                create_new_count=1,
                reuse_existing_count=0,
                restricted_user_ids=(reviewer_id,),
            ),
        ),
    )

    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert projection.release_action.reason_code == SecondaryWorkflowReleaseReasonCode.BAD_REQUEST
    assert projection.release_action.restriction_effects is None


def test_project_slot_rejects_conflicting_release_policy_arguments() -> None:
    projection = project_slot(
        _clear_assigned_facts(concern_state=ConcernState.PENDING_REVIEWER_RESPONSE),
        context=ProjectionContext(
            actor_user_id=None,
            actor_role="admin",
            surface="detail",
        ),
        release_context=ReleasePolicyContext(
            actor_user_id=None,
            actor_role="admin",
            policy="admin_generic_release",
            surface="detail",
        ),
        release_policy="reviewer_initiated_release",
    )

    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert projection.release_action.reason_code == SecondaryWorkflowReleaseReasonCode.BAD_REQUEST


def test_release_policy_requires_public_task_id_for_enabled_action() -> None:
    action = release_action_for_slot(
        replace(_clear_assigned_facts(), public_task_id=None),
        context=ReleasePolicyContext(
            actor_user_id=None,
            actor_role="admin",
            policy="admin_generic_release",
            surface="detail",
        ),
    )

    assert action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert action.reason_code == SecondaryWorkflowReleaseReasonCode.OWNERSHIP_INCONSISTENT
    assert action.task_id is None
    assert action.task_uuid is None


def test_release_policy_omits_incomplete_command_targets() -> None:
    for facts in (
        replace(_clear_assigned_facts(), public_task_id=None),
        replace(_clear_assigned_facts(), task_uuid=None),
    ):
        action = release_action_for_slot(
            facts,
            context=ReleasePolicyContext(
                actor_user_id=None,
                actor_role="admin",
                policy="admin_generic_release",
                surface="detail",
            ),
        )

        assert action.kind != SecondaryWorkflowReleaseKind.ENABLED
        assert action.task_id is None
        assert action.task_uuid is None


def test_release_policy_core_does_not_own_display_reason_copy() -> None:
    action = release_action_for_slot(
        replace(_clear_assigned_facts(), task_uuid=None, public_task_id=None),
        context=ReleasePolicyContext(
            actor_user_id=None,
            actor_role="admin",
            policy="admin_generic_release",
            surface="detail",
        ),
    )

    assert action.kind == SecondaryWorkflowReleaseKind.NO_TARGET
    assert action.reason_code == SecondaryWorkflowReleaseReasonCode.TASK_MISSING
    assert action.reason is None


def test_reviewer_projection_diagnostics_do_not_expose_admin_owned_findings() -> None:
    facts = replace(
        _clear_assigned_facts(),
        findings=(
            SecondaryRoleSlotFinding(
                code=SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED,
                category=SecondaryWorkflowFindingCategory.CONCERN,
                severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                owner=SecondaryWorkflowFindingOwner.ADMIN,
            ),
        ),
    )

    projection = project_slot(
        facts,
        context=ProjectionContext(
            actor_user_id=facts.assignee_user_id,
            actor_role="reviewer",
            surface="detail",
            include_diagnostics=True,
        ),
    )

    assert projection.findings == ()
    assert projection.finding_summary.status == "none"


def test_lifecycle_contract_types_exported_from_package_api() -> None:
    surface: LifecycleSurface = "detail"
    policy_name: ReleasePolicyName = "admin_generic_release"
    public_admin_status: SecondaryWorkflowPublicAdminActionStatus = "none"
    internal_admin_status: SecondaryWorkflowInternalAdminActionStatus = "lifecycle_issue"

    assert surface == "detail"
    assert policy_name == "admin_generic_release"
    assert public_admin_status == "none"
    assert internal_admin_status == "lifecycle_issue"
    assert ProtocolDeviationAdapterResult(
        findings_by_key={},
        case_level_protocol_case_ids=frozenset(),
    )
    assert callable(protocol_deviation_findings_for_facts)
    assert "query_projection_matches_admin_action" not in lifecycle_api.__all__
    assert "query_projections_from_slot_projections" not in lifecycle_api.__all__
    assert "SecondaryWorkflowQueryAdminActionStatus" not in lifecycle_api.__all__


def test_ownership_issue_mapper_includes_stale_concern_sources() -> None:
    expected_repairability = {
        "stale_concern_ownership": SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE,
        "active_concern_reviewer_mismatch": SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE,
        "active_concern_on_released_task": SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE,
        "released_concern_task_still_assigned_to_reviewer": (
            SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE
        ),
    }

    for source_issue, repairability in expected_repairability.items():
        finding = map_ownership_issue_to_finding(
            source_issue,
            entity_ids={"task_id": uuid4()},
        )

        assert finding.code == SecondaryWorkflowFindingCode.STALE_CONCERN_OWNERSHIP
        assert finding.repairability == repairability
        assert finding.context["source_issue"] == source_issue


def test_resolve_slot_returns_no_task_facts_and_no_target_release(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    assert facts.ownership_state == OwnershipState.NO_TASK
    assert facts.work_state == WorkState.UNKNOWN
    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.NO_TARGET
    assert projection.release_action.reason_code == SecondaryWorkflowReleaseReasonCode.TASK_MISSING
    assert projection.release_action.task_id is None
    assert projection.release_action.task_uuid is None


def test_resolve_slot_returns_unassigned_facts_and_disabled_release(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-002",
        )
        task = Task(case_id=case.id, role=StudyRole.B, status=TaskStatus.TASK_NEEDS_REASSIGNMENT)
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    assert facts.ownership_state == OwnershipState.UNASSIGNED
    assert facts.work_state == WorkState.NOT_STARTED
    assert SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT in {
        finding.code for finding in facts.findings
    }
    assert projection.finding_summary.status == "action_required"
    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert (
        projection.release_action.reason_code
        == SecondaryWorkflowReleaseReasonCode.TASK_NOT_ASSIGNED
    )


def test_resolve_slot_blocks_reassignment_task_with_assignee(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-002A",
        )
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=reviewer.id,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        )
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    assert facts.ownership_state == OwnershipState.ASSIGNED
    assert "released_task_has_assignee" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }
    assert projection.finding_summary.status == "blocked"
    assert projection.release_action.reason_code == (
        SecondaryWorkflowReleaseReasonCode.OWNERSHIP_INCONSISTENT
    )
    assert SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT in {
        finding.code for finding in facts.findings
    }


def test_terminal_unassigned_task_returns_terminal_release_reason(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-002B",
        )
        task = Task(case_id=case.id, role=StudyRole.B, status=TaskStatus.TASK_SUPERSEDED)
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    assert facts.ownership_state == OwnershipState.UNASSIGNED
    assert facts.work_state == WorkState.TERMINAL
    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert projection.release_action.reason_code == SecondaryWorkflowReleaseReasonCode.TASK_TERMINAL


def test_resolve_slot_returns_assigned_clear_facts_and_enabled_release(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-003",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    assert facts.task_uuid == task.id
    assert facts.ownership_state == OwnershipState.ASSIGNED
    assert facts.work_state == WorkState.NOT_STARTED
    assert facts.findings == ()
    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.ENABLED
    assert projection.release_action.reason_code is None


@pytest.mark.parametrize("role", [StudyRole.B, StudyRole.C, StudyRole.D])
def test_secondary_roles_share_clear_assignment_and_reassignment_contract(
    app_client,
    role: StudyRole,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        clear_case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn=f"LIFE-PARITY-CLEAR-{role.value}",
        )
        clear_task = _assigned_task(session, case=clear_case, reviewer=reviewer, role=role)
        reassignment_case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn=f"LIFE-PARITY-REASSIGN-{role.value}",
        )
        reassignment_task = Task(
            case_id=reassignment_case.id,
            role=role,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        )
        session.add(reassignment_task)
        session.flush()

        facts_by_key = resolve_slots(
            session,
            (
                SecondaryRoleSlotKey(case_id=clear_case.id, role=role),
                SecondaryRoleSlotKey(case_id=reassignment_case.id, role=role),
            ),
        )

    clear_facts = facts_by_key[SecondaryRoleSlotKey(case_id=clear_case.id, role=role)]
    reassignment_facts = facts_by_key[SecondaryRoleSlotKey(case_id=reassignment_case.id, role=role)]
    assert clear_facts.task_uuid == clear_task.id
    assert clear_facts.role == role
    assert clear_facts.ownership_state == OwnershipState.ASSIGNED
    assert clear_facts.findings == ()
    assert project_slot(clear_facts, context=_admin_context()).release_action.kind == (
        SecondaryWorkflowReleaseKind.ENABLED
    )
    assert reassignment_facts.task_uuid == reassignment_task.id
    assert reassignment_facts.role == role
    assert reassignment_facts.ownership_state == OwnershipState.UNASSIGNED
    assert SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT in {
        finding.code for finding in reassignment_facts.findings
    }


def test_query_projection_parity_with_resolved_admin_projection_matrix(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        anes_a_user = _user(session, "rater1")
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")
        block = _default_block(session)
        no_task_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-NO-TASK",
        )
        clear_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-CLEAR",
        )
        _assigned_task(session, case=clear_case, reviewer=reviewer)
        reassignment_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-REASSIGN",
        )
        session.add(
            Task(
                case_id=reassignment_case.id,
                role=StudyRole.B,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            )
        )
        escalated_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-ESCALATED",
        )
        escalated_task = _assigned_task(session, case=escalated_case, reviewer=reviewer)
        _concern(
            session,
            task=escalated_task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
        )
        session.flush()

        keys = (
            SecondaryRoleSlotKey(case_id=no_task_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=clear_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=reassignment_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=escalated_case.id, role=StudyRole.B),
        )
        facts_by_key = resolve_slots(session, keys)
        projections_by_key = {
            key: project_slot(facts_by_key[key], context=_admin_context()) for key in keys
        }
        query_projections_by_key = {
            key: query_projection_from_slot_projection(
                projection,
                context=_admin_context(),
            )
            for key, projection in projections_by_key.items()
        }

    expected_admin_action_by_key = {
        SecondaryRoleSlotKey(case_id=no_task_case.id, role=StudyRole.B): "none",
        SecondaryRoleSlotKey(case_id=clear_case.id, role=StudyRole.B): "none",
        SecondaryRoleSlotKey(case_id=reassignment_case.id, role=StudyRole.B): (
            "needs_reassignment"
        ),
        SecondaryRoleSlotKey(case_id=escalated_case.id, role=StudyRole.B): (
            "assignment_concern_escalated"
        ),
    }
    for key, projection in projections_by_key.items():
        query_projection = query_projections_by_key[key]
        assert query_projection.case_id == key.case_id
        assert query_projection.role == key.role
        assert query_projection.task_uuid == projection.facts.task_uuid
        assert query_projection.visible_finding_status == projection.finding_summary.status
        assert (
            query_projection.visible_primary_finding_code == projection.finding_summary.primary_code
        )
        assert query_projection.visible_finding_categories == projection.finding_summary.categories
        assert query_projection.has_visible_lifecycle_finding is (
            projection.finding_summary.status != "none"
        )
        assert query_projection.has_internal_lifecycle_finding is bool(projection.facts.findings)
        assert query_projection.internal_admin_action_status == expected_admin_action_by_key[key]


def test_query_provider_adds_task_protocol_and_keeps_case_protocol_separate(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        anes_a_user = _user(session, "rater1")
        reviewer = _user(session, "rater2")
        block = _default_block(session)
        task_protocol_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROTOCOL-TASK",
        )
        task_protocol_task = _assigned_task(
            session,
            case=task_protocol_case,
            reviewer=reviewer,
        )
        case_protocol_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROTOCOL-CASE",
        )
        _assigned_task(
            session,
            case=case_protocol_case,
            reviewer=reviewer,
        )
        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=task_protocol_case.id,
                    task_id=task_protocol_task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "task protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case_protocol_case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "case protocol"},
                ),
            ]
        )
        session.commit()

        task_key = SecondaryRoleSlotKey(case_id=task_protocol_case.id, role=StudyRole.B)
        case_key = SecondaryRoleSlotKey(case_id=case_protocol_case.id, role=StudyRole.B)
        batch = resolve_admin_query_projections_for_keys(session, (task_key, case_key))

    assert batch.slots[task_key].public_admin_action_status == "protocol_deviation"
    assert batch.slots[task_key].has_visible_protocol_deviation is True
    assert batch.slots[task_key].has_internal_protocol_deviation is True
    assert batch.slots[case_key].public_admin_action_status == "none"
    assert batch.slots[case_key].has_visible_protocol_deviation is False
    assert batch.slots[case_key].has_internal_protocol_deviation is False
    assert batch.case_level_protocol_case_ids == frozenset({case_protocol_case.id})


def test_protocol_deviation_adapter_uses_only_canonical_task_level_events(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        anes_a_user = _user(session, "rater1")
        reviewer = _user(session, "rater2")
        block = _default_block(session)
        task_protocol_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-PROTOCOL-ADAPTER-TASK",
        )
        task_protocol_task = _assigned_task(
            session,
            case=task_protocol_case,
            reviewer=reviewer,
            role=StudyRole.B,
        )
        case_protocol_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-PROTOCOL-ADAPTER-CASE",
        )
        _assigned_task(
            session,
            case=case_protocol_case,
            reviewer=reviewer,
            role=StudyRole.C,
        )
        other_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-PROTOCOL-ADAPTER-OTHER",
        )
        mismatched_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-PROTOCOL-ADAPTER-MISMATCH",
        )
        legacy_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-PROTOCOL-ADAPTER-LEGACY",
        )
        legacy_task = _assigned_task(
            session,
            case=legacy_case,
            reviewer=reviewer,
            role=StudyRole.D,
        )
        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=task_protocol_case.id,
                    task_id=task_protocol_task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "task protocol 1"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=task_protocol_case.id,
                    task_id=task_protocol_task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "task protocol 2"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case_protocol_case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "case protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=mismatched_case.id,
                    task_id=task_protocol_task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "mismatched protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=None,
                    task_id=legacy_task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "legacy task-only protocol"},
                ),
            ]
        )
        session.commit()

        keys = (
            SecondaryRoleSlotKey(case_id=task_protocol_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=case_protocol_case.id, role=StudyRole.C),
            SecondaryRoleSlotKey(case_id=legacy_case.id, role=StudyRole.D),
            SecondaryRoleSlotKey(case_id=other_case.id, role=StudyRole.B),
        )
        facts_by_key = resolve_slots(session, keys)
        adapter_result = protocol_deviation_findings_for_facts(
            session,
            facts_by_key=facts_by_key,
        )

    task_key = keys[0]
    case_key = keys[1]
    legacy_key = keys[2]
    other_key = keys[3]
    assert set(adapter_result.findings_by_key) == {task_key}
    assert adapter_result.case_level_protocol_case_ids == frozenset({case_protocol_case.id})
    assert adapter_result.findings_by_key.get(case_key) is None
    assert adapter_result.findings_by_key.get(legacy_key) is None
    assert adapter_result.findings_by_key.get(other_key) is None
    assert len(adapter_result.findings_by_key[task_key]) == 1
    finding = adapter_result.findings_by_key[task_key][0]
    assert finding.code == SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED
    assert finding.category == SecondaryWorkflowFindingCategory.PROTOCOL
    assert finding.severity == SecondaryWorkflowFindingSeverity.ACTION_REQUIRED
    assert finding.owner == SecondaryWorkflowFindingOwner.ADMIN
    assert finding.repairability == SecondaryWorkflowFindingRepairability.NOT_REPAIRABLE
    assert finding.entity_ids == {
        "case_id": task_protocol_case.id,
        "task_id": task_protocol_task.id,
    }
    assert finding.context == {"source": "protocol_deviation_event"}


def test_query_provider_matches_admin_lifecycle_payloads_for_hardened_matrix(
    app_client,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        anes_a_user = _user(session, "rater1")
        reviewer = _user(session, "rater2")
        other_reviewer = _user(session, "rater3")
        participant = _user(session, "rater4")
        block = _default_block(session)

        no_task_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROVIDER-NO-TASK",
        )
        clear_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROVIDER-CLEAR",
        )
        _assigned_task(session, case=clear_case, reviewer=reviewer)
        reassignment_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROVIDER-REASSIGN",
        )
        reassignment_task = Task(
            case_id=reassignment_case.id,
            role=StudyRole.B,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        )
        session.add(reassignment_task)
        escalated_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROVIDER-ESCALATED",
        )
        escalated_task = _assigned_task(session, case=escalated_case, reviewer=reviewer)
        _concern(
            session,
            task=escalated_task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
        )
        pending_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROVIDER-PENDING",
        )
        pending_task = _assigned_task(session, case=pending_case, reviewer=reviewer)
        _concern(
            session,
            task=pending_task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )
        protocol_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROVIDER-TASK-PROTOCOL",
        )
        protocol_task = _assigned_task(session, case=protocol_case, reviewer=reviewer)
        case_protocol_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROVIDER-CASE-PROTOCOL",
        )
        _assigned_task(session, case=case_protocol_case, reviewer=reviewer)
        missing_pointer_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROVIDER-MISSING-POINTER",
        )
        missing_pointer_task = _assigned_task(
            session,
            case=missing_pointer_case,
            reviewer=reviewer,
        )
        missing_pointer_task.current_assignment_decision_id = None
        missing_pointer_task.current_work_artifact_id = None
        artifact_drift_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROVIDER-ARTIFACT-DRIFT",
        )
        artifact_drift_task = _assigned_task(
            session,
            case=artifact_drift_case,
            reviewer=reviewer,
        )
        assignment = session.get(
            AssignmentDecision,
            artifact_drift_task.current_assignment_decision_id,
        )
        assert assignment is not None
        assignment_artifact = session.get(TaskWorkArtifact, assignment.task_work_artifact_id)
        assert assignment_artifact is not None
        stale_artifact = TaskWorkArtifact(
            task_id=artifact_drift_task.id,
            case_id=artifact_drift_task.case_id,
            role=StudyRole.B,
            owner_user_id=other_reviewer.id,
            status=TaskWorkArtifactStatus.RELEASED,
            attribution_block_id=assignment_artifact.attribution_block_id,
        )
        session.add(stale_artifact)
        session.flush()
        artifact_drift_task.current_work_artifact_id = stale_artifact.id
        duplicate_assignment_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn="LIFE-QUERY-PROVIDER-DUP-ASSIGN",
        )
        duplicate_assignment_task = _assigned_task(
            session,
            case=duplicate_assignment_case,
            reviewer=reviewer,
        )
        _assignment_decision(
            session,
            task=duplicate_assignment_task,
            role=StudyRole.C,
            reviewer=other_reviewer,
            artifact_id=duplicate_assignment_task.current_work_artifact_id,
        )
        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=protocol_case.id,
                    task_id=protocol_task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "task protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case_protocol_case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "case protocol"},
                ),
            ]
        )
        session.add_all(
            [
                missing_pointer_task,
                artifact_drift_task,
            ]
        )
        session.commit()

        keys = (
            SecondaryRoleSlotKey(case_id=no_task_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=clear_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=reassignment_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=escalated_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=pending_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=protocol_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=case_protocol_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=missing_pointer_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=artifact_drift_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=duplicate_assignment_case.id, role=StudyRole.B),
        )
        payloads = admin_workspace_projections.secondary_lifecycle_payloads_for_keys(
            session,
            keys=keys,
            surface="live_row",
        )
        batch = resolve_admin_query_projections_for_keys(session, keys)
        facts_by_key = resolve_slots(session, keys)

    expected_public_action = {
        keys[0]: "none",
        keys[1]: "none",
        keys[2]: "needs_reassignment",
        keys[3]: "assignment_concern_escalated",
        keys[4]: "none",
        keys[5]: "protocol_deviation",
        keys[6]: "none",
        keys[7]: "none",
        keys[8]: "none",
        keys[9]: "none",
    }
    expected_internal_action = {
        keys[4]: "lifecycle_issue",
        keys[7]: "lifecycle_issue",
        keys[8]: "lifecycle_issue",
        keys[9]: "lifecycle_issue",
    }
    expected_source_issues = {
        keys[7]: {
            "assigned_task_missing_current_assignment_pointer",
            "assigned_task_missing_current_artifact_pointer",
        },
        keys[8]: {"current_artifact_pointer_mismatch"},
        keys[9]: {"duplicate_active_assignments_by_task"},
    }

    assert set(batch.slots) == set(keys)
    assert batch.case_level_protocol_case_ids == frozenset({case_protocol_case.id})
    for key in keys:
        projection = batch.slots[key]
        payload = payloads[key]
        fact_source_issues = {
            str(finding.context.get("source_issue")) for finding in facts_by_key[key].findings
        }
        payload_codes = {finding.code for finding in payload.findings}

        assert not hasattr(projection, "release_action")
        assert projection.case_id == key.case_id
        assert projection.role == key.role
        assert projection.visible_finding_status == payload.finding_summary.status
        assert projection.visible_primary_finding_code == payload.finding_summary.primary_code
        assert projection.visible_finding_categories == tuple(payload.finding_summary.categories)
        assert projection.has_visible_lifecycle_finding is bool(payload.findings)
        assert projection.public_admin_action_status == expected_public_action[key]
        assert projection.internal_admin_action_status == expected_internal_action.get(
            key,
            expected_public_action[key],
        )
        assert projection.has_visible_needs_reassignment is (
            SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT in payload_codes
        )
        assert projection.has_visible_assignment_concern_escalated is (
            SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED in payload_codes
        )
        assert projection.has_visible_protocol_deviation is (
            SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED in payload_codes
        )
        if key in expected_source_issues:
            assert expected_source_issues[key] <= fact_source_issues
            assert projection.public_lifecycle_issue_status == "visible"
            assert projection.internal_lifecycle_issue_status == "visible"
            assert projection.has_visible_lifecycle_issue is True
            assert projection.has_internal_lifecycle_issue is True

    pending_projection = batch.slots[keys[4]]
    assert pending_projection.visible_finding_status == "none"
    assert pending_projection.public_lifecycle_issue_status == "none"
    assert pending_projection.internal_lifecycle_issue_status == "hidden"
    assert pending_projection.has_internal_pending_reviewer_concern is True
    assert query_case_matches_admin_action(
        (batch.slots[keys[6]],),
        "protocol_deviation",
        has_case_level_protocol_deviation=True,
    )


@pytest.mark.parametrize("role", [StudyRole.B, StudyRole.C, StudyRole.D])
def test_query_provider_matches_admin_lifecycle_payloads_for_each_secondary_role(
    app_client,
    role: StudyRole,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    role_tag = role.value
    with app.state.session_factory() as session:
        anes_a_user = _user(session, "rater1")
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")
        block = _default_block(session)

        escalated_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn=f"LIFE-QUERY-ROLE-{role_tag}-ESCALATED",
        )
        escalated_task = _assigned_task(
            session,
            case=escalated_case,
            reviewer=reviewer,
            role=role,
        )
        _concern(
            session,
            task=escalated_task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
        )

        pending_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn=f"LIFE-QUERY-ROLE-{role_tag}-PENDING",
        )
        pending_task = _assigned_task(
            session,
            case=pending_case,
            reviewer=reviewer,
            role=role,
        )
        _concern(
            session,
            task=pending_task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )

        protocol_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn=f"LIFE-QUERY-ROLE-{role_tag}-PROTOCOL",
        )
        protocol_task = _assigned_task(
            session,
            case=protocol_case,
            reviewer=reviewer,
            role=role,
        )

        drift_case = _case(
            session,
            anes_a_user=anes_a_user,
            block=block,
            mrn=f"LIFE-QUERY-ROLE-{role_tag}-DRIFT",
        )
        drift_task = _assigned_task(
            session,
            case=drift_case,
            reviewer=reviewer,
            role=role,
        )
        drift_task.current_assignment_decision_id = None
        drift_task.current_work_artifact_id = None

        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=protocol_case.id,
                    task_id=protocol_task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "task protocol"},
                ),
                drift_task,
            ]
        )
        session.commit()

        keys = (
            SecondaryRoleSlotKey(case_id=escalated_case.id, role=role),
            SecondaryRoleSlotKey(case_id=pending_case.id, role=role),
            SecondaryRoleSlotKey(case_id=protocol_case.id, role=role),
            SecondaryRoleSlotKey(case_id=drift_case.id, role=role),
        )
        payloads = admin_workspace_projections.secondary_lifecycle_payloads_for_keys(
            session,
            keys=keys,
            surface="live_row",
        )
        batch = resolve_admin_query_projections_for_keys(session, keys)

    expected_public_action = {
        keys[0]: "assignment_concern_escalated",
        keys[1]: "none",
        keys[2]: "protocol_deviation",
        keys[3]: "none",
    }
    expected_internal_action = {
        keys[1]: "lifecycle_issue",
        keys[3]: "lifecycle_issue",
    }
    admin_actions = (
        "none",
        "no_action",
        "action_required",
        "needs_reassignment",
        "assignment_concern_escalated",
        "protocol_deviation",
    )

    for key in keys:
        query_projection = batch.slots[key]
        payload = payloads[key]
        assert query_projection.role == role
        assert query_projection.visible_finding_status == payload.finding_summary.status
        assert query_projection.visible_primary_finding_code == (
            payload.finding_summary.primary_code
        )
        assert query_projection.public_admin_action_status == expected_public_action[key]
        assert query_projection.internal_admin_action_status == expected_internal_action.get(
            key,
            expected_public_action[key],
        )
        for admin_action in admin_actions:
            assert query_projection_matches_slot_admin_action(
                query_projection,
                admin_action,
            ) is _query_projection_public_action_matches(
                query_projection,
                admin_action,
            )


def test_query_provider_does_not_invoke_release_policy_or_projection(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        block = _default_block(session)
        clear_case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=block,
            mrn="LIFE-QUERY-PROVIDER-NO-POLICY-CLEAR",
        )
        _assigned_task(session, case=clear_case, reviewer=reviewer)
        reassignment_case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=block,
            mrn="LIFE-QUERY-PROVIDER-NO-POLICY-REASSIGN",
        )
        session.add(
            Task(
                case_id=reassignment_case.id,
                role=StudyRole.B,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            )
        )
        session.commit()
        keys = (
            SecondaryRoleSlotKey(case_id=clear_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=reassignment_case.id, role=StudyRole.B),
        )

        def fail_release_policy(*_args, **_kwargs):
            raise AssertionError("query provider must not call release policy")

        def fail_project_slot(*_args, **_kwargs):
            raise AssertionError("query provider must not build release-bearing projections")

        monkeypatch.setattr(
            "study_app.services.secondary_workflow_lifecycle.projection.release_action_for_slot",
            fail_release_policy,
        )
        monkeypatch.setattr(
            "study_app.services.secondary_workflow_lifecycle.release_policy.release_action_for_slot",
            fail_release_policy,
        )
        monkeypatch.setattr(
            "study_app.services.secondary_workflow_lifecycle.projection.project_slot",
            fail_project_slot,
        )

        batch = resolve_admin_query_projections_for_keys(session, keys)

    assert batch.slots[keys[0]].public_admin_action_status == "none"
    assert batch.slots[keys[1]].public_admin_action_status == "needs_reassignment"
    assert all(not hasattr(projection, "release_action") for projection in batch.slots.values())


def test_query_provider_batches_resolver_and_protocol_scope(monkeypatch) -> None:
    facts_one = _clear_assigned_facts()
    facts_two = replace(_clear_assigned_facts(), case_id=facts_one.case_id)
    key_one = SecondaryRoleSlotKey(case_id=facts_one.case_id, role=StudyRole.B)
    key_two = SecondaryRoleSlotKey(case_id=facts_two.case_id, role=StudyRole.C)
    requested_keys = (key_one, key_two, key_one)
    case_level_protocol_case_id = uuid4()
    calls: dict[str, list] = {"resolve": [], "adapter": [], "projection": []}
    original_query_projection_from_facts = query_provider.query_projection_from_facts

    def fake_resolve_slots(_session, keys):
        calls["resolve"].append(tuple(keys))
        return {
            key_one: facts_one,
            key_two: facts_two,
        }

    def fake_protocol_adapter(_session, *, facts_by_key):
        calls["adapter"].append(facts_by_key)
        return ProtocolDeviationAdapterResult(
            findings_by_key={
                key_one: (
                    SecondaryRoleSlotFinding(
                        code=SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED,
                        category=SecondaryWorkflowFindingCategory.PROTOCOL,
                        severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                        owner=SecondaryWorkflowFindingOwner.ADMIN,
                        repairability=SecondaryWorkflowFindingRepairability.NOT_REPAIRABLE,
                        entity_ids={
                            "case_id": facts_one.case_id,
                            "task_id": facts_one.task_uuid,
                        },
                        context={"source": "protocol_deviation_event"},
                    ),
                )
            },
            case_level_protocol_case_ids=frozenset({case_level_protocol_case_id}),
        )

    def spy_query_projection_from_facts(facts, *, context, adapter_findings=()):
        calls["projection"].append((facts, context, tuple(adapter_findings)))
        return original_query_projection_from_facts(
            facts,
            context=context,
            adapter_findings=adapter_findings,
        )

    monkeypatch.setattr(query_provider, "resolve_slots", fake_resolve_slots)
    monkeypatch.setattr(
        query_provider,
        "protocol_deviation_findings_for_facts",
        fake_protocol_adapter,
    )
    monkeypatch.setattr(
        query_provider,
        "query_projection_from_facts",
        spy_query_projection_from_facts,
    )

    batch = query_provider.resolve_admin_query_projections_for_keys(
        object(),
        requested_keys,
    )

    assert calls["resolve"] == [requested_keys]
    assert calls["adapter"] == [{key_one: facts_one, key_two: facts_two}]
    assert set(batch.slots) == {key_one, key_two}
    assert batch.case_level_protocol_case_ids == frozenset({case_level_protocol_case_id})
    assert len(calls["projection"]) == 2
    protocol_call = next(
        call for call in calls["projection"] if call[0].task_uuid == facts_one.task_uuid
    )
    _facts, context, adapter_findings = protocol_call
    assert context.actor_user_id is None
    assert context.actor_role == "admin"
    assert context.surface == "live_row"
    assert context.include_diagnostics is False
    assert len(adapter_findings) == 1
    protocol_finding = adapter_findings[0]
    assert protocol_finding.code == SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED
    assert protocol_finding.category == SecondaryWorkflowFindingCategory.PROTOCOL
    assert protocol_finding.severity == SecondaryWorkflowFindingSeverity.ACTION_REQUIRED
    assert protocol_finding.owner == SecondaryWorkflowFindingOwner.ADMIN
    assert protocol_finding.repairability == (SecondaryWorkflowFindingRepairability.NOT_REPAIRABLE)
    assert protocol_finding.entity_ids == {
        "case_id": facts_one.case_id,
        "task_id": facts_one.task_uuid,
    }
    assert protocol_finding.context == {"source": "protocol_deviation_event"}


def test_query_provider_filters_non_secondary_role_keys(monkeypatch) -> None:
    secondary_facts = _clear_assigned_facts()
    secondary_key = SecondaryRoleSlotKey(case_id=secondary_facts.case_id, role=StudyRole.B)
    primary_key = SecondaryRoleSlotKey(case_id=secondary_facts.case_id, role=StudyRole.A)
    calls: list[tuple[SecondaryRoleSlotKey, ...]] = []

    def fake_resolve_slots(_session, keys):
        requested_keys = tuple(keys)
        calls.append(requested_keys)
        return {secondary_key: secondary_facts}

    monkeypatch.setattr(query_provider, "resolve_slots", fake_resolve_slots)
    monkeypatch.setattr(
        query_provider,
        "protocol_deviation_findings_for_facts",
        lambda _session, *, facts_by_key: ProtocolDeviationAdapterResult(
            findings_by_key={},
            case_level_protocol_case_ids=frozenset(),
        ),
    )

    batch = query_provider.resolve_admin_query_projections_for_keys(
        object(),
        (primary_key, secondary_key),
    )

    assert calls == [(secondary_key,)]
    assert set(batch.slots) == {secondary_key}


def test_active_task_status_maps_to_active_work_state(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-ACTIVE-WORK",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer, role=StudyRole.C)
        task.status = TaskStatus.TASK_IN_PROGRESS
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.C))

    assert facts.work_state == WorkState.ACTIVE


def test_active_assignment_fallback_drives_effective_ownership_facts(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-003A0",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        task.assignee_user_id = None
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    assert facts.current_assignment_id == assignment.id
    assert facts.assignee_user_id == reviewer.id
    assert facts.ownership_state == OwnershipState.ASSIGNED
    assert "unassigned_task_has_active_assignment" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }
    assert projection.finding_summary.status == "blocked"
    assert projection.release_action.reason_code == (
        SecondaryWorkflowReleaseReasonCode.OWNERSHIP_INCONSISTENT
    )


def test_reassignment_task_with_active_assignment_preserves_released_source_issue(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-003A0R",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        task.assignee_user_id = None
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    assert "active_assignment_on_released_task" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }
    assert SecondaryWorkflowFindingCode.ACTIVE_ASSIGNMENT_NOT_CURRENT in {
        finding.code for finding in facts.findings
    }


def test_active_assignment_assignee_wins_over_stale_task_assignee(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        stale_reviewer = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-003A1",
        )
        _assigned_task(session, case=case, reviewer=reviewer).assignee_user_id = stale_reviewer.id
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    assert facts.assignee_user_id == reviewer.id
    assert facts.ownership_state == OwnershipState.ASSIGNED
    assert "active_assignment_assignee_mismatch" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }


def test_resolve_slot_prefers_valid_current_assignment_pointer_over_newer_duplicate(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        duplicate_reviewer = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-003A1P",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        pointer_assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert pointer_assignment is not None
        pointer_artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert pointer_artifact is not None
        duplicate_assignment = AssignmentDecision(
            case_id=task.case_id,
            role=StudyRole.C,
            assigned_user_id=duplicate_reviewer.id,
            task_id=task.id,
            task_work_artifact_id=pointer_artifact.id,
            assignment_block_id=pointer_artifact.attribution_block_id,
            decided_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        session.add(duplicate_assignment)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    assert facts.current_assignment_id == pointer_assignment.id
    assert facts.assignee_user_id == reviewer.id
    source_issues = {str(finding.context.get("source_issue")) for finding in facts.findings}
    assert "duplicate_active_assignments_by_task" in source_issues
    assert "current_assignment_mismatch" in source_issues
    assert "active_assignment_role_mismatch" in source_issues
    assert "active_assignment_assignee_mismatch" in source_issues
    assert all(
        finding.repairability != SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE
        for finding in facts.findings
        if finding.context.get("source_issue")
        in {
            "duplicate_active_assignments_by_task",
            "current_assignment_mismatch",
        }
    )


def test_resolve_slot_uses_assignment_artifact_when_task_pointer_and_assignee_are_stale(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        stale_reviewer = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-003A2",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        assignment_artifact = session.get(TaskWorkArtifact, assignment.task_work_artifact_id)
        assert assignment_artifact is not None
        stale_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=task.case_id,
            role=StudyRole.B,
            owner_user_id=stale_reviewer.id,
            status=TaskWorkArtifactStatus.RELEASED,
            attribution_block_id=assignment_artifact.attribution_block_id,
        )
        session.add(stale_artifact)
        session.flush()
        task.assignee_user_id = stale_reviewer.id
        task.current_work_artifact_id = stale_artifact.id
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    assert facts.assignee_user_id == reviewer.id
    assert facts.current_assignment_id == assignment.id
    assert facts.current_artifact_id == assignment.task_work_artifact_id
    assert SecondaryWorkflowFindingCode.CURRENT_ARTIFACT_OWNER_MISMATCH not in {
        finding.code for finding in facts.findings
    }
    assert "current_artifact_pointer_mismatch" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }
    assert "active_assignment_assignee_mismatch" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }


def test_release_policy_attaches_restriction_effects_only_when_requested(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-003A",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        facts = resolve_slot(
            session,
            SecondaryRoleSlotKey(case_id=task.case_id, role=StudyRole.B),
        )
        effects = SecondaryWorkflowRestrictionEffects(
            will_ensure_restrictions=True,
            ensure_count=1,
            create_new_count=1,
            reuse_existing_count=0,
            restricted_user_ids=(participant.id,),
        )

    omitted = release_action_for_slot(
        facts,
        context=ReleasePolicyContext(
            actor_user_id=None,
            actor_role="admin",
            policy="admin_generic_release",
            surface="release_dialog",
            include_restriction_effects=False,
            restriction_effects=effects,
        ),
    )
    included = release_action_for_slot(
        facts,
        context=ReleasePolicyContext(
            actor_user_id=None,
            actor_role="admin",
            policy="admin_generic_release",
            surface="release_dialog",
            include_restriction_effects=True,
            restriction_effects=effects,
        ),
    )
    wrong_surface = release_action_for_slot(
        facts,
        context=ReleasePolicyContext(
            actor_user_id=None,
            actor_role="admin",
            policy="admin_generic_release",
            surface="card",
            include_restriction_effects=True,
            restriction_effects=effects,
        ),
    )

    assert omitted.restriction_effects is None
    assert included.restriction_effects == effects
    assert wrong_surface.restriction_effects is None
    assert omitted.authority_key is not None
    assert included.authority_key is not None
    assert wrong_surface.authority_key == omitted.authority_key
    assert included.authority_key != omitted.authority_key


@pytest.mark.parametrize(
    ("surface", "expected_included"),
    [
        ("release_dialog", True),
        ("bulk_preview", True),
        ("release_and_block_conflict_preview", True),
        ("detail", False),
        ("card", False),
        ("live_row", False),
    ],
)
def test_project_slot_restriction_effects_are_scoped_to_release_surfaces(
    surface: LifecycleSurface,
    expected_included: bool,
) -> None:
    effects = SecondaryWorkflowRestrictionEffects(
        will_ensure_restrictions=True,
        ensure_count=1,
        create_new_count=1,
        reuse_existing_count=0,
        restricted_user_ids=(uuid4(),),
    )
    context = ProjectionContext(actor_user_id=None, actor_role="admin", surface=surface)

    projection = project_slot(
        _clear_assigned_facts(),
        context=context,
        release_context=release_context_for_admin_surface(
            context,
            include_restriction_effects=True,
            restriction_effects=effects,
        ),
    )

    assert projection.release_action.restriction_effects == (effects if expected_included else None)
    assert not hasattr(projection.facts, "restriction_effects")


@pytest.mark.parametrize(
    ("surface", "expected_included"),
    [
        ("release_dialog", True),
        ("bulk_preview", True),
        ("release_and_block_conflict_preview", True),
        ("detail", False),
        ("card", False),
        ("live_row", False),
    ],
)
def test_admin_workspace_payload_restriction_effects_follow_release_surface_policy(
    monkeypatch: pytest.MonkeyPatch,
    surface: LifecycleSurface,
    expected_included: bool,
) -> None:
    facts = _clear_assigned_facts()
    key = SecondaryRoleSlotKey(case_id=facts.case_id, role=facts.role)
    effects = SecondaryWorkflowRestrictionEffects(
        will_ensure_restrictions=True,
        ensure_count=1,
        create_new_count=1,
        reuse_existing_count=0,
        restricted_user_ids=(facts.assignee_user_id,),
    )
    effect_calls = 0

    def fake_resolve_slots(_session, keys):
        assert tuple(keys) == (key,)
        return {key: facts}

    def fake_restriction_effects(_session, *, facts_by_key):
        nonlocal effect_calls
        effect_calls += 1
        assert facts_by_key == {key: facts}
        return {key: effects}

    def fake_protocol_findings(_session, *, facts_by_key):
        assert facts_by_key == {key: facts}
        return ProtocolDeviationAdapterResult(
            findings_by_key={},
            case_level_protocol_case_ids=frozenset(),
        )

    monkeypatch.setattr(
        admin_workspace_projections,
        "resolve_secondary_workflow_slots",
        fake_resolve_slots,
    )
    monkeypatch.setattr(
        admin_workspace_projections,
        "_admin_generic_restriction_effects_by_key",
        fake_restriction_effects,
    )
    monkeypatch.setattr(
        admin_workspace_projections,
        "protocol_deviation_findings_for_facts",
        fake_protocol_findings,
    )

    payloads = admin_workspace_projections.secondary_lifecycle_payloads_for_keys(
        object(),
        keys=(key,),
        surface=surface,
        include_restriction_effects=True,
    )

    payload_effects = payloads[key].release_action.restriction_effects
    assert release_surface_includes_restriction_effects(surface) is expected_included
    assert effect_calls == (1 if expected_included else 0)
    if expected_included:
        assert payload_effects is not None
        assert payload_effects.will_ensure_restrictions is True
        assert payload_effects.ensure_count == 1
        assert payload_effects.create_new_count == 1
        assert payload_effects.reuse_existing_count == 0
        assert payload_effects.restricted_user_ids == [facts.assignee_user_id]
    else:
        assert payload_effects is None


def test_restriction_effects_are_omitted_for_non_enabled_actions() -> None:
    effects = SecondaryWorkflowRestrictionEffects(
        will_ensure_restrictions=True,
        ensure_count=1,
        create_new_count=1,
        reuse_existing_count=0,
        restricted_user_ids=(uuid4(),),
    )
    context = ProjectionContext(actor_user_id=None, actor_role="admin", surface="release_dialog")

    projection = project_slot(
        replace(_clear_assigned_facts(), task_uuid=None, public_task_id=None),
        context=context,
        release_context=release_context_for_admin_surface(
            context,
            include_restriction_effects=True,
            restriction_effects=effects,
        ),
    )

    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.NO_TARGET
    assert projection.release_action.restriction_effects is None


def test_case_role_assignment_does_not_become_current_ownership(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        other_reviewer = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-003B",
        )
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=reviewer.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        session.add(task)
        session.flush()
        other_task = _add_task_with_current_artifact(
            session,
            case_id=case.id,
            role=StudyRole.C,
            assignee_user_id=other_reviewer.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        _ensure_current_assignment_artifact_for_task(
            session,
            task=other_task,
            assigned_user_id=other_reviewer.id,
        )
        other_assignment = session.get(
            AssignmentDecision,
            other_task.current_assignment_decision_id,
        )
        assert other_assignment is not None
        other_assignment.role = StudyRole.B
        session.add(other_assignment)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    assert facts.current_assignment_id is None
    assert "active_assignment_task_mismatch" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }
    assert projection.release_action.reason_code == (
        SecondaryWorkflowReleaseReasonCode.OWNERSHIP_INCONSISTENT
    )


def test_duplicate_active_assignment_by_task_blocks_release(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        other_reviewer = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-003C",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        _assignment_decision(
            session,
            task=task,
            role=StudyRole.C,
            reviewer=other_reviewer,
            artifact_id=task.current_work_artifact_id,
        )

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    assert SecondaryWorkflowFindingCode.DUPLICATE_ACTIVE_ASSIGNMENT in {
        finding.code for finding in facts.findings
    }
    assert projection.finding_summary.status == "blocked"
    assert projection.release_action.reason_code == (
        SecondaryWorkflowReleaseReasonCode.OWNERSHIP_INCONSISTENT
    )


def test_duplicate_active_assignment_by_case_role_constraint_bypass_is_blocking() -> None:
    # The database prevents this shape through the active case/role partial unique index.
    # Keep the classifier covered so a repair/audit path can still reason about
    # externally corrupted snapshots.
    task = Task(
        id=uuid4(),
        case_id=uuid4(),
        role=StudyRole.B,
        assignee_user_id=uuid4(),
        current_assignment_decision_id=uuid4(),
        current_work_artifact_id=uuid4(),
        status=TaskStatus.TASK_ASSIGNED,
    )
    current_assignment = AssignmentDecision(
        id=task.current_assignment_decision_id,
        case_id=task.case_id,
        role=StudyRole.B,
        assigned_user_id=task.assignee_user_id,
        task_id=task.id,
        task_work_artifact_id=task.current_work_artifact_id,
        assignment_block_id=uuid4(),
    )
    duplicate_assignment = AssignmentDecision(
        id=uuid4(),
        case_id=task.case_id,
        role=StudyRole.B,
        assigned_user_id=task.assignee_user_id,
        task_id=task.id,
        task_work_artifact_id=task.current_work_artifact_id,
        assignment_block_id=uuid4(),
    )
    issues: list[str] = []

    assignment, evidence = lifecycle_resolver._assignment_for_task(
        task,
        TaskStatus.TASK_ASSIGNED,
        current_assignment,
        (current_assignment,),
        (current_assignment, duplicate_assignment),
        issues,
    )
    findings = [
        map_ownership_issue_to_finding(
            source_issue,
            entity_ids={"case_id": task.case_id, "task_id": task.id},
        )
        for source_issue in dict.fromkeys(issues)
    ]

    assert assignment == current_assignment
    assert evidence == (current_assignment, duplicate_assignment)
    assert "duplicate_active_assignments_by_case_role" in issues
    assert SecondaryWorkflowFindingCode.DUPLICATE_ACTIVE_ASSIGNMENT in {
        finding.code for finding in findings
    }
    assert "duplicate_active_assignments_by_case_role" in {
        str(finding.context.get("source_issue")) for finding in findings
    }


def test_resolve_slot_pending_and_escalated_concerns_set_owner_state(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-004",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        _concern(
            session,
            task=task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )
        pending = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        pending_admin_projection = project_slot(pending, context=_admin_context())
        pending_reviewer_projection = project_slot(pending, context=_reviewer_context(reviewer))

        session.exec(
            delete(ReviewerAssignmentConcern).where(ReviewerAssignmentConcern.task_id == task.id)
        )
        _concern(
            session,
            task=task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
        )
        escalated = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        escalated_admin_projection = project_slot(escalated, context=_admin_context())
        escalated_reviewer_projection = project_slot(
            escalated,
            context=_reviewer_context(reviewer),
        )

    assert pending.concern_state == ConcernState.PENDING_REVIEWER_RESPONSE
    assert [finding.code for finding in pending.findings] == [
        SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_PENDING
    ]
    assert pending.findings[0].context["source_issue"] == "assignment_concern_pending"
    assert escalated.concern_state == ConcernState.ESCALATED_TO_ADMIN
    assert [finding.code for finding in escalated.findings] == [
        SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED
    ]
    assert escalated.findings[0].context["source_issue"] == "assignment_concern_escalated"
    assert pending_admin_projection.finding_summary.status == "none"
    assert pending_reviewer_projection.finding_summary.status == "action_required"
    assert pending_reviewer_projection.release_action.kind == SecondaryWorkflowReleaseKind.ENABLED
    assert pending_admin_projection.release_action.reason_code == (
        SecondaryWorkflowReleaseReasonCode.ASSIGNMENT_CONCERN_ACTIVE
    )
    assert escalated_admin_projection.finding_summary.status == "action_required"
    assert escalated_reviewer_projection.finding_summary.status == "none"
    assert (
        escalated_reviewer_projection.release_action.reason_code
        == SecondaryWorkflowReleaseReasonCode.PERMISSION_DENIED
    )
    assert escalated_admin_projection.release_action.reason_code == (
        SecondaryWorkflowReleaseReasonCode.ASSIGNMENT_CONCERN_ACTIVE
    )


def test_reviewer_initiated_release_requires_assigned_actor(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        other_reviewer = _user(session, "rater3")
        participant = _user(session, "rater4")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-004B",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        _concern(
            session,
            task=task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )
        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    action = release_action_for_slot(
        facts,
        context=ReleasePolicyContext(
            actor_user_id=other_reviewer.id,
            actor_role="reviewer",
            policy="reviewer_initiated_release",
            surface="detail",
        ),
    )

    assert action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert action.reason_code == SecondaryWorkflowReleaseReasonCode.PERMISSION_DENIED


def test_reviewer_initiated_release_rejects_escalated_concern(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-004C",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        _concern(
            session,
            task=task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
        )
        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    action = release_action_for_slot(
        facts,
        context=ReleasePolicyContext(
            actor_user_id=reviewer.id,
            actor_role="reviewer",
            policy="reviewer_initiated_release",
            surface="detail",
        ),
    )

    assert action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert action.reason_code == SecondaryWorkflowReleaseReasonCode.PERMISSION_DENIED


def test_resolve_slot_terminal_work_disables_release(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-005",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        current_artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert current_artifact is not None
        task.status = TaskStatus.TASK_LOCKED
        current_artifact.status = TaskWorkArtifactStatus.LOCKED
        current_artifact.locked_at = datetime.now(UTC)
        session.add(task)
        session.add(current_artifact)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    assert facts.work_state == WorkState.TERMINAL
    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert projection.release_action.reason_code == SecondaryWorkflowReleaseReasonCode.TASK_TERMINAL


def test_resolve_slot_terminal_artifact_status_mismatch_blocks_release(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-005B",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        current_artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert current_artifact is not None
        current_artifact.status = TaskWorkArtifactStatus.LOCKED
        current_artifact.locked_at = datetime.now(UTC)
        session.add(current_artifact)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    assert facts.work_state == WorkState.TERMINAL
    assert SecondaryWorkflowFindingCode.ARTIFACT_STATUS_MISMATCH in {
        finding.code for finding in facts.findings
    }
    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert (
        projection.release_action.reason_code
        == SecondaryWorkflowReleaseReasonCode.OWNERSHIP_INCONSISTENT
    )


def test_resolve_slot_blocks_stale_concern_and_ownership_drift(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        wrong_reviewer = _user(session, "rater3")
        participant = _user(session, "rater4")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-006",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        _concern(
            session,
            task=task,
            reviewer=wrong_reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))
        projection = project_slot(facts, context=_admin_context())

    codes = {finding.code for finding in facts.findings}
    assert SecondaryWorkflowFindingCode.STALE_CONCERN_OWNERSHIP in codes
    assert SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH in codes
    stale_findings = [
        finding
        for finding in facts.findings
        if finding.code == SecondaryWorkflowFindingCode.STALE_CONCERN_OWNERSHIP
    ]
    assert stale_findings
    assert stale_findings[0].entity_ids.get("concern_id") is not None
    assert stale_findings[0].context["source_issue"] == "active_concern_reviewer_mismatch"
    assert stale_findings[0].context["status"] == str(
        ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE
    )
    assert projection.finding_summary.status == "blocked"
    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.DISABLED
    assert (
        projection.release_action.reason_code
        == SecondaryWorkflowReleaseReasonCode.OWNERSHIP_INCONSISTENT
    )


def test_released_task_with_lingering_reviewer_concern_preserves_source_issue(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-006R",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        _concern(
            session,
            task=task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )
        task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        task.current_assignment_decision_id = None
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    stale_findings = [
        finding
        for finding in facts.findings
        if finding.code == SecondaryWorkflowFindingCode.STALE_CONCERN_OWNERSHIP
    ]
    assert stale_findings
    assert stale_findings[0].context["source_issue"] == (
        "released_concern_task_still_assigned_to_reviewer"
    )
    assert (
        stale_findings[0].repairability
        == SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE
    )


def test_resolve_slot_partitions_concern_by_resolved_assignment_and_artifact(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-006A",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        _concern(
            session,
            task=task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )
        task.current_assignment_decision_id = None
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    assert facts.concern_state == ConcernState.PENDING_REVIEWER_RESPONSE
    assert SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_PENDING in {
        finding.code for finding in facts.findings
    }
    assert SecondaryWorkflowFindingCode.STALE_CONCERN_OWNERSHIP not in {
        finding.code for finding in facts.findings
    }
    assert "assigned_task_missing_current_assignment_pointer" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }
    assert "assigned_task_missing_current_artifact_pointer" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }


def test_resolve_slot_reports_ended_current_assignment_pointer(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-006B",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        assignment.ownership_ended_at = datetime.now(UTC)
        assignment.ownership_end_reason = AssignmentOwnershipEndReason.RELEASED
        session.add(assignment)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    assert SecondaryWorkflowFindingCode.ACTIVE_ASSIGNMENT_NOT_CURRENT in {
        finding.code for finding in facts.findings
    }
    assert "task_current_assignment_ended" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }


def test_resolve_slot_scopes_missing_pointer_fallback_artifact_to_current_assignee(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        other_reviewer = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-006C",
        )
        task = _add_task_with_current_artifact(
            session,
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=reviewer.id,
            owner_user_id=other_reviewer.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    assert facts.current_artifact_id is None
    assert SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH in {
        finding.code for finding in facts.findings
    }


def test_resolve_slot_keeps_matching_fallback_artifact_diagnostic_only(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-006C0",
        )
        task = _add_task_with_current_artifact(
            session,
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=reviewer.id,
            owner_user_id=reviewer.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        fallback_artifact_id = task.current_work_artifact_id
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    assert fallback_artifact_id is not None
    assert facts.current_artifact_id is None
    assert "assigned_task_missing_current_artifact_pointer" in {
        str(finding.context.get("source_issue")) for finding in facts.findings
    }


def test_resolve_slot_skips_corrupt_role_fallback_artifact_without_raising(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-006C1",
        )
        task = _add_task_with_current_artifact(
            session,
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=reviewer.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        artifact_id = task.current_work_artifact_id
        assert artifact_id is not None
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()
        session.execute(
            text("UPDATE task_work_artifacts SET role = :role WHERE id = :artifact_id"),
            {"role": "Z", "artifact_id": artifact_id},
        )
        session.expire_all()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    assert facts.current_artifact_id is None
    source_issues = {str(finding.context.get("source_issue")) for finding in facts.findings}
    assert "current_artifact_invalid_role" in source_issues
    assert "assigned_task_missing_current_artifact_pointer" in source_issues
    missing_pointer_findings = [
        finding
        for finding in facts.findings
        if finding.context.get("source_issue") == "assigned_task_missing_current_artifact_pointer"
    ]
    assert missing_pointer_findings
    assert all(
        finding.repairability != SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE
        for finding in missing_pointer_findings
    )


def test_resolve_slot_maps_invalid_task_status_to_unknown_work_state(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-006D",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        session.execute(
            text("UPDATE tasks SET status = :status WHERE id = :task_id"),
            {"status": "task_corrupt", "task_id": task.id},
        )
        session.expire_all()

        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B))

    assert facts.work_state == WorkState.UNKNOWN
    invalid_status_findings = [
        finding
        for finding in facts.findings
        if finding.code == SecondaryWorkflowFindingCode.TASK_STATUS_INVALID
    ]
    assert invalid_status_findings
    assert invalid_status_findings[0].severity == SecondaryWorkflowFindingSeverity.BLOCKED
    assert invalid_status_findings[0].context == {
        "source_issue": "task_invalid_status",
        "task_status": "task_corrupt",
    }


def test_release_policy_returns_not_applicable_for_unsupported_role(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-007",
        )
        task = Task(case_id=case.id, role=StudyRole.A, status=TaskStatus.TASK_NEEDS_REASSIGNMENT)
        session.add(task)
        session.flush()
        facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.A))
        projection = project_slot(facts, context=_admin_context())

    assert projection.release_action.kind == SecondaryWorkflowReleaseKind.NOT_APPLICABLE
    assert projection.release_action.role == StudyRole.A
    assert (
        projection.release_action.reason_code == SecondaryWorkflowReleaseReasonCode.UNSUPPORTED_ROLE
    )
    assert projection.release_action.reason is None
    assert projection.release_action.task_id is None
    assert projection.release_action.task_uuid is None


def test_duplicate_current_concerns_constraint_bypass_is_blocking_findings() -> None:
    # The database prevents two open concerns for the same artifact. This covers the
    # deterministic finding classification for externally corrupted snapshots.
    now = datetime.now(UTC)
    task = Task(case_id=uuid4(), role=StudyRole.B, assignee_user_id=uuid4())
    task.id = uuid4()
    task.current_assignment_decision_id = uuid4()
    task.current_work_artifact_id = uuid4()
    concerns = [
        ReviewerAssignmentConcern(
            task_id=task.id,
            case_id=task.case_id,
            assignment_decision_id=task.current_assignment_decision_id,
            task_work_artifact_id=task.current_work_artifact_id,
            reviewer_user_id=task.assignee_user_id,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
            opened_at=now,
        ),
        ReviewerAssignmentConcern(
            task_id=task.id,
            case_id=task.case_id,
            assignment_decision_id=task.current_assignment_decision_id,
            task_work_artifact_id=task.current_work_artifact_id,
            reviewer_user_id=task.assignee_user_id,
            status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
            opened_at=now + timedelta(seconds=1),
        ),
    ]

    findings = lifecycle_resolver._concern_findings(
        task,
        concerns,
        (),
        task_status=TaskStatus.TASK_ASSIGNED,
        current_assignment_id=task.current_assignment_decision_id,
        current_artifact_id=task.current_work_artifact_id,
        effective_assignee_user_id=task.assignee_user_id,
    )

    assert findings[0].code == SecondaryWorkflowFindingCode.DUPLICATE_ACTIVE_CONCERN
    assert findings[0].severity == SecondaryWorkflowFindingSeverity.BLOCKED
    assert findings[0].context["source_issue"] == "duplicate_active_concern"


def test_resolve_slots_uses_batched_query_shape(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case_one = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-009A",
        )
        _assigned_task(session, case=case_one, reviewer=reviewer)
        case_two = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="LIFE-009B",
        )
        _assigned_task(session, case=case_two, reviewer=reviewer)

        single_key = (SecondaryRoleSlotKey(case_id=case_one.id, role=StudyRole.B),)
        multi_keys = (
            SecondaryRoleSlotKey(case_id=case_one.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=case_one.id, role=StudyRole.C),
            SecondaryRoleSlotKey(case_id=case_one.id, role=StudyRole.D),
            SecondaryRoleSlotKey(case_id=case_two.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=case_two.id, role=StudyRole.C),
            SecondaryRoleSlotKey(case_id=case_two.id, role=StudyRole.D),
        )

        single_selects = _count_selects_for_resolve(app.state.engine, session, single_key)
        multi_selects = _count_selects_for_resolve(app.state.engine, session, multi_keys)
        facts_by_key = resolve_slots(session, multi_keys)

    assert set(facts_by_key) == set(multi_keys)
    assert len(single_selects) <= 8
    assert len(multi_selects) <= len(single_selects) + 1
    assert any(" IN " in statement.upper() for statement in multi_selects)


def test_query_provider_uses_batched_query_shape_with_protocol_events(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        block = _default_block(session)
        case_one = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=block,
            mrn="LIFE-QUERY-SHAPE-A",
        )
        task_one = _assigned_task(session, case=case_one, reviewer=reviewer)
        case_two = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=block,
            mrn="LIFE-QUERY-SHAPE-B",
        )
        _assigned_task(session, case=case_two, reviewer=reviewer)
        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case_one.id,
                    task_id=task_one.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "task protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case_two.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "case protocol"},
                ),
            ]
        )
        session.commit()

        single_key = (SecondaryRoleSlotKey(case_id=case_one.id, role=StudyRole.B),)
        multi_keys = (
            SecondaryRoleSlotKey(case_id=case_one.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=case_one.id, role=StudyRole.C),
            SecondaryRoleSlotKey(case_id=case_one.id, role=StudyRole.D),
            SecondaryRoleSlotKey(case_id=case_two.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=case_two.id, role=StudyRole.C),
            SecondaryRoleSlotKey(case_id=case_two.id, role=StudyRole.D),
        )

        single_selects = _count_selects_for_admin_query_provider(
            app.state.engine,
            session,
            single_key,
        )
        multi_selects = _count_selects_for_admin_query_provider(
            app.state.engine,
            session,
            multi_keys,
        )
        without_protocol_selects = _count_selects_for_admin_query_provider(
            app.state.engine,
            session,
            multi_keys,
            include_protocol_deviations=False,
        )
        batch = resolve_admin_query_projections_for_keys(session, multi_keys)

    assert set(batch.slots) == set(multi_keys)
    assert batch.slots[
        SecondaryRoleSlotKey(case_id=case_one.id, role=StudyRole.B)
    ].has_visible_protocol_deviation
    assert batch.case_level_protocol_case_ids == frozenset({case_two.id})
    assert len(single_selects) <= 11
    assert len(multi_selects) <= len(single_selects) + 3
    assert any(" IN " in statement.upper() for statement in multi_selects)
    assert sum("system_events" in statement.lower() for statement in multi_selects) == 3
    assert not any("system_events" in statement.lower() for statement in without_protocol_selects)
    assert len(multi_selects) <= len(without_protocol_selects) + 3


def _count_selects_for_resolve(engine, session, keys) -> list[str]:
    select_statements: list[str] = []

    def track_select(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().lower().startswith("select"):
            select_statements.append(statement)

    event.listen(engine, "before_cursor_execute", track_select)
    try:
        resolve_slots(session, keys)
    finally:
        event.remove(engine, "before_cursor_execute", track_select)
    return select_statements


def _count_selects_for_admin_query_provider(
    engine,
    session,
    keys,
    *,
    include_protocol_deviations: bool = True,
) -> list[str]:
    select_statements: list[str] = []

    def track_select(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().lower().startswith("select"):
            select_statements.append(statement)

    event.listen(engine, "before_cursor_execute", track_select)
    try:
        resolve_admin_query_projections_for_keys(
            session,
            keys,
            include_protocol_deviations=include_protocol_deviations,
        )
    finally:
        event.remove(engine, "before_cursor_execute", track_select)
    return select_statements


def test_finding_summary_priority_and_categories_are_deterministic() -> None:
    findings = (
        SecondaryRoleSlotFinding(
            code=SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_PENDING,
            category=SecondaryWorkflowFindingCategory.CONCERN,
            severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
            owner=SecondaryWorkflowFindingOwner.REVIEWER,
            repairability=SecondaryWorkflowFindingRepairability.NOT_REPAIRABLE,
        ),
        SecondaryRoleSlotFinding(
            code=SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
            category=SecondaryWorkflowFindingCategory.INTEGRITY,
            severity=SecondaryWorkflowFindingSeverity.BLOCKED,
            owner=SecondaryWorkflowFindingOwner.SYSTEM,
            repairability=SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
        ),
    )

    summary = summarize_findings(findings)

    assert summary.status == "blocked"
    assert summary.primary_code == SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH
    assert summary.categories == (
        SecondaryWorkflowFindingCategory.CONCERN,
        SecondaryWorkflowFindingCategory.INTEGRITY,
    )
