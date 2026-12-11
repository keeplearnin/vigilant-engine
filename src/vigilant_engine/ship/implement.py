"""Write an implementation onto the build branch. This does not touch prod."""

from __future__ import annotations

from pathlib import Path

from vigilant_engine.evidence import RunStore
from vigilant_engine.intake.quality import Finding, has_errors

from .models import ImplementationDraft, SourceFile
from .scope import lint_scope
from .workspace import git, head

COPY_SUFFIXES = {".py", ".ini"}


def draft_from_dir(root: Path, summary: str) -> ImplementationDraft:
    files: list[SourceFile] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path.suffix not in COPY_SUFFIXES:
            continue
        rel = path.relative_to(root).as_posix()
        files.append(SourceFile(path=rel, content=path.read_text(encoding="utf-8")))
    return ImplementationDraft(summary=summary, files=files)


def commit_build(
    workspace: Path,
    draft: ImplementationDraft,
    store: RunStore,
) -> tuple[list[Finding], str | None]:
    findings = lint_scope(draft)
    if has_errors(findings):
        store.events.append(
            "implement.blocked",
            actor="agent:implementer",
            payload={
                "findings": [f.to_dict() for f in findings],
            },
        )
        return findings, None
    prod_before = head(workspace, "prod")
    for source in draft.files:
        dest = workspace / source.path
        if not dest.resolve().is_relative_to(workspace.resolve()):
            raise RuntimeError(f"Refusing to write outside the workspace: {source.path}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(source.content, encoding="utf-8")
        git(workspace, "add", "--", source.path, identity="implementer")
    git(workspace, "commit", "-m", draft.summary, identity="implementer")
    sha = head(workspace, "build")
    if head(workspace, "prod") != prod_before:
        raise RuntimeError("The implementer moved prod. Promotion is the only step that may.")
    store.write_json(
        "implementation.json",
        {"summary": draft.summary, "sha": sha, "files": [f.path for f in draft.files]},
    )
    store.events.append(
        "implement.committed",
        actor="agent:implementer",
        payload={
            "sha": sha,
            "files": [f.path for f in draft.files],
            "prod": prod_before,
        },
    )
    return findings, sha
