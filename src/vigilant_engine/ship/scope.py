"""Scope gate for an implementation. Paths outside src/ and tests/ are rejected."""

from __future__ import annotations

from pathlib import PurePosixPath

from vigilant_engine.intake.quality import Finding

from .models import ImplementationDraft

MAX_FILE_BYTES = 100_000


def lint_scope(draft: ImplementationDraft) -> list[Finding]:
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
        allowed = source.path == "pytest.ini" or (
            path.parts[0] in {"src", "tests"} and path.suffix == ".py"
        )
        if not allowed:
            findings.append(
                Finding(
                    "error",
                    "path-out-of-scope",
                    source.path,
                    "Only src/**/*.py, tests/**/*.py, and pytest.ini may be written.",
                )
            )
        if len(source.content.encode()) > MAX_FILE_BYTES:
            findings.append(
                Finding(
                    "error", "file-too-large", source.path, f"File is over {MAX_FILE_BYTES} bytes."
                )
            )
    if not any(f.path.startswith("src/") for f in draft.files):
        findings.append(
            Finding("error", "no-source", "implementation", "The implementation has no src/ files.")
        )
    if not any(f.path.startswith("tests/") for f in draft.files):
        findings.append(
            Finding("error", "no-tests", "implementation", "The implementation has no tests.")
        )
    return findings


def has_errors(findings: list[Finding]) -> bool:
    return any(f.severity == "error" for f in findings)
