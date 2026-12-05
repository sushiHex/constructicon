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
is **no-go** because offline preparation cannot establish current host qualification
or select spending. Source hashes describe the checkout used for preparation.

The fixed diagnostic consumer uses eight separately qualified one-turn READ
permits in the frozen order. The host operator mints a candidate and retains
its exact selection and permit files privately. The spending decision binds
that selection digest and exposure. See the [operator commands](../scripts/ops/README.md)
and [ADR 0029](adr/0029-supervise-enumerated-diagnostic-reads.md).
Token counts are observational. Actual monetary cost and backend request count
can remain unknown.

After the writers have stopped, verify the private retained candidate against
the settled native journals at their original paths:

```bash
uv run python -m constructicon.api.m9_offline verify --custody ARCHIVE --selection-digest SHA256
```

The verifier reconstructs each arm from its admitted manifest and journal. Its
summary gives the four paired outcomes, order, timestamps and available usage.
Missing evidence leaves the comparison inconclusive. Keep the ledger, native
journals, answers and exam under custodian access controls. The synthetic
report command remains available for examples. Host withdrawal, park and
custody release require independent evidence before closing a live window.
