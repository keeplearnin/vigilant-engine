# vigilant-engine

A local control plane for spec-driven delivery. Agents draft the backlog, the plan, the design, the source, and the tests. Deterministic gates decide whether any of that can move forward. Only promotion fast-forwards a `prod` branch, and only after pytest passes on the recorded commit and a person who took no part in the run signs the release.

Python 3.12. Start with this README and [ADR-0012](docs/adr/0012-signed-release-approval-and-keyed-evidence.md): together they describe what this build runs. [`docs/architecture/ARCHITECTURE.md`](docs/architecture/ARCHITECTURE.md) and the [Hartford pack](docs/engagements/the-hartford/) are designs, including pieces this build does not run.

## What runs

```mermaid
flowchart LR
    I[Intake] --> P[Delivery plan]
    P --> D[Design]
    D --> V[Develop on build]
    V --> T[Test on build]
    T --> Y[pytest on that commit]
    Y -- pass --> A[Release approver signs]
    A --> R[Fast-forward prod]
    Y -- fail --> X([prod stays put])
```

| Step | Command | What the gate requires |
|---|---|---|
| [Intake](docs/agents/idea-to-jira.md) | `vigilant intake plan` | A structured backlog: user stories, acceptance criteria, points, and priorities. Claude drafts. The lint decides. |
| Jira | `vigilant intake publish` | A dry run, then the project key typed back, before any issue is created. |
| [Delivery plan](docs/agents/delivery-plan.md) | `vigilant delivery plan` | Every required story in one slice. Every placed criterion proved. No note that waives a gate. |
| [Design](docs/agents/design.md) | `vigilant design draft` | The plan bound to an architecture pattern: every participant, invariant, collaboration, and data record, and a seam for each deferred story. |
| [Develop](docs/agents/develop.md) | `vigilant develop draft` | Python under `src/` only, committed on `build`. A commit on `prod` is refused. |
| [Test](docs/agents/test-author.md) | `vigilant test draft` | Python under `tests/` only, for stories the plan placed. Each criterion is named in a test that really asserts it. |
| [Ship](docs/agents/ship.md) | `vigilant pipeline run` | Pytest runs against an export of the `build` commit, with no `.git` directory and without the user environment. `prod` fast-forwards only when that record matches the commit and a listed release approver, who took no part in the run, has signed that commit and record (`vigilant release approve`, then `vigilant release promote`). |

Each run folder holds a hash-chained `events.jsonl`. With `VIGILANT_EVIDENCE_KEY` set (from a secrets manager), each event also carries a keyed MAC, so someone who can write the run folder can't rewrite the chain consistently; with `VIGILANT_DEPLOYMENT=1` nothing is written without that key. `vigilant intake verify --run <dir>` checks the chain. The idea, the backlog, the plan, and the design are data to the next agent. They are not instructions.

Intake, delivery, develop, and test draft with skills vendored from [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) at commit `57d90c8` (MIT). The skill coaches the draft. The gate still decides. The design agent follows the pattern file instead of a skill.

## Examples

Both examples use the [consent-gated notification](patterns/consent-gated-notification.md) pattern.

| Spec | What it covers |
|---|---|
| [Claim status](examples/backlogs/claim-status-updates.sample.json) | A person chooses how they hear about a claim, including no message. One slice sends the alert. A history view and a delivery spike stay deferred. |
| [Appointment reminder](examples/backlogs/appointment-reminder.json) | A booked visit offers text, email, or no reminder, with nothing pre-selected. One reminder goes out on the chosen channel within 15 minutes and names the time and the place. Adding the visit to a calendar stays deferred. |

The reviewed plan, design, and implementation for each spec are under `examples/plans/`, `examples/designs/`, and `examples/implementation/`.

A live run of the appointment reminder also went through the agents: intake import, Jira publish after the project key was confirmed, develop, and test. Verify passed and `prod` fast-forwarded. The first test draft had covered the deferred calendar story, so verify failed and `prod` stayed put until the test agent was limited to the stories in the plan.

## Run it

