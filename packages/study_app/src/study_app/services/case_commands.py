"""Write-side case commands used by route adapters."""

from __future__ import annotations

from uuid import UUID

from sqlmodel import Session
from study_app.domain_errors import DomainNotFoundError
from study_app.models import Case, User
from study_app.schemas_workflow import CaseCreateRequest
from study_app.services.assignment_exposure import add_case_participant, remove_case_participant
from study_app.services.workflow_common import (
    create_case_for_anes_a,
    delete_case_for_anes_a,
)


def create_case_command(
    session: Session,
    *,
    actor: User,
    payload: CaseCreateRequest,
) -> Case:
    return create_case_for_anes_a(
        session,
        actor=actor,
        rater_service=payload.rater_service,
        patient_mrn=payload.patient_mrn,
        patient_first_name=payload.patient_first_name,
        patient_last_name=payload.patient_last_name,
        patient_dob=payload.patient_dob,
        procedure_date=payload.procedure_date,
        case_classification=payload.case_classification,
        surgical_specialty=payload.surgical_specialty,
        procedure_name=payload.procedure_name,
        participant_user_ids=payload.participant_user_ids,
    )


def delete_case_command(
    session: Session,
    *,
    case: Case,
    actor: User,
) -> None:
    delete_case_for_anes_a(session, case=case, actor=actor)


def add_case_participant_command(
    session: Session,
    *,
    case: Case,
    participant_user_id: UUID,
    actor: User,
) -> None:
    participant_user = session.get(User, participant_user_id)
    if participant_user is None:
        raise DomainNotFoundError("User not found")
    add_case_participant(
        session,
        case=case,
        participant_user=participant_user,
        actor=actor,
    )


def remove_case_participant_command(
    session: Session,
    *,
    case: Case,
    participant_user_id: UUID,
    actor: User,
    reason: str,
) -> None:
    remove_case_participant(
        session,
        case=case,
        participant_user_id=participant_user_id,
        actor=actor,
        reason=reason,
    )
