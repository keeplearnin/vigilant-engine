"""Review markdown for a design record."""

from __future__ import annotations

from vigilant_engine.intake.quality import Finding

from .models import DesignDraft


def to_markdown(draft: DesignDraft, findings: list[Finding]) -> str:
    lines = [
        f"# {draft.pattern_name} {draft.pattern_version}",
        "",
        draft.summary,
        "",
        "## Participants",
        "",
    ]
    for row in draft.participants:
        component = row.component_ref or "(not in the plan)"
        lines.append(f"- `{row.participant}` → `{component}` on `{row.slice_ref}`. {row.reason}")
    lines.extend(["", "## Invariants", ""])
    for row in draft.invariants:
        if row.proves:
            proved = ", ".join(f"{p.story_ref} criterion {p.criterion_index}" for p in row.proves)
        else:
            proved = "gap"
        lines.append(f"- **{row.id}** `{row.component_ref}`: {proved}. {row.note}")
    lines.extend(["", "## Left out", ""])
    lines.append(", ".join(draft.left_out) or "None.")
    lines.extend(["", "## Assumptions", ""])
    if draft.assumptions:
        lines.extend(f"- {item}" for item in draft.assumptions)
    else:
        lines.append("None.")
    errors = [f for f in findings if f.severity == "error"]
    lines.extend(["", "## Gate", ""])
    if errors:
        lines.append(f"**Blocked.** {len(errors)} error(s).")
        lines.extend(f"- {f.rule} `{f.ref}`: {f.message}" for f in errors)
    else:
        lines.append("**Passed.**")
    lines.append("")
    return "\n".join(lines)
