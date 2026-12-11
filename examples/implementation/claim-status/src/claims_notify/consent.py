"""Channel choice. Nothing is pre-selected, and a change keeps the previous choice."""

from __future__ import annotations

from dataclasses import dataclass, field

CHANNELS = ("text", "email", "none")


@dataclass(frozen=True)
class Choice:
    channel: str
    captured_at: str
    source: str


@dataclass
class ConsentStore:
    current: Choice | None = None
    history: list[Choice] = field(default_factory=list)

    def capture(self, channel: str, captured_at: str, source: str) -> Choice:
        if channel not in CHANNELS:
            raise ValueError(f"Channel must be one of {', '.join(CHANNELS)}.")
        choice = Choice(channel, captured_at, source)
        if self.current is not None:
            self.history.append(self.current)
        self.current = choice
        return choice
