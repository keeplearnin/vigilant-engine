# Develop agent

Writes the product source for a design that passed its gate. This is the implementer. It
commits on `build` and cannot move `prod`.

**Status:** implemented. Command: `vigilant develop draft`.

```mermaid
flowchart LR
    D[Design passed] --> A[Develop agent]
    A --> S[src/ only<br/>commit on build]
```

## What it is given

The run's backlog, delivery plan, and design record. All three are data. It is not given
the tests, so it cannot write code that only satisfies a test it has seen. The draft is
coached by the vendored `incremental-implementation` skill. The develop gate still decides
which paths may be committed.

## What it may write

`src/**/*.py` only. A test path, `pytest.ini`, or a path outside the workspace is rejected
before the commit. The control plane, not this agent, adds `pytest.ini`.

## Command

```bash
uv run vigilant develop draft --run runs/<id>
```

The run must already contain a delivery plan and a design record that pass their gates.
Exit `0` when the source is committed on `build`. Exit `2` when the gate blocks.

The test agent runs next.
