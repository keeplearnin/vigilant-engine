"""Vendored drafting skills coach the model. They do not become a gate."""

from __future__ import annotations

import pytest

from vigilant_engine.drafting.guidance import (
    AGENT_SKILLS,
    SKILL_COMMIT,
    load_skill,
    with_guidance,
)
from vigilant_engine.intake.prompts import SYSTEM_PROMPT_V1


def test_each_drafting_agent_loads_one_pinned_skill():
    assert set(AGENT_SKILLS) == {"intake", "delivery", "develop", "test-author"}
    for name in AGENT_SKILLS.values():
        text = load_skill(name)
        assert text.startswith("---\n")
        assert f"name: {name}" in text.split("---", 2)[1]


def test_the_prompt_contract_outranks_the_skill():
    guided = with_guidance(SYSTEM_PROMPT_V1, AGENT_SKILLS["intake"])
    skill = load_skill(AGENT_SKILLS["intake"])
    assert guided.startswith(SYSTEM_PROMPT_V1.rstrip())
    assert "The quality gate decides." in guided
    assert guided.index("The quality gate decides.") < guided.index("<drafting_guidance")
    assert skill.strip() in guided
    assert SKILL_COMMIT in guided


def test_an_unknown_skill_is_refused():
    with pytest.raises(FileNotFoundError, match="code-review-and-quality"):
        load_skill("code-review-and-quality")
