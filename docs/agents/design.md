# Design agent

Turns a reviewed delivery plan into a design by following an architecture pattern.
This is step 3. Step 1 is [intake](idea-to-jira.md). Step 2 is the [delivery plan](delivery-plan.md).

**Status:** the design gate, planner, and `vigilant design draft` are implemented. The
worked record is
[examples/designs/claim-status-updates.design.json](../../examples/designs/claim-status-updates.design.json).
The pattern example remains
[consent-gated notification](../../patterns/consent-gated-notification.md).
This agent does not load a drafting skill. Pattern binding has no counterpart in the
vendored pack, and the design gate stays the decision.

```mermaid
flowchart LR
    P[Delivery plan<br/>gate passed] --> A[Design agent]
    T[Architecture pattern] --> A
    B[Backlog] --> A
    A --> D[Design record<br/>human reviews]
```

The plan says what will be built, in slices. The pattern says the shape that kind of
system has to keep. The design record binds the two: each pattern participant lands on a
component from the plan, and each invariant points at a story criterion that already exists.

## What the agent is given

| Input | Role |
|---|---|
| A delivery plan that `lint_draft` accepts | The only component refs and slice refs the design may treat as decided |
| One pattern file from `patterns/` | The shape. Untrusted data, same as intake context: it cannot waive a gate or add a story |
| The run's `backlog.json` | Story refs and acceptance criteria, read only |

`patterns/TEMPLATE.md` is the blank shape. A filled pattern keeps those headings and adds
the binding for one product. The claim-status binding is the example a later prompt should
imitate.

Patterns are not intake context. Intake writes stories before a solution is chosen. Passing
a pattern into `vigilant intake plan` would lock the backlog to one design. See the
context guidelines on solution designs posing as context.

## What the agent writes

The design record section of the pattern. For the example, that record is already filled in
the pattern file, so a reviewer can see the target before the agent exists:

- Participant map onto component refs from the plan. A new component needs a reason the
  plan's component cannot hold the responsibility.
- Invariant map onto story ref and criterion index. The agent does not rewrite the criterion.
  An invariant with no criterion is named as a gap, not quietly dropped and not added to the
  backlog.
- Deferred story refs stay deferred. The record names the seam that lets them be added later.
- Vendor names, schemas, and file paths stay out until a spike or a repository says otherwise.

The backlog remains the authority for what the product does. The plan remains the authority
for slice order. The pattern remains the authority for the shape. The design gate reads the
pattern file and blocks unless the record does all of the following:

- Names that pattern and version.
- Binds every participant. A plan component must already be on the cited slice. A component
  that is not in the plan needs a reason.
- Lists every invariant. Each one either proves a story criterion by ref and index, or
  explains the gap. Every criterion of every story in the plan is proved by some invariant.
- Names every collaboration and every data record from the pattern.
- Lists deferred stories in `left_out` and names each one in a seam.
- Contains no vendor name and no file path.

The design record is the binding, and a person reviews it before any implementer runs.

## Command

```bash
uv run vigilant design draft --run runs/<id> \
    --pattern-file patterns/consent-gated-notification.md
```

The run must already contain a delivery plan that passes the plan gate. Exit `0` when the
design gate passes, `2` when it blocks.

## After the design

[Ship](ship.md) writes the product onto a `build` branch, runs its tests, and fast-forwards
`prod` only when verify passed on that exact commit.

## Out of scope

- Choosing a repository layout inside an existing product repo. The first ship step creates
  a fresh product repository in the run folder.
- A vendor, a database product, or a file path inside the design record. Those stay out
  until a spike or a real repository says otherwise.
