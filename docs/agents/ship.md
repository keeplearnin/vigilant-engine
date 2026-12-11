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
    V -- pass --> P[Fast-forward prod]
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
- A failing test does not move `prod`.

## Command

Apply the reviewed claim-status files and promote, with no model call:

```bash
uv run vigilant pipeline run \
    --backlog-file examples/backlogs/claim-status-updates.sample.json \
    --plan-file examples/plans/claim-status-updates.delivery-plan.json \
    --design-file examples/designs/claim-status-updates.design.json \
    --pattern-file patterns/consent-gated-notification.md \
    --impl-dir examples/implementation/claim-status
```

The same command promotes the smaller appointment-reminder spec. Swap the backlog, plan, design, and impl-dir for the files under `examples/` named `appointment-reminder`. The pattern file stays the same.

Exit `0` when `prod` is at the verified commit. Exit `2` when a gate blocks. The run folder
holds the plan, the design, the product repository, `verify.json`, and the hash-chained log.

`vigilant delivery plan` and `vigilant design draft` call Claude when you want a new draft
instead of these reviewed files.
