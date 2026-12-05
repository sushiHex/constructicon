# Rehearse the M9 comparison offline

Choose a fresh directory under a writable parent. A successful command emits
one JSON report to standard output. A refused command emits a JSON error to
standard error and exits with status 1.

```bash
uv run python -m constructicon.api.m9_offline run --directory ./m9-offline-trial
uv run python -m constructicon.api.m9_offline report --directory ./m9-offline-trial
```

`run` uses scripted answers for four synthetic network and storage cases. It
delivers both fixed instructions for each case, alternating the order between
cases, and stores the evidence in `comparison.sqlite3` inside the directory.
`report` reads that record in a fresh process and reconstructs the ordered
attempts, paired outcomes, counts, and verdict. It can also report retained
partial evidence after an interruption. An incomplete or uncertain comparison
is inconclusive. If a crash interrupts a SQLite commit, keep the database and its
rollback journal together in a writable directory. SQLite can then discard the
uncommitted transaction before the report reads the last committed evidence. Keep the directory
and use `report` after a stopped run.
`run` refuses to reuse an existing comparison record.

The synthetic package exercises the protocol and scoring using local code. The
scripted verdict describes fixture behavior. Live model quality and an
independently curated held-out exam require separate evidence. See the
[comparison preparation record](plans/handoffs/M9-quality-comparison-preparation.md).

## Prepare a private comparison

Run this on the custodian's machine with the canonical exam file and its independently
retained SHA-256. Supply the digest including its `sha256:` prefix.

```bash
uv run python -m constructicon.api.m9_offline preflight --exam PATH --exam-digest SHA256
```

The command checks the exact file bytes and prints only the exam digest, ordered
task digests, arm graph hashes, local assembly and grant pins, and the live
decision. Exit status zero means preparation succeeded. The printed live decision
is **no-go** while placement for this diagnostic consumer and current qualification
are unavailable. These source hashes describe the checkout used for preparation.
A live package needs matching reviewed and installed artifacts.

The public report command renders only the bundled synthetic package. The comparison
ledger and native journals may contain case text and answers. Keep any future
private run artifacts under custodian access controls. Rehearsal checks the run
journal, spent attempt and closed lease when capturing evidence. Later ledger
replay checks retained receipts. Independent verification against retained
native journals is still needed for a live result.

Each case changes the admitted graph inputs. Eight READs therefore require
eight execution manifests, eight one-run permits, a qualified provider and
an unused durable attempt for each run. The installed selector and change-advice
commands cover different tasks. The stop conditions include any loss of
provenance, timeout, uncertain dispatch, drift, or cleanup failure. A future
subscription decision must identify the exact package and exposure: token
usage is observational, backend request count and monetary cost may be unknown,
and bounding application dispatches does not enforce a monetary ceiling.

The current decision is **no-go for live dispatch**. ADR 0025 allows this permit
for named consumers and describes a window containing several separately selected
permits. The standing change-advice approval in ADR 0026 applies to its own
consumer. The proposed next decision is one fixed diagnostic consumer and one
reviewed window containing eight enumerated one-turn permits, spent serially in
the frozen order. A failed or uncertain attempt ends the comparison. Choosing
this design would still require qualifying that window and approving its exact
exposure. The classifier's score supplies evidence for a human decision.
[ADR 0025](adr/0025-consumer-runs-earn-a-permit.md) ·
[ADR 0026](adr/0026-consumer-reads-spend-a-standing-approval.md)
