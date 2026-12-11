# Pattern: Consent-gated notification

Owner: platform / design · Version: 1.0 · Last reviewed: 2026-12-10

Use this pattern when a product must tell a person about something that already happened,
on a channel they chose, including the choice to be left alone. Pass it to the design
agent together with a delivery plan that has already passed the plan gate.

Do not use it for marketing broadcasts, two-way conversation, or a status page that never
pushes a message. Do not pass it to intake. Intake writes the backlog; this pattern shapes
the design after the backlog and the plan exist.

The worked binding below is the claim-status sample:
`examples/backlogs/claim-status-updates.sample.json` and
`examples/plans/claim-status-updates.delivery-plan.json`.

## Participants

A participant is a responsibility. The design names a component for it. The pattern does
not name a vendor.

| Ref | Responsibility |
|---|---|
| `source` | Emits the fact that something changed, with the time it happened. It does not send a message. |
| `preference` | The only writer of a person's channel choice. It stores the new choice and the previous one. |
| `policy` | Reads the current choice at send time and decides send or suppress. It does not compose prose. |
| `template` | The versioned wording for one kind of event. It cannot be sent until a readability check has passed. |
| `sender` | Delivers on the channel `policy` already chose. It does not pick the channel. |
| `decision` | Append-only record of send or suppress: which choice was read, which template version, and the outcome. |

## Invariants

- **N1.** No message is sent unless a choice is already stored, because a missing record is not consent. The contact step offers text, email, and no updates, and nothing is pre-selected.
- **N2.** A choice of no updates writes a suppress decision and sends nothing, because silence cannot be reviewed later.
- **N3.** A new choice applies to the next message, and the previous choice is kept with its time, because the person and an auditor both need to see what changed.
- **N4.** The channel is chosen by `policy` from the current choice, because the sender must not invent a channel the person did not pick.
- **N5.** A template is sent only after its readability check has passed, because the wording is part of the product, not an afterthought.
- **N6.** A time limit is measured from the event time on `source`, because a slow worker must not stretch the promise.
- **N7.** The decision record stores the channel and the template version, and does not store the full phone number or email address, because the audit trail should outlive a contact detail without copying it.

## Collaborations

1. **Capture.** The person chooses a channel, or no updates. `preference` writes the choice with the time and where it was captured. Nothing is sent.
2. **Notify.** `source` emits a change and the time it happened. `policy` reads the current choice. Either `decision` records suppress, or `sender` delivers the current `template` and `decision` records send.
3. **Change of mind.** The person saves a new choice before the next send. `preference` keeps both values. The next **Notify** reads the new choice, not the choice that was current when the event was emitted.

## Data to name

- **Choice:** who, channel (`text`, `email`, or `none`), captured-at, source, previous channel, previous captured-at.
- **Event:** who, what changed, occurred-at.
- **Decision:** event, choice captured-at that was read, outcome (`send` or `suppress`), template version, channel. Not the full contact address.

## Design record

This is the record the design agent writes for the claim-status plan. A later design copies
the headings. Story text stays in the backlog; the record only points at it.

**Pattern.** Consent-gated notification 1.0.

**Participant map.** In-scope stories are `story-consent` and `story-send-alert`.

| Participant | Component in the plan | Slice |
|---|---|---|
| `preference` | `comp-consent-store` | `slice-consent` |
| `source` | Not a component in the plan. The plan assumes the claims system emits a stage-change event. | `slice-stage-alert` |
| `policy`, `template`, `sender`, `decision` | `comp-alert-sender` | `slice-stage-alert` |

`comp-alert-sender` holds four participants. The design does not split it, because the plan
already gave that component the whole send path, and neither story asks for a separate
service. A later story can split it without changing the invariants.

**Invariant map.**

| Invariant | Upheld by | Proved by |
|---|---|---|
| N1 | `comp-consent-store` | `story-consent` criterion 1 |
| N2 | `comp-alert-sender` | `story-consent` criterion 2 |
| N3 | `comp-consent-store` | `story-consent` criterion 3 |
| N4 | `comp-alert-sender`, reading `comp-consent-store` | `story-consent` criterion 2 and `story-send-alert` criterion 1 |
| N5 | `comp-alert-sender` | `story-send-alert` criterion 2 |
| N6 | `comp-alert-sender` | `story-send-alert` criterion 1, using the event time |
| N7 | `comp-alert-sender` | No story criterion tests masking yet. The design records it as a pattern invariant, not as a new acceptance criterion. |

**Collaborations.** Capture is `slice-consent`. Notify and change-of-mind are
`slice-stage-alert`, and both read the choice `slice-consent` stored. Change-of-mind is
criterion 3 of `story-consent`: the new choice applies to the next message.

**Data.** Choice lives in `comp-consent-store`. Event is the assumed stage-change from the
claims system (`received`, `adjuster assigned`, `inspection booked`, `documents needed`,
`payment approved`, `paid`). Decision lives with `comp-alert-sender`.

**Left out.** `story-history-view` and `story-delivery-spike` are deferred by the plan.
The decision record is the seam for the handler timeline: history can list decisions later
without sending the message again. No SMS vendor is named, because the provider spike is
still open.

**Assumptions.** The claims system emits a stage-change event with an occurred-at time.
The backlog states that as an assumption, and this design does not turn it into a component.

```mermaid
sequenceDiagram
    participant Person
    participant Preference as comp-consent-store
    participant Source as Claims event
    participant Alert as comp-alert-sender

    Person->>Preference: choose text, email, or none
    Preference->>Preference: store choice and previous choice
    Source->>Alert: stage changed, with event time
    Alert->>Preference: read current choice
    alt choice is none
        Alert->>Alert: record suppress, send nothing
    else choice is text or email
        Alert->>Person: template for that stage
        Alert->>Alert: record send, without the full address
    end
```
