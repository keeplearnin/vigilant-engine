"""Run a reviewed backlog through plan, design, implementation and verify, to a release approval.

File inputs skip the model. The gates are the same ones the agents use.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from vigilant_engine.delivery.models import DeliveryDraft
from vigilant_engine.delivery.planner import DeliveryResult
from vigilant_engine.delivery.quality import has_errors as plan_has_errors
from vigilant_engine.delivery.quality import lint_draft
from vigilant_engine.delivery.service import save_delivery
from vigilant_engine.design.models import DesignDraft
from vigilant_engine.design.planner import DesignResult
from vigilant_engine.design.quality import lint_design
from vigilant_engine.design.service import save_design
from vigilant_engine.evidence import RunStore, digest
from vigilant_engine.intake.models import Backlog
from vigilant_engine.intake.quality import lint as lint_backlog
from vigilant_engine.ship.implement import commit_build, drafts_from_dir
from vigilant_engine.ship.scope import has_errors as scope_has_errors
from vigilant_engine.ship.verify import run_verify
from vigilant_engine.ship.workspace import init_product


@dataclass
class PipelineResult:
    run_dir: Path
    status: str
    message: str
    prod_sha: str | None = None


def run_from_files(
    *,
    runs_dir: Path,
    backlog_file: Path,
    plan_file: Path,
    design_file: Path,
    pattern_file: Path,
    impl_dir: Path,
    requested_by: str,
) -> PipelineResult:
    """requested_by is who started the run, as an actor (``human:<login>``). It is recorded on
    run.started, so that person can't approve the run's release (ship/release.py)."""
    backlog = Backlog.model_validate_json(backlog_file.read_text(encoding="utf-8"))
    store = RunStore(runs_dir)
    store.write_json("backlog.json", backlog.model_dump())
    store.write_text("idea.md", backlog.problem_statement)
    store.events.append(
        "run.started",
        actor=requested_by,
        payload={
            "backlog_digest": digest(backlog.model_dump()),
            "source": "files",
        },
    )

    intake_errors = [f for f in lint_backlog(backlog) if f.severity == "error"]
    if intake_errors:
        return _blocked(store, "The backlog fails the intake gate.")

    plan = DeliveryDraft.model_validate_json(plan_file.read_text(encoding="utf-8"))
    plan_findings = lint_draft(plan, backlog)
    save_delivery(
        store,
        backlog,
        DeliveryResult(
            draft=plan,
            findings=plan_findings,
            attempts=1,
            calls=[],
        ),
    )
    if plan_has_errors(plan_findings):
        return _blocked(store, "The delivery plan fails the plan gate.")

    pattern_text = pattern_file.read_text(encoding="utf-8")
    design = DesignDraft.model_validate_json(design_file.read_text(encoding="utf-8"))
    design_findings = lint_design(design, backlog, plan, pattern_text)
    save_design(
        store,
        DesignResult(draft=design, findings=design_findings, attempts=1, calls=[]),
        plan=plan,
        pattern_text=pattern_text,
        pattern_digest=digest(pattern_text.encode()),
    )
    if any(f.severity == "error" for f in design_findings):
        return _blocked(store, "The design record fails the design gate.")

    workspace = store.path("workspace")
    init_product(workspace)
    source, tests = drafts_from_dir(impl_dir, summary=design.summary)
    scope_findings, sha = commit_build(workspace, source, store, role="implementer")
    if scope_has_errors(scope_findings) or sha is None:
        return _blocked(store, "The develop agent wrote paths it is not allowed to write.")
    test_findings, sha = commit_build(
        workspace, tests, store, role="test-author", backlog=backlog, plan=plan
    )
    if scope_has_errors(test_findings) or sha is None:
        return _blocked(store, "The test agent did not cover the planned stories.")

    verified = run_verify(workspace, store)
    if verified["status"] != "pass":
        return _blocked(store, "Verify failed. Prod was not moved.")

    # Verify passing doesn't move prod: a release approver must sign first (ship/release.py).
    message = (
        "Verified. Prod moves only after a release approver signs: "
        f"vigilant release approve --run {store.dir} --as APPROVER, "
        f"then vigilant release promote --run {store.dir}."
    )
    store.events.append(
        "release.awaiting_approval",
        actor="system:pipeline",
        payload={"sha": verified["sha"]},
    )
    return PipelineResult(store.dir, "awaiting_release_approval", message)


def _blocked(store: RunStore, message: str) -> PipelineResult:
    store.events.append("pipeline.blocked", actor="system:pipeline", payload={"reason": message})
    return PipelineResult(store.dir, "blocked", message)
