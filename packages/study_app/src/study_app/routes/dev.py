"""Development and test helper routes."""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlmodel import select

from study_app.auth.security import hash_password_reset_token, hash_session_token
from study_app.models import PasswordResetToken, SessionToken, utcnow
from study_app.schemas_auth import normalize_email
from study_app.services.devtools import reset_database, seed_demo_data
from study_app.services.email import OutboxMessage, extract_first_link
from study_app.services.password_resets import validate_reset_token

router = APIRouter(prefix="/api/dev", tags=["dev"])


def _email_outbox(request: Request) -> list[OutboxMessage]:
    outbox = getattr(request.app.state, "email_outbox", None)
    if not isinstance(outbox, list):
        raise HTTPException(status_code=404, detail="Email outbox is not available")
    return outbox


def _extract_reset_token_from_link(link: str) -> str | None:
    parsed = urlparse(link)
    fragment = parsed.fragment
    if fragment:
        token_values = parse_qs(fragment).get("token")
        if token_values and token_values[0]:
            return token_values[0]
        if fragment:
            return fragment
    path_token = parsed.path.rsplit("/", 1)[-1]
    return path_token or None


@router.get("/email-outbox/password-reset-link")
def latest_password_reset_link(
    request: Request,
    email: str = Query(...),
) -> dict[str, str]:
    normalized_email = normalize_email(email)
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        raise HTTPException(status_code=404, detail="Session factory is not available")
    for message in reversed(_email_outbox(request)):
        if message.kind != "password_reset":
            continue
        if message.to_email != normalized_email:
            continue
        link = extract_first_link(message.text_body)
        if link is None:
            continue
        token = _extract_reset_token_from_link(link)
        if not token:
            continue
        with session_factory() as session:
            if validate_reset_token(session, raw_token=token):
                return {"link": link}
    raise HTTPException(status_code=404, detail="Password reset email not found")


@router.post("/email-outbox/clear", status_code=204)
def clear_email_outbox(request: Request) -> Response:
    _email_outbox(request).clear()
    return Response(status_code=204)


@router.post("/reset-demo-data", status_code=204)
def reset_demo_data(request: Request, scenario: str = Query("e2e")) -> Response:
    if scenario not in {"dev", "e2e", "study_sim"}:
        raise HTTPException(status_code=400, detail="Unsupported reset scenario")
    settings = getattr(request.app.state, "settings", None)
    engine = getattr(request.app.state, "engine", None)
    if settings is None or engine is None:
        raise HTTPException(status_code=404, detail="Application state is not available")
    engine.dispose()
    _email_outbox(request).clear()
    reset_database(settings=settings, drop_schema=False)
    engine.dispose()
    seed_demo_data(settings=settings, scenario=scenario)
    engine.dispose()
    _email_outbox(request).clear()
    return Response(status_code=204)


@router.post("/password-reset/expire", status_code=204)
def expire_password_reset_token(request: Request, token: str = Query(...)) -> Response:
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        raise HTTPException(status_code=404, detail="Session factory is not available")
    with session_factory() as session:
        token_row = session.exec(
            select(PasswordResetToken).where(
                PasswordResetToken.token_hash == hash_password_reset_token(token)
            )
        ).first()
        if token_row is None:
            raise HTTPException(status_code=404, detail="Password reset token not found")
        token_row.expires_at = utcnow() - timedelta(minutes=1)
        session.add(token_row)
        session.commit()
    return Response(status_code=204)


@router.post("/auth/expire-current-session", status_code=204)
def expire_current_auth_session(request: Request) -> Response:
    settings = getattr(request.app.state, "settings", None)
    session_factory = getattr(request.app.state, "session_factory", None)
    if settings is None or session_factory is None:
        raise HTTPException(status_code=404, detail="Application state is not available")
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        raise HTTPException(status_code=401, detail="No active session cookie")
    with session_factory() as session:
        token_row = session.exec(
            select(SessionToken).where(SessionToken.token_hash == hash_session_token(raw_token))
        ).first()
        if token_row is None:
            raise HTTPException(status_code=404, detail="Session token not found")
        token_row.expires_at = utcnow() - timedelta(minutes=1)
        session.add(token_row)
        session.commit()
    return Response(status_code=204)
