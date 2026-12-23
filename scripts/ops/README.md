# READ operator tooling

## M9 paired diagnostic

The installed guest entry `constructicon.api._m9.comparison_host` supports
one fixed four-case diagnostic exam. The procedure requires a fresh qualified
boot, private custody and an owner decision selecting the exact candidate
digest and subscription exposure. Prepare withdrawal before activation. Use
the existing operator custody, park and idle-observation procedures.

Invoke the entry with the designated OS actor and the installed controller on
the isolated interpreter's import path.

```bash
/usr/bin/python3 -I -S -B -c '
import sys
sys.path.insert(0, "/opt/constructicon-m8-controller")
from constructicon.api._m9.comparison_host import main
raise SystemExit(main())
' STAGE OPTIONS < /dev/null
```

1. Prepare the existing READ state and reserve an empty `paired-diagnostic`
   child directory owned by `m8-service` with mode `0700`. In a clean interpreter
   under that service account, invoke the installed entry with `mint`, the fixed
   `--store-key n4-codex-pro`, and the `--session`, `--sealed`, `--qualification`
   and `--state` paths from this boot. Supply a unique `--window-id`, the private
   `--exam`, the independently retained `--exam-digest`, a private fresh `--out`
   directory, `--not-after` as an offset-aware timestamp, and the installed
   supervisor's exact `EXPOSURE` text as `--subscription-acceptance`. The
   timestamp is the end of the whole window. Permits expire 740 seconds earlier
   to reserve time for closure, withdrawal and park.
2. Review `selection.json` and `permit-01.json` through `permit-08.json` in the
   candidate directory. The selection pins the exam, boot, source identities,
   provider generation, configuration, ordered admission manifests and permit
   digests. Keep a private copy for independent verification. The owner decision
   pins the exact selection digest from the installed host.
3. In a clean interpreter under root, invoke `place-run` with the same host and
   `--window-id` arguments, `--candidate` naming that private directory, and
   `--selection-digest` set to the owner-selected digest. This reserves the
   frozen exam under root custody, places the eight permit files exclusively,
   and runs the fixed service entry once. Preserve the durable root reservation.
   It prevents placement under another window name on this host. The service
   runs serially and stops at the first operational failure.
4. The root entry removes the eight exact permits after affirmative service join
   and leaves `closure-required`. An affirmative join is the service entry's
   exit status 0 or 2 with its exact join line on stdout. The service's stderr
   is not read and does not affect custody. After the join and the permit
   removal, `place-run` reports `withdrawal-and-park-required` with exit
   status 2. A lost join instead prints the refusal record on stderr and exits
   with status 1. Complete generation withdrawal and park under the
   already prepared operator procedure. Verify park and idle observations
   before releasing custody. A lost join, failed removal or unresolved withdrawal
   requires custody retention and the existing recovery procedure. Never reissue
   `place-run` to recover a result.
5. Preserve the original private attempt journals, native attempt records and
   comparison ledger under `paired-diagnostic`, the candidate files, and the
   separate withdrawal and park receipts for independent verification.

## M9 Codex READ

For staged Codex credentials, use the [current operator evidence checker](../../docs/codex-operator-checker.md).
It supersedes the frozen N4 checker's publication rule; selecting it does not
authorize installation, qualification or a live window.

`m9_native_read.py` composes one selected qualification with one slot of the
owner's standing approval
([ADR 0026](../../docs/adr/0026-consumer-reads-spend-a-standing-approval.md)),
one possible native READ, evidence acceptance, withdrawal and verified park. The current qualification boundary starts with an already
started guest under separately held, reviewed VM custody. Follow the
[VM custody procedure](../../docs/plans/handoffs/M8-vm-custody.md) for the start
and address observation. The retained local `active` marker is not a substitute
for cooperative custody.

Before selecting a live window, review and rehearse the **exact** private
qualification bundle, including the preflight and cleanup phases. The
`QualificationBoundary` contract names the fixed phase set, content and receipt
digests, previous boot, expected runtime, generation, and destination. It
recompiles the selected D2 phases, checks the installed D2 helper before
each phase, and validates the protected LR2 readback on the measured boot before
later qualification can proceed. The runner accepts an independently reviewed selection digest. Old
captures, old grants, and a prior boot's approvals are not inputs. Keep the
scope short enough for the earliest qualification deadline and reserve time for
withdrawal and park. The CLI caps the window at 75 minutes once it starts.

### Preparing successor input offline

`m9_native_read.py prepare-input` prepares one private host-values file from
an independently pinned template and the records of a completed advice READ.
Select `--template` / `--template-sha256`, `--previous-selection` /
`--previous-selection-sha256`, the prior `--work`, `--prior-record` and
`--prior-packet`, and a fresh `--out` file under a private directory.

The reader uses the existing reply collector, the prior selection's canonical
qualification directory and the producer's hash-linked qualification,
withdrawal and park receipts. It derives only `previous_boot`,
`previous_generation`, `prior_session` and `prior_label`; all other template
fields remain opaque and unchanged. It validates before creating the output,
writes canonical LF bytes exclusively, checks readback and prints the output
digest. Existing or interrupted output is retained and never overwritten.

