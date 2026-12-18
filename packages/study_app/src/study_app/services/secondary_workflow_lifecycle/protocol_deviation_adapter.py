"""Lifecycle adapter for protocol deviation audit signals."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlmodel import Session
from study_app.services.protocol_deviations import protocol_deviation_scope_for_cases

from .enums import (
    SecondaryWorkflowFindingCategory,
    SecondaryWorkflowFindingCode,
    SecondaryWorkflowFindingOwner,
    SecondaryWorkflowFindingRepairability,
    SecondaryWorkflowFindingSeverity,
)
from .facts import SecondaryRoleSlotFacts
from .findings import SecondaryRoleSlotFinding
from .keys import SecondaryRoleSlotKey


@dataclass(frozen=True, slots=True)
class ProtocolDeviationAdapterResult:
    findings_by_key: dict[SecondaryRoleSlotKey, tuple[SecondaryRoleSlotFinding, ...]]
    case_level_protocol_case_ids: frozenset[UUID]


def protocol_deviation_findings_for_facts(
    session: Session,
    *,
    facts_by_key: Mapping[SecondaryRoleSlotKey, SecondaryRoleSlotFacts],
) -> ProtocolDeviationAdapterResult:
    if not facts_by_key:
        return ProtocolDeviationAdapterResult(
            findings_by_key={},
            case_level_protocol_case_ids=frozenset(),
        )

    protocol_scope = protocol_deviation_scope_for_cases(
        session,
        case_ids={key.case_id for key in facts_by_key},
        task_ids={
            facts.task_uuid for facts in facts_by_key.values() if facts.task_uuid is not None
        },
    )
    findings_by_key = {
        key: (protocol_deviation_finding_for_facts(facts),)
        for key, facts in facts_by_key.items()
        if facts.task_uuid is not None and facts.task_uuid in protocol_scope.task_ids
    }
    return ProtocolDeviationAdapterResult(
        findings_by_key=findings_by_key,
        case_level_protocol_case_ids=frozenset(protocol_scope.case_level_case_ids),
    )


def protocol_deviation_finding_for_facts(
    facts: SecondaryRoleSlotFacts,
) -> SecondaryRoleSlotFinding:
    entity_ids = {"case_id": facts.case_id}
    if facts.task_uuid is not None:
        entity_ids["task_id"] = facts.task_uuid
    return SecondaryRoleSlotFinding(
        code=SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED,
        category=SecondaryWorkflowFindingCategory.PROTOCOL,
        severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
        owner=SecondaryWorkflowFindingOwner.ADMIN,
        repairability=SecondaryWorkflowFindingRepairability.NOT_REPAIRABLE,
        entity_ids=entity_ids,
        context={"source": "protocol_deviation_event"},
    )
