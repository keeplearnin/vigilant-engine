"""Run the product tests for the build commit, outside the repo and without the user environment."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from vigilant_engine.evidence import RunStore

from .workspace import head

VERIFY_FILE = "verify.json"


def run_verify(workspace: Path, store: RunStore) -> dict:
    sha = head(workspace, "build")
    with tempfile.TemporaryDirectory(prefix="vigilant-verify-") as tmp:
        dest = Path(tmp)
        error = _extract_commit(workspace, sha, dest)
        if error:
            record = {"status": "fail", "sha": sha, "pytest_exit": None, "output": error}
        else:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-c",
                    "pytest.ini",
                    "--rootdir",
                    str(dest),
                    "tests",
                    "-q",
                    "-p",
                    "no:cacheprovider",
                ],
                cwd=dest,
                capture_output=True,
                text=True,
                check=False,
                env=_pytest_env(dest),
            )
            output = (proc.stdout + proc.stderr)[-4000:]
            record = {
                "status": "pass" if proc.returncode == 0 else "fail",
                "sha": sha,
                "pytest_exit": proc.returncode,
                "output": output,
            }
    store.write_json(VERIFY_FILE, record)
    store.events.append(
        "verify.completed",
        actor="system:verify",
        payload={
            "status": record["status"],
            "sha": sha,
            "pytest_exit": record["pytest_exit"],
        },
    )
    return record


def _extract_commit(workspace: Path, sha: str, dest: Path) -> str | None:
    """Copy the commit's tree into `dest`. The copy has no .git directory."""
    archive = subprocess.run(
        ["git", "-C", str(workspace), "archive", sha],
        check=False,
        capture_output=True,
    )
    if archive.returncode != 0:
        detail = archive.stderr.decode(errors="replace").strip()
        return detail or "Could not read the build commit."
    extracted = subprocess.run(
        ["tar", "-x", "-C", str(dest)],
        input=archive.stdout,
        check=False,
        capture_output=True,
    )
    if extracted.returncode != 0:
        detail = extracted.stderr.decode(errors="replace").strip()
        return detail or "Could not extract the build commit."
    return None


def _pytest_env(dest: Path) -> dict[str, str]:
    """The interpreter needs PATH. Secrets and git location variables stay behind."""
    return {
        "PATH": os.environ.get("PATH", ""),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "HOME": str(dest),
        "TMPDIR": str(dest),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONSAFEPATH": "1",
        "PYTHONPATH": str(dest / "src"),
    }
