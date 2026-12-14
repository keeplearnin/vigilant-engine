# ADR-0011: Where deterministic rules gate model and tool calls: hall-monitor at runtime, vigilant-engine at the lifecycle

- **Status:** Accepted (December 2026, by the repository owner). The decisions below are accepted; none is implemented yet, and the verification plan at the end is the work that makes them true.
- **Date:** 2026-12-13
- **Related:** [ADR-0001](0001-dual-plane-separation-of-duties.md), [ADR-0003](0003-deterministic-gates-are-authoritative.md), [ADR-0005](0005-hash-chained-evidence-log.md); hall-monitor ADRs 0001, 0004, 0007, 0008, 0028, 0035, 0036 (https://github.com/keeplearnin/hall-monitor)
- **Basis:** read from vigilant-engine `423c7ab` and hall-monitor `af8979d`. No code was run to write this.

## Context

Two repositories already enforce "code decides, the model advises", at different layers.

**vigilant-engine** governs a *software-delivery lifecycle*: intake → plan → design → develop → test →
ship. Its gates (`intake/quality.py`, `delivery/quality.py`, `design/quality.py`, `ship/scope.py`,
`ship/verify.py`) decide whether a drafted artifact may move on, and only `ship/promote.py`
fast-forwards `prod`. It keeps a hash-chained JSONL log (`evidence.py`, `EventLog`). The model
is reached through its own client (`llm.py`, `ClaudeLLM`). A search of `src/` finds no MCP or
tool-use code: the MCP Tool Gateway, signed attestations, OPA and the sandbox exist only in
`ARCHITECTURE.md` and the Proposed ADRs.

**hall-monitor** governs *what an agent may do while it runs*, with claims triage as the worked
example. Its enforcement points are in code:

| Mechanism | Where | What it refuses |
|---|---|---|
| Agent registry and pinned hashes | `registry.py`, `approvals.py` | an agent, prompt or manifest nobody approved |
| Pinned model and served-config check, no fallback | `agents/base.py` `run_agent` | a call on any other model or setting |
| Tool gateway | `tools/gateway.py` `ToolGateway.call` | a tool not in the manifest, a lookup outside the case's scope, arguments outside the schema, a result that addresses the AI |
| Budgets and kill switch | `agents/base.py` `BudgetGuard`, `kill_switch.py` | a model request past the step, cost or time budget; a stopped agent |
| Routing and failure rules | `claims/routing.py` | automatic outcomes; any failure sends the case to a person |
| Hash-chained audit log | `governance/audit.py` `AuditLog` | undetected edits (SQLite triggers, per-entry MAC, externally anchored head) |
| HTTP boundary for MCP | `boundary/app.py` | bad audience, expiry, replay, header/body mismatch (no pipeline calls it yet) |

The gap: vigilant-engine's lifecycle gates check the *output* of a model call, but nothing
deterministic yet gates the *call itself* (which model, which tools, what budget, who can stop it).
hall-monitor has those controls, but they are bound to claims (`claim_id`, a policy-number scope)
and say nothing about whether code may be committed or promoted. Without a stated line, each repo
will drift toward re-implementing the other.

## Decision

**Split by the question being asked.**

1. *"May this step of the delivery lifecycle advance?"* belongs to **vigilant-engine**. Backlog,
   plan and design lint, path scope (agents write `src/` or `tests/` only), "every planned
   criterion is asserted by a test", pytest on the exported commit, and promotion are lifecycle
   gates. hall-monitor has no say in them and never holds a promotion credential.
2. *"May this agent make this model call or this tool call, within what limits, and is it
   recorded?"* belongs to the **runtime governance layer**, whose reference implementation is
   hall-monitor: manifest allow-list, pinned model and configuration, tool gateway
   (scope, schema, result screening), budgets, kill switch, audit record.
3. *"Who is the human of record?"* is split: hall-monitor's signed approvals pin what an agent
   *is* (prompt, manifest, model); vigilant-engine's promotion identity signs what was *shipped*
   (its Promotion Service, ADR-0001).

**Direction of dependency.** vigilant-engine calls the runtime layer; the runtime layer never calls
vigilant-engine and never imports lifecycle code. Every model call and tool call a vigilant-engine
agent makes goes through the governed path. A gate in vigilant-engine may *require* governance
evidence (a verified chain, no refused calls) but may not be overridden by it: runtime checks can
only add refusals and human review, never waive a lifecycle gate.

**Invariants at the boundary.** Each is already a rule in one repo; this ADR extends it to both.

- **B1 Fail closed.** An unregistered or unapproved agent, a served model or setting that differs
  from the pin, a tool outside the allow-list, a scope or schema violation, a budget overrun, a
  stopped agent, or a log that cannot be written stops the run (hall-monitor ADR 0007, ADR 0008).
  No fallback model, no "continue anyway".
- **B2 Model and tool output is data.** Tool results are screened at the gateway before an agent
  reads them (hall-monitor ADR 0035). A match withholds the result and adds review; it does not
  stop being a deterministic outcome of code. The idea, backlog, plan and design stay data to the
  next agent (already true in vigilant-engine).
- **B3 Models can tighten, code loosens.** A critic or supervisor may raise risk or ask for review.
  Only deterministic code may lower a tier or release a gate (ADR-0003 here; hall-monitor ADR 0001,
  ADR 0028). If a supervising agent is added to the lifecycle, it sees codes and counts, never
  artifact text, and code checks each step before it runs.
- **B4 Governance configuration is a prohibited path for agents.** Manifests, approvals, gate
  config, kill-switch list and the governance package join the guardrail paths in ADR-0001.
  Changing one needs a version bump and a new approval, reviewed by a person.
- **B5 One run, one audit scope, two chains that reference each other.** Do not merge the logs.
  vigilant-engine's `events.jsonl` records, at each gate that consumes governance evidence, the
  runtime chain's head and entry count. `vigilant intake verify` also verifies that chain and the
  head it recorded. A gate treats governance evidence as absent if verification fails.
- **B6 What is written to the chain.** IDs, digests, decision fields and costs. Source diffs,
  prompts and model I/O are stored content-addressed beside it, with the digest in the event
  (ADR-0005). Free text is recorded only as a keyed hash (hall-monitor ADR 0008), so the chain
  does not itself become a copy of the code base.
- **B7 Tampering is detected, not prevented.** The chain head must be anchored somewhere the
  writer cannot change (WORM storage or a transparency log); until then say so in every doc.

**How vigilant-engine adopts it (proposed order).**

1. *Model-call path.* Route `ClaudeLLM` through a runtime-governance entry point that enforces the
   pinned model and config, the budget guard and the kill switch, and records each call. This needs
   no MCP and is the smallest useful step.
2. *Tool path.* When the first agent gets tools, they go through a gateway equivalent to
   `ToolGateway`, with the scope generalised from "the claim's policy" to "this run and story".
3. *Out-of-process agents.* If agents run in a sandbox (ARCHITECTURE.md M3), they reach tools only
   over the HTTP boundary pattern of hall-monitor ADR 0036 (audience, expiry, replay, header/body
   agreement), with the token's run, story and tools narrowing, never widening, the manifest.

The packaging choice (a pinned dependency on hall-monitor versus a small extracted governance
package both import) is decided below: a pinned dependency first.

## Consequences

- **Positive:** A single sentence tells a contributor where a new check belongs. Agent or model
  swaps do not touch lifecycle gates. The audit story covers both what a model was allowed to do
  and what was shipped.
- **Negative:** More moving parts. Two logs to verify. A new agent role needs a manifest and an
  approval, not just a prompt.
- **Not true today, and this ADR does not claim otherwise:**
  - vigilant-engine does not yet route model calls through any of hall-monitor's controls.
  - There is no MCP gateway in vigilant-engine; ARCHITECTURE.md describes it.
  - hall-monitor's `ToolGateway` accepts only an in-process server and a policy-number scope,
    and `AuditLog` is keyed by `claim_id`; both need generalising before vigilant-engine can use them.
  - hall-monitor's boundary is tested over a socket but no pipeline or live MCP client uses it.
  - Approvals and keys in hall-monitor are demo keys; its own gaps list (HM-01, HM-06, HM-38)
    applies to anything built on it.

## Alternatives considered

- **Build the gateway, pins and audit inside vigilant-engine.** Rejected for now: it duplicates
  controls hall-monitor has already attacked with review and fault-injection tests. Reconsidered if
  generalising hall-monitor costs more than a rewrite.
- **Fold vigilant-engine into hall-monitor, or the reverse.** Rejected: hall-monitor is a public
  repo whose rule is that every doc claim is true of its code; vigilant-engine's design includes
  unbuilt parts. Different review standards, different release cadence.
- **Rely on CI and branch protection alone (ADR-0001's rejected option).** It gates what is
  merged, not what an agent did on the way, and not the model or tool call itself.
- **Let an LLM reviewer gate tool calls.** Rejected: it can be injected by the content it reads
  (ADR-0003).

## Decisions on the open questions

Approved by the repository owner, December 2026.

1. **Packaging.** vigilant-engine takes a pinned git dependency on a hall-monitor commit, for the model-call path only. A small governance package is extracted once the first tool-using agent (roadmap item 3.1) shows what the seam needs. This avoids carrying langgraph, fastmcp and langfuse into a rewrite.
2. **Audit scope.** One audit log per run folder. The scoping column `claim_id` becomes a generic `scope_id`, which fits vigilant-engine run folders and avoids SQLite single-writer contention.
3. **Routing configuration.** Agent manifests are the source of truth for enforcement. The Hartford `model-routing.yaml` stays a reference, with a test that the two agree.
4. **Approval root.** The repository owner holds the demo root for now. A real root is a deployment decision, and hall-monitor's refusal of demo keys in deployment mode stays on.

## Verification plan (the work that makes the decisions true)

- A test in vigilant-engine that fails if `ClaudeLLM` is reachable without the governed entry point.
- A test that a tool outside the manifest, a result that addresses the AI, and an out-of-scope
  argument are each refused and recorded in a run folder.
- A test that `vigilant intake verify` fails when the referenced runtime chain is edited, truncated
  or replaced.
- A test that no gate passes on a missing or failed governance chain.
