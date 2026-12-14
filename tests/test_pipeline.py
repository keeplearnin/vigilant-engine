"""End-to-end: a reviewed backlog is planned, designed, built, verified, approved and promoted."""

from __future__ import annotations

import shutil
from pathlib import Path

from vigilant_engine.delivery import prompts as delivery_prompts
from vigilant_engine.delivery.models import DeliveryDraft
from vigilant_engine.delivery.planner import DeliveryPlanner
from vigilant_engine.design import prompts as design_prompts
from vigilant_engine.design.models import DesignDraft
from vigilant_engine.design.pattern import parse_pattern
from vigilant_engine.design.planner import DesignPlanner
from vigilant_engine.design.quality import lint_design
from vigilant_engine.drafting.guidance import AGENT_SKILLS, with_guidance
from vigilant_engine.evidence import RunStore
from vigilant_engine.intake.models import Backlog, output_schema
from vigilant_engine.pipeline import run_from_files
from vigilant_engine.ship.promote import promote
from vigilant_engine.ship.release import approve_release, demo_private_key
from vigilant_engine.ship.workspace import current_branch, head

from .conftest import FakeLLM

ROOT = Path(__file__).parents[1]
BACKLOG = ROOT / "examples" / "backlogs" / "claim-status-updates.sample.json"
PLAN = ROOT / "examples" / "plans" / "claim-status-updates.delivery-plan.json"
DESIGN = ROOT / "examples" / "designs" / "claim-status-updates.design.json"
PATTERN = ROOT / "patterns" / "consent-gated-notification.md"
IMPL = ROOT / "examples" / "implementation" / "claim-status"
APPT_BACKLOG = ROOT / "examples" / "backlogs" / "appointment-reminder.json"
APPT_PLAN = ROOT / "examples" / "plans" / "appointment-reminder.delivery-plan.json"
APPT_DESIGN = ROOT / "examples" / "designs" / "appointment-reminder.design.json"
APPT_IMPL = ROOT / "examples" / "implementation" / "appointment-reminder"


def test_schemas_fit_structured_outputs():
    for model in (DeliveryDraft, DesignDraft):
        schema = output_schema(model)
        assert schema["additionalProperties"] is False
        assert "backlog_digest" not in schema["properties"]
        assert "plan_digest" not in schema["properties"]


def test_example_design_passes_the_gate():
    backlog = Backlog.model_validate_json(BACKLOG.read_text(encoding="utf-8"))
    plan = DeliveryDraft.model_validate_json(PLAN.read_text(encoding="utf-8"))
    design = DesignDraft.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    pattern = PATTERN.read_text(encoding="utf-8")
    assert parse_pattern(pattern) is not None
    assert [f for f in lint_design(design, backlog, plan, pattern) if f.severity == "error"] == []


def test_design_gate_rejects_a_missing_invariant_and_a_vendor():
    backlog = Backlog.model_validate_json(BACKLOG.read_text(encoding="utf-8"))
    plan = DeliveryDraft.model_validate_json(PLAN.read_text(encoding="utf-8"))
    pattern = PATTERN.read_text(encoding="utf-8")
    design = DesignDraft.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    dropped = design.model_copy(deep=True)
    dropped.invariants = [row for row in dropped.invariants if row.id != "N7"]
    assert any(f.rule == "missing-invariant" for f in lint_design(dropped, backlog, plan, pattern))
    leaked = design.model_copy(deep=True)
    leaked.assumptions = [*leaked.assumptions, "Store the choice in postgres."]
    assert any(f.rule == "solution-leak" for f in lint_design(leaked, backlog, plan, pattern))
    unseamed = design.model_copy(deep=True)
    unseamed.seams = ["No deferred story is named here."]
    assert any(f.rule == "seam-missing" for f in lint_design(unseamed, backlog, plan, pattern))


