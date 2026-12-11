# Test agent

Writes pytest for the stories in the plan. It commits on `build` and cannot change `src/`
or move `prod`.

**Status:** implemented. Command: `vigilant test draft`.

```mermaid
flowchart LR
    C[Acceptance criteria] --> T[Test agent]
    S[Source on build] --> T
    T --> F[tests/ only<br/>commit on build]
```

## What it is given

The acceptance criteria, the design record, and the source the develop agent committed.
The criteria are the spec. Only stories the plan placed are given to the agent. A story
the plan left out is not tested. The source is untrusted: if the code and a criterion
disagree, the test encodes the criterion. The draft is coached by the vendored
`test-driven-development` skill. A test still has to cite each criterion and assert it.

## What it may write

`tests/**/*.py` only. Every acceptance criterion of every story in the plan must appear,
inside a test function, as `<story-ref> criterion <index>`. That function must assert the
criterion. `assert True` does not count. A source path is rejected before the commit.

## Command

```bash
uv run vigilant test draft --run runs/<id>
```

Run the develop agent first. Exit `0` when the tests are committed on `build`. Exit `2`
when a planned story is unnamed or a path is outside `tests/`.

Verify then runs pytest on that commit. Promote moves `prod` only after that pass. See
[ship](ship.md).
