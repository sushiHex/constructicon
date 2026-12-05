# 0029 — One supervised M9 comparison uses eight enumerated READ permits

**Status:** selected for implementation in [#513](https://github.com/sushiHex/constructicon/issues/513).
This decision extends the named consumers in [ADR 0025](0025-consumer-runs-earn-a-permit.md)
to the baseline and citation variants of the fixed M9 diagnostic task. It selects
the design and its credential-free verification. A live window and its cost
exposure require a separate selection against actual host pins.

## Authority and stopping condition

One comparison uses the frozen four-case exam and eight serial one-turn runs
in the order specified by the [comparison protocol](../plans/handoffs/M9-quality-comparison-preparation.md).
Selection binds the exact package, generation, ordered cases and arms, task
digests, eight execution manifests and eight distinct one-run permits. Each
permit binds the existing run identity, graph, node, capability, grants and
attempt record. The trusted operator controls placement. The scorer can report
a verdict only; it cannot approve, promote or mint an attestation.

Check the entire selection before the first dispatch. A substituted or reordered
permit, occupied attempt, changed input, uncertain completion, timeout, missing
evidence or cleanup failure stops the comparison. An attempt that may have run
stays spent. Recovery reads retained evidence. Each run uses its own journal and
releases its lease. The window ends with withdrawal, parking and release of custody.

## Evidence and cost

Reconstruct each result independently from its native run, terminal checkpoint,
lease and attempt record under the selected pins. A missing or inconsistent link
makes the experiment inconclusive. Keep exam answers and raw replies private.
Retain native usage where available according to [ADR 0024](0024-retain-native-executor-metering.md).
Eight application dispatches bound neither backend requests nor subscription charges.

ADR 0025 already permits selecting several exact permits together. One window
avoids eight qualification and custody handoffs. A standing authorization would
allow inputs selected later; this experiment has every input before dispatch.
Existing change-advice standing approvals and historical pilot results retain
their original scopes.
