"""Shared block view capability rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from study_app.models import BlockStatus, StudyBlock

BlockViewMode = Literal["live", "preview"]


@dataclass(frozen=True)
class BlockViewCapabilities:
    live_view_available: bool
    draft_view_available: bool
    default_view_mode: BlockViewMode


def _block_phase_value(block: StudyBlock | BlockStatus | str) -> str:
    phase = block.phase if isinstance(block, StudyBlock) else block
    return phase.value if isinstance(phase, BlockStatus) else str(phase)


def block_supports_draft_view(block: StudyBlock | BlockStatus | str) -> bool:
    return _block_phase_value(block) in {
        BlockStatus.PHASE_1_ACTIVE.value,
        BlockStatus.PHASE_2_QUEUE.value,
        BlockStatus.PHASE_2_ACTIVE.value,
    }


def block_supports_live_view(
    block: StudyBlock | BlockStatus | str,
    *,
    has_published_live_version: bool = False,
) -> bool:
    phase = _block_phase_value(block)
    return phase in {
        BlockStatus.PHASE_1_ACTIVE.value,
        BlockStatus.PHASE_2_ACTIVE.value,
        BlockStatus.COMPLETE.value,
    } or (phase == BlockStatus.PHASE_2_QUEUE.value and has_published_live_version)


def block_default_view_mode(block: StudyBlock | BlockStatus | str) -> BlockViewMode:
    return "preview" if _block_phase_value(block) == BlockStatus.PHASE_2_QUEUE.value else "live"


def resolve_block_view_capabilities(
    block: StudyBlock | BlockStatus | str,
    *,
    has_published_live_version: bool = False,
) -> BlockViewCapabilities:
    return BlockViewCapabilities(
        live_view_available=block_supports_live_view(
            block,
            has_published_live_version=has_published_live_version,
        ),
        draft_view_available=block_supports_draft_view(block),
        default_view_mode=block_default_view_mode(block),
    )
