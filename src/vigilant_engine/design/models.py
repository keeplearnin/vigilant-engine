"""What the design agent writes: a binding from a pattern onto a delivery plan.

Every field is required and extra fields are forbidden, so the schema can be sent
as a structured output. The plan digest is stamped by code, not by the model.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ParticipantBinding(_Strict):
    participant: str
    component_ref: str
    slice_ref: str
    reason: str


class CriterionRef(_Strict):
    story_ref: str
    criterion_index: int


class InvariantBinding(_Strict):
    id: str
    component_ref: str
    proves: list[CriterionRef]
    note: str


class DesignDraft(_Strict):
    pattern_name: str
    pattern_version: str
    summary: str
    participants: list[ParticipantBinding]
    invariants: list[InvariantBinding]
    collaborations: list[str]
    data_notes: list[str]
    left_out: list[str]
    assumptions: list[str]
    seams: list[str]
