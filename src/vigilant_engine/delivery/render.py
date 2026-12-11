"""Review markdown for a delivery plan."""

from __future__ import annotations

from vigilant_engine.intake.models import Backlog
from vigilant_engine.intake.quality import Finding

from .models import DeliveryDraft, Slice
from .quality import required_story_refs


def to_markdown(draft: DeliveryDraft, backlog: Backlog, findings: list[Finding]) -> str:
    stories = {story.ref: story for _, _, story in backlog.iter_stories()}
    lines = [f"# {backlog.product_name}", "", draft.summary, "", "## Slices", ""]
    for sl in _ordered(draft.slices):
        points = sum(stories[ref].story_points for ref in sl.story_refs if ref in stories)
        deps = ", ".join(sl.depends_on) or "none"
        lines.append(f"### {sl.ref}: {sl.title}")
        lines.append("")
        lines.append(sl.intent)
        lines.append("")
        lines.append(f"Stories: {', '.join(sl.story_refs) or 'none'} ({points} points).")
        lines.append(f"Depends on: {deps}.")
        lines.append(f"Components: {', '.join(sl.components) or 'none'}.")
        lines.append("")
        lines.append(sl.test_strategy)
        lines.append("")
        covered = {(p.story_ref, p.criterion_index) for p in sl.proves}
        for ref in sl.story_refs:
            story = stories.get(ref)
            if story is None:
                lines.append(f"- `{ref}` is not in the backlog.")
                continue
            for index, ac in enumerate(story.acceptance_criteria, 1):
                mark = "proved" if (ref, index) in covered else "not proved"
                lines.append(f"- `{ref}` criterion {index} ({mark}): {ac.then}")
        if sl.risk_notes:
            lines.append("")
            lines.extend(f"- Risk: {note}" for note in sl.risk_notes)
        lines.append("")

    placed = {ref for sl in draft.slices for ref in sl.story_refs}
    deferred = [ref for ref in stories if ref not in placed]
    lines.append("## Deferred")
    lines.append("")
    lines.append(", ".join(deferred) or "None.")
    lines.append("")
    lines.append("## Required stories")
    lines.append("")
    lines.append(", ".join(required_story_refs(backlog)) or "None.")
    lines.append("")
    errors = [f for f in findings if f.severity == "error"]
    lines.append("## Gate")
    lines.append("")
    if errors:
        lines.append(f"**Blocked.** {len(errors)} error(s).")
        lines.extend(f"- {f.rule} `{f.ref}`: {f.message}" for f in errors)
    else:
        lines.append("**Passed.**")
    lines.append("")
    return "\n".join(lines)


def _ordered(slices: list[Slice]) -> list[Slice]:
    pending = {sl.ref: sl for sl in slices}
    done: list[Slice] = []
    while pending:
        ready = [sl for sl in pending.values() if all(dep not in pending for dep in sl.depends_on)]
        if not ready:
            done.extend(pending.values())
            break
        ready.sort(key=lambda sl: sl.ref)
        for sl in ready:
            done.append(sl)
            del pending[sl.ref]
    return done
