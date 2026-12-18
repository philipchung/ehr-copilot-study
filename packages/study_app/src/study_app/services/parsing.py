"""ChatEHR parsing helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from study_app.constants import CHART_REVIEW_SECTIONS, SECTION_HEADER_MAP


@dataclass(slots=True, frozen=True)
class ParseResult:
    sections: dict[str, str]
    missing_keys: tuple[str, ...]
    parsed_headers: tuple[str, ...]


def _normalize_header_text(value: str) -> str:
    normalized = value.strip()
    normalized = re.sub(r"^\s{0,3}#{1,6}\s*", "", normalized)
    normalized = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", normalized)
    normalized = normalized.strip("*_` ")
    normalized = re.sub(r"\s*:\s*$", "", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.casefold()


def _markdown_header_level(value: str) -> int | None:
    match = re.match(r"^\s{0,3}(#{1,6})\s+\S", value)
    if not match:
        return None
    return len(match.group(1))


LEGACY_HEADER_ALIASES = {
    _normalize_header_text("## Airway"): "airway",
    _normalize_header_text("Airway"): "airway",
}


def parse_chat_ehr_markdown(raw_text: str) -> ParseResult:
    lines = raw_text.splitlines()
    current_key: str | None = None
    collected: dict[str, list[str]] = {section.key: [] for section in CHART_REVIEW_SECTIONS}
    seen_headers: list[str] = []
    normalized_header_map = {
        _normalize_header_text(section.markdown_header): section.key
        for section in CHART_REVIEW_SECTIONS
    }
    normalized_header_map.update(
        {_normalize_header_text(section.label): section.key for section in CHART_REVIEW_SECTIONS}
    )
    normalized_header_map.update(LEGACY_HEADER_ALIASES)

    for line in lines:
        stripped = line.strip()
        normalized = _normalize_header_text(stripped)
        header_level = _markdown_header_level(line)
        if stripped in SECTION_HEADER_MAP:
            current_key = SECTION_HEADER_MAP[stripped]
            seen_headers.append(stripped)
            continue
        if normalized in normalized_header_map:
            current_key = normalized_header_map[normalized]
            seen_headers.append(stripped)
            continue
        if header_level in (1, 2):
            current_key = None
            continue
        if current_key is not None:
            collected[current_key].append(line)

    sections = {
        key: "\n".join(value).strip()
        for key, value in collected.items()
        if "\n".join(value).strip()
    }
    missing_keys = tuple(
        section.key for section in CHART_REVIEW_SECTIONS if section.key not in sections
    )
    return ParseResult(
        sections=sections,
        missing_keys=missing_keys,
        parsed_headers=tuple(seen_headers),
    )
