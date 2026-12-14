"""Minimal evidence plane: a run folder plus an append-only, hash-chained event log.

Each event commits to the hash of the previous one, so any edit to the history is
detectable with `EventLog.verify()` (invariant I8). This is the local-first form of the
evidence plane described in docs/architecture/ARCHITECTURE.md.

A hash chain alone can be rewritten consistently by anyone who can write the file. So, when
VIGILANT_EVIDENCE_KEY is set (from a secrets manager, never a file in the run folder), each
event also carries a MAC over its hash made with that key, and verify with the key fails any
event without a valid one. In a deployment (VIGILANT_DEPLOYMENT=1) nothing is written without
a key of at least 32 characters. Whoever holds the key can still rewrite the log; only a head
recorded elsewhere (verify's expect_head) catches that.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

GENESIS = "sha256:" + "0" * 64
KEY_ENV = "VIGILANT_EVIDENCE_KEY"
DEPLOYMENT_ENV = "VIGILANT_DEPLOYMENT"
MIN_DEPLOYMENT_KEY_LENGTH = 32


def in_deployment() -> bool:
    return os.getenv(DEPLOYMENT_ENV, "").strip().lower() in {"1", "true", "yes"}


def evidence_key() -> bytes | None:
    """The MAC key from the environment, or None. In a deployment a key too short to be a real
    secret counts as none."""
    value = os.getenv(KEY_ENV, "")
    if in_deployment() and len(value) < MIN_DEPLOYMENT_KEY_LENGTH:
        return None
    return value.encode() if value else None


def event_mac(key: bytes, event_hash: str) -> str:
    """MAC over an event's hash, with a key derived for this purpose alone."""
    mac_key = hmac.new(key, b"vigilant-engine evidence event MAC key", hashlib.sha256).digest()
    return hmac.new(mac_key, event_hash.encode(), hashlib.sha256).hexdigest()


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(obj: Any) -> str:
    data = obj if isinstance(obj, bytes) else canonical(obj)
    return "sha256:" + hashlib.sha256(data).hexdigest()


def new_run_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)


class EvidenceError(RuntimeError):
    """The event log is damaged or was edited; nothing more may be appended to it."""


class EventLog:
    """Append-only, hash-chained JSONL log. Assumes one writer at a time per run."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._head: tuple[int, str] | None = None  # (seq, hash) of the last event
        self._size: int | None = None  # file size after our last write

    def events(self):
        """Yield every event. Raises EvidenceError on a line that is not a JSON object."""
        if not self.path.exists():
            return
        with self.path.open(encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise EvidenceError(f"Event {n}: not valid JSON ({exc.msg}).") from exc
                if not isinstance(event, dict):
                    raise EvidenceError(f"Event {n}: not a JSON object.")
                yield event

    def _changed_elsewhere(self) -> bool:
        """Another EventLog instance (a web request, a background job) appended since we
        last wrote: our cached head is stale and must be re-read."""
        if self._size is None:
            return False
        try:
            return self.path.stat().st_size != self._size
        except FileNotFoundError:
            return True

    def append(self, event_type: str, *, actor: str, payload: dict[str, Any]) -> dict[str, Any]:
        key = evidence_key()
        if key is None and in_deployment():
            raise EvidenceError(
                f"A deployment writes evidence only with {KEY_ENV} set to a key of at least "
                f"{MIN_DEPLOYMENT_KEY_LENGTH} characters from its secrets manager."
            )
        if self._head is None or self._changed_elsewhere():
            ok, message = self.verify()
            if not ok and self.path.exists():
                raise EvidenceError(
                    f"Refusing to extend a damaged event log ({self.path}): {message}"
                )
            self._head = self._scan_head()
        seq, prev = self._head
        event = {
            "seq": seq + 1,
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "type": event_type,
            "actor": actor,
            "payload": payload,
            "prev_hash": prev,
        }
        event["hash"] = digest(event)
        if key is not None:
            event["mac"] = event_mac(key, event["hash"])
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        self._head = (event["seq"], event["hash"])
        self._size = self.path.stat().st_size
        return event

    def _scan_head(self) -> tuple[int, str]:
        head = (0, GENESIS)
        for event in self.events():
            head = (event["seq"], event["hash"])
        return head

    @property
    def head(self) -> str:
        """Hash of the latest event (GENESIS for an empty log)."""
        if self._head is None or self._changed_elsewhere():
            self._head = self._scan_head()
        return self._head[1]

    def verify(self, expect_head: str | None = None) -> tuple[bool, str]:
        """Check the chain. A hash chain alone cannot reveal deleted trailing events or a
        fully rewritten log, so pass `expect_head` (a hash recorded somewhere else, such as
        the approval hash written into each Jira issue) to prove that record is still here."""
        if not self.path.exists():
            return False, "No event log found."
        prev = GENESIS
        hashes: set[str] = set()
        key = evidence_key()
        try:
            for n, event in enumerate(self.events(), 1):
                mac = event.pop("mac", None)
                claimed = event.pop("hash", None)
                if claimed is None or "prev_hash" not in event:
                    return False, f"Event {n}: missing hash fields."
                if event.get("seq") != n:
                    return False, f"Event {n}: sequence number {event.get('seq')} is out of order."
                if event["prev_hash"] != prev:
                    return False, f"Event {n}: chain broken (prev_hash mismatch)."
                if digest(event) != claimed:
                    return False, f"Event {n}: content does not match its hash."
                if key is not None and not (
                    isinstance(mac, str) and hmac.compare_digest(mac, event_mac(key, claimed))
                ):
                    return False, (
                        f"Event {n}: no valid MAC for this key: written or rewritten without "
                        "the evidence key."
                    )
                hashes.add(claimed)
                prev = claimed
        except EvidenceError as exc:
            return False, str(exc)
        if expect_head and expect_head not in hashes:
            return False, (
                f"Record {expect_head} is not in this log: events after it were "
                "removed or the log was rewritten."
            )
        suffix = f"; contains record {expect_head}" if expect_head else ""
        if key is None:
            suffix += f"; MACs not checked (set {KEY_ENV})"
        return True, f"Chain intact; head {prev}{suffix}."


class RunStore:
    """Folder holding every artefact of one intake run."""

    def __init__(self, root: Path, run_id: str | None = None):
        self.run_id = run_id or new_run_id()
        self.dir = root / self.run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.events = EventLog(self.dir / "events.jsonl")

    @classmethod
    def open(cls, run_dir: Path) -> RunStore:
        if not run_dir.is_dir():
            raise FileNotFoundError(2, "Run folder not found", str(run_dir))
        return cls(run_dir.parent, run_dir.name)

    def path(self, name: str) -> Path:
        return self.dir / name

    def write_text(self, name: str, text: str) -> Path:
        p = self.path(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def write_json(self, name: str, obj: Any) -> Path:
        return self.write_text(name, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")

    def read_json(self, name: str) -> Any:
        return json.loads(self.path(name).read_text(encoding="utf-8"))
