"""Commit one agent's files onto build. This does not touch prod."""

from __future__ import annotations

from pathlib import Path

from vigilant_engine.delivery.models import DeliveryDraft
from vigilant_engine.evidence import RunStore
from vigilant_engine.intake.models import Backlog
from vigilant_engine.intake.quality import Finding

from .models import ImplementationDraft, SourceFile
from .scope import has_errors, lint_develop, lint_tests
from .workspace import current_branch, git, head

COPY_SUFFIXES = {".py"}
ROLE_ROOTS = {"implementer": "src", "test-author": "tests"}
ROLES = {
    "implementer": (
        "agent:implementer",
        "implement.committed",
        "implement.blocked",
        "implementation.json",
    ),
    "test-author": (
        "agent:test-author",
        "test.committed",
        "test.blocked",
        "tests.json",
    ),
}


def drafts_from_dir(root: Path, summary: str) -> tuple[ImplementationDraft, ImplementationDraft]:
    """Split a reviewed tree into the develop agent's files and the test agent's files."""
    source: list[SourceFile] = []
    tests: list[SourceFile] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix not in COPY_SUFFIXES:
            continue
        rel = path.relative_to(root).as_posix()
        item = SourceFile(path=rel, content=path.read_text(encoding="utf-8"))
        if rel.startswith("src/"):
            source.append(item)
        elif rel.startswith("tests/"):
            tests.append(item)
    return (
        ImplementationDraft(summary=summary, files=source),
        ImplementationDraft(summary=summary, files=tests),
    )


def read_source(workspace: Path) -> list[SourceFile]:
    """Source files already committed by the develop agent. The test agent may read these."""
    root = workspace / "src"
    if not root.is_dir():
        return []
    files: list[SourceFile] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(workspace).as_posix()
        files.append(SourceFile(path=rel, content=path.read_text(encoding="utf-8")))
    return files


def commit_build(
    workspace: Path,
    draft: ImplementationDraft,
    store: RunStore,
    *,
    role: str,
    backlog: Backlog | None = None,
    plan: DeliveryDraft | None = None,
) -> tuple[list, str | None]:
    actor, committed, blocked, filename = ROLES[role]
    if role == "implementer":
        findings = lint_develop(draft)
    else:
        if backlog is None or plan is None:
            raise RuntimeError("The test agent commit needs the backlog and the plan.")
        findings = lint_tests(draft, backlog, plan)
    if current_branch(workspace) != "build":
        findings.append(
            Finding(
                "error",
                "not-on-build",
                role,
                "Agents commit only on the build branch. Nothing was written.",
            )
        )
    if has_errors(findings):
        store.events.append(
            blocked, actor=actor, payload={"findings": [f.to_dict() for f in findings]}
        )
        return findings, None
    prod_before = head(workspace, "prod")
    kept = {source.path for source in draft.files}
    _retire_omitted(workspace, role, kept)
    for source in draft.files:
        dest = workspace / source.path
        if not dest.resolve().is_relative_to(workspace.resolve()):
            raise RuntimeError(f"Refusing to write outside the workspace: {source.path}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(source.content, encoding="utf-8")
        git(workspace, "add", "--", source.path, identity=role)
    git(workspace, "commit", "-m", draft.summary, identity=role)
    sha = head(workspace, "build")
    if head(workspace, "prod") != prod_before:
        raise RuntimeError("An agent moved prod. Promotion is the only step that may.")
    store.write_json(
        filename,
        {"summary": draft.summary, "sha": sha, "files": [f.path for f in draft.files]},
    )
    store.events.append(
        committed,
        actor=actor,
        payload={"sha": sha, "files": [f.path for f in draft.files], "prod": prod_before},
    )
    return findings, sha


def _retire_omitted(workspace: Path, role: str, kept: set[str]) -> None:
    """A new draft replaces that agent's tree. Files it no longer returns are removed."""
    root = ROLE_ROOTS[role]
    listed = git(workspace, "ls-files", "--", root, identity=role)
    for path in listed.splitlines():
        if path in kept or not path.startswith(f"{root}/"):
            continue
        git(workspace, "rm", "-f", "--", path, identity=role)
