# ADR-0012: Prod moves only with a signed release approval; the evidence log is keyed

- **Status:** Accepted
- **Date:** 2026-12-14

## Context

Until this change, `vigilant pipeline run` promoted `prod` as soon as verify passed: no person
approved a release, so the engine could not show the separation between who builds a change and
who releases it that change management in a regulated firm expects. Its evidence log was a plain
SHA-256 chain: anyone who could write the run folder could rewrite it and re-chain it, and verify
would pass.

## Decision

- **A signed release approval.** `vigilant pipeline run` stops after verify with the status
  `awaiting_release_approval`. A person listed in `governance/release-approvers.json` signs, with
  Ed25519, the run ID, the verified `build` commit, the SHA-256 of `verify.json` and the evidence
  log's head as they reviewed it (`vigilant release approve`). `vigilant release promote` moves
  `prod` only when that signature verifies against the listed key, the commit and verify record
  are still the ones signed, the evidence the approver saw is still in the log, and no event
  before the approval was by the approver's login. A `release.approved` event precedes
  `promote.completed`.
- **A keyed evidence log.** With `VIGILANT_EVIDENCE_KEY` set, each event carries an HMAC over its
  hash, and verify with the key fails any event without a valid one. With
  `VIGILANT_DEPLOYMENT=1`, nothing is written without a key of at least 32 characters.
- **Demo keys are demo only.** The shipped approver's key is derived from a public seed
  (`demo_key: true`). In a deployment that key, and any key equal to the derived one, approves
  nothing.

## Consequences

- A release takes a person's signature. The approver list is the trust root: changing it needs
  the owner's review (`.github/CODEOWNERS`), which holds only once a branch ruleset requires that
  review. `main`'s ruleset (in force since 14 December 2026, ADR-0013) requires a pull request
  and the CI checks but zero approving reviews, so CODEOWNERS doesn't bind yet.
- `VIGILANT_RELEASE_APPROVERS` can point at another approver list, so whoever controls the
  engine's environment controls who may approve. A deployment sets it in managed configuration
  the run's requester can't change; nothing here enforces that.
- Separation of duties is checked against the logins the run recorded (`human:<login>`),
  including who started it: `pipeline run` records the person who ran it on `run.started`
  (added after a review found the initiator could approve their own release). Work done outside
  the run, or under another login, isn't seen. The login is self-asserted: the CLI takes it from
  the operating system (`getpass.getuser()`), which the environment controls, so until an
  identity provider vouches for it, separation of duties stops honest mistakes, not someone
  determined to approve their own change.
- The key holder can still rewrite the evidence log; only a head recorded elsewhere (the
  approval's `evidence_head`, or `verify --expect-head`) catches that. Anchoring heads in
  write-once storage is not built.
- One approver suffices; a two-approver rule for higher-risk changes is not built. Approval
  signatures carry the signer's own time, with no trusted timestamp.
- Keys come from PEM files here. Integration with an HSM, cloud KMS or keyless signing behind
  single sign-on is not built.
- Model calls made by vigilant-engine's agents are still not routed through hall-monitor's
  runtime controls ([ADR-0011](0011-runtime-governance-boundary-with-hall-monitor.md)).
