"""Path gates. The develop agent may write src/. The test agent may write tests/."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from vigilant_engine.delivery.models import DeliveryDraft
from vigilant_engine.intake.models import Backlog
from vigilant_engine.intake.quality import Finding

from .models import ImplementationDraft

_FUNCTION = re.compile(r"(?=^def )", re.M)
_ASSERT = re.compile(r"(?m)^\s*assert\s+(.+)$")
_TAUTOLOGY = re.compile(
    r"^(?:not\s+)?(?:True|False|None|0|1)"
    r"(?:\s*(?:==|!=|is|is not)\s*(?:not\s+)?(?:True|False|None|0|1))?$"
)

MAX_FILE_BYTES = 100_000


def lint_develop(draft: ImplementationDraft) -> list[Finding]:
    findings = _files(draft, root="src")
    if not any(f.path.startswith("src/") and f.path.endswith(".py") for f in draft.files):
        findings.append(
            Finding("error", "no-source", "develop", "The develop agent wrote no src/ files.")
        )
    return findings


def lint_tests(draft: ImplementationDraft, backlog: Backlog, plan: DeliveryDraft) -> list[Finding]:
    """Every planned acceptance criterion needs a test that asserts it, not a tautology."""
    findings = _files(draft, root="tests")
    stories = {story.ref: story for _, _, story in backlog.iter_stories()}
    proved, vacuous = _criterion_coverage(draft)
    if "def test_" not in "\n".join(source.content for source in draft.files):
        findings.append(
            Finding("error", "no-tests", "test", "The test agent wrote no pytest functions.")
        )
    placed = {ref for sl in plan.slices for ref in sl.story_refs if ref in stories}
    for ref in sorted(placed):
        story = stories[ref]
        for index in range(1, len(story.acceptance_criteria) + 1):
            key = (ref, index)
            if key in proved:
                continue
            if key in vacuous:
                findings.append(
                    Finding(
                        "error",
                        "vacuous-assert",
                        ref,
                        f"Story '{ref}' criterion {index} is named in a test whose only "
                        "assertion is a constant.",
                    )
                )
            else:
                findings.append(
                    Finding(
                        "error",
                        "criterion-not-tested",
                        ref,
                        f"Story '{ref}' criterion {index} needs a test that contains "
                        f"'{ref} criterion {index}' and asserts that criterion.",
                    )
                )
    return findings


def _criterion_coverage(
    draft: ImplementationDraft,
) -> tuple[set[tuple[str, int]], set[tuple[str, int]]]:
    proved: set[tuple[str, int]] = set()
    vacuous: set[tuple[str, int]] = set()
    for source in draft.files:
        for func in _functions(source.content):
            if not func.startswith("def test_"):
                continue
            cited = _cited(func)
            if _real_assert(func):
                proved.update(cited)
            else:
                vacuous.update(cited)
    return proved, vacuous


def _functions(content: str) -> list[str]:
    return [part for part in _FUNCTION.split(content) if part.startswith("def ")]


def _cited(func: str) -> set[tuple[str, int]]:
    found: set[tuple[str, int]] = set()
    for ref, index in re.findall(r"\b([A-Za-z0-9_-]+)\s+criterion\s+(\d+)\b", func):
        found.add((ref, int(index)))
    return found


def _real_assert(func: str) -> bool:
    expressions = []
    for raw in _ASSERT.findall(func):
        expr = raw.split(",", 1)[0].strip()
        expressions.append(expr)
    return any(expr and _TAUTOLOGY.fullmatch(expr) is None for expr in expressions)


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