This command replaces recurring input-writing and predecessor-binding glue.
It does not compile a qualification package, copy a private compiler, observe
the current host, establish current exclusive custody, issue approval or grant
another attempt. Its historical park evidence is not a fresh idle observation.
Run the separately selected compiler on the exact output bytes, then use the
existing preflight on its selection and that pinned input. New physical facts
remain unresolved until measured under a selected live scope.

### Before-start local preflight

Before starting the guest, use `m9_native_read.py` with `--preflight` and an
explicit positive `--reserve-seconds`. Supply the existing selection, approval,
work directory, target and alias arguments, including the independently selected
`--selection-sha256` and `--approval-sha256`. This portable mode reuses the
package constructor and source-only literal helper-contract checks, then checks
the standing record against the selected pins both now and at the stated reservation's end.
It reads local files without claiming a slot or running a host process.

Optionally supply `--host-values` together with `--host-values-sha256` to check
the exact pinned preparation input before start. Its bytes must match
`claude_read_session.json_bytes` (sorted JSON and one trailing LF), written with
`write_bytes`; CRLF output is refused, never repaired. Only `previous_boot` and
`previous_generation` are compared with the checked selection. Other host-values
fields remain uninterpreted; this is not a replacement private input schema.

The result identifies the checked digests and reservation end. It does not run
or verify execution of a private writer/compiler, establish fresh physical facts
or qualification, acquire or release custody, issue approval or authorize a live
window. Existing scope selection, physical checks and post-start qualification
remain required. The native mode keeps its Windows restriction and existing
supervisor behavior; omit the local preparation options when invoking it.

### The standing approval

No human step runs inside a window and nothing waits for one. Before any
window, the owner issues one standing record for the change-review advice
consumer from a reviewed schema 3 selection:

```bash
python -I -B scripts/ops/m9_owner_approval.py \
  --selection PRIVATE_SELECTION_JSON --selection-sha256 REVIEWED_SELECTION_DIGEST \
  --out STABLE_PRIVATE_CUSTODY_DIR/standing-approval.json < /dev/null
```

