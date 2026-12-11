"""Read the shape of a pattern file. The design gate treats this as the spec."""

from __future__ import annotations

import re
from dataclasses import dataclass

_NAME = re.compile(r"^# Pattern:\s*(.+?)\s*$", re.M)
_VERSION = re.compile(r"Version:\s*([0-9][\w.]*)")
_PARTICIPANT = re.compile(r"^\|\s*`([^`]+)`", re.M)
_INVARIANT = re.compile(r"^- \*\*([A-Za-z0-9-]+)\.\*\*", re.M)
_COLLABORATION = re.compile(r"^\d+\.\s+\*\*(.+?)\.\*\*", re.M)
_RECORD = re.compile(r"^- \*\*([^:*]+):\*\*", re.M)


@dataclass(frozen=True)
class PatternShape:
    name: str
    version: str
    participants: tuple[str, ...]
    invariants: tuple[str, ...]
    collaborations: tuple[str, ...]
    records: tuple[str, ...]


def parse_pattern(text: str) -> PatternShape | None:
    """Return the pattern's obligations, or None when the file has no usable shape."""
    name = _NAME.search(text)
    version = _VERSION.search(text)
    participants = tuple(_PARTICIPANT.findall(_section(text, "Participants")))
    invariants = tuple(_INVARIANT.findall(_section(text, "Invariants")))
    if name is None or version is None or not participants or not invariants:
        return None
    return PatternShape(
        name=name.group(1).strip(),
        version=version.group(1),
        participants=participants,
        invariants=invariants,
        collaborations=tuple(_COLLABORATION.findall(_section(text, "Collaborations"))),
        records=tuple(item.strip() for item in _RECORD.findall(_section(text, "Data to name"))),
    )


def _section(text: str, heading: str) -> str:
    for part in re.split(r"\n(?=## )", "\n" + text):
        if part.startswith(f"## {heading}\n"):
            return part
    return ""
