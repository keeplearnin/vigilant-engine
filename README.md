# vigilant-engine

> **Governed multi-agent control plane driving autonomous software delivery, continuous verification, and lifecycle guardrails.**

`vigilant-engine` is a local-first, deterministic execution framework for governing autonomous developer agents across the enterprise Software Development Lifecycle (SDLC). Built on **Python 3.12** and **LangGraph**, it enforces a strict dual-plane architecture: active execution agents run alongside an uncompromised **Vigilance Layer** that performs static policy checks, AST analysis, security scanning, and human-in-the-loop (HITL) approval gating before any code modification hits production branches.

---

## Key Features

* **Dual-Plane Separation:** Decouples creative agent execution (planning, writing code, generating tests) from deterministic governance enforcement.
* **Deterministic Guardrails:** Inline evaluation loops using static analysis, security scanners, and pytest verification suites.
* **Stateful Orchestration:** Explicit, auditable state machine powered by LangGraph with full event-tracing capabilities.
* **MCP & Local Tooling Integration:** Native support for Model Context Protocol (MCP) servers, AST parsers, Git workflows, and CLI environments (`uv`).
* **CI/CD & HITL Approval Gates:** Configurable policy thresholds that automatically trigger manual human reviews for high-risk operations.

---

## Architectural Control Plane Overview

`vigilant-engine` operates on a dual-plane architecture designed to prevent unmonitored agent drift or unverified execution loops.

```mermaid
flowchart LR
    T([Task]) --> C[Change Contract<br/>scope + acceptance criteria]
    C --> EP
    subgraph EP[Execution Plane — agents, sandboxed, untrusted]
      P[Planner] --> I[Implementer + Test Author] --> R[Repair]
    end
    EP -- changeset @ SHA --> VP
    subgraph VP[Vigilance Plane — deterministic, authoritative]
      G[Gates G0–G5<br/>scope · lint · types · SAST · secrets · supply chain · tests] --> K[Risk Engine] --> O[Policy Engine<br/>OPA/Rego]
    end
    VP -- fail + budget left --> R
    O -- R0/R1 allow --> PR[Promotion Service<br/>signed PR]
    O -- R2/R3 --> H{{Human approval<br/>quorum by risk}} --> PR
    O -- R4 deny --> X([Rejected])
    EP & VP & H & PR --> E[(Evidence Plane<br/>hash-chained log · attestations · SBOM)]
```

| Plane | Role | Trust |
|---|---|---|
| **Control** | Orchestrates the lifecycle (LangGraph), budgets, approvals, promotion | Trusted, holds no code-writing logic |
| **Execution** | Planner, Implementer, Test Author, Repair, Critic agents in ephemeral sandboxes | Untrusted — never has push rights |
| **Vigilance** | Deterministic gates, risk scoring, policy-as-code decisions | Authoritative — LLM review can only raise risk |
| **Evidence** | Append-only hash-chained events, signed attestations, evidence bundles, OTel | System of record for audit and replay |

**Core invariants:** separation of duties (agents never promote their own code) · fail closed ·
declared scope per change · least privilege with short-lived capabilities · agents can never edit the
guardrails · every action is evidence · bounded autonomy · deterministic replay.

📐 Full design: [`docs/architecture/ARCHITECTURE.md`](docs/architecture/ARCHITECTURE.md) ·
Decisions: [`docs/adr/`](docs/adr/) ·
Enterprise deployment example: [`docs/engagements/the-hartford/`](docs/engagements/the-hartford/)

---

## Agents

| Agent | Status | What it does |
|---|---|---|
| [Idea-to-Jira intake](docs/agents/idea-to-jira.md) | Working, Jira Cloud | Turns a product idea into reviewed epics, features and stories, then creates them in Jira after human approval |
| [Delivery plan](docs/agents/delivery-plan.md) | Planner and gate | Turns that reviewed backlog into a sequenced technical plan. |
| [Design](docs/agents/design.md) | Planner and gate | Binds the plan to an architecture pattern. |
| [Develop](docs/agents/develop.md) | Implementer | Writes `src/` from the design and commits it on `build`. |
| [Test](docs/agents/test-author.md) | Test author | Writes `tests/` from the acceptance criteria and commits them on `build`. |
| [Ship](docs/agents/ship.md) | Through prod | Runs pytest, and fast-forwards `prod` only after verify. |

**Prefer a browser?** `uv run vigilant ui` opens a local web UI: see [docs/agents/web-ui.md](docs/agents/web-ui.md).

Writing context for the agent: [context guidelines](docs/agents/context-guidelines.md) · templates in `standards/TEMPLATE.md` and `examples/context/TEMPLATE.md`.

Architecture patterns for the design agent live in [`patterns/`](patterns/). The worked example is [consent-gated notification](patterns/consent-gated-notification.md).

The intake, delivery, develop, and test agents draft with skills vendored from [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) at commit `57d90c8`. The skills coach the draft. The gates still decide.

```bash
uv sync
uv run vigilant intake plan --idea-file examples/ideas/claim-status-updates.md --interactive
uv run vigilant intake publish --run runs/<run-id> --project CLAIMS          # dry run
uv run vigilant intake publish --run runs/<run-id> --project CLAIMS --apply  # create issues
uv run vigilant pipeline run \
    --backlog-file examples/backlogs/claim-status-updates.sample.json \
    --plan-file examples/plans/claim-status-updates.delivery-plan.json \
    --design-file examples/designs/claim-status-updates.design.json \
    --pattern-file patterns/consent-gated-notification.md \
    --impl-dir examples/implementation/claim-status
uv run pytest
```

## Status

Intake, delivery planning, design, and ship-to-prod run locally. `vigilant pipeline run`
carries the claim-status sample from the reviewed backlog onto a `prod` branch. See
[docs/agents/ship.md](docs/agents/ship.md) and the
[roadmap](docs/architecture/ARCHITECTURE.md#19-delivery-roadmap).
