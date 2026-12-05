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
