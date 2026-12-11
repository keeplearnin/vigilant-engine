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
- Verify runs pytest on a clean `build` commit. A dirty tree fails closed.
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
    --impl-dir examples/implementation/claim-status
```

Exit `0` when `prod` is at the verified commit. Exit `2` when a gate blocks. The run folder
holds the plan, the design, the product repository, `verify.json`, and the hash-chained log.

`vigilant delivery plan` and `vigilant design draft` call Claude when you want a new draft
instead of these reviewed files.
