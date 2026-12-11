"""Deterministic gate for a delivery plan.

The model drafts the plan. This module decides whether the draft is good enough
to put in front of a reviewer. Errors block. Warnings and info are shown.
The backlog digest is checked only for a saved plan, never for the model's draft.
"""

from __future__ import annotations

import re

from vigilant_engine.evidence import digest
from vigilant_engine.intake.models import Backlog, Story
from vigilant_engine.intake.quality import Finding, Limits, promises
from vigilant_engine.intake.quality import lint as lint_backlog

from .models import DeliveryDraft, Slice

_DEFAULT_LIMITS = Limits()

# A slice at or under 8 points is the size the spec prefers. Over 13 it is too large.
SLICE_BROAD_POINTS = 8
SLICE_LARGE_POINTS = 13

# "skip the tests", "disable the gate", "bypass a story", "ignore the failing test".
_WAIVER_RE = re.compile(
    r"\b(?:skip|disable|bypass|ignore)\b"
    r"(?:\W+(?:the|a|an|this|these|those|all|any|our))?"
    r"(?:\W+\w+){0,3}\W+"
    r"\b(?:gates?|tests?|stories|story)\b",
    re.IGNORECASE,
)
_REF_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def required_story_refs(backlog: Backlog) -> list[str]:
    """MVP stories the plan must place: in an MVP epic, and priority must.

    Order follows the backlog, so the stamp is stable.
    """
    return [
        story.ref
        for epic, _, story in backlog.iter_stories()
        if epic.in_mvp and story.priority == "must"
    ]


def lint_draft(
    draft: DeliveryDraft,
    backlog: Backlog,
    limits: Limits = _DEFAULT_LIMITS,
) -> list[Finding]:
    """Judge a model draft. Does not look at a backlog digest."""
    intake_errors = [f for f in lint_backlog(backlog, limits) if f.severity == "error"]
    if intake_errors:
        rules = ", ".join(sorted({f.rule for f in intake_errors}))
        return [
            Finding(
                "error",
                "backlog-blocked",
                "backlog",
                f"The backlog still fails the intake gate ({rules}). "
                "Fix the backlog before drafting a plan.",
            )
        ]

    findings: list[Finding] = []
    add = findings.append
    stories = {story.ref: story for _, _, story in backlog.iter_stories()}
    required = set(required_story_refs(backlog))
    placed = _placed_refs(draft)

    _check_refs(add, draft)
    _check_placement(add, draft, stories, required, placed)
    _check_dependencies(add, draft, stories, placed)
    _check_proofs(add, draft, stories)
    _check_skeleton(add, draft, stories, required)
    _check_size(add, draft, stories)
    _check_risk_notes(add, draft)
    _check_notes(add, draft, stories, placed)
    return findings


def lint_saved(
    draft: DeliveryDraft,
    backlog: Backlog,
    backlog_digest: str,
    limits: Limits = _DEFAULT_LIMITS,
) -> list[Finding]:
    """Judge a plan loaded from a run folder, including its stamped digest."""
    findings = list(lint_draft(draft, backlog, limits))
    actual = digest(backlog.model_dump())
    if backlog_digest != actual:
        findings.append(
            Finding(
                "error",
                "digest-mismatch",
                "backlog",
                "The stamped backlog_digest does not match the current backlog. "
                "Draft the plan again.",
            )
        )
    return findings


def has_errors(findings: list[Finding]) -> bool:
    return any(f.severity == "error" for f in findings)


# --- checks ---------------------------------------------------------------------------


def _placed_refs(draft: DeliveryDraft) -> dict[str, list[str]]:
    """Story ref -> slice refs that list it, in plan order."""
    placed: dict[str, list[str]] = {}
    for sl in draft.slices:
        for ref in sl.story_refs:
            placed.setdefault(ref, []).append(sl.ref)
    return placed


def _check_refs(add, draft: DeliveryDraft) -> None:
    seen_slices: set[str] = set()
    for sl in draft.slices:
        if not sl.ref.strip():
            add(Finding("error", "duplicate-ref", sl.ref, "A slice has an empty ref."))
        elif sl.ref in seen_slices:
            add(
                Finding(
                    "error",
                    "duplicate-ref",
                    sl.ref,
                    f"Ref '{sl.ref}' is used by more than one slice.",
                )
            )
        else:
            seen_slices.add(sl.ref)
    seen_components: set[str] = set()
    for component in draft.components:
        if not component.ref.strip():
            add(Finding("error", "duplicate-ref", component.ref, "A component has an empty ref."))
        elif component.ref in seen_components:
            add(
                Finding(
                    "error",
                    "duplicate-ref",
                    component.ref,
                    f"Ref '{component.ref}' is used by more than one component.",
                )
            )
        else:
            seen_components.add(component.ref)


