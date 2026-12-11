"""Save and load a delivery plan on an existing intake run."""

from __future__ import annotations

import json

from vigilant_engine.evidence import RunStore, digest
from vigilant_engine.intake.models import Backlog
from vigilant_engine.intake.quality import Finding

from .models import DeliveryDraft
from .planner import DeliveryResult
from .quality import lint_saved, required_story_refs
from .render import to_markdown

PLAN_FILE = "delivery-plan.json"


def stamp(draft: DeliveryDraft, backlog: Backlog) -> dict:
    """The saved plan: the model's draft plus the digests it must not invent."""
    saved = draft.model_dump()
    saved["backlog_digest"] = digest(backlog.model_dump())
    saved["required_story_refs"] = required_story_refs(backlog)
    return saved


def save_delivery(store: RunStore, backlog: Backlog, result: DeliveryResult) -> str:
    saved = stamp(result.draft, backlog)
    store.write_json(PLAN_FILE, saved)
    store.write_json("delivery-lint.json", [f.to_dict() for f in result.findings])
    store.write_json("delivery-model-calls.json", result.calls)
    store.write_text("delivery-plan.md", to_markdown(result.draft, backlog, result.findings))
    plan_digest = digest(result.draft.model_dump())
    store.events.append(
        "delivery.planned",
        actor="agent:delivery",
        payload={
            "backlog_digest": saved["backlog_digest"],
            "plan_digest": plan_digest,
            "slices": len(result.draft.slices),
            "attempts": result.attempts,
            "chosen_attempt": result.chosen_attempt,
            "passed": result.passed,
        },
    )
    return plan_digest


def load_delivery(store: RunStore, backlog: Backlog) -> tuple[DeliveryDraft, list[Finding]]:
    """Load a saved plan and judge it, including the stamped backlog digest."""
    data = json.loads(store.path(PLAN_FILE).read_text(encoding="utf-8"))
    stamped = data.pop("backlog_digest", "")
    data.pop("required_story_refs", None)
    draft = DeliveryDraft.model_validate(data)
    return draft, lint_saved(draft, backlog, stamped)
