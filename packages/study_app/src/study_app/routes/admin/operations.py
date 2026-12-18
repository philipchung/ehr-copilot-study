"""Admin operations routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlmodel import Session, select

from study_app.auth.deps import require_role
from study_app.config import Settings
from study_app.dependencies import get_app_settings, get_session
from study_app.models import AdminNotification, SystemEventType, User, UserRole
from study_app.routes._helpers import raise_domain_http_error, run_domain_action
from study_app.schemas_operations import (
    AdminNotificationSummary,
    AnesAIntakeControlResponse,
    AnesAIntakeControlUpdateRequest,
    JobSummary,
    NotificationBulkActionRequest,
    NotificationBulkActionResponse,
    OperationsFeedPageResponse,
    OperationsFeedStatus,
    PathWriteTestRequest,
    PathWriteTestResponse,
    RaterStatusEmailQueueResponse,
    RuntimeSettingsResponse,
    RuntimeSettingsUpdateRequest,
    ScheduledOperationStatusSummary,
    StudyClockAdvanceRequest,
    StudyClockResetRequest,
    StudyClockResponse,
    StudyClockUpdateRequest,
    build_runtime_settings_summary,
)
from study_app.services.admin.blocks import set_anes_a_intake_control
from study_app.services.admin.operations.study_clock import (
    advance_study_clock,
    build_study_clock_response,
    reset_study_clock,
    set_study_clock,
)
from study_app.services.block_planner import build_block_summary
from study_app.services.blocks import (
    build_anes_a_intake_status,
    resolve_current_intake_context_block,
)
from study_app.services.events import log_system_event
from study_app.services.notifications import (
    dismiss_notification,
    dismiss_notifications,
    list_active_notifications,
    mark_notification_read,
    mark_notifications_read,
)
from study_app.services.operations_feed import list_operations_feed_page
from study_app.services.rater_status_emails import queue_manual_rater_status_email_deliveries
from study_app.services.runtime_settings import (
    RuntimeSettingsStaleWriteError,
    apply_runtime_settings_update,
    assert_runtime_settings_update_version,
    effective_backup_dir,
    effective_primary_export_dir,
    effective_runtime_settings,
    effective_secondary_backup_dir,
    effective_secondary_export_dir,
    get_or_create_runtime_settings_for_update,
    load_runtime_settings,
    operation_statuses,
    test_write_access,
)
from study_app.services.study_clock import now as study_now
from study_app.sqltypes import sql_attr
from study_app.workers.runner import dispatch_pending_jobs_in_background

router = APIRouter(prefix="/admin/operations", tags=["admin_operations"])
OPERATIONS_FEED_PAGE_SIZE = 50


@router.get("/runtime-settings", response_model=RuntimeSettingsResponse)
def get_runtime_settings(
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> RuntimeSettingsResponse:
    runtime = effective_runtime_settings(
        load_runtime_settings(session),
        settings=settings,
    )
    return RuntimeSettingsResponse(
        settings=build_runtime_settings_summary(
            runtime,
            effective_primary_export_dir=effective_primary_export_dir(
                runtime=runtime,
                settings=settings,
            ),
            effective_secondary_export_dir=effective_secondary_export_dir(
                runtime=runtime,
                settings=settings,
            ),
            effective_backup_dir=effective_backup_dir(runtime=runtime, settings=settings),
            effective_secondary_backup_dir=effective_secondary_backup_dir(
                runtime=runtime,
                settings=settings,
            ),
            rater_correction_ui_enabled=settings.rater_correction_ui_enabled,
            rater_correction_open_enabled=settings.rater_correction_open_enabled,
        ),
        operations=[
            ScheduledOperationStatusSummary.model_validate(operation, from_attributes=True)
            for operation in operation_statuses(session, settings=settings, runtime=runtime)
        ],
    )


@router.get("/study-clock", response_model=StudyClockResponse)
def get_study_clock(
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> StudyClockResponse:
    return build_study_clock_response(session, settings=settings)


@router.put("/study-clock", response_model=StudyClockResponse)
def update_study_clock(
    payload: StudyClockUpdateRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> StudyClockResponse:
    reconciliation = run_domain_action(
        session,
        lambda: set_study_clock(
            session,
            override_utc=payload.override_utc,
            actor_user_id=admin.id,
            reason=payload.reason,
            settings=settings,
        ),
        commit=True,
    )
    return build_study_clock_response(
        session,
        settings=settings,
        reconciliation=reconciliation,
    )


@router.post("/study-clock/advance", response_model=StudyClockResponse)
def advance_study_clock_route(
    payload: StudyClockAdvanceRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> StudyClockResponse:
    reconciliation = run_domain_action(
        session,
        lambda: advance_study_clock(
            session,
            minutes=payload.minutes,
            actor_user_id=admin.id,
            reason=payload.reason,
            settings=settings,
        ),
        commit=True,
    )
    return build_study_clock_response(
        session,
        settings=settings,
        reconciliation=reconciliation,
    )


@router.post("/study-clock/reset", response_model=StudyClockResponse)
def reset_study_clock_route(
    payload: StudyClockResetRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> StudyClockResponse:
    reconciliation = run_domain_action(
        session,
        lambda: reset_study_clock(
            session,
            actor_user_id=admin.id,
            reason=payload.reason,
            settings=settings,
        ),
        commit=True,
    )
    return build_study_clock_response(
        session,
        settings=settings,
        reconciliation=reconciliation,
    )


@router.get("/feed", response_model=OperationsFeedPageResponse)
def operations_feed(
    job_type: str | None = None,
    status: OperationsFeedStatus | None = None,
    source: str | None = None,
    search: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=OPERATIONS_FEED_PAGE_SIZE, ge=1, le=OPERATIONS_FEED_PAGE_SIZE),
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> OperationsFeedPageResponse:
    items, total, filter_options = list_operations_feed_page(
        session,
        job_type=job_type.strip() if job_type else None,
        status=status,
        source=source.strip() if source else None,
        search=search.strip() if search else None,
        page=page,
        page_size=page_size,
    )
    return OperationsFeedPageResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        filter_options=filter_options,
    )


@router.patch("/runtime-settings", response_model=RuntimeSettingsResponse)
def update_runtime_settings(
    payload: RuntimeSettingsUpdateRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> RuntimeSettingsResponse | JSONResponse:
    try:
        runtime = get_or_create_runtime_settings_for_update(session)
        assert_runtime_settings_update_version(runtime, payload=payload)
        _apply_runtime_settings_update(
            session,
            runtime=runtime,
            admin=admin,
            payload=payload,
            settings=settings,
        )
        session.commit()
        session.refresh(runtime)
    except RuntimeSettingsStaleWriteError as exc:
        session.rollback()
        latest_runtime = effective_runtime_settings(
            load_runtime_settings(session), settings=settings
        )
        return JSONResponse(
            status_code=409,
            content={
                "detail": str(exc),
                "code": "runtime_settings_stale_write",
                "current_updated_at": exc.current_updated_at.isoformat().replace("+00:00", "Z"),
                "latest": _build_runtime_settings_response(
                    session,
                    runtime=latest_runtime,
                    settings=settings,
                ).model_dump(mode="json"),
            },
        )
    except Exception as exc:
        session.rollback()
        raise_domain_http_error(exc)

    assert runtime is not None
    return _build_runtime_settings_response(
        session,
        runtime=runtime,
        settings=settings,
    )


@router.get("/anes-a-intake", response_model=AnesAIntakeControlResponse)
def get_anes_a_intake_control(
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> AnesAIntakeControlResponse:
    def build_response() -> AnesAIntakeControlResponse:
        runtime = effective_runtime_settings(
            load_runtime_settings(session),
            settings=settings,
        )
        now = study_now(session, settings=settings)
        current_block = resolve_current_intake_context_block(
            session,
            now=now,
            settings=settings,
        )
        return AnesAIntakeControlResponse(
            intake_enabled=runtime.future_auto_created_blocks_intake_enabled,
            current_block=(
                build_block_summary(session, block=current_block)
                if current_block is not None
                else None
            ),
            anes_a_intake=build_anes_a_intake_status(session, now=now, settings=settings),
            future_auto_created_blocks_intake_enabled=(
                runtime.future_auto_created_blocks_intake_enabled
            ),
            runtime_updated_at=runtime.updated_at,
        )

    return run_domain_action(
        session,
        build_response,
        commit=True,
    )


@router.patch("/anes-a-intake", response_model=AnesAIntakeControlResponse)
def update_anes_a_intake_control(
    payload: AnesAIntakeControlUpdateRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> AnesAIntakeControlResponse:
    return run_domain_action(
        session,
        lambda: set_anes_a_intake_control(
            session,
            payload=payload,
            actor=admin,
            settings=settings,
        ),
        commit=True,
    )


def _build_runtime_settings_response(
    session: Session,
    *,
    runtime,
    settings: Settings,
) -> RuntimeSettingsResponse:
    return RuntimeSettingsResponse(
        settings=build_runtime_settings_summary(
            runtime,
            effective_primary_export_dir=effective_primary_export_dir(
                runtime=runtime,
                settings=settings,
            ),
            effective_secondary_export_dir=effective_secondary_export_dir(
                runtime=runtime,
                settings=settings,
            ),
            effective_backup_dir=effective_backup_dir(runtime=runtime, settings=settings),
            effective_secondary_backup_dir=effective_secondary_backup_dir(
                runtime=runtime,
                settings=settings,
            ),
            rater_correction_ui_enabled=settings.rater_correction_ui_enabled,
            rater_correction_open_enabled=settings.rater_correction_open_enabled,
        ),
        operations=[
            ScheduledOperationStatusSummary.model_validate(operation, from_attributes=True)
            for operation in operation_statuses(session, settings=settings, runtime=runtime)
        ],
    )


@router.post("/runtime-settings/test-path", response_model=PathWriteTestResponse)
def runtime_settings_test_path(
    payload: PathWriteTestRequest,
    _: User = Depends(require_role(UserRole.ADMIN)),
) -> PathWriteTestResponse:
    ok, detail = test_write_access(payload.path)
    return PathWriteTestResponse(ok=ok, detail=detail)


@router.post(
    "/rater-status-emails/send",
    response_model=RaterStatusEmailQueueResponse,
    status_code=202,
)
def send_rater_status_emails_now(
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> RaterStatusEmailQueueResponse:
    result = queue_manual_rater_status_email_deliveries(
        session,
        settings=settings,
        actor_user_id=admin.id,
    )
    session.commit()
    job = result.job
    if job is not None:
        session.refresh(job)
        dispatch_pending_jobs_in_background(settings=settings)
    return RaterStatusEmailQueueResponse(
        delivery_count=result.delivery_count,
        created_count=result.created_count,
        existing_count=result.existing_count,
        reactivated_count=result.reactivated_count,
        job=JobSummary.model_validate(job) if job is not None else None,
    )


@router.get("/notifications", response_model=list[AdminNotificationSummary])
def admin_notifications(
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> list[AdminNotificationSummary]:
    return [
        AdminNotificationSummary.model_validate(notification)
        for notification in list_active_notifications(session)
    ]


def _get_notification(session: Session, notification_id: UUID) -> AdminNotification:
    notification = session.get(AdminNotification, notification_id)
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    return notification


def _get_notifications_by_ids(
    session: Session,
    ids: list[UUID],
) -> list[AdminNotification]:
    if not ids:
        return []
    notifications = list(
        session.exec(select(AdminNotification).where(sql_attr(AdminNotification.id).in_(ids))).all()
    )
    notification_ids = {notification.id for notification in notifications}
    missing_ids = [
        notification_id for notification_id in ids if notification_id not in notification_ids
    ]
    if missing_ids:
        raise HTTPException(status_code=404, detail=f"Notifications not found: {missing_ids}")
    return notifications


@router.post("/notifications/{notification_id}/read", response_model=AdminNotificationSummary)
def read_notification(
    notification_id: UUID,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminNotificationSummary:
    notification = _get_notification(session, notification_id)
    run_domain_action(
        session,
        lambda: mark_notification_read(session, notification),
        commit=True,
        refresh=notification,
    )
    return AdminNotificationSummary.model_validate(notification)


@router.post("/notifications/{notification_id}/dismiss", response_model=AdminNotificationSummary)
def dismiss_admin_notification(
    notification_id: UUID,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminNotificationSummary:
    notification = _get_notification(session, notification_id)
    run_domain_action(
        session,
        lambda: dismiss_notification(session, notification),
        commit=True,
        refresh=notification,
    )
    return AdminNotificationSummary.model_validate(notification)


@router.post("/notifications/bulk-read", response_model=NotificationBulkActionResponse)
def bulk_read_notifications(
    payload: NotificationBulkActionRequest,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> NotificationBulkActionResponse:
    notifications = _get_notifications_by_ids(session, payload.ids)
    run_domain_action(
        session,
        lambda: mark_notifications_read(session, notifications),
        commit=True,
    )
    return NotificationBulkActionResponse(updated_count=len(notifications), ids=payload.ids)


@router.post("/notifications/bulk-dismiss", response_model=NotificationBulkActionResponse)
def bulk_dismiss_notifications(
    payload: NotificationBulkActionRequest,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> NotificationBulkActionResponse:
    notifications = _get_notifications_by_ids(session, payload.ids)
    run_domain_action(
        session,
        lambda: dismiss_notifications(session, notifications),
        commit=True,
    )
    return NotificationBulkActionResponse(updated_count=len(notifications), ids=payload.ids)


def _apply_runtime_settings_update(
    session: Session,
    *,
    runtime,
    admin: User,
    payload: RuntimeSettingsUpdateRequest,
    settings: Settings,
) -> None:
    from study_app.services.study_goals import reconcile_study_goal_milestones

    apply_runtime_settings_update(
        session,
        runtime=runtime,
        payload=payload,
        actor_user_id=admin.id,
    )
    reconcile_study_goal_milestones(
        session,
        settings=settings,
        source="runtime_settings_updated",
        actor_user_id=admin.id,
    )
    log_system_event(
        session,
        event_type=SystemEventType.RUNTIME_SETTINGS_UPDATED,
        actor_user_id=admin.id,
        payload={
            "reason": payload.reason,
            "updated_fields": sorted(
                field_name
                for field_name in payload.model_dump(exclude_unset=True).keys()
                if field_name not in {"reason", "expected_updated_at"}
            ),
        },
    )
