"""Plan-gate tests. No model calls.

The hand-written plan for the claim-status sample is the fixture. Each test breaks
one rule from docs/agents/delivery-plan.md.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from vigilant_engine.delivery.models import DeliveryDraft
from vigilant_engine.delivery.quality import lint_draft, lint_saved, required_story_refs
from vigilant_engine.evidence import digest
from vigilant_engine.intake.models import Backlog, output_schema

ROOT = Path(__file__).parents[1]
BACKLOG_PATH = ROOT / "examples" / "backlogs" / "claim-status-updates.sample.json"
PLAN_PATH = ROOT / "examples" / "plans" / "claim-status-updates.delivery-plan.json"


def rules(findings, severity="error"):
    return {f.rule for f in findings if f.severity == severity}


@pytest.fixture
def sample_backlog() -> Backlog:
    return Backlog.model_validate_json(BACKLOG_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def plan_dict() -> dict:
    return json.loads(PLAN_PATH.read_text(encoding="utf-8"))


def drafted(plan_dict, mutate=None) -> DeliveryDraft:
    data = json.loads(json.dumps(plan_dict))
    if mutate is not None:
        mutate(data)
    return DeliveryDraft.model_validate(data)


def test_schema_fits_structured_outputs_subset():
    schema = output_schema(DeliveryDraft)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
    assert "backlog_digest" not in schema["properties"]


def test_delivery_package_does_not_import_integrations():
    package = ROOT / "src" / "vigilant_engine" / "delivery"
    offenders = []
    for path in package.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            offenders.extend(
                f"{path.name}: {name}"
                for name in modules
                if name == "vigilant_engine.integrations"
                or name.startswith("vigilant_engine.integrations.")
            )
    assert offenders == []


def test_sample_plan_passes(sample_backlog, plan_dict):
    assert required_story_refs(sample_backlog) == ["story-consent", "story-send-alert"]
    findings = lint_draft(drafted(plan_dict), sample_backlog)
    assert rules(findings) == set()
    assert rules(findings, "warning") == set()
    assert rules(findings, "info") == {"deferred-stories"}


def test_backlog_blocked_when_intake_gate_fails(sample_backlog, plan_dict):
    broken = sample_backlog.model_dump()
    broken["epics"][0]["features"][0]["stories"][0]["user_story"] = "Show claim status"
    backlog = Backlog.model_validate(broken)
    findings = lint_draft(drafted(plan_dict), backlog)
    assert rules(findings) == {"backlog-blocked"}


def test_missing_required_story(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"] = [s for s in d["slices"] if s["ref"] != "slice-stage-alert"]
        d["out_of_scope"].append("story-send-alert")

    assert "missing-required-story" in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_story_in_two_slices(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][1]["story_refs"].append("story-consent")

    assert "story-in-two-slices" in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_unknown_story(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][0]["story_refs"].append("story-ghost")

    assert "unknown-story" in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_empty_slice(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][0]["story_refs"] = []
        d["slices"][0]["proves"] = []

    found = rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))
    assert {"empty-slice", "missing-required-story"} <= found


def test_duplicate_ref(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][1]["ref"] = "slice-consent"
        d["components"][1]["ref"] = "comp-consent-store"

    found = rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))
    assert "duplicate-ref" in found


def test_unknown_component(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][0]["components"].append("comp-missing")

    assert "unknown-component" in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_dependency_order_when_alert_slice_does_not_depend_on_consent(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][1]["depends_on"] = []

    found = rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))
    assert {"dependency-order", "not-a-skeleton"} <= found


def test_dependency_order_when_needed_story_is_not_placed(sample_backlog, plan_dict):
    def mutate(d):
        # Drop consent from the plan but keep the alert, which depends on it.
        d["slices"] = [s for s in d["slices"] if s["ref"] == "slice-stage-alert"]
        d["slices"][0]["depends_on"] = []
        d["out_of_scope"].append("story-consent")

    assert "dependency-order" in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_dependency_cycle(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][0]["depends_on"] = ["slice-stage-alert"]

    assert "dependency-cycle" in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_unproven_criterion(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][0]["proves"] = d["slices"][0]["proves"][:2]

    assert "unproven-criterion" in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_bad_criterion_pointer(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][0]["proves"][0]["criterion_index"] = 0
        d["slices"][1]["proves"].append(
            {
                "story_ref": "story-consent",
                "criterion_index": 1,
                "proof": "wrong slice",
            }
        )

    found = rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))
    assert "bad-criterion-pointer" in found
    assert "unproven-criterion" in found


def test_not_a_skeleton_when_root_is_a_spike(sample_backlog, plan_dict):
    def mutate(d):
        spike = {
            "ref": "slice-spike",
            "title": "Compare SMS providers",
            "intent": "Remove the provider uncertainty first.",
            "story_refs": ["story-delivery-spike"],
            "proves": [
                {
                    "story_ref": "story-delivery-spike",
                    "criterion_index": 1,
                    "proof": "The time box ends with a written recommendation and a cost estimate.",
                }
            ],
            "depends_on": [],
            "components": [],
            "test_strategy": "The spike's only criterion is the written recommendation.",
            "risk_notes": [],
        }
        d["slices"][0]["depends_on"] = ["slice-spike"]
        d["out_of_scope"] = ["story-history-view"]
        d["slices"].insert(0, spike)

    assert "not-a-skeleton" in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_deferred_story_must_be_listed(sample_backlog, plan_dict):
    def mutate(d):
        d["out_of_scope"] = ["story-history-view"]

    assert "deferred-not-listed" in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_deferred_ref_is_recognised_inside_a_sentence(sample_backlog, plan_dict):
    def mutate(d):
        d["out_of_scope"] = [
            "story-history-view stays on the handler timeline for a later release",
            "story-delivery-spike is a research item, not this plan",
        ]

    assert rules(lint_draft(drafted(plan_dict, mutate), sample_backlog)) == set()


def test_risk_waiver(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][1]["risk_notes"].append("Skip the tests for the readability check.")

    assert "risk-waiver" in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_negated_waiver_is_not_an_error(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][1]["risk_notes"].append("Do not skip the tests if the template is late.")

    assert "risk-waiver" not in rules(lint_draft(drafted(plan_dict, mutate), sample_backlog))


def test_combined_slice_of_13_points_is_broad_not_too_large(sample_backlog, plan_dict):
    def mutate(d):
        consent, alert = d["slices"]
        consent["story_refs"] = ["story-consent", "story-send-alert"]
        consent["proves"] = consent["proves"] + alert["proves"]
        consent["components"] = ["comp-consent-store", "comp-alert-sender"]
        d["slices"] = [consent]

    findings = lint_draft(drafted(plan_dict, mutate), sample_backlog)
    assert rules(findings) == set()
    assert rules(findings, "warning") == {"slice-broad"}


def test_slice_over_13_points_is_too_large(sample_backlog, plan_dict):
    def mutate(d):
        consent, alert = d["slices"]
        history_proofs = [
            {
                "story_ref": "story-history-view",
                "criterion_index": 1,
                "proof": "Three messages appear newest first with time, channel, and status.",
            },
            {
                "story_ref": "story-history-view",
                "criterion_index": 2,
                "proof": "A failed delivery is flagged with its reason.",
            },
        ]
        consent["story_refs"] = ["story-consent", "story-send-alert", "story-history-view"]
        consent["proves"] = consent["proves"] + alert["proves"] + history_proofs
        d["slices"] = [consent]
        d["out_of_scope"] = ["story-delivery-spike"]

    findings = lint_draft(drafted(plan_dict, mutate), sample_backlog)
    assert rules(findings) == set()
    assert rules(findings, "warning") == {"slice-broad", "slice-too-large"}


def test_open_questions_are_info(sample_backlog, plan_dict):
    def mutate(d):
        d["open_questions"] = ["Which event clock is the source for the 15 minutes?"]

    findings = lint_draft(drafted(plan_dict, mutate), sample_backlog)
    assert "open-questions" in rules(findings, "info")


def test_digest_mismatch_is_checked_only_on_a_saved_plan(sample_backlog, plan_dict):
    draft = drafted(plan_dict)
    assert "digest-mismatch" not in rules(lint_draft(draft, sample_backlog))

    stamped = digest(sample_backlog.model_dump())
    assert "digest-mismatch" not in rules(lint_saved(draft, sample_backlog, stamped))

    swapped = lint_saved(draft, sample_backlog, "sha256:" + "ab" * 32)
    assert "digest-mismatch" in rules(swapped)
    assert "missing-required-story" not in rules(swapped)


def test_including_a_deferred_story_is_allowed_when_it_is_proved(sample_backlog, plan_dict):
    def mutate(d):
        d["slices"][1]["story_refs"].append("story-delivery-spike")
        d["slices"][1]["proves"].append(
            {
                "story_ref": "story-delivery-spike",
                "criterion_index": 1,
                "proof": "The time box ends with a written recommendation and a cost estimate.",
            }
        )
        d["out_of_scope"] = ["story-history-view"]

    assert rules(lint_draft(drafted(plan_dict, mutate), sample_backlog)) == set()