def test_delivery_planner_repairs_until_the_gate_passes():
    backlog = Backlog.model_validate_json(BACKLOG.read_text(encoding="utf-8"))
    good = DeliveryDraft.model_validate_json(PLAN.read_text(encoding="utf-8")).model_dump()
    broken = json_copy(good)
    broken["slices"] = [broken["slices"][0]]
    broken["out_of_scope"] = [*broken["out_of_scope"], "story-send-alert"]
    llm = FakeLLM(broken, good)
    result = DeliveryPlanner(llm).plan(backlog)
    assert result.passed and result.attempts == 2
    assert llm.requests[0]["system"] == with_guidance(
        delivery_prompts.SYSTEM_PROMPT, AGENT_SKILLS["delivery"]
    )
    assert "<backlog>" in llm.requests[0]["preamble"]
    assert "missing-required-story" in llm.requests[1]["prompt"]


def test_design_planner_repairs_a_missing_deferred_story():
    backlog = Backlog.model_validate_json(BACKLOG.read_text(encoding="utf-8"))
    plan = DeliveryDraft.model_validate_json(PLAN.read_text(encoding="utf-8"))
    good = DesignDraft.model_validate_json(DESIGN.read_text(encoding="utf-8")).model_dump()
    broken = json_copy(good)
    broken["left_out"] = ["story-history-view"]
    llm = FakeLLM(broken, good)
    result = DesignPlanner(llm).design(
        pattern=PATTERN.read_text(encoding="utf-8"),
        plan=plan,
        backlog=backlog,
    )
    assert result.passed and result.attempts == 2
    assert llm.requests[0]["system"] == design_prompts.SYSTEM_PROMPT
    assert "drafting_guidance" not in llm.requests[0]["system"]


def _approve_and_promote(result):
    """A release approver signs, then prod moves (ship/release.py)."""
    assert result.status == "awaiting_release_approval", result.message
    store = RunStore.open(result.run_dir)
    workspace = result.run_dir / "workspace"
    approve_release(store, workspace, "rel-101", demo_private_key("rel-101"))
    ok, message = promote(workspace, store)
    assert ok, message
    return head(workspace, "prod")


def test_pipeline_promotes_the_claim_status_product(tmp_path):
    result = run_from_files(
        runs_dir=tmp_path,
        backlog_file=BACKLOG,
        plan_file=PLAN,
        design_file=DESIGN,
        pattern_file=PATTERN,
        impl_dir=IMPL,
        requested_by="human:dev-test",
    )
    prod = _approve_and_promote(result)
    workspace = result.run_dir / "workspace"
    assert prod == head(workspace, "build")
    assert current_branch(workspace) == "build"
    store = RunStore.open(result.run_dir)
    assert store.events.verify()[0]
    actors = {event["actor"] for event in store.events.events()}
    assert "agent:implementer" in actors
    assert "agent:test-author" in actors
    assert "system:promotion" in actors


def test_pipeline_promotes_the_appointment_reminder(tmp_path):
    result = run_from_files(
        runs_dir=tmp_path,
        backlog_file=APPT_BACKLOG,
        plan_file=APPT_PLAN,
        design_file=APPT_DESIGN,
        pattern_file=PATTERN,
        impl_dir=APPT_IMPL,
        requested_by="human:dev-test",
    )
    prod = _approve_and_promote(result)
    workspace = result.run_dir / "workspace"
    assert prod == head(workspace, "build")
    assert current_branch(workspace) == "build"


def test_a_failing_product_test_does_not_move_prod(tmp_path):
    broken = tmp_path / "impl"
    shutil.copytree(IMPL, broken, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    test = broken / "tests" / "test_claims.py"
    test.write_text(
        test.read_text(encoding="utf-8") + "\n\ndef test_broken():\n    assert False\n",
        encoding="utf-8",
    )
    result = run_from_files(
        runs_dir=tmp_path / "runs",
        backlog_file=BACKLOG,
        plan_file=PLAN,
        design_file=DESIGN,
        pattern_file=PATTERN,
        impl_dir=broken,
        requested_by="human:dev-test",
    )
    assert result.status == "blocked"
    assert result.prod_sha is None
    workspace = result.run_dir / "workspace"
    assert head(workspace, "prod") != head(workspace, "build")
    assert RunStore.open(result.run_dir).events.verify()[0]


def json_copy(data):
    import json

    return json.loads(json.dumps(data))
