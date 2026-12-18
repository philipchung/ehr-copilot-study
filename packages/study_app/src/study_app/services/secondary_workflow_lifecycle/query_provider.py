"""Resolver-backed lifecycle query projection provider."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from sqlmodel import Session
from study_app.models import StudyRole

from .keys import SECONDARY_ROLES, SecondaryRoleSlotKey
from .projection import ProjectionContext
from .protocol_deviation_adapter import (
    ProtocolDeviationAdapterResult,
    protocol_deviation_findings_for_facts,
)
from .query_projection import (
    SecondaryRoleSlotQueryProjection,
    query_projection_from_facts,
)
from .resolver import resolve_slots


@dataclass(frozen=True, slots=True)
class SecondaryWorkflowQueryProjectionBatch:
    slots: dict[SecondaryRoleSlotKey, SecondaryRoleSlotQueryProjection]
    case_level_protocol_case_ids: frozenset[UUID]


def resolve_admin_query_projections_for_keys(
    session: Session,
    keys: Iterable[SecondaryRoleSlotKey],
    *,
    include_protocol_deviations: bool = True,
) -> SecondaryWorkflowQueryProjectionBatch:
    requested_keys = tuple(key for key in keys if key.role in SECONDARY_ROLES)
    if not requested_keys:
        return SecondaryWorkflowQueryProjectionBatch(
            slots={},
            case_level_protocol_case_ids=frozenset(),
        )

    facts_by_key = resolve_slots(session, requested_keys)
    protocol_adapter = (
        protocol_deviation_findings_for_facts(session, facts_by_key=facts_by_key)
        if include_protocol_deviations
        else ProtocolDeviationAdapterResult(
            findings_by_key={},
            case_level_protocol_case_ids=frozenset(),
        )
    )

    context = ProjectionContext(actor_user_id=None, actor_role="admin", surface="live_row")
    return SecondaryWorkflowQueryProjectionBatch(
        slots={
            key: query_projection_from_facts(
                facts,
                context=context,
                adapter_findings=protocol_adapter.findings_by_key.get(key, ()),
            )
            for key, facts in facts_by_key.items()
        },
        case_level_protocol_case_ids=protocol_adapter.case_level_protocol_case_ids,
    )


def resolve_admin_query_projections_for_cases(
    session: Session,
    case_ids: Iterable[UUID],
    *,
    roles: Iterable[StudyRole] = SECONDARY_ROLES,
    include_protocol_deviations: bool = True,
) -> SecondaryWorkflowQueryProjectionBatch:
    requested_case_ids = tuple(case_ids)
    requested_roles = tuple(roles)
    return resolve_admin_query_projections_for_keys(
        session,
        (
            SecondaryRoleSlotKey(case_id=case_id, role=role)
            for case_id in requested_case_ids
            for role in requested_roles
        ),
        include_protocol_deviations=include_protocol_deviations,
    )
