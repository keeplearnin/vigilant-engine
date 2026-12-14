"""The evidence log is keyed: each event carries a MAC made with a key held outside the run
folder, so someone who can write the folder can't rewrite the chain consistently."""

from __future__ import annotations

import json

import pytest

from vigilant_engine.evidence import DEPLOYMENT_ENV, KEY_ENV, EventLog, EvidenceError

KEY = "k" * 64


def _rewrite(path, index, **changes):
    """Edit event `index` and re-chain everything after it, as someone with file access could."""
    from vigilant_engine.evidence import GENESIS, digest

    events = [json.loads(line) for line in path.read_text().splitlines()]
    events[index - 1]["payload"].update(changes)
    prev = GENESIS
    for event in events:
        event.pop("hash")
        event.pop("mac", None)
        event["prev_hash"] = prev
        event["hash"] = digest(event)
        prev = event["hash"]
    path.write_text("".join(json.dumps(e) + "\n" for e in events))


def test_a_consistent_rewrite_is_caught_with_the_key(tmp_path, monkeypatch):
    monkeypatch.setenv(KEY_ENV, KEY)
    log = EventLog(tmp_path / "events.jsonl")
    for n in range(3):
        log.append("step", actor="system:test", payload={"n": n})
    assert log.verify()[0]
    _rewrite(log.path, 2, n=99)
    ok, message = EventLog(log.path).verify()
    assert not ok and "MAC" in message


def test_without_the_key_verify_says_the_macs_were_not_checked(tmp_path, monkeypatch):
    monkeypatch.setenv(KEY_ENV, KEY)
    log = EventLog(tmp_path / "events.jsonl")
    log.append("step", actor="system:test", payload={})
    monkeypatch.delenv(KEY_ENV)
    ok, message = EventLog(log.path).verify()
    assert ok and "not checked" in message


def test_a_wrong_key_fails_verification(tmp_path, monkeypatch):
    monkeypatch.setenv(KEY_ENV, KEY)
    log = EventLog(tmp_path / "events.jsonl")
    log.append("step", actor="system:test", payload={})
    monkeypatch.setenv(KEY_ENV, "x" * 64)
    assert not EventLog(log.path).verify()[0]


def test_an_unkeyed_event_in_a_keyed_check_fails(tmp_path, monkeypatch):
    monkeypatch.delenv(KEY_ENV, raising=False)
    log = EventLog(tmp_path / "events.jsonl")
    log.append("step", actor="system:test", payload={})
    monkeypatch.setenv(KEY_ENV, KEY)
    ok, message = EventLog(log.path).verify()
    assert not ok and "MAC" in message


def test_a_deployment_refuses_to_write_without_a_key(tmp_path, monkeypatch):
    monkeypatch.setenv(DEPLOYMENT_ENV, "1")
    monkeypatch.delenv(KEY_ENV, raising=False)
    log = EventLog(tmp_path / "events.jsonl")
    with pytest.raises(EvidenceError, match=KEY_ENV):
        log.append("step", actor="system:test", payload={})
    monkeypatch.setenv(KEY_ENV, "short")
    with pytest.raises(EvidenceError, match=KEY_ENV):
        log.append("step", actor="system:test", payload={})
    assert not log.path.exists()
    monkeypatch.setenv(KEY_ENV, KEY)
    log.append("step", actor="system:test", payload={})
    assert log.verify()[0]