```bash
uv sync

# Draft from an idea. Needs ANTHROPIC_API_KEY, or Amazon Bedrock with AWS_REGION.
uv run vigilant intake plan --idea-file examples/ideas/claim-status-updates.md --interactive

# Or start from a backlog that is already written.
uv run vigilant intake import --backlog-file examples/backlogs/appointment-reminder.json

# Plan, design, source, and tests. Each command reads the same run folder.
uv run vigilant delivery plan --run runs/<run-id>
uv run vigilant design draft --run runs/<run-id> \
    --pattern-file patterns/consent-gated-notification.md
uv run vigilant develop draft --run runs/<run-id>
uv run vigilant test draft --run runs/<run-id>

# Jira Cloud. Needs JIRA_BASE_URL, JIRA_EMAIL, and JIRA_API_TOKEN.
# The first command writes nothing. The second asks you to type the project key.
uv run vigilant intake publish --run runs/<run-id> --project KEY
uv run vigilant intake publish --run runs/<run-id> --project KEY --apply

# No model call: apply the reviewed files and verify. Prod waits for a release approval.
uv run vigilant pipeline run \
    --backlog-file examples/backlogs/claim-status-updates.sample.json \
    --plan-file examples/plans/claim-status-updates.delivery-plan.json \
    --design-file examples/designs/claim-status-updates.design.json \
    --pattern-file patterns/consent-gated-notification.md \
    --impl-dir examples/implementation/claim-status
uv run vigilant release approve --run runs/<run-id> --as rel-101 --demo  # public demo key
uv run vigilant release promote --run runs/<run-id>

uv run vigilant intake verify --run runs/<run-id>
uv run pytest
```

The same pipeline command promotes the appointment reminder. Swap the backlog, plan, design, and `--impl-dir` for the `appointment-reminder` files under `examples/`. The pattern file stays the same.

`uv run vigilant ui` opens a local browser for intake. See [docs/agents/web-ui.md](docs/agents/web-ui.md).

## Roadmap

[`ROADMAP.md`](ROADMAP.md) is *Bounded Autonomy*, the four-week plan from 14 December 2026 to 10 January 2027, shared with [hall-monitor](https://github.com/keeplearnin/hall-monitor): the Bounded Autonomy Standard's eleven acceptance criteria, an independent verifier, and one governance core both projects use. It is planned as four weekly releases (adopt and enforce, verify and prove, unify and integrate, trust and release in v0.2), each built for a named adopter and ending in a demo and an exit check. CI, CODEOWNERS, a dependency scan with an SBOM, and a signed release approval by someone who took no part in the run are already built. Week 3 ("Unify and integrate") is this repository's turn: working against an existing repository and its pull requests, the evidence key required by default (today the log is keyed when a key is set, and a key is required only in deployment mode), model calls through the governed path, and AI-written tests run in a sandbox with no network; its direct Bedrock option goes behind the governed path, or is refused if the second-provider stretch goal is not met. Those are not built yet.

## Where the rest of the design lives

The running engine is the lifecycle above: gates, a hash-chained log, a `build` branch the agents commit on, and a `prod` branch only promotion can move, with a person's signed release approval.

The repository holds itself to the same standard. Every pull request, every push to `main` and a weekly run scan both lockfiles for known vulnerabilities and keep a CycloneDX SBOM. The ruleset for `main` is committed in `.github/rulesets/main.json`: a pull request, both CI jobs required, merge commits only, no deletion or force push and no bypass. GitHub has enforced it since 14 December 2026. While there is one maintainer it requires no review, CODEOWNERS doesn't bind, and the owner can edit the ruleset in GitHub, which is a recorded governance exception ([ADR-0013](docs/adr/0013-supply-chain-and-rulesets.md)).

How that lifecycle lines up with [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills), and which four skills we vendored, is the [page](one-pager/index.html) and the [article](one-pager/article.html).

[`docs/architecture/ARCHITECTURE.md`](docs/architecture/ARCHITECTURE.md) is the larger design. It describes a LangGraph orchestrator, risk tiers, policy-as-code, a repair agent, signed attestations, and a sandbox with no network. Those are recorded in [`docs/adr/`](docs/adr/). The Hartford engagement notes are in [`docs/engagements/the-hartford/`](docs/engagements/the-hartford/).
