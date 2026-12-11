"""A product git repository. Only promotion may move the prod branch."""

from __future__ import annotations

import subprocess
from pathlib import Path

IDENTITIES = {
    "control": ("system:control", "control@vigilant.local"),
    "implementer": ("agent:implementer", "implementer@vigilant.local"),
    "test-author": ("agent:test-author", "test-author@vigilant.local"),
    "promotion": ("system:promotion", "promotion@vigilant.local"),
}

PYTEST_INI = "[pytest]\npythonpath = src\n"


class ShipError(RuntimeError):
    pass


def git(workspace: Path, *args: str, identity: str = "control") -> str:
    name, email = IDENTITIES[identity]
    result = subprocess.run(
        [
            "git",
            "-C",
            str(workspace),
            "-c",
            "commit.gpgsign=false",
            "-c",
            f"user.name={name}",
            "-c",
            f"user.email={email}",
            *args,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ShipError(detail or f"git {' '.join(args)} failed")
    return result.stdout.strip()


def init_product(workspace: Path) -> None:
    """Create prod at an empty commit and a build branch for the implementer."""
    workspace.mkdir(parents=True, exist_ok=True)
    git(workspace, "init", "-b", "prod")
    git(
        workspace,
        "commit",
        "--allow-empty",
        "-m",
        "Establish the production branch.",
        identity="control",
    )
    git(workspace, "checkout", "-b", "build")
    (workspace / "pytest.ini").write_text(PYTEST_INI, encoding="utf-8")
    git(workspace, "add", "--", "pytest.ini", identity="control")
    git(workspace, "commit", "-m", "Add the pytest harness.", identity="control")


def head(workspace: Path, ref: str) -> str:
    return git(workspace, "rev-parse", ref)


def current_branch(workspace: Path) -> str:
    return git(workspace, "rev-parse", "--abbrev-ref", "HEAD")
