"""Deterministic gate for a design record.

The plan gate stays the authority for slices. This gate checks that the design
binds that plan to a pattern and does not pull deferred stories back in.
"""

from __future__ import annotations

import re

from vigilant_engine.delivery.models import DeliveryDraft
from vigilant_engine.delivery.quality import lint_draft as lint_plan
from vigilant_engine.intake.models import Backlog, Story
from vigilant_engine.intake.quality import Finding

from .models import DesignDraft

_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def lint_design(draft: DesignDraft, backlog: Backlog, plan: DeliveryDraft) -> list[Finding]:
    plan_errors = [f for f in lint_plan(plan, backlog) if f.severity == "error"]
    if plan_errors:
        rules = ", ".join(sorted({f.rule for f in plan_errors}))
        return [
            Finding(
                "error",
                "plan-blocked",
                "plan",
                f"The delivery plan still fails its gate ({rules}). Fix the plan before designing.",
            )
        ]

    findings: list[Finding] = []
    add = findings.append
    stories = {story.ref: story for _, _, story in backlog.iter_stories()}
    components = {c.ref for c in plan.components}
    slices = {sl.ref for sl in plan.slices}
    placed = {ref for sl in plan.slices for ref in sl.story_refs}

    if not draft.pattern_name.strip() or not draft.pattern_version.strip():
        add(
            Finding(
                "error",
                "unnamed-pattern",
                "design",
                "The design must name the pattern and its version.",
            )
        )
    _participants(add, draft, components, slices)
    _invariants(add, draft, stories, components, placed)
    _coverage(add, draft, stories, placed)
    _left_out(add, draft, stories, placed)
    return findings


def has_errors(findings: list[Finding]) -> bool:
    return any(f.severity == "error" for f in findings)


def _participants(add, draft: DesignDraft, components: set[str], slices: set[str]) -> None:
    seen: set[str] = set()
    for row in draft.participants:
        if not row.participant.strip():
            add(Finding("error", "empty-participant", "design", "A participant has an empty ref."))
        elif row.participant in seen:
            add(
                Finding(
                    "error",
                    "duplicate-participant",
                    row.participant,
                    f"Participant '{row.participant}' is listed twice.",
                )
            )
        else:
            seen.add(row.participant)
        if row.slice_ref not in slices:
            add(
                Finding(
                    "error",
                    "unknown-slice",
                    row.participant,
                    f"Participant '{row.participant}' cites unknown slice '{row.slice_ref}'.",
                )
            )
        if row.component_ref:
            if row.component_ref not in components:
                add(
                    Finding(
                        "error",
                        "unknown-component",
                        row.participant,
                        f"Participant '{row.participant}' cites component '{row.component_ref}', "
                        "which is not in the plan.",
                    )
                )
        elif not row.reason.strip():
            add(
                Finding(
                    "error",
                    "unmapped-participant",
                    row.participant,
                    f"Participant '{row.participant}' has no plan component and no reason.",
                )
            )


def _invariants(
    add,
    draft,
    stories: dict[str, Story],
    components: set[str],
    placed: set[str],
) -> None:
    seen: set[str] = set()
    for row in draft.invariants:
        if row.id in seen:
            add(
                Finding(
                    "error", "duplicate-invariant", row.id, f"Invariant '{row.id}' is listed twice."
                )
            )
        else:
            seen.add(row.id)
        if row.component_ref not in components:
            add(
                Finding(
                    "error",
                    "unknown-component",
                    row.id,
                    f"Invariant '{row.id}' cites component '{row.component_ref}', "
                    "which is not in the plan.",
                )
            )
        if not row.proves and not row.note.strip():
            add(
                Finding(
                    "error",
                    "gap-unexplained",
                    row.id,
                    f"Invariant '{row.id}' proves nothing and does not explain the gap.",
                )
            )
        for proof in row.proves:
            story = stories.get(proof.story_ref)
            if proof.story_ref not in placed:
                if story is None:
                    add(
                        Finding(
                            "error",
                            "bad-criterion-pointer",
                            row.id,
                            f"Invariant '{row.id}' points at '{proof.story_ref}', "
                            "which is not in the backlog.",
                        )
                    )
                else:
                    add(
                        Finding(
                            "error",
                            "deferred-story-used",
                            proof.story_ref,
                            f"Invariant '{row.id}' cites '{proof.story_ref}', "
                            "which the plan left out.",
                        )
                    )
                continue
            in_range = 1 <= proof.criterion_index <= len(story.acceptance_criteria)
            if not in_range:
                add(
                    Finding(
                        "error",
                        "bad-criterion-pointer",
                        row.id,
                        f"Invariant '{row.id}' points at {proof.story_ref} "
                        f"criterion {proof.criterion_index}, which that story does not have.",
                    )
                )


def _coverage(add, draft: DesignDraft, stories: dict[str, Story], placed: set[str]) -> None:
    covered: set[tuple[str, int]] = set()
    for row in draft.invariants:
        for proof in row.proves:
            covered.add((proof.story_ref, proof.criterion_index))
    for ref in sorted(placed):
        story = stories.get(ref)
        if story is None:
            continue
        for index in range(1, len(story.acceptance_criteria) + 1):
            if (ref, index) not in covered:
                add(
                    Finding(
                        "error",
                        "uncovered-criterion",
                        ref,
                        f"Story '{ref}' criterion {index} is in the plan "
                        "and no invariant proves it.",
                    )
                )


def _left_out(add, draft: DesignDraft, stories: dict[str, Story], placed: set[str]) -> None:
    for ref in stories:
        if ref in placed:
            continue
        if not any(ref in _TOKEN.findall(item) for item in draft.left_out):
            add(
                Finding(
                    "error",
                    "deferred-not-listed",
                    ref,
                    f"Story '{ref}' is not in the plan and is not listed as left out.",
                )
            )
