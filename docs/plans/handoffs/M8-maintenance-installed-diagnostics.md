# Maintenance diagnostics from a reviewed installed controller

Source-only successor under [#186](https://github.com/sushiHex/constructicon/issues/186).
This does not authorize a host start, recovery or model attempt. The next exact
session procedure must name the merged controller, fresh paths and execution
order. It must pass review and CI before use.

The five capture refusals introduced by PR #200 now map to fixed categories in
the existing bounded diagnostic. The historical grouped message remains
`capture-mismatch`; it cannot establish which comparison failed. Unknown text,
including a known message with appended private content, remains `unknown`.

| Exact recorded comparison failure | Public category |
| --- | --- |
| Candidate differs from capture return | `capture-return` |
| Candidate equals the pinned base | `capture-unchanged` |
| Candidate has another repository | `capture-repository` |
| Candidate has path restrictions | `capture-paths` |
| Candidate has another comparison base | `capture-base` |

These are selected journal facts, not claims about every backend action or
filesystem write. They do not alter capture acceptance, attempt accounting,
the task, finite exam, runtime limits or recovery authority. The reader still
copies the fixed evidence set and validates an independent disposable copy;
no writing journal constructor, migration or scheduler runs.

## Installed route, not a staged override

Both helpers are ordinary controller source files. A successor session installs
and verifies the reviewed controller tree containing this revision. After
positive command completion and joined teardown, its separately reviewed
procedure may invoke the installed `maintenance_diagnostic` module once with
the exact run, authorization, retained command report and a fresh evidence
destination. Successful diagnostic completion means selected facts validated,
not application acceptance. An incomplete command, unexpected diagnostics or
uncertain teardown stops; it is not permission to inspect a live writer.

Use the controller's isolated Python entry and verified source tree, never
the old missing-module bootstrap or a replacement helper injected at runtime.
This note deliberately supplies no unpinned host command. The successor
procedure must capture producer and saver statuses separately, require bounded
schema-valid output and empty stderr, preserve every partial artifact, and park
without another dispatch. No extra forensic session is implied.

## Historical bytes remain historical

The frozen [diagnosis procedure](M8-maintenance-diagnosis.md) at
`2ce8338abd5110c6514672243cc6ff06d9286c93` describes different helper bytes:

- Evidence SHA-256: `2f654a218fcb55eee65a59c1c8ae63bc8a761db3fe71143f41dff69e22a1b578`.
- Diagnostic SHA-256: `f0555df16b076b7a5d65d786d9ffd5febb9878b3065e1a2fbc7565d0197a6c69`.

Its commands and pins are unchanged. They are not instructions for installing
today's helper under yesterday's digest. The old reader reported the five new
messages as unknown; the new reader recognizes them explicitly. This is a
prospective diagnostic change, not a reinterpretation of the completed g10
capture or evidence that g10 made no change.

Schema-9 source-byte checks (LF required; historical field names retained):

```text
CURRENT_EVIDENCE_SHA256=2f654a218fcb55eee65a59c1c8ae63bc8a761db3fe71143f41dff69e22a1b578
CURRENT_DIAGNOSTIC_SHA256=421790bb5f850627f2828179efcc28bbd346134a35ccb5097356b3262f6d39c3
```

The tests separately pin the frozen procedure's historical literals and these
schema-9 helper bytes. They do not need Git ancestry in shallow CI. The actual
controller verification, exact session pins and host evidence remain separate
requirements; a local hash comparison does not establish an installation.

## Schema-2 refusal-code successor

The refusal-code change in [#435](https://github.com/sushiHex/constructicon/pull/435)
advances current diagnostic output to schema 2. It projects the sealed refusal
chain when present and preserves the legacy uncoded cause map. The earlier
schema-9, schema-10, channel, content-digest and instruction-binding source pins
remain records of their own bytes; none is a digest of the current helper.
The evidence helper is unchanged and still matches `CURRENT_EVIDENCE_SHA256`.
The refusal-code diagnostic's LF bytes were:

```text
REFUSAL_CODES_DIAGNOSTIC_SHA256=a1a408ce26f14403881f82d938936e35f8cb1bf03a9344169d2b5bd0fcc5304f
```

## Inventory check name (#569)

The schema-2 diagnostic now identifies the fixed `maintenance-tree-inventory`
check. Other unrecognized names still appear as `unknown`.

```text
INVENTORY_CHECK_DIAGNOSTIC_SHA256=a7bbc6eebf863229579f5229a9f8abddee95882623734568f0a543f1adb8dabe
```

`tests/test_m8_maintenance_diagnosis.py` preserves every earlier era pin and
compares the current diagnostic with this successor. A later package must pin
these successor bytes and accept schema 2; this source record supplies no host
procedure, installation evidence or execution authorization.
