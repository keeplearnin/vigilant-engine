"""Move prod to the verified build commit. Nothing else in the engine does this."""

from __future__ import annotations

from pathlib import Path

from vigilant_engine.evidence import RunStore

from .verify import VERIFY_FILE
from .workspace import ShipError, current_branch, git, head


def promote(workspace: Path, store: RunStore) -> tuple[bool, str]:
    """Fast-forward prod. Returns (moved, message). A miss is a block, not an exception."""
    path = store.path(VERIFY_FILE)
    if not path.exists():
        return _deny(store, "No verify record. Run verify before promotion.")
    record = store.read_json(VERIFY_FILE)
    build = head(workspace, "build")
    if record.get("status") != "pass":
        return _deny(store, "Verify did not pass. Prod was not moved.")
    if record.get("sha") != build:
        return _deny(store, "The build commit changed after verify. Verify again.")
    current = head(workspace, "prod")
    if current == build:
        _return_to_build(workspace)
        store.events.append(
            "promote.completed",
            actor="system:promotion",
            payload={
                "sha": build,
                "already": True,
            },
        )
        return True, f"Prod is already at {build}."
    git(workspace, "checkout", "prod", identity="promotion")
    try:
        git(workspace, "merge", "--ff-only", build, identity="promotion")
    except ShipError as exc:
        git(workspace, "checkout", "build", identity="promotion")
        return _deny(store, f"Prod could not fast-forward: {exc}")
    moved = head(workspace, "prod")
    if moved != build:
        return _deny(store, f"Prod is at {moved}, not the verified commit {build}.")
    _return_to_build(workspace)
    store.events.append(
        "promote.completed",
        actor="system:promotion",
        payload={
            "sha": moved,
            "already": False,
        },
    )
    return True, f"Prod is now {moved}."


def _return_to_build(workspace: Path) -> None:
    """Leave the workspace on build so the next agent commit cannot land on prod."""
    if current_branch(workspace) != "build":
        git(workspace, "checkout", "build", identity="promotion")


def _deny(store: RunStore, message: str) -> tuple[bool, str]:
    store.events.append("promote.denied", actor="system:promotion", payload={"reason": message})
    return False, message
