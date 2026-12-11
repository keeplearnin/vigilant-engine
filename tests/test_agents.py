"""The develop agent writes src/. The test agent writes tests from the acceptance criteria."""

from __future__ import annotations

import json
from pathlib import Path

from vigilant_engine.delivery.models import DeliveryDraft
from vigilant_engine.design.models import DesignDraft
from vigilant_engine.develop.planner import DevelopPlanner
from vigilant_engine.develop.prompts import SYSTEM_PROMPT as DEVELOP_PROMPT
from vigilant_engine.drafting.guidance import AGENT_SKILLS, with_guidance
from vigilant_engine.intake.models import Backlog
from vigilant_engine.ship.implement import drafts_from_dir
from vigilant_engine.ship.models import ImplementationDraft
from vigilant_engine.ship.scope import lint_develop, lint_tests
from vigilant_engine.test_author.planner import TestAuthor
from vigilant_engine.test_author.prompts import SYSTEM_PROMPT as TEST_PROMPT
from vigilant_engine.test_author.prompts import criteria_rows as placed_criteria

from .conftest import FakeLLM

ROOT = Path(__file__).parents[1]
BACKLOG = ROOT / "examples" / "backlogs" / "claim-status-updates.sample.json"
PLAN = ROOT / "examples" / "plans" / "claim-status-updates.delivery-plan.json"
DESIGN = ROOT / "examples" / "designs" / "claim-status-updates.design.json"
IMPL = ROOT / "examples" / "implementation" / "claim-status"


def _loaded():
    backlog = Backlog.model_validate_json(BACKLOG.read_text(encoding="utf-8"))
    plan = DeliveryDraft.model_validate_json(PLAN.read_text(encoding="utf-8"))
    design = DesignDraft.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    source, tests = drafts_from_dir(IMPL, summary=design.summary)
    return backlog, plan, design, source, tests


def test_the_test_agent_is_not_given_deferred_stories():
    backlog, plan, _design, _source, _tests = _loaded()
    refs = {row["story_ref"] for row in placed_criteria(backlog, plan)}
    assert "story-consent" in refs
    assert "story-history-view" not in refs
    assert "story-delivery-spike" not in refs


def test_develop_gate_rejects_tests_and_test_gate_rejects_source():
    backlog, plan, _design, source, tests = _loaded()
    assert lint_develop(source) == []
    assert lint_tests(tests, backlog, plan) == []
    swapped = ImplementationDraft(summary="nope", files=list(tests.files))
    assert any(f.rule == "path-out-of-scope" for f in lint_develop(swapped))
    missing = ImplementationDraft(
        summary="tests",
        files=[{"path": "tests/test_one.py", "content": "def test_only():\n    assert True\n"}],
    )
    rules = {f.rule for f in lint_tests(missing, backlog, plan)}
    assert "criterion-not-tested" in rules
    assert "vacuous-assert" not in rules


def test_develop_agent_repairs_until_it_writes_only_source():
    backlog, plan, design, source, _tests = _loaded()
    broken = {
        "summary": "wrong",
        "files": [{"path": "tests/test_leak.py", "content": "def test_leak():\n    assert True\n"}],
    }
    llm = FakeLLM(broken, source.model_dump())
    result = DevelopPlanner(llm).draft(backlog=backlog, plan=plan, design=design)
    assert result.passed and result.attempts == 2
    assert "def test_" not in llm.requests[0]["preamble"]
    assert "Do not write tests" in DEVELOP_PROMPT
    assert llm.requests[0]["system"] == with_guidance(DEVELOP_PROMPT, AGENT_SKILLS["develop"])
    assert "path-out-of-scope" in llm.requests[1]["prompt"]


def test_test_agent_repairs_until_every_story_is_named():
    backlog, plan, design, source, tests = _loaded()
    broken = {
        "summary": "incomplete",
        "files": [
            {
                "path": "tests/test_partial.py",
                "content": 'def test_choice():\n    """story-consent"""\n    assert True\n',
            }
        ],
    }
    llm = FakeLLM(broken, tests.model_dump())
    result = TestAuthor(llm).author(
        backlog=backlog, plan=plan, design=design, changeset=source.files
    )
    assert result.passed and result.attempts == 2
    assert "<criteria>" in llm.requests[0]["preamble"]
    assert "<changeset>" in llm.requests[0]["preamble"]
    assert "ConsentStore" in llm.requests[0]["preamble"]
    assert "acceptance criteria are the spec" in TEST_PROMPT
    assert llm.requests[0]["system"] == with_guidance(TEST_PROMPT, AGENT_SKILLS["test-author"])
    assert "criterion-not-tested" in llm.requests[1]["prompt"]
    assert "story-send-alert criterion 1" in llm.requests[1]["prompt"]


def test_a_constant_assert_does_not_prove_a_criterion():
    backlog, plan, _design, _source, _tests = _loaded()
    named = ImplementationDraft(
        summary="thin",
        files=[
            {
                "path": "tests/test_thin.py",
                "content": (
                    'def test_named():\n    """story-consent criterion 1"""\n    assert True\n'
                ),
            }
        ],
    )
    rules = {f.rule for f in lint_tests(named, backlog, plan)}
    assert "vacuous-assert" in rules
    assert "criterion-not-tested" in rules


def test_reviewed_files_round_trip_through_both_gates():
    backlog, plan, _design, source, tests = _loaded()
    again = ImplementationDraft.model_validate(json.loads(json.dumps(source.model_dump())))
    assert lint_develop(again) == []
    assert lint_tests(tests, backlog, plan) == []
