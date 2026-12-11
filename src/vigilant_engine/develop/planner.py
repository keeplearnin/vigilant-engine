"""Design -> product source, with a bounded repair loop. Tests are out of scope."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import anthropic
from pydantic import ValidationError

from vigilant_engine.delivery.models import DeliveryDraft
from vigilant_engine.design.models import DesignDraft
from vigilant_engine.drafting.guidance import AGENT_SKILLS, with_guidance
from vigilant_engine.evidence import EventLog
from vigilant_engine.intake.models import Backlog, output_schema
from vigilant_engine.intake.quality import Finding, has_errors
from vigilant_engine.llm import DEFAULT_MAX_TOKENS, Effort, LLMError, LLMResult, StructuredLLM
from vigilant_engine.ship.models import ImplementationDraft
from vigilant_engine.ship.scope import lint_develop

from . import prompts

SCHEMA = output_schema(ImplementationDraft)
AttemptCallback = Callable[[int, ImplementationDraft, list[Finding]], None]


class PlannerError(RuntimeError):
    pass


@dataclass
class DevelopResult:
    draft: ImplementationDraft
    findings: list[Finding]
    attempts: int
    chosen_attempt: int = 1
    repair_error: str | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not has_errors(self.findings)


class DevelopPlanner:
    def __init__(
        self,
        llm: StructuredLLM,
        *,
        max_repairs: int = 2,
        effort: Effort = "high",
        events: EventLog | None = None,
        on_attempt: AttemptCallback | None = None,
    ):
        self.llm = llm
        self.max_repairs = max_repairs
        self.effort = effort
        self.events = events
        self.on_attempt = on_attempt

    def draft(self, *, backlog: Backlog, plan: DeliveryDraft, design: DesignDraft) -> DevelopResult:
        calls: list[dict[str, Any]] = []
        preamble = prompts.context_block(
            backlog.model_dump(), plan.model_dump(), design.model_dump()
        )
        result = self._call("draft", prompts.draft_prompt(), preamble=preamble, calls=calls)
        draft = self._parse(result)
        findings = lint_develop(draft)
        self._record(1, draft, findings)
        best = (1, draft, findings)
        attempts, repair_error = 1, None
        while has_errors(findings) and attempts <= self.max_repairs:
            errors = [f for f in findings if f.severity == "error"]
            try:
                result = self._call(
                    "repair",
                    prompts.repair_prompt(draft.model_dump(), errors),
                    preamble=preamble,
                    calls=calls,
                )
                draft = self._parse(result)
            except (LLMError, PlannerError, anthropic.AnthropicError) as exc:
                repair_error = f"Repair {attempts} failed: {exc}"
                self._emit("develop.repair_failed", {"attempt": attempts + 1, "error": str(exc)})
                break
            attempts += 1
            findings = lint_develop(draft)
            self._record(attempts, draft, findings)
            if _errors(findings) <= _errors(best[2]):
                best = (attempts, draft, findings)
        chosen, draft, findings = best
        return DevelopResult(
            draft=draft,
            findings=list(findings),
            attempts=attempts,
            chosen_attempt=chosen,
            repair_error=repair_error,
            calls=calls,
        )

    def _record(self, attempt: int, draft: ImplementationDraft, findings: list[Finding]) -> None:
        self._emit(
            "develop.lint",
            {"attempt": attempt, "findings": [f.to_dict() for f in findings]},
        )
        if self.on_attempt is not None:
            self.on_attempt(attempt, draft, findings)

    def _call(
        self, step: str, prompt: str, *, preamble: str, calls: list[dict[str, Any]]
    ) -> LLMResult:
        self._emit("model.request", {"step": step, "model": self.llm.model})
        try:
            result = self.llm.structured(
                system=with_guidance(prompts.SYSTEM_PROMPT, AGENT_SKILLS["develop"]),
                preamble=preamble,
                prompt=prompt,
                schema=SCHEMA,
                effort=self.effort,
                max_tokens=DEFAULT_MAX_TOKENS,
            )
        except (LLMError, anthropic.AnthropicError) as exc:
            self._emit("model.error", {"step": step, "error": str(exc), "kind": type(exc).__name__})
            raise
        record = {
            "step": step,
            "model": result.model,
            "stop_reason": result.stop_reason,
            "usage": result.usage,
        }
        calls.append(record)
        self._emit("model.response", record)
        return result

    def _parse(self, result: LLMResult) -> ImplementationDraft:
        try:
            return ImplementationDraft.model_validate_json(result.text)
        except ValidationError as exc:
            raise PlannerError(f"Source did not match the schema: {exc}") from exc

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.events is not None:
            self.events.append(event_type, actor="agent:implementer", payload=payload)


def _errors(findings: list[Finding]) -> int:
    return sum(1 for finding in findings if finding.severity == "error")
