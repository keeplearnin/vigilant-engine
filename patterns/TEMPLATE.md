# Pattern: <name>

<!--
Owner: <team or role>          Version: 1.0          Last reviewed: <YYYY-MM-DD>
Drives the design agent. Do not pass this file to intake: a pattern is a solution
shape, and intake context should stay free of solution designs.
Keep it to one or two pages. No secrets, no customer data, no vendor names unless
a spike has already chosen one.
-->

Use this pattern when <the situation, in one sentence>. Do not use it when <the
neighbouring situations it does not cover>.

## Participants

<!-- A participant is a responsibility, not a product. One sentence each. -->

| Ref | Responsibility |
|---|---|
| `<participant>` | <what it is accountable for, and what it must not do> |

## Invariants

<!-- Each invariant is observable in a design. Say the behaviour and the reason. -->

- **<id>.** <What must always be true>, because <reason>.

## Collaborations

<!-- The few sequences a design has to be able to walk. Name participants, not classes. -->

1. **<name>.** <Trigger> → <participant> → <participant>. <What is recorded>.

## Data to name

<!-- Fields a design must give a name to. Not a database schema. -->

- **<record>:** <the fields that matter, and which ones must not be stored in full>.

## Design record

<!-- The design agent fills this in. It points at the backlog and the delivery plan.
     It does not rewrite stories or acceptance criteria. -->

| Heading | What to write |
|---|---|
| Pattern | This pattern's name and version |
| Participant map | Each participant used by an in-scope story, bound to a component ref from the delivery plan, or a new component with a reason |
| Invariant map | Each invariant, the component that upholds it, and the story ref plus criterion index that proves it |
| Collaborations | The sequences above, with this product's names |
| Data | The records above, named for this product |
| Left out | Story refs the plan deferred, and the seam that lets them be added later |
| Assumptions | Anything the backlog does not say. Not stated as fact |