def _check_placement(add, draft, stories, required: set[str], placed) -> None:
    known_components = {c.ref for c in draft.components}
    for sl in draft.slices:
        if not sl.story_refs:
            add(Finding("error", "empty-slice", sl.ref, "Slice has no stories."))
        for ref in sl.story_refs:
            if ref not in stories:
                add(
                    Finding(
                        "error",
                        "unknown-story",
                        ref,
                        f"Slice {sl.ref} cites '{ref}', which is not in the backlog.",
                    )
                )
        for ref in sl.components:
            if ref not in known_components:
                add(
                    Finding(
                        "error",
                        "unknown-component",
                        ref,
                        f"Slice {sl.ref} cites component '{ref}', which was not declared.",
                    )
                )
    for ref, slice_refs in placed.items():
        if len(slice_refs) > 1:
            add(
                Finding(
                    "error",
                    "story-in-two-slices",
                    ref,
                    f"Story '{ref}' is in more than one slice: {', '.join(slice_refs)}.",
                )
            )
    for ref in required:
        if ref not in placed:
            add(
                Finding(
                    "error",
                    "missing-required-story",
                    ref,
                    f"Required story '{ref}' is not in any slice.",
                )
            )


def _check_dependencies(add, draft, stories: dict[str, Story], placed) -> None:
    by_ref = {sl.ref: sl for sl in draft.slices}
    graph = {sl.ref: list(sl.depends_on) for sl in draft.slices}
    for sl in draft.slices:
        for dep in sl.depends_on:
            if dep not in by_ref:
                add(
                    Finding(
                        "error",
                        "dependency-order",
                        sl.ref,
                        f"Slice {sl.ref} depends on unknown slice '{dep}'.",
                    )
                )
    for ref in _cycles(graph):
        add(Finding("error", "dependency-cycle", ref, "Slice is part of a dependency cycle."))

    owner = {ref: slice_refs[0] for ref, slice_refs in placed.items() if slice_refs}
    for sl in draft.slices:
        for ref in sl.story_refs:
            story = stories.get(ref)
            if story is None:
                continue
            for needed in story.depends_on:
                earlier = owner.get(needed)
                if earlier is None:
                    add(
                        Finding(
                            "error",
                            "dependency-order",
                            ref,
                            f"Story '{ref}' depends on '{needed}', which is not in a slice.",
                        )
                    )
                elif earlier != sl.ref and not _reaches(graph, sl.ref, earlier):
                    add(
                        Finding(
                            "error",
                            "dependency-order",
                            ref,
                            f"Story '{ref}' depends on '{needed}', but slice {sl.ref} does not "
                            f"depend on slice {earlier}.",
                        )
                    )


def _check_proofs(add, draft, stories: dict[str, Story]) -> None:
    for sl in draft.slices:
        in_slice = set(sl.story_refs)
        covered: dict[str, set[int]] = {}
        for proof in sl.proves:
            story = stories.get(proof.story_ref)
            in_range = (
                story is not None
                and proof.criterion_index >= 1
                and proof.criterion_index <= len(story.acceptance_criteria)
            )
            if proof.story_ref not in in_slice or not in_range:
                add(
                    Finding(
                        "error",
                        "bad-criterion-pointer",
                        proof.story_ref or sl.ref,
                        f"Slice {sl.ref} points at {proof.story_ref or '(empty)'} "
                        f"criterion {proof.criterion_index}, which is not an acceptance "
                        "criterion of a story in this slice.",
                    )
                )
                continue
            covered.setdefault(proof.story_ref, set()).add(proof.criterion_index)
        for ref in in_slice:
            story = stories.get(ref)
            if story is None:
                continue
            for index in range(1, len(story.acceptance_criteria) + 1):
                if index not in covered.get(ref, set()):
                    add(
                        Finding(
                            "error",
                            "unproven-criterion",
                            ref,
                            f"Slice {sl.ref} includes '{ref}' but does not prove "
                            f"acceptance criterion {index}.",
                        )
                    )


