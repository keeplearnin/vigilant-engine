"""Prod moves only with a person's signed release approval, over the verified commit and the
verify record, from an approver who took no part in the run (separation of duties)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vigilant_engine.evidence import RunStore
from vigilant_engine.pipeline import run_from_files
from vigilant_engine.ship.promote import promote
from vigilant_engine.ship.release import (
    APPROVAL_FILE,
    DEPLOYMENT_ENV,
    approve_release,
    demo_private_key,
    load_approvers,
)
from vigilant_engine.ship.workspace import head

from .test_pipeline import BACKLOG, DESIGN, IMPL, PATTERN, PLAN

APPROVER = "rel-101"


@pytest.fixture
def verified(tmp_path):
    result = run_from_files(
        runs_dir=tmp_path,
        backlog_file=BACKLOG,
        plan_file=PLAN,
        design_file=DESIGN,
        pattern_file=PATTERN,
        impl_dir=IMPL,
        requested_by="human:dev-test",
    )
    return result


def _store(result) -> tuple[RunStore, Path]:
    return RunStore.open(result.run_dir), result.run_dir / "workspace"


def test_the_pipeline_stops_at_verify_and_waits_for_a_person(verified):
    assert verified.status == "awaiting_release_approval", verified.message
    store, workspace = _store(verified)
    assert head(workspace, "prod") != head(workspace, "build")
    types = [e["type"] for e in store.events.events()]
    assert "promote.completed" not in types


def test_a_signed_approval_moves_prod_and_is_recorded(verified):
    store, workspace = _store(verified)
    approve_release(store, workspace, APPROVER, demo_private_key(APPROVER))
    ok, message = promote(workspace, store)
    assert ok, message
    assert head(workspace, "prod") == head(workspace, "build")
    events = list(store.events.events())
    approved = [e for e in events if e["type"] == "release.approved"]
    assert approved and approved[0]["payload"]["approver"] == APPROVER
    assert [e["type"] for e in events].index("release.approved") < [
        e["type"] for e in events
    ].index("promote.completed")
    assert store.events.verify()[0]


def test_no_approval_no_release(verified):
    store, workspace = _store(verified)
    ok, message = promote(workspace, store)
    assert not ok and "release approval" in message
    assert head(workspace, "prod") != head(workspace, "build")


def test_an_approval_for_another_commit_is_refused(verified):
    store, workspace = _store(verified)
    approve_release(store, workspace, APPROVER, demo_private_key(APPROVER))
    record = store.read_json(APPROVAL_FILE)
    record["release"]["build_sha"] = "0" * 40
    store.write_json(APPROVAL_FILE, record)
    ok, message = promote(workspace, store)
    assert not ok and "signature" in message


def test_a_verify_record_changed_after_approval_is_refused(verified):
    store, workspace = _store(verified)
    approve_release(store, workspace, APPROVER, demo_private_key(APPROVER))
    record = store.read_json("verify.json")
    record["note"] = "edited after approval"
    store.write_json("verify.json", record)
    ok, message = promote(workspace, store)
    assert not ok and "verify record" in message


def test_a_signature_by_another_key_is_refused(verified):
    store, workspace = _store(verified)
    approve_release(store, workspace, APPROVER, demo_private_key("someone-else"))
    ok, message = promote(workspace, store)
    assert not ok and "signature" in message


def test_an_unknown_approver_is_refused(verified):
    store, workspace = _store(verified)
    with pytest.raises(ValueError, match="not a release approver"):
        approve_release(store, workspace, "dev-999", demo_private_key("dev-999"))


def test_an_approver_who_took_part_in_the_run_is_refused(verified):
    store, workspace = _store(verified)
    login = load_approvers()[APPROVER]["login"]
    store.events.append("intake.clarified", actor=f"human:{login}", payload={})
    with pytest.raises(ValueError, match="took part"):
        approve_release(store, workspace, APPROVER, demo_private_key(APPROVER))


def test_a_demo_key_approves_nothing_in_a_deployment(tmp_path, monkeypatch):
    monkeypatch.setenv(DEPLOYMENT_ENV, "1")
    monkeypatch.setenv("VIGILANT_EVIDENCE_KEY", "k" * 64)
    result = run_from_files(
        runs_dir=tmp_path,
        backlog_file=BACKLOG,
        plan_file=PLAN,
        design_file=DESIGN,
        pattern_file=PATTERN,
        impl_dir=IMPL,
        requested_by="human:dev-test",
    )
    store, workspace = _store(result)
    with pytest.raises(ValueError, match="demo key"):
        approve_release(store, workspace, APPROVER, demo_private_key(APPROVER))
    ok, message = promote(workspace, store)
    assert not ok and "release approval" in message


def test_the_approval_binds_the_evidence_as_reviewed(verified):
    store, workspace = _store(verified)
    approve_release(store, workspace, APPROVER, demo_private_key(APPROVER))
    record = store.read_json(APPROVAL_FILE)
    assert record["release"]["evidence_head"].startswith("sha256:")
    lines = store.path("events.jsonl").read_text().splitlines()
    store.path("events.jsonl").write_text("\n".join(lines[:3]) + "\n")  # history cut
    ok, message = promote(workspace, store)
    assert not ok


def test_the_approvers_file_is_valid():
    approvers = load_approvers()
    assert APPROVER in approvers
    for entry in approvers.values():
        assert entry["login"] and entry["public_key"]
    raw = json.loads(
        (Path(__file__).parents[1] / "governance" / "release-approvers.json").read_text()
    )
    assert all(a.get("demo_key") is True for a in raw["approvers"])  # demo only in this repo


def test_the_cli_runs_the_release_steps(tmp_path):
    import io

    from vigilant_engine.interfaces.cli import build_parser, cmd_pipeline, cmd_release

    parser = build_parser()
    out = io.StringIO()
    args = parser.parse_args(
        [
            "pipeline", "run",
            "--backlog-file", str(BACKLOG), "--plan-file", str(PLAN),
            "--design-file", str(DESIGN), "--pattern-file", str(PATTERN),
            "--impl-dir", str(IMPL), "--runs-dir", str(tmp_path),
        ]
    )  # fmt: skip
    assert cmd_pipeline(args, out) == 0
    run = next(tmp_path.iterdir())
    promote_args = parser.parse_args(["release", "promote", "--run", str(run)])
    assert cmd_release(promote_args, out) == 2  # no approval yet
    approve = parser.parse_args(
        ["release", "approve", "--run", str(run), "--as", APPROVER, "--demo"]
    )
    assert cmd_release(approve, out) == 0
    assert cmd_release(promote_args, out) == 0
    store, workspace = RunStore.open(run), run / "workspace"
    assert head(workspace, "prod") == head(workspace, "build")
    assert store.events.verify()[0]


def test_the_person_who_ran_the_pipeline_cannot_approve_its_release(tmp_path):
    """The run records who started it, so the initiator can't sign their own release."""
    login = load_approvers()[APPROVER]["login"]
    result = run_from_files(
        runs_dir=tmp_path,
        backlog_file=BACKLOG,
        plan_file=PLAN,
        design_file=DESIGN,
        pattern_file=PATTERN,
        impl_dir=IMPL,
        requested_by=f"human:{login}",
    )
    store, workspace = _store(result)
    started = next(e for e in store.events.events() if e["type"] == "run.started")
    assert started["actor"] == f"human:{login}"
    with pytest.raises(ValueError, match="took part"):
        approve_release(store, workspace, APPROVER, demo_private_key(APPROVER))


def test_the_cli_records_who_ran_the_pipeline(tmp_path, monkeypatch):
    import io

    from vigilant_engine.interfaces.cli import build_parser, cmd_pipeline, cmd_release

    login = load_approvers()[APPROVER]["login"]
    monkeypatch.setattr("getpass.getuser", lambda: login)
    parser = build_parser()
    out = io.StringIO()
    args = parser.parse_args(
        [
            "pipeline", "run",
            "--backlog-file", str(BACKLOG), "--plan-file", str(PLAN),
            "--design-file", str(DESIGN), "--pattern-file", str(PATTERN),
            "--impl-dir", str(IMPL), "--runs-dir", str(tmp_path),
        ]
    )  # fmt: skip
    assert cmd_pipeline(args, out) == 0
    run = next(tmp_path.iterdir())
    approve = parser.parse_args(
        ["release", "approve", "--run", str(run), "--as", APPROVER, "--demo"]
    )
    assert cmd_release(approve, out) == 2
    assert "took part" in out.getvalue()
