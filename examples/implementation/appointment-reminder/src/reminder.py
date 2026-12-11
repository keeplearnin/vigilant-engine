"""One visit reminder. Nothing is sent until the person chooses a channel."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

CHANNELS = ("text", "email", "none")
WINDOW = timedelta(minutes=15)


@dataclass(frozen=True)
class Choice:
    channel: str
    captured_at: str


@dataclass
class Book:
    current: Choice | None = None

    def capture(self, channel: str, captured_at: str) -> Choice:
        if channel not in CHANNELS:
            raise ValueError(f"Channel must be one of {', '.join(CHANNELS)}.")
        self.current = Choice(channel, captured_at)
        return self.current


@dataclass(frozen=True)
class Decision:
    outcome: str
    channel: str
    event_at: str
    choice_at: str


def remind(
    book: Book,
    *,
    when_label: str,
    place: str,
    event_at: str,
    now: str,
    address: str,
) -> tuple[str | None, Decision]:
    """Send on the stored choice, or record why nothing was sent.

    `address` is how a carrier would deliver the message. It is not stored.
    """
    del address
    choice = book.current
    if choice is None:
        return None, Decision("blocked", "", event_at, "")
    if choice.channel == "none":
        return None, Decision("suppress", "none", event_at, choice.captured_at)
    event = datetime.fromisoformat(event_at)
    clock = datetime.fromisoformat(now)
    if clock - event > WINDOW:
        return None, Decision("late", choice.channel, event_at, choice.captured_at)
    message = f"Your visit is at {when_label}. Place: {place}."
    return message, Decision("send", choice.channel, event_at, choice.captured_at)
