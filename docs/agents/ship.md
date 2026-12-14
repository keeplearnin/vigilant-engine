# Ship: implement, verify, promote

Takes a design that passed its gate and puts the product on a `prod` branch. The develop
agent and the test agent commit only on `build`. The promotion step is the only code that
moves `prod`.

**Status:** implemented for a product workspace created inside the run folder.

```mermaid
flowchart LR
    D[Design passed] --> I[Develop agent<br/>src/ on build]
    I --> T[Test agent<br/>tests/ on build]
    T --> V[pytest on that commit]
    V -- pass --> A[Release approver signs<br/>not a run participant]
    A --> P[Fast-forward prod]
    V -- fail --> X([Prod stays put])
```

## Rules

- The develop agent may write `src/**/*.py`. The test agent may write `tests/**/*.py`.
  The control plane adds `pytest.ini`. Anything else is blocked before the commit.
- Agents commit only when the workspace is on `build`. A commit is refused while `prod`
  is checked out, and promotion checks `build` back out when it finishes.
- Verify exports that `build` commit to a temporary directory with no `.git` and runs
  pytest there. The user environment is not passed in. Uncommitted files are not tested.
- Promote fast-forwards `prod` only when the verify record says pass and its commit is
  still the tip of `build`. A later commit requires verify again.
- Verify passing is not enough: a person listed in `governance/release-approvers.json` must
  sign the release (Ed25519) over the run, the verified commit, the verify record's hash and
  the evidence log's head as they reviewed it. Promotion checks the signature, that nothing it
  covers changed, and that the approver took no part in the run, starting it included (the
  run records who ran `pipeline run` by their operating-system login, which is self-asserted). See
  [ADR-0012](../adr/0012-signed-release-approval-and-keyed-evidence.md).
- A failing test does not move `prod`.

## Command

Apply the reviewed claim-status files and verify, with no model call, then approve and promote:

```bash
uv run vigilant pipeline run \
    --backlog-file examples/backlogs/claim-status-updates.sample.json \
    --plan-file examples/plans/claim-status-updates.delivery-plan.json \
    --design-file examples/designs/claim-status-updates.design.json \
    --pattern-file patterns/consent-gated-notification.md \
    --impl-dir examples/implementation/claim-status

# A release approver who took no part in the run signs; --demo uses the public demo key.
uv run vigilant release approve --run runs/<run-id> --as rel-101 --demo
uv run vigilant release promote --run runs/<run-id>
```

The same commands promote the smaller appointment-reminder spec. Swap the backlog, plan, design, and impl-dir for the files under `examples/` named `appointment-reminder`. The pattern file stays the same.

`pipeline run` exits `0` when verify passed and the run waits for a release approval, `2`
when a gate blocks. `release promote` exits `0` when `prod` is at the approved commit, `2`
when the approval is missing or doesn't hold. The run folder
holds the plan, the design, the product repository, `verify.json`, and the hash-chained log.

`vigilant delivery plan` and `vigilant design draft` call Claude when you want a new draft
instead of these reviewed files.
