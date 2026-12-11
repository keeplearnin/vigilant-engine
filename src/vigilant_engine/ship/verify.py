"""Run the product tests on the build commit. A dirty tree or a failure blocks."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from vigilant_engine.evidence import RunStore

from .workspace import head, porcelain

VERIFY_FILE = "verify.json"


def run_verify(workspace: Path, store: RunStore) -> dict:
    sha = head(workspace, "build")
    dirty = porcelain(workspace)
    if dirty:
        record = {
            "status": "fail",
            "sha": sha,
            "pytest_exit": None,
            "output": "Workspace is dirty, so the tests would not match the commit.\n" + dirty,
        }
    else:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(workspace / "src")
        env.pop("PYTEST_ADDOPTS", None)
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-c",
                "pytest.ini",
                "--rootdir",
                str(workspace),
                "tests",
                "-q",
            ],
            cwd=workspace,
            capture_output=True,
            text=True,
            check=False,
            env=env,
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
