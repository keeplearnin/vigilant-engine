"""Domain models for a delivery plan.

`DeliveryDraft` is what the model fills in. It follows the same structured-output
rules as the intake backlog: extra fields forbidden, every field required, and no
numeric or length constraints in the schema. The plan gate enforces those limits.

The backlog digest and the required-story set are stamped by code when a plan is
saved. They are not fields on this draft, so the model cannot invent them.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

ComponentKind = Literal["service", "ui", "data", "integration", "job"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Component(_Strict):
    ref: str
    name: str
    responsibility: str
    kind: ComponentKind


class SliceCriterion(_Strict):
    """A pointer at one acceptance criterion. The plan does not rewrite the criterion."""

    story_ref: str
    criterion_index: int  # 1-based index into that story's acceptance_criteria
    proof: str


class Slice(_Strict):
    ref: str
    title: str
    intent: str
    story_refs: list[str]
    proves: list[SliceCriterion]
    depends_on: list[str]
    components: list[str]
    test_strategy: str
    risk_notes: list[str]


class DeliveryDraft(_Strict):
    summary: str
    components: list[Component]
    slices: list[Slice]
    assumptions: list[str]
    open_questions: list[str]
    out_of_scope: list[str]
    definition_of_done: list[str]
