"""Path gates. The develop agent may write src/. The test agent may write tests/."""

from __future__ import annotations

from pathlib import PurePosixPath

from vigilant_engine.delivery.models import DeliveryDraft
from vigilant_engine.intake.models import Backlog
from vigilant_engine.intake.quality import Finding

from .models import ImplementationDraft

MAX_FILE_BYTES = 100_000


def lint_develop(draft: ImplementationDraft) -> list[Finding]:
    findings = _files(draft, root="src")
    if not any(f.path.startswith("src/") and f.path.endswith(".py") for f in draft.files):
        findings.append(
            Finding("error", "no-source", "develop", "The develop agent wrote no src/ files.")
        )
    return findings


def lint_tests(draft: ImplementationDraft, backlog: Backlog, plan: DeliveryDraft) -> list[Finding]:
    """Tests may live only under tests/, and every planned story must be named in one."""
    findings = _files(draft, root="tests")
    body = "\n".join(f.content for f in draft.files)
    if "def test_" not in body:
        findings.append(
            Finding("error", "no-tests", "test", "The test agent wrote no pytest functions.")
        )
    known = {story.ref for _, _, story in backlog.iter_stories()}
    placed = {ref for sl in plan.slices for ref in sl.story_refs if ref in known}
    for ref in sorted(placed):
        if ref not in body:
            findings.append(
                Finding(
                    "error",
                    "story-not-tested",
                    ref,
                    f"Story '{ref}' is in the plan and no test names it.",
                )
            )
    return findings


def has_errors(findings: list[Finding]) -> bool:
    return any(f.severity == "error" for f in findings)


def _files(draft: ImplementationDraft, *, root: str) -> list[Finding]:
    findings: list[Finding] = []
    seen: set[str] = set()
    for source in draft.files:
        path = PurePosixPath(source.path)
        if not source.path or path.is_absolute() or ".." in path.parts or "\\" in source.path:
            findings.append(
                Finding(
                    "error",
                    "path-escape",
                    source.path or "(empty)",
                    "Path must be a relative path inside the product workspace.",
                )
            )
            continue
        if source.path in seen:
            findings.append(
                Finding(
                    "error",
                    "duplicate-path",
                    source.path,
                    f"Path '{source.path}' is written twice.",
                )
            )
        seen.add(source.path)
        allowed = path.parts[0] == root and path.suffix == ".py"
        if not allowed:
            findings.append(
                Finding(
                    "error",
                    "path-out-of-scope",
                    source.path,
                    f"This agent may only write {root}/**/*.py.",
                )
            )
        if len(source.content.encode()) > MAX_FILE_BYTES:
            findings.append(
                Finding(
                    "error",
                    "file-too-large",
                    source.path,
                    f"File is over {MAX_FILE_BYTES} bytes.",
                )
            )
    return findings
