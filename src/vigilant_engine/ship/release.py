"""Release approval: prod moves only with a person's signature (separation of duties).

    vigilant release approve --run RUN_DIR --as rel-101 --key KEY.pem   # a real key
    vigilant release approve --run RUN_DIR --as rel-101 --demo          # the demo key
    vigilant release promote --run RUN_DIR

An approver listed in governance/release-approvers.json (or the file VIGILANT_RELEASE_APPROVERS
names) signs, with Ed25519, the run ID, the verified build commit, the hash of the verify record
and the evidence log's head as they reviewed it. Promotion checks that signature against the
listed public key, that the commit and verify record are still the ones signed, that the
evidence the approver saw is still in the log, and that the approver took no part in the run
(no event before the approval by their login). The approver list is the trust root: a change to
it needs review (.github/CODEOWNERS), effective once branch protection requires that review.

demo_key: true marks a key derived from a public seed, so anyone can sign as that person. A
deployment (VIGILANT_DEPLOYMENT=1) refuses those, and any key equal to the derived one.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from vigilant_engine.evidence import DEPLOYMENT_ENV, RunStore, canonical, digest, in_deployment

from .verify import VERIFY_FILE
from .workspace import head

__all__ = [
    "APPROVAL_FILE",
    "APPROVERS_ENV",
    "DEPLOYMENT_ENV",
    "approve_release",
    "check_release",
    "demo_private_key",
    "load_approvers",
]

APPROVAL_FILE = "release-approval.json"
APPROVERS_ENV = "VIGILANT_RELEASE_APPROVERS"
DEFAULT_APPROVERS = Path(__file__).resolve().parents[3] / "governance" / "release-approvers.json"
_DEMO_SEED = b"vigilant-engine public demo release key:"


def demo_private_key(approver_id: str) -> Ed25519PrivateKey:
    """The demo key for an ID: derived from a public seed, so it proves nothing about who."""
    return Ed25519PrivateKey.from_private_bytes(
        hashlib.sha256(_DEMO_SEED + approver_id.encode()).digest()
    )


def public_key_b64(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def load_private_key(path: Path) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError(f"{path} is not an Ed25519 private key.")
    return key


def load_approvers(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Approvers by ID. A malformed file raises: nobody may approve from a list that can't be
    read."""
    path = path or Path(os.getenv(APPROVERS_ENV) or DEFAULT_APPROVERS)
    raw = json.loads(path.read_text(encoding="utf-8"))
    approvers: dict[str, dict[str, Any]] = {}
    for entry in raw["approvers"]:
        for field in ("id", "login", "public_key"):
            if not isinstance(entry.get(field), str) or not entry[field]:
                raise ValueError(f"A release approver has no {field}.")
        if entry["id"] in approvers:
            raise ValueError(f"Release approver {entry['id']} is listed twice.")
        approvers[entry["id"]] = entry
    return approvers


def _is_demo(entry: dict[str, Any]) -> bool:
    return entry.get("demo_key") is True or entry["public_key"] == public_key_b64(
        demo_private_key(entry["id"])
    )


def _subject(store: RunStore, workspace: Path) -> dict[str, Any]:
    """What the approver signs: this run's verified commit, the verify record's hash, and the
    evidence log's head as it stood when they reviewed it."""
    path = store.path(VERIFY_FILE)
    if not path.exists():
        raise ValueError("No verify record. Run verify before asking for a release approval.")
    record = store.read_json(VERIFY_FILE)
    build = head(workspace, "build")
    if record.get("status") != "pass" or record.get("sha") != build:
        raise ValueError("The build commit is not the one that passed verify.")
    return {
        "run_id": store.run_id,
        "build_sha": build,
        "verify_digest": digest(path.read_bytes()),
        "evidence_head": store.events.head,
    }


def _participants(store: RunStore, until: str | None = None) -> set[str]:
    """The actors of the run's events, up to and including the event `until` (all if None)."""
    actors = set()
    for event in store.events.events():
        actors.add(event.get("actor"))
        if until is not None and event.get("hash") == until:
            break
    return actors


def _signed_bytes(release: dict[str, Any], approver: str, at: str) -> bytes:
    return canonical({"release": release, "approver": approver, "at": at})


def approve_release(
    store: RunStore,
    workspace: Path,
    approver_id: str,
    private_key: Ed25519PrivateKey,
    *,
    approvers: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Sign the release and record it. Raises ValueError when this person may not approve."""
    approvers = load_approvers() if approvers is None else approvers
    entry = approvers.get(approver_id)
    if entry is None:
        raise ValueError(f"{approver_id} is not a release approver.")
    if in_deployment() and _is_demo(entry):
        raise ValueError(f"{approver_id} has a demo key, which approves nothing in a deployment.")
    if f"human:{entry['login']}" in _participants(store):
        raise ValueError(f"{approver_id} took part in this run, so may not approve its release.")
    release = _subject(store, workspace)
    at = datetime.now(UTC).isoformat(timespec="seconds")
    signature = private_key.sign(_signed_bytes(release, approver_id, at))
    record = {
        "release": release,
        "approver": approver_id,
        "at": at,
        "signature": base64.b64encode(signature).decode(),
    }
    store.write_json(APPROVAL_FILE, record)
    store.events.append(
        "release.approval_recorded",
        actor=f"human:{entry['login']}",
        payload={"approver": approver_id, "approval_digest": digest(record)},
    )
    return record


def check_release(
    store: RunStore,
    workspace: Path,
    *,
    approvers: dict[str, dict[str, Any]] | None = None,
) -> tuple[bool, str, dict[str, Any] | None]:
    """(ok, message, record): whether a valid release approval covers this build now."""
    if not store.path(APPROVAL_FILE).exists():
        return False, "No release approval. A release approver must sign before prod moves.", None
    try:
        approvers = load_approvers() if approvers is None else approvers
        record = store.read_json(APPROVAL_FILE)
        release, approver_id, at = record["release"], record["approver"], record["at"]
        signature = base64.b64decode(record["signature"], validate=True)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return False, f"The release approval can't be read ({type(exc).__name__}).", None
    entry = approvers.get(approver_id) if isinstance(approver_id, str) else None
    if entry is None:
        return False, "The release approval is not by a listed release approver.", None
    if in_deployment() and _is_demo(entry):
        return False, "The release approval is signed with a demo key.", None
    try:
        public = Ed25519PublicKey.from_public_bytes(base64.b64decode(entry["public_key"]))
        public.verify(signature, _signed_bytes(release, approver_id, at))
    except (InvalidSignature, ValueError):
        return False, "The release approval's signature doesn't verify.", None
    if release.get("run_id") != store.run_id:
        return False, "The release approval is for another run.", None
    if release.get("build_sha") != head(workspace, "build"):
        return False, "The release approval is for another commit.", None
    path = store.path(VERIFY_FILE)
    if not path.exists() or digest(path.read_bytes()) != release.get("verify_digest"):
        return False, "The verify record changed after the release approval.", None
    ok, message = store.events.verify(expect_head=release.get("evidence_head"))
    if not ok:
        return False, f"The evidence the approver reviewed is not intact: {message}", None
    if f"human:{entry['login']}" in _participants(store, until=release.get("evidence_head")):
        return False, "The release approver took part in this run.", None
    return True, f"Release approved by {approver_id}.", record