It prints the record's SHA-256. The defaults are the recommended issuance:
seven days (`--days`) and three runs (`--max-runs`). The record is canonical
JSON (sorted keys, one trailing LF) with exactly these keys: `schema_version`
(1), `consumer` (`change-review-advice`), `controller`, `runtime`,
`source_graph`, `component`, `guard`, `capability`, `actor`, `scope`,
`grants`, `instruction_max_bytes` (at most the route's 8,192), `max_runs`,
`not_after` (UTC ISO 8601), `exposure` (the exact literal
`subscription; backend requests unknown; no enforced monetary ceiling`) and
`host_key_alias`. A key that is fresh per window (`boot`, `candidate`,
`generation`, `operator_binding_digest`, `provider_revision`, `target`) or
unknown is refused by name. The owner reviews the bytes and records the
digest in an owner issue comment; there is no signing key. M9 cannot be
issued a record, so every M9 window refuses with `approval-consumer`.

The record must sit directly in the custody directory. The supervisor
checks it before any process against what the selection fixes, and again
after qualification against the actual pins. Any mismatch ends the window
with `approval-<field>`, naming the field. It is never an escalation and
there is no manual fallback. Each window spends the lowest unspent slot
(`selection-<H(record digest, slot)>`, created exclusively) and never
refunds it. A window that does not end accepted and clean leaves
`suspended-<record digest>` behind. So does a crash, because the marker is
written at admission. Every later window then refuses with
`approval-suspended` until the owner issues a new record. To revoke a
record, the owner deletes or replaces it, or creates `revoked-<record digest>`
in the custody directory (`approval-revoked`). Before load, a deleted or
replaced record refuses with `approval-unreadable` or `approval-digest`.
After load, both check points re-read the record's file and refuse with
`approval-revoked` if it is gone or no longer holds the loaded bytes. An
expired record refuses with
`approval-expired`, and a fully spent one with `approval-exhausted`.

`PARK-NOW` in the custody directory requests a stop.

The operator entry, after separate scope selection and the fresh start, is:

```bash
python -I -B scripts/ops/m9_native_read.py \
  --selection PRIVATE_SELECTION_JSON --selection-sha256 REVIEWED_SELECTION_DIGEST \
  --approval STABLE_PRIVATE_CUSTODY_DIR/standing-approval.json \
  --approval-sha256 RECORDED_APPROVAL_DIGEST \
  --work STABLE_PRIVATE_CUSTODY_DIR \
  --target CHECKED_OPERATOR_AT_ADDRESS --alias CHECKED_HOST_KEY_ALIAS < /dev/null
```

The `--target` address may change with every boot. The record pins only the
strict host-key alias that `ssh -o StrictHostKeyChecking=yes -o
HostKeyAlias=...` verifies. Use the same checked private custody directory for
every window on the target. Only an accepted READ digest and verified cleanup
yield exit zero. An unresolved dispatch or withdrawal retains custody. Do not
park or retry by inference.
The fake-host tests demonstrate the operator wiring. They do not qualify a
private deployment bundle or authorize access to the VM.

## Claude READ

`claude_read_session.py` is the versioned entry point for the existing bounded
Claude READ procedure. It compiles, transports, reads back, or checks **one
explicit phase**. It neither starts a VM nor selects a successor, retries an
operation, creates a login, or grants model-call authority.

The operator-tool content revision and the installed controller commit are
different inputs. An operator-only change does not require reinstalling an
unchanged controller. Phase packages bind both revisions, the exact private
bindings, script bytes, phase, boot and target-specific grant.

## Commands

For a new bounded READ window, use `claude_read_window.py` to compose these
same phase operations. It retains the checked prefix, derives late bindings
from the canonical receipts, and prepares withdrawal before activation. Each
`advance` still requires an independently reviewed, phase-specific grant;
the entry does not manufacture approvals or automatically release successors.

```bash
python -I -B scripts/ops/claude_read_window.py describe < /dev/null

python -I -B scripts/ops/claude_read_window.py create \
  --bindings PRIVATE_INITIAL_BINDINGS_JSON --evidence PRIVATE_EVIDENCE_DIR \
  --work FRESH_PRIVATE_WINDOW_DIR --operator-revision REVIEWED_OPERATOR_REVISION \
  --target OPERATOR_AT_ADDRESS --alias CHECKED_ALIAS \
  --owner-approval-sha256 INDEPENDENTLY_APPROVED_SHA256 < /dev/null

python -I -B scripts/ops/claude_read_window.py prepare \
  --work PRIVATE_WINDOW_DIR < /dev/null

python -I -B scripts/ops/claude_read_window.py advance \
  --work PRIVATE_WINDOW_DIR --grant PRIVATE_PHASE_GRANT_JSON \
  --grant-sha256 REVIEWED_PHASE_GRANT_SHA256 < /dev/null
```

`prepare` returns the exact package, manifest, required checks and a complete
`grant_template` with every check false. Save that template privately and affirm
only checks supported by the reviewed evidence; an unchanged template is refused.
The independently selected digest of that reviewed grant releases the phase.
Preparation supplies neither approval nor a grant digest. `advance` spends an
exclusive phase claim before transport; failed or interrupted phases cannot be retried.
The claim records possible dispatch, not successful completion. A checked result
requires every declared external operation and canonical receipt to complete.
Existing source, boot, custody, drift, scope and cost decisions remain prerequisites.

After an activation claim, `prepare --cleanup` and `advance --cleanup` select
the already prepared withdrawal package, with its own reviewed grant. This path
remains available after a later refusal; it never recompiles recovery from damaged
later evidence. An uncertain withdrawal requires the existing recovery procedure.
No local success marker proves remote process termination or host idleness.
An expired candidate blocks further ordinary phases when the retained prefix is
rechecked; the explicit cleanup route remains available.

The window executes only its phase's exact declared SSH/SCP operations. Unknown
commands, altered interpreter/transport arguments and repeated operations refuse;
there is no fixture environment switch that falls back to native execution.
Credential-free CLI tests substitute the external boundary under a process-spawn
denial hook and retain affirmative substitution records. This test guard is not
a production containment boundary. The Linux rehearsal invokes the shared Python
composition against its disposable foundation. CLI process tests use synthetic
responses; they do not establish physical guest behavior.

VM custody, start, address discovery, park and final idle observation remain the
existing separately reviewed host operations. They are deliberately outside this
entry and cannot be invoked through its external boundary. Do not wrap those
operations into an untested private sequencer. This tooling supplies no permission
to resume a stopped window, change controller/runtime pins or make another READ.

The complete operator order remains:

1. Select the reviewed source and bounded owner scope; use the existing host
   helpers for custody, usage, start, address and measured boot.
2. Run `prepare-bindings` with that boot, prepare the owner-decision artifact,
   and `create` the fresh window. Preparation is not host qualification.
3. `prepare`, inspect the complete records and grant template, then `advance`
   exactly once for each explicitly released phase. Stop on unexpected output.
4. Discharge withdrawal using the precompiled cleanup package. Collect bounded
   failure metadata only under its existing separate procedure and evidence
   prerequisites; the window does not silently launch a diagnostic action.
5. Use the reviewed host helpers to park, affirm the resulting usage state,
   and release custody only when the required cleanup evidence permits it.

The `pre-reload-inventory` phase is **mutating maintenance**, not a read-only
listing: it durably withdraws the active binding and performs the existing
conditional boot-anchor repair under the retained maintenance lock. Its own
bounded outputs must positively establish withdrawal and a descriptor generation
of at least one before RELOAD can compile. Post-qualification `inventory` still
owns the generation used for publication; the two observations are distinct.

Use a reviewed checkout and its project environment. Run commands with closed
stdin. These examples contain placeholders; they are not a host-ready session.

```bash
python -I -B scripts/ops/claude_read_session.py describe < /dev/null

python -I -B scripts/ops/claude_read_session.py compile \
  --phase PHASE --bindings PRIVATE_BINDINGS_JSON --evidence PRIVATE_EVIDENCE_DIR \
  --out FRESH_PACKAGE_DIR --operator-revision REVIEWED_OPERATOR_REVISION < /dev/null

python -I -B scripts/ops/claude_read_session.py transport \
  --package PACKAGE_DIR --manifest PACKAGE_SHA256 \
  --operator-revision REVIEWED_OPERATOR_REVISION --evidence PRIVATE_EVIDENCE_DIR \
  --captures PRIVATE_CAPTURE_DIR --target OPERATOR_AT_ADDRESS --alias CHECKED_ALIAS \
  --grant PRIVATE_GRANT_JSON --grant-sha256 REVIEWED_GRANT_SHA256 < /dev/null

python -I -B scripts/ops/claude_read_session.py readback \
  --package PACKAGE_DIR --manifest PACKAGE_SHA256 \
  --operator-revision REVIEWED_OPERATOR_REVISION --evidence PRIVATE_EVIDENCE_DIR \
  --captures PRIVATE_CAPTURE_DIR --target OPERATOR_AT_ADDRESS --alias CHECKED_ALIAS \
  --part DECLARED_READBACK_NAME < /dev/null

python -I -B scripts/ops/claude_read_session.py check \
  --package PACKAGE_DIR --manifest PACKAGE_SHA256 \
  --operator-revision REVIEWED_OPERATOR_REVISION --evidence PRIVATE_EVIDENCE_DIR \
  < /dev/null
```

`describe` publishes the content revision, fixed phase names, named manual
checks and permitted readbacks. Bindings contain the controller/launch/D2
source identities, checked helper/checker/drift pins, selected compatible Pro
or Max plan, fresh namespace and private paths, and measured late pins. Keep
the bindings, owner decision, target, grants and captures outside the repository.
Do not place credentials or raw vendor transcripts in any of these inputs.

A phase's command and exact output contract are selected together. Callers
cannot supply an alternative success marker. Collect its declared readbacks
and check the retained result before releasing dependent work. A successful
transport exit means native completion, not permission to skip the remaining
receipt, actual-pin or owner checks. Failed native transport returns nonzero
while retaining its status and bounded captures.

After a phase completes with status 1, `readback` also accepts the parts
`drift-status`, `drift-stdout` and `drift-stderr`, except for `d2-preserve`,
which runs no guard of its own. They read the drift guard's retained capture
below the directory staging created for that phase: `drift`, or
`drift-d2/after-record` for `d2-verify`. The read starts from the guest's own
`$HOME`, as staging did, so no operator-supplied absolute path is involved. A
home that changed between staging and readback is not detected.
The parts are bounded at 256, 4096 and 4096 bytes. The step does not rerun the guard or any
phase command, and it releases nothing: the phase stays refused. Read
`drift-status` first. The guard writes it last and only into a capture it
created, so the two stream parts are refused as `capture-status-not-read` until
it has been retrieved. After a phase that completed with status 0 every part
is refused as `phase-not-refused` before any transport.

Status 1 does not say which step refused. When a later command refused, the
capture shows a passing guard: return code 0, the expected line and an empty
stderr. Attribution rests on host custody, as for every readback: the staged
phase directory must be the one this session created and must stay in place
until collection. The retrieved bytes are private diagnostics. Keep them with
the other captures.

The metadata-only session below has the same step for its own guard.

## Source bytes before host use

Use `reviewed_source.py` from its reviewed tooling revision to materialize the
explicit controller commit into a fresh private source directory. It reads raw
Git blobs, not a checkout or archive, and verifies the complete file inventory.
Run `verify` again before using that source for a host session:

```bash
python -I -S -B scripts/ops/reviewed_source.py export \
  --repository LOCAL_REPOSITORY --commit REVIEWED_CONTROLLER_COMMIT \
  --out FRESH_PRIVATE_SOURCE_DIR < /dev/null

python -I -S -B scripts/ops/reviewed_source.py verify \
  --repository LOCAL_REPOSITORY --commit REVIEWED_CONTROLLER_COMMIT \
  --source PRIVATE_SOURCE_DIR < /dev/null
```

The Claude READ operator revision also binds the qualification law measured from
its own source tree. Select the revision from the verified image. A translated
qualification module or a foreign import refuses before transport.

Keep session evidence, bindings, grants and captures outside that source tree.
Run its Python entries with `-B` so bytecode caches do not change the inventory.
The parent directory still needs the existing private custody checks. The
exporter establishes source bytes, not permission, branch approval, runtime
isolation or host qualification. An interrupted export is not reusable; retain
it and choose a different fresh target.

A Git archive's commit label, or equality to another archive, does not prove
blob-byte equality: ambient Git configuration can convert text. Do not normalize
files to make a qualification revision match. Correct the source image and
compare it with the selected Git blobs; the installed source-law comparator
must remain unchanged. A source correction never resumes a stopped window.

## Local preparation

Use `prepare-bindings` with a trusted installation-only JSON and one fresh
namespace. `describe` lists its exact fields. Installation inputs carry the
independently checked controller, launch, checker and drift identities, operator
home, actor and selected compatible plan. They contain no old session roots,
qualification, generation or authority. The preparer derives R (the fresh
operator evidence workspace), RUN, AUTH, ACQ, QUAL, the idempotency key and
authorization ID. R is never the operator-store directory.

```bash
python -I -B scripts/ops/claude_read_session.py prepare-bindings   --installation PRIVATE_INSTALLATION_JSON --namespace FRESH_NAMESPACE   --out FRESH_BINDINGS_JSON --operator-revision REVIEWED_OPERATOR_REVISION   < /dev/null
```

Omitting `--boot` preserves `UNREVIEWED`; it does not qualify a host or certify
path absence. After measuring the actual boot in the separately approved
session, repeat preparation with the same installation and namespace plus
`--boot MEASURED_BOOT_UUID`, writing a different fresh bindings file. Physical
absence and custody remain the existing host gates. No output is overwritten.

After explicitly checking one completed phase and collecting all its declared
readbacks, derive only that phase's late bindings:

```bash
python -I -B scripts/ops/claude_read_session.py prepare-late   --phase COMPLETED_PHASE --bindings PRIVATE_BINDINGS_JSON   --evidence PRIVATE_EVIDENCE_DIR --out FRESH_BINDINGS_JSON   --operator-revision REVIEWED_OPERATOR_REVISION < /dev/null
```

Supported phases are `qualify-check`, `inventory`, `publish`, `mint` and
`candidate-pins`. Qualification uses `checker.stdout`, never a phase-success
marker; generation comes from the checked inventory. Later digests bind the
canonical retained seal and candidate. The `candidate-pins` action additionally
requires `--owner-approval PRIVATE_EVIDENCE_DIR/owner-approval.json` and
`--owner-approval-sha256 INDEPENDENTLY_APPROVED_SHA256`. Supply the existing
explicit decision artifact; preparation never writes one or treats a freshly
computed file digest as owner approval. Phase grants remain separate inputs.

Before activation, prepare withdrawal at its canonical location:

```bash
python -I -B scripts/ops/claude_read_session.py prepare-cleanup   --bindings PRIVATE_BINDINGS_JSON --evidence PRIVATE_EVIDENCE_DIR   --operator-revision REVIEWED_OPERATOR_REVISION < /dev/null
```

This builds only `PRIVATE_EVIDENCE_DIR/cleanup-package`. Each preparation action
is local and returns without transport, choosing a successor, granting work or
changing the installed controller. Local operator and metadata source digests
change with this tooling; installed controller identity remains independent.
Retain both accurately instead of claiming a new local tree equals an older
installed tree. Prior phase receipts retain their original operator revision and cannot satisfy
a new revision's phase gates. Do not resume across revisions or relabel old receipts.

## Execution and recovery

The source references the existing repository procedure fences through
`m8_procedure_package`; it introduces no second runbook language. Current
source and actual fresh facts must match the separately approved session.
Never add a remote-command wrapper after freezing that source. A missing step
is an offline tooling defect, not permission to invent a command during a run.

Prepare the generation-bound `withdraw-after` package before activation.
Activation retains its may-have-completed duty before possible dispatch. Every
later abort carries that duty, including failures before mint or READ. Unknown
remote outcome or lock ownership requires the reviewed recovery disposition;
absence of a file is not proof of withdrawal. Preserve the interrupted prefix,
never replace a journal/key/attempt or retry to obtain a passing result.

## Evidence boundaries

Portable tests cover actual isolated entry, immutable packages and grants,
phase-specific receipt contracts, transport failure propagation and refusal
paths. They do not establish execution of the complete generated Bash chain.

`test_claude_read_linux_rehearsal.py` executes that chain in the disposable
foundation fixture, using actual generated scripts, real controller/store/lane
commands and the existing compiled harmless protocol peer. Actual outputs and
readbacks feed subsequent checks. SSH/SCP are replaced at their process
boundary by local execution/copy; the host drift baseline is a measured
test-scoped platform double. This is not an SSH-network, private-host drift,
vendor-conformance or subscription-availability proof. The Linux cases count
only when the required hosted step actually executes them.

Live use retains its separate custody, host, qualification, exact authorization,
one-attempt budget, cleanup and owner-decision requirements. The runtime remains
unavailable merely because the operator tests pass.

## Source review after activation

Use an LF operator checkout, one custodian, a pinned SSH host alias and
a dedicated Claude store reservation through withdrawal. Under the selected
deployment scope, verify the controller and immediately measure the installed
tree with the same inventory used by `RemoteWindow`. Recheck the launch set.
Before activation, provision one absent guest directory under /srv using
the reviewed root step, with a fresh suffix of one to four lowercase letters
or digits. For example, under a trusted /srv on the checked boot, stop on
any failure and never reuse a directory.

```bash
set -eu
sudo -n mkdir -m 0700 /srv/csr589
sudo -n chgrp m8-service /srv/csr589
sudo -n chmod 0750 /srv/csr589
sudo -n install -d -o m8-service -g m8-service -m 0700 /srv/csr589/p
```

Run the checked READ phases through activation. Reserve the next phase
exclusively for source review. Use the record issued separately under ADR
0030 and the independently selected SHA-256 of the canonical
`dispatch_pin` inputs (controller commit, installed digest, guest root,
boot, generation and record digest). The record stays in the one permanent
operator custody directory. Keep all paths absolute and captures fresh.

Before boot, run the pre-start check through the same wrapper and interpreter
that will start the entry:

```bash
"$PYTHON" -I -B "$OPERATOR_CHECKOUT/scripts/ops/source_review_entry.py" --check-only \
  --repository "$PUBLISHED_REPO" --record-path "$RECORD" \
  --record-sha256 "$RECORD_SHA" --captures "$PRIVATE_CAPTURES"
```

The check contacts no guest, claims nothing and writes no file. The wrapper still
writes its three receipts in its own folder. It judges line endings, the private
folders, empty captures, the repository path, the record, its standing and the
subject derived from the repository. It also refuses an approval that ends before
a permit could be made. That is a floor: the approval must outlast your whole
window. Add `--work "$READ_WORK"` once that window exists. It refuses the guest
root, installed digest and dispatch digest, because it cannot judge them. A pass
reserves nothing.

```bash
"$PYTHON" -I -B "$OPERATOR_CHECKOUT/scripts/ops/source_review_entry.py" \
  --work "$READ_WORK" --repository "$PUBLISHED_REPO" \
  --record-path "$RECORD" --record-sha256 "$RECORD_SHA" \
  --captures "$PRIVATE_CAPTURES" --root "$GUEST_ROOT" \
  --installation "$INSTALLED_DIGEST" --dispatch-sha256 "$DISPATCH_SHA"
```

The entry repeats the same check first. `source-review-refused-before-source-claim`
with one reason means that this run claimed nothing. The activated store still
needs its withdrawal. A wrapper built on `capture()` needs the absolute script
path and its own folder, not `$PRIVATE_CAPTURES`. Both mistakes are refused
before the claim.

The source claim consumes the fixture position. No fixture turn follows.
Keep delivery.json and all captures private. 600 seconds is the limit of the `run`
command alone. The entry's 15 guest commands have limits that add up to 2,490
seconds, 930 of them its own cleanup. Give an outer capture at least 3,000 seconds.
An outer timeout kills the entry before its cleanup: treat it as operator loss
with a permit possibly placed.

After operator loss, first make sure that the entry process is dead. Then run the
separate cleanup with fresh, empty captures (up to 930 seconds with a placed permit):

```bash
"$PYTHON" -I -B "$OPERATOR_CHECKOUT/scripts/ops/source_review_entry.py" --cleanup \
  --work "$READ_WORK" --captures "$FRESH_CAPTURES"
```

It reads every other input from the source claim and the lost captures, so keep
both, and use the checkout that made the claim. It removes the permit, closes the
guest window and withdraws the store. It never dispatches. A guest turn that still
runs keeps the window open: the store is withdrawn, but the command refuses. Run it
again with new captures after that turn ends.

Use the precompiled withdrawal backstop (up to 2,250 seconds) only if cleanup cannot
withdraw the store, because cleanup refuses after it. The backstop alone does not
remove a permit or close the guest window. These numbers are sums of command limits,
not a guarantee.

`{"cleaned_up":true,...}` proves the permit absent, the window closed and the store
withdrawn. `"dispatch_unresolved":true` means that a permit was placed, so a turn may
have run. Without that proof the stop is uncertain. When time runs out, park and
verify idle anyway, but keep the custody, report it as uncertain and reuse nothing.
The same is true while `active` remains in the custody folder. Never race cleanup
against an active operator. No retry or implied issuance.

## Retained READ evidence

`read_attempt_evidence.py` is a standalone standard-library reader for the two
fixed artifacts `read-attempt.json` and `read.sqlite` in a private run directory.
It runs as `m8-service`, never root, using previously checked authorization and
run identities:

```bash
/usr/bin/python3 -I -S -B read_attempt_evidence.py \
  --run-root PRIVATE_RUN_ROOT --authorization-id CHECKED_AUTHORIZATION_ID \
  --run-id CHECKED_RUN_ID --max-epoch 1 < /dev/null
```

This interface example is not a host-ready command package. Any later host
collection needs a separately reviewed source-hash-bound transport and fresh
custody/boot checks. It grants no installation, acquisition, retry or model-call
authority. It does not extend an expired READ authorization.

The reader checks private ownership, modes, stable file identities and bounded
sizes. The root must be service-owned `0700`. Attempt records require `0600`;
SQLite files may add read bits inside that private directory, while non-owner
write, execute and special bits still refuse. The reader does not chmod evidence.
SQLite opens in read-only/query-only mode without a journal constructor,
migration, recovery or checkpoint. SQLite read locks may touch its guarded shared
memory; this is not a zero-filesystem-write claim. The attempt and journal are
separate observations, not an atomic snapshot or journal-integrity attestation.

Output contains only a closed bounded vocabulary, never raw exception text,
model output, relay destinations, credentials, identities or private paths.
Contextual refusals retain fixed family, receive-phase and predicate labels
plus terminal-result acceptance separately from callback counts. Historical
flat refusals stay readable. Up to 64 contextual events fit the shared 32 KiB
metadata capture/validation bound; no arbitrary vendor subtype is exposed.
Missing and incomplete facts remain null/partial. A valid record means that its
observed shape and identity passed these checks, not that a run succeeded. Only
an affirmative retained `not dispatched` outcome rules out dispatch; an intent
or missing record cannot establish vendor request count or billing. Callback
settlement counts are distinct from optional worker observations.

Exit 1 can accompany structured invalid evidence: retain and inspect that JSON.
Do not discard it or treat absent diagnostics as a passing observation. The
Linux generated-chain test exercises this reader against the actual fake READ
artifacts; portable tests exercise missing, refusing and bounded publication paths.

## Metadata-only session

`read_metadata_session.py` compiles, transports or checks one fixed collection,
and reads back a refused collection's drift capture.
It shares the READ entry's existing private staging, SSH/SCP arguments and
closed-stdin capture boundary. There is no successor, retry, VM operation,
installation, store acquisition, login or vendor/model execution.

```bash
python -I -B scripts/ops/read_metadata_session.py describe < /dev/null

python -I -B scripts/ops/read_metadata_session.py compile \
  --request PRIVATE_REQUEST_JSON --history PRIVATE_HISTORY_DIR \
  --out FRESH_PACKAGE_DIR --revision REVIEWED_SOURCE_REVISION < /dev/null

python -I -B scripts/ops/read_metadata_session.py transport \
  --package PACKAGE_DIR --manifest PACKAGE_SHA256 \
  --history PRIVATE_HISTORY_DIR --captures FRESH_PRIVATE_CAPTURE_DIR \
  --revision REVIEWED_SOURCE_REVISION < /dev/null

python -I -B scripts/ops/read_metadata_session.py check \
  --package PACKAGE_DIR --manifest PACKAGE_SHA256 \
  --history PRIVATE_HISTORY_DIR --captures PRIVATE_CAPTURE_DIR \
  --revision REVIEWED_SOURCE_REVISION < /dev/null

python -I -B scripts/ops/read_metadata_session.py readback \
  --package PACKAGE_DIR --manifest PACKAGE_SHA256 \
  --history PRIVATE_HISTORY_DIR --captures PRIVATE_CAPTURE_DIR \
  --revision REVIEWED_SOURCE_REVISION --part drift-status < /dev/null
```

`readback` applies only after `transport` completed with status 1. It accepts
`drift-status`, then `drift-stdout` and `drift-stderr`, under the rules and
bounds of the READ entry's refusal readback above, and retains each as
`metadata.refusal.PART` in the same capture directory, only after the read
passed its checks. It reruns nothing. A status 1 from an invalid observation shows a passing guard.

The private history contains exact `read-context.json`, `bindings.json` and
`authorization-candidate.json` bytes. The request binds their hashes and checks
the original boot, controller, run directory, authorization and derived run ID.
These are historical lookup identities. Expiry and model grants are not reused
as present authority. The independent `fresh` context binds the observed boot,
SSH target/alias, fresh namespace and previously owner-approved drift inputs.
Custody and address discovery remain measured operator prerequisites; no JSON
boolean manufactures approval.

The generated command checks the current boot and reuses the reviewed G1 drift
guard, separating its exact marker from collector JSON. It invokes only the
fixed reader as `m8-service` with isolated system Python and closed stdin. Source
travels as a safely quoted `-c` argument: service access to the operator's private
staging directory is not widened. This standalone inspection does not run or
qualify the installed controller. Drift retains its declared coverage limits.

`check` validates the package, request, capture context, actual process completion
and closed bounded observation. A completed reader exit1 retains invalid/partial
facts and returns `collection_checked: false`; timeout, SSH failure or absent
output cannot pass. `collection_checked: true` confirms the inspection and
projection checks only. Missing or partial records remain unknown and cannot
authorize another attempt or establish model execution, request count or billing.

Keep all requests, history, packages, custody observations and captures private.
Use a Git-byte-exact source image and explicitly select its measured revision;
Windows checkout line endings are not interchangeable with reviewed Git bytes.
Live use requires the bounded owner-selected window and fresh custody/boot/drift
checks. Unexpected output stops collection; retain the prefix and park without
retry. This metadata window carries no model-call authority.


## Completed qualification refusal and custody

`m9_qualification_boundary.py` permits one read-only withdrawal observation
following an affirmatively completed qualification phase exit in `1..127`,
only before any store phase was entered. The exit does not establish that
native work joined. The existing `_WITHDRAWN` reader must acquire the actual
store lock and read the existing withdrawal record at the selected generation
floor; a missing record or unavailable lock refuses. Its eligibility is consumed
before that single observation. No mutating cleanup command runs on this path.

Only that affirmative withdrawal and the existing clean stop plus independent
Off observation permit custody release. Qualification remains unproved, its
uncertainty remains recorded, and no pin challenge, READ or retry follows.
Timeouts, transport failures (including SSH exit 255), signal-style exits,
malformed completion, any entered store phase, a failed withdrawal observation
or an unproved Off state retain custody. This operator correction is not an
installation and cannot reconcile a historical retained marker retrospectively.

Selections still require independent review of the actual phase commands and
fresh custody/boot checks. A completed shell exit alone cannot prove remote
process quiescence. The physical locked withdrawal observation is load-bearing;
this path does not grant another operation or another attempt. Explicit frozen
stop/recovery rules and bounded owner scope continue to apply.


## Structural advice input versions

Current advice preparation uses the V2 structural summary under
[ADR 0027](../../docs/adr/0027-bounded-structural-change-facts.md). It adds
aligned kinds/changed-part lists and an exact whole-module AST-change bit
without transmitting source or repeating authored identifiers in the added
metadata. The instruction budget stays 8,192 UTF-8 bytes, including framing;
an oversized instruction gets a named refusal before a packet is published.

Use reviewed input, qualification and reply tooling that matches the selected
controller's V2 source and route pins; operator and controller revisions may
differ. The input producer checks its imported source bytes against the selected
Git blobs, so preserve those exact bytes, including line endings. The V2
guard/component/graph pins differ from V1, so a V1 standing record cannot admit V2. Old
packets and retained replies stay with their original pinned tooling; no
automatic migration or fallback is performed. Credential-free V2 proof grants
no installation, standing-record issuance, live qualification or model dispatch.

## Return a finished change-review advice reply

After the native window ends, its run owner invokes the read-only collector:

```text
python -I -B scripts/ops/change_review_reply.py --work PRIVATE_CUSTODY --record WINDOW_RECORD --packet OPERATOR_PACKET
```

`WINDOW_RECORD` is the nonce directory returned by the supervisor, directly
under the private custody root. `OPERATOR_PACKET` is the run owner's own
`change_review_input.py` output, not files supplied by the requester. The
collector derives its fixed capture paths from the bounded challenge; it accepts
no caller-supplied evidence digest or capture path. The custody's existing
private-directory checks apply to every directory read.

Stdout is one JSON reply. `delivered` includes the whole bounded advice and
metering exactly as recorded, after reproducing the accepted evidence digest
and checking terminal, clean, release-eligible disposition. `not-delivered`
preserves another finished window's disposition, including a refusal before a
challenge was written. Unproved records, evidence or packet binding produce a
named `refused` response and exit 1. Send the JSON privately to the authenticated
requester; public records carry digests and lengths only. This command writes
nothing and performs no SSH, replay, model call or authority change.

Private JSON passed to the strict preparation builder must be UTF-8/LF bytes;
use `write_bytes` rather than default Windows text newline translation. Exercise
the actual serialization and unchanged builder entry offline before starting
the VM. A local preparation refusal does not grant a retry of a stopped window.

## Report a batch's recorded usage

`change_review_batch_report.py` accepts one to 32 repeated
`--window WORK RECORD PACKET` triplets, with the same private paths as the
single-window collector above. Each input passes that collector again; the
report reads no journal directly and stores no second accounting ledger.
The default JSON includes each window's accounting cut. Add `--format text`
for a summary of duplicates, coverage, recorded attempts and known tokens
by source. Both formats omit advice, private paths and detail URIs.

A repeated canonical custody/record pair counts once. Across directories,
the same window nonce and accepted-read digest identify a copied delivery.
Both kinds of duplicate must reproduce identical reply and packet bytes or
the report refuses. Undelivered windows use only the canonical path pair.
Independent windows count separately even when they share a RunId.

`recorded_attempt_count` counts retained native attempts, not backend requests.
Token values are known subtotals grouped by their original measurement source;
Codex fresh-thread and Claude main-loop measurements are not combined into one
unqualified total. Unknown axes stay null, while an observed zero stays zero.
Coverage counts distinguish supported observations, unmeasured and legacy
results, and windows whose reply was not delivered. Missing observations never
establish zero usage or zero cost.

Per-window metering values retain the producer's money and coverage fields.
The current contract supplies no monetary amount; aggregate estimate and charge
remain null/unknown. Elapsed time is also null/unavailable because the retained
run-result metering has no timing field. Backend request count remains unknown.
No price lookup, subscription-balance query, spending cap or model call is part
of this report. Keep its usage data private unless deliberately sharing a
bounded summary.
