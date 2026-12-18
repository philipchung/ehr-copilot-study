"""Case routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import desc, or_
from sqlmodel import Session, select

from study_app.auth.deps import get_auth_context
from study_app.auth.policies import (
    can_access_case,
    get_case_for_participant_management_or_404,
    get_case_for_read_or_404,
    get_case_for_write_or_404,
    has_role,
    require_any_role,
    viewer_case_role,
)
from study_app.auth.session_service import AuthContext
from study_app.dependencies import get_session
from study_app.domain_errors import DomainBadRequestError, DomainConflictError
from study_app.models import Case, CaseArtifact, CaseStatus, Task, User, UserRole
from study_app.routes._helpers import run_domain_action
from study_app.schemas_workflow import (
    AnesAIntakeBlockedResponse,
    CaseArtifactSummary,
    CaseCreateRequest,
    CaseParticipantAddRequest,
    CaseParticipantRemoveRequest,
    CaseParticipantsResponse,
    CaseParticipantValidationErrorResponse,
    CaseSummary,
    DuplicateCaseConflictResponse,
    DuplicateCaseExistingCaseSummary,
    UnderageCaseBlockedResponse,
)
from study_app.services.assignment_exposure import (
    get_case_participants_payload,
)
from study_app.services.case_commands import (
    add_case_participant_command,
    create_case_command,
    delete_case_command,
    remove_case_participant_command,
)
from study_app.services.case_participants import (
    IneligibleCaseParticipantUsersError,
    MissingCaseParticipantUsersError,
)
from study_app.services.workflow_common import (
    AnesAIntakeClosedError,
    DuplicateCaseConflictError,
    UnderageCaseBlockedError,
    get_case_artifact_summary,
    get_case_summary,
)
from study_app.sqltypes import sql_attr

router = APIRouter(prefix="/cases", tags=["cases"])


def _duplicate_case_conflict_response(
    session: Session,
    *,
    case: Case,
    auth_context: AuthContext,
) -> JSONResponse:
    owner = session.get(User, case.anes_a_user_id)
    summary = get_case_summary(session, case=case)
    payload = DuplicateCaseConflictResponse(
        detail="A case with the same MRN, specialty, and procedure date already exists.",
        existing_case=DuplicateCaseExistingCaseSummary(
            id=summary.case_id,
            case_id=summary.case_id,
            case_uuid=case.id,
            case_display_name=summary.case_display_name,
            rater_service=case.rater_service,
            procedure_date=case.procedure_date,
            surgical_specialty=case.surgical_specialty,
            status=case.status,
            anes_a_display_name=owner.display_name if owner is not None else None,
            can_open=can_access_case(session, case_id=case.id, context=auth_context),
        ),
    )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=jsonable_encoder(payload.model_dump(mode="json")),
    )


def _anes_a_intake_blocked_response(session: Session) -> JSONResponse:
    from study_app.services.blocks import build_anes_a_intake_status

    intake = build_anes_a_intake_status(session)
    payload = AnesAIntakeBlockedResponse(
        detail=intake.message,
        code=("anes_a_goal_reached" if intake.reason == "goal_reached" else "anes_a_intake_closed"),
        intake=intake,
    )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=jsonable_encoder(payload.model_dump(mode="json")),
    )


@router.get("", response_model=list[CaseSummary])
def list_cases(
    status_filter: CaseStatus | None = Query(default=None),
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> list[CaseSummary]:
    statement = select(Case)
    if not has_role(auth_context, UserRole.ADMIN):
        owned_case_ids = list(
            session.exec(
                select(Task.case_id).where(Task.assignee_user_id == auth_context.user.id)
            ).all()
        )
        statement = statement.where(
            or_(
                sql_attr(Case.anes_a_user_id) == auth_context.user.id,
                sql_attr(Case.id).in_(owned_case_ids),
            )
        )
    if status_filter:
        statement = statement.where(Case.status == status_filter)
    cases = list(session.exec(statement.order_by(desc(sql_attr(Case.created_at)))).all())
    return [get_case_summary(session, case=case) for case in cases]


@router.post(
    "",
    response_model=CaseSummary,
    status_code=201,
    responses={
        404: {"model": CaseParticipantValidationErrorResponse},
        409: {
            "model": (
                DuplicateCaseConflictResponse
                | CaseParticipantValidationErrorResponse
                | AnesAIntakeBlockedResponse
            ),
            "description": "Duplicate case, intake closed, or invalid seeded participants.",
        },
        422: {"model": UnderageCaseBlockedResponse},
    },
)
def create_case(
    payload: CaseCreateRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> CaseSummary | JSONResponse:
    current_user = require_any_role(auth_context, UserRole.RATER).user
    try:
        case = create_case_command(session, actor=current_user, payload=payload)
    except AnesAIntakeClosedError:
        session.rollback()
        return _anes_a_intake_blocked_response(session)
    except UnderageCaseBlockedError as exc:
        session.rollback()
        error_payload = UnderageCaseBlockedResponse(
            detail=exc.detail,
            age_years=exc.age_years,
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=jsonable_encoder(error_payload.model_dump(mode="json")),
        )
    except DomainBadRequestError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except DuplicateCaseConflictError as exc:
        session.rollback()
        case = session.get(Case, exc.existing_case_id)
        if case is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        return _duplicate_case_conflict_response(
            session,
            case=case,
            auth_context=auth_context,
        )
    except DomainConflictError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except MissingCaseParticipantUsersError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except IneligibleCaseParticipantUsersError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    session.commit()
    session.refresh(case)
    return get_case_summary(session, case=case)


@router.get("/{case_id}", response_model=CaseSummary)
def get_case(
    case_id: str,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> CaseSummary:
    case = get_case_for_read_or_404(session, case_id, context=auth_context)
    return get_case_summary(session, case=case)


@router.delete("/{case_id}", status_code=204)
def delete_case(
    case_id: str,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> Response:
    case = get_case_for_write_or_404(session, case_id, context=auth_context)
    run_domain_action(
        session,
        lambda: delete_case_command(session, case=case, actor=auth_context.user),
        commit=True,
    )
    return Response(status_code=204)


@router.get("/{case_id}/artifact", response_model=CaseArtifactSummary)
def get_case_artifact(
    case_id: str,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> CaseArtifactSummary:
    case = get_case_for_read_or_404(session, case_id, context=auth_context)
    artifact = session.exec(select(CaseArtifact).where(CaseArtifact.case_id == case.id)).first()
    if artifact is None:
        raise HTTPException(status_code=404, detail="Case artifact not found")
    return get_case_artifact_summary(
        session,
        case=case,
        artifact=artifact,
        viewer_role=viewer_case_role(session, case=case, context=auth_context),
        is_admin=has_role(auth_context, UserRole.ADMIN),
    )


@router.get("/{case_id}/participants", response_model=CaseParticipantsResponse)
def get_case_participants(
    case_id: str,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> CaseParticipantsResponse:
    case = get_case_for_participant_management_or_404(
        session,
        case_id,
        context=auth_context,
    )
    return get_case_participants_payload(session, case=case)


@router.post("/{case_id}/participants", response_model=CaseParticipantsResponse)
def add_participant(
    case_id: str,
    payload: CaseParticipantAddRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> CaseParticipantsResponse:
    case = get_case_for_write_or_404(session, case_id, context=auth_context)
    if has_role(auth_context, UserRole.ADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    run_domain_action(
        session,
        lambda: add_case_participant_command(
            session,
            case=case,
            participant_user_id=payload.user_id,
            actor=auth_context.user,
        ),
        commit=True,
    )
    return get_case_participants_payload(session, case=case)


@router.post(
    "/{case_id}/participants/{participant_user_id}/remove",
    response_model=CaseParticipantsResponse,
)
def remove_participant(
    case_id: str,
    participant_user_id: UUID,
    payload: CaseParticipantRemoveRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> CaseParticipantsResponse:
    case = get_case_for_write_or_404(session, case_id, context=auth_context)
    if has_role(auth_context, UserRole.ADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    run_domain_action(
        session,
        lambda: remove_case_participant_command(
            session,
            case=case,
            participant_user_id=participant_user_id,
            actor=auth_context.user,
            reason=payload.reason,
        ),
        commit=True,
    )
    return get_case_participants_payload(session, case=case)
