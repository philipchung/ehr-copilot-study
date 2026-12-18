from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlmodel import select
from study_app.constants import DEFAULT_BLOCK_CLOSE_GRACE_MINUTES
from study_app.models import (
    BlockStatus,
    StudyBlock,
)

from .auth import _login


def _create_block(
    client,
    *,
    block_id: str,
    start: datetime,
    end: datetime,
    intake_enabled: bool = True,
) -> UUID:
    _login(client, username="admin", password="admin-password")
    response = client.post(
        "/api/admin/blocks",
        json={
            "block_id": block_id,
            "display_label": block_id,
            "start_at": start.isoformat().replace("+00:00", "Z"),
            "end_at": end.isoformat().replace("+00:00", "Z"),
            "close_grace_minutes": DEFAULT_BLOCK_CLOSE_GRACE_MINUTES,
        },
    )
    assert response.status_code == 201, response.text
    created_block_id = UUID(response.json()["id"])
    if intake_enabled:
        with client.app.state.session_factory() as session:
            block = session.exec(select(StudyBlock).where(StudyBlock.id == created_block_id)).one()
            block.intake_enabled = True
            session.add(block)
            session.commit()
    return created_block_id


def _set_block_intake_status(
    client,
    *,
    block_id: UUID,
    intake_enabled: bool,
    reason: str,
):
    del block_id
    _login(client, username="admin", password="admin-password")
    response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": intake_enabled,
            "reason": reason,
        },
    )
    assert response.status_code == 200, response.text
    return response


def _close_block(client, block_id: UUID) -> None:
    with client.app.state.session_factory() as session:
        block = session.get(StudyBlock, block_id)
        assert block is not None
        block.phase = BlockStatus.PHASE_2_QUEUE
        block.intake_enabled = False
        block.updated_at = datetime.now(UTC)
        session.add(block)
        session.commit()


__all__ = [name for name in globals() if not name.startswith("__")]
