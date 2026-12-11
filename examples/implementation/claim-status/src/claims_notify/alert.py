"""Stage-change alerts. The decision record never stores the contact address."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

JARGON = {"fnol", "subrogation", "indemnification"}
WINDOW = timedelta(minutes=15)


@dataclass(frozen=True)
class Template:
    id: str
    text: str
    approved: bool
    grade: int


@dataclass(frozen=True)
class Decision:
    outcome: str
    channel: str
    template_id: str
    stage: str
    event_at: str
    choice_at: str


def review_template(template_id: str, text: str) -> Template:
    """Approve wording only when it is plain and free of internal jargon."""
    visible = text.replace("{stage}", "stage").replace("{next_step}", "next")
    words = re.findall(r"[A-Za-z']+", visible.lower())
    long_words = sum(1 for word in words if len(word) >= 12)
    grade = min(12, 3 + long_words * 4)
    approved = bool(words) and grade <= 6 and not any(word in JARGON for word in words)
    return Template(template_id, text, approved, grade)


def notify(
    store,
    *,
    stage: str,
    next_step: str,
    event_at: str,
    now: str,
    template: Template,
    address: str,
) -> tuple[str | None, Decision]:
    """Send on the current choice, or record why nothing was sent.

    `address` is how a carrier would deliver the message. It is not stored.
    """
    del address
    choice = store.current
    if choice is None:
        return None, _decision("blocked", "", template, stage, event_at, "")
    if not template.approved:
        return None, _decision("blocked", choice.channel, template, stage, event_at,
                               choice.captured_at)
    if choice.channel == "none":
        return None, _decision("suppress", "none", template, stage, event_at, choice.captured_at)
    event = datetime.fromisoformat(event_at)
    clock = datetime.fromisoformat(now)
    if clock - event > WINDOW:
        return None, _decision("late", choice.channel, template, stage, event_at,
                               choice.captured_at)
    message = template.text.format(stage=stage, next_step=next_step)
    return message, _decision("send", choice.channel, template, stage, event_at, choice.captured_at)


def _decision(outcome: str, channel: str, template: Template, stage: str, event_at: str,
              choice_at: str) -> Decision:
    return Decision(outcome, channel, template.id, stage, event_at, choice_at)
