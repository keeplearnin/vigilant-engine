"""Save a design record beside the delivery plan it binds."""

from __future__ import annotations

import json

from vigilant_engine.delivery.models import DeliveryDraft
from vigilant_engine.evidence import RunStore, digest
from vigilant_engine.intake.models import Backlog

from .models import DesignDraft
from .planner import DesignResult
from .quality import lint_design
from .render import to_markdown

DESIGN_FILE = "design.json"


def save_design(
    store: RunStore,
    result: DesignResult,
    *,
    plan: DeliveryDraft,
    pattern_text: str,
    pattern_digest: str,
) -> str:
    store.write_text("pattern.md", pattern_text)
    saved = result.draft.model_dump()
    saved["plan_digest"] = digest(plan.model_dump())
    saved["pattern_digest"] = pattern_digest
    store.write_json(DESIGN_FILE, saved)
    store.write_json("design-lint.json", [f.to_dict() for f in result.findings])
    store.write_text("design.md", to_markdown(result.draft, result.findings))
    design_digest = digest(result.draft.model_dump())
    store.events.append(
        "design.planned",
        actor="agent:design",
        payload={
            "design_digest": design_digest,
            "plan_digest": saved["plan_digest"],
            "pattern_digest": pattern_digest,
            "attempts": result.attempts,
            "passed": result.passed,
        },
    )
    return design_digest


def load_design(store: RunStore, backlog: Backlog, plan: DeliveryDraft):
    data = json.loads(store.path(DESIGN_FILE).read_text(encoding="utf-8"))
    stamped = data.pop("plan_digest", "")
    data.pop("pattern_digest", None)
    draft = DesignDraft.model_validate(data)
    pattern_path = store.path("pattern.md")
    pattern = pattern_path.read_text(encoding="utf-8") if pattern_path.exists() else ""
    findings = lint_design(draft, backlog, plan, pattern)
    if stamped != digest(plan.model_dump()):
        from vigilant_engine.intake.quality import Finding

        findings.append(
            Finding(
                "error",
                "plan-digest-mismatch",
                "plan",
                "The design was bound to a different delivery plan. Design again.",
            )
        )
    return draft, findings
