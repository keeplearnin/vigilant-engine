"""Agent commits stay on build. Verify tests the commit, not the worktree or the environment."""

from __future__ import annotations

import os

from vigilant_engine.evidence import RunStore
from vigilant_engine.ship.implement import commit_build
from vigilant_engine.ship.models import ImplementationDraft, SourceFile
from vigilant_engine.ship.verify import run_verify
from vigilant_engine.ship.workspace import current_branch, git, head, init_product


def test_a_commit_while_prod_is_checked_out_writes_nothing(tmp_path):
    workspace = tmp_path / "workspace"
    init_product(workspace)
    store = RunStore(tmp_path / "runs")
    prod = head(workspace, "prod")
    git(workspace, "checkout", "prod")
    draft = ImplementationDraft(
        summary="must not land",
        files=[SourceFile(path="src/pkg.py", content="VALUE = 1\n")],
    )
    findings, sha = commit_build(workspace, draft, store, role="implementer")
    assert sha is None
    assert any(f.rule == "not-on-build" for f in findings)
    assert head(workspace, "prod") == prod
    assert not (workspace / "src" / "pkg.py").exists()


def test_a_later_draft_removes_files_it_no_longer_returns(tmp_path):
    workspace = tmp_path / "workspace"
    init_product(workspace)
    store = RunStore(tmp_path / "runs")
    first = ImplementationDraft(
        summary="both modules",
        files=[
            SourceFile(path="src/keep.py", content="KEEP = 1\n"),
            SourceFile(path="src/drop.py", content="DROP = 1\n"),
        ],
    )
    _, sha = commit_build(workspace, first, store, role="implementer")
    assert sha
    second = ImplementationDraft(
        summary="keep only",
        files=[SourceFile(path="src/keep.py", content="KEEP = 1\n")],
    )
    _, sha = commit_build(workspace, second, store, role="implementer")
    assert sha
    listed = git(workspace, "ls-files", "--", "src")
    assert "src/keep.py" in listed.splitlines()
    assert "src/drop.py" not in listed.splitlines()
    assert not (workspace / "src" / "drop.py").exists()


def test_verify_tests_the_commit_and_hides_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_SECRET", "top-secret")
    workspace = tmp_path / "workspace"
    init_product(workspace)
    store = RunStore(tmp_path / "runs")
    (workspace / "src").mkdir()
    (workspace / "src" / "pkg.py").write_text("VALUE = 1\n", encoding="utf-8")
    (workspace / "tests").mkdir()
    (workspace / "tests" / "test_env.py").write_text(
        "import os\n"
        "from pkg import VALUE\n\n"
        "def test_secret_is_hidden():\n"
        "    assert 'SENTINEL_SECRET' not in os.environ\n"
        "    assert VALUE == 1\n",
        encoding="utf-8",
    )
    git(workspace, "add", "--", "src", "tests", identity="implementer")
    git(workspace, "commit", "-m", "Product.", identity="implementer")
    (workspace / "tests" / "test_uncommitted.py").write_text(
        "def test_uncommitted():\n    assert False\n",
        encoding="utf-8",
    )
    record = run_verify(workspace, store)
    assert record["status"] == "pass", record["output"]
    assert record["sha"] == head(workspace, "build")
    assert "SENTINEL_SECRET" in os.environ
    assert current_branch(workspace) == "build"