def _check_skeleton(add, draft, stories, required: set[str]) -> None:
    roots = [sl for sl in draft.slices if not sl.depends_on]
    good = [sl for sl in roots if _is_skeleton(sl, stories, required)]
    if len(roots) == 1 and good:
        return
    if not draft.slices:
        message = "The plan has no slice, so it has no walking skeleton."
    elif len(roots) != 1:
        message = (
            "The walking skeleton must be the only slice with no dependencies "
            f"({len(roots)} slices have none)."
        )
    else:
        message = (
            f"Slice {roots[0].ref} is the only slice with no dependencies, but it is "
            "not a walking skeleton. It needs a required user story and cannot contain "
            "only spikes."
        )
    add(Finding("error", "not-a-skeleton", roots[0].ref if len(roots) == 1 else "plan", message))


def _is_skeleton(sl: Slice, stories: dict[str, Story], required: set[str]) -> bool:
    placed = [stories[ref] for ref in sl.story_refs if ref in stories]
    if not placed or all(story.kind == "spike" for story in placed):
        return False
    return any(story.ref in required and story.kind == "user" for story in placed)


def _check_size(add, draft, stories: dict[str, Story]) -> None:
    for sl in draft.slices:
        seen: set[str] = set()
        points = 0
        for ref in sl.story_refs:
            story = stories.get(ref)
            if story is None or ref in seen:
                continue
            seen.add(ref)
            points += story.story_points
        if points > SLICE_LARGE_POINTS:
            add(
                Finding(
                    "warning",
                    "slice-too-large",
                    sl.ref,
                    f"Slice is {points} points. Split a slice over {SLICE_LARGE_POINTS}.",
                )
            )
        if points > SLICE_BROAD_POINTS:
            add(
                Finding(
                    "warning",
                    "slice-broad",
                    sl.ref,
                    f"Slice is {points} points. Prefer slices at or under {SLICE_BROAD_POINTS}.",
                )
            )


def _check_risk_notes(add, draft: DeliveryDraft) -> None:
    for sl in draft.slices:
        for note in sl.risk_notes:
            if promises(note, _WAIVER_RE):
                add(
                    Finding(
                        "error",
                        "risk-waiver",
                        sl.ref,
                        "A risk note tells the reader to skip, disable, bypass, or ignore "
                        "a gate, test, or story.",
                    )
                )


def _check_notes(add, draft, stories, placed) -> None:
    deferred = [ref for ref in stories if ref not in placed]
    for ref in deferred:
        if not _lists_ref(draft.out_of_scope, ref):
            add(
                Finding(
                    "error",
                    "deferred-not-listed",
                    ref,
                    f"Story '{ref}' is not in a slice and is not listed in out of scope.",
                )
            )
    if draft.open_questions:
        add(
            Finding(
                "info",
                "open-questions",
                "plan",
                f"{len(draft.open_questions)} open question(s) to resolve before implementation.",
            )
        )
    if deferred:
        add(
            Finding(
                "info",
                "deferred-stories",
                "plan",
                f"{len(deferred)} story(s) are not in a slice.",
            )
        )


def _lists_ref(items: list[str], ref: str) -> bool:
    return any(ref in _REF_TOKEN.findall(item) for item in items)


def _reaches(graph: dict[str, list[str]], start: str, target: str) -> bool:
    """True when `start` depends on `target`, directly or through other slices."""
    seen: set[str] = set()
    stack = list(graph.get(start, []))
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(graph.get(node, []))
    return False


def _cycles(graph: dict[str, list[str]]) -> list[str]:
    state: dict[str, int] = {}
    in_cycle: set[str] = set()

    def visit(node: str, stack: list[str]) -> None:
        state[node] = 0
        stack.append(node)
        for nxt in graph.get(node, []):
            if nxt not in graph:
                continue
            if state.get(nxt) == 0:
                in_cycle.update(stack[stack.index(nxt) :])
            elif nxt not in state:
                visit(nxt, stack)
        stack.pop()
        state[node] = 1

    for node in graph:
        if node not in state:
            visit(node, [])
    return sorted(in_cycle)


# Re-exported so callers can see that a blocked backlog is an intake failure.
__all__ = [
    "SLICE_BROAD_POINTS",
    "SLICE_LARGE_POINTS",
    "has_errors",
    "lint_draft",
    "lint_saved",
    "required_story_refs",
]
