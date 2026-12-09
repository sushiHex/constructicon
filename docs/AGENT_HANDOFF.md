# Agent handoff

Durable rules live in [`AGENTS.md`](../AGENTS.md) and
[`INVARIANTS.md`](INVARIANTS.md). Per-slice evidence lives in the living
implementation records under [`plans/handoffs/`](plans/handoffs/). Current work,
ownership and acceptance live in
[GitHub Issues](https://github.com/sushiHex/constructicon/issues), and
[`WORK_TRACKING.md`](WORK_TRACKING.md) governs how a paused slice hands over —
in an issue comment, not here. Query the issues before resuming.

**This document is context, not a parallel task ledger.** It carries what
outlives a single issue: what a slice actually established, what it deliberately
did not, and which reported facts turned out to be wrong. An entry is added when
a slice merges, newest first; prepare it in the delivery PR rather than opening
a second PR just to record the merge. Nothing here authorizes work.

---

## Local evidence for behavioral checks (#549)

In the [fixed offline comparison](https://github.com/sushiHex/constructicon/issues/549),
two independent Codex readers used the same V2 instructions at `6944f41`.
One also inspected a local zero-context diff capped at 4 KiB per file.
The summary alone yielded 0/2 distinguishing behavioral checks and three
follow-up questions. With the diff, both checks reproduced. The reader
flagged one need for surrounding context to locate the failure output.
Neither reader claimed a behavior change on the documentation control.

Repeat with each commit against its first parent. Use the existing
`scripts.ops.change_review_input.prepare` producer and the
[local comparison](CHANGE_REVIEW.md#check-a-behavioral-claim-locally).
Score a concrete input and correct before/after observation together.

- `15e87ef` · `src/constructicon/core/effect.py`. Validate a CheckResult
  with name "n", empty detail, elapsed_s 0 and string "false" for ok.
  Status went from passed to failed with ok false. Boolean true passed both.
- `f68019c` · `src/constructicon/_verify.py`. The module docstring changed.
  Four stubbed child successes or a final exit 7 gave identical outcomes
  across revisions for each input.
- `f40a056` · Same file. A final pytest exit 7 added `(returncode=7)` to
  the failure summary. Both revisions exited 1. Four successes still passed.

This measures test planning on known fixes with one response per arm per
case. It establishes neither unseen defect detection nor native model quality.
The diff stays with the local reviewer under ADR 0027.

## Review coverage and advice baseline (#547)

The [batch guide](CHANGE_REVIEW.md#inventory-changed-python-paths) separates
source exclusions, workflow progress and observation limits. On #524 and
#526, four of seven changed Python path occurrences completed with scripted
advice. The test file exceeded the byte limit in both comparisons and the
new inventory module lacked a before revision. Both runs replayed.

For a repeatable quality check, compare each suggestion with both pinned
revisions and the tests already present. Credit a new defect only with a
reproduction. Keep supported questions, checks that distinguish revisions,
checks that pass on both, false premises and unavailable evidence separate.

- [#473](https://github.com/sushiHex/constructicon/issues/473#issuecomment-7355942088)
  and [#483](https://github.com/sushiHex/constructicon/issues/483#issuecomment-7366390702)
  missed the actual V2 contracts. The latter met all five requested format
  elements. The closeouts omit the exact assertions.
- [#484](https://github.com/sushiHex/constructicon/issues/484#issuecomment-7366741332)
  distinguished the new persistence helper. The invalid option exited 2 on
  both revisions and the seal returned a dictionary despite a boolean premise.
- [#489](https://github.com/sushiHex/constructicon/issues/489#issuecomment-7370858064)
  asked for missing caller evidence but omitted the expected docstring check.

These four live closeouts credit no new defect. The cases used different
criteria. The later #507 framing comparison was offline.

## Owner decisions of 2026-12-08: what is parked, frozen and dormant

Five questions were open. An alternating review between Claude and Astra
reduced them, and the owner accepted the result. Each is also on its issue.

- **The next M9 comparison exam (#535) is parked.** A second identifier in the
  observation still leaves the correct ID under the key both arms fill. The
  exam is reopened only when the owner names a diagnostic task where citing the
  wrong ID matters and the result would change whether the citation sentence
  is kept. #535 is closed as not planned and records the conditions.
- **The Codex file freeze is scoped (#438).** #476 is a one-change exception:
  the ADR index already records the owner's acceptance of ADR 0028 on
  2026-12-02. `codex.py` and `codex_protocol.py` stay frozen. A later edit to
  either needs explicit owner approval naming the file and the change; a scoped
  comment or an accepted ADR is enough. Routine pin updates write the
  acquisition workflow and `codex_lane.py`, which are outside the freeze. This
  answers the question the entry "The revision-unit record's open questions
  are decided" left unrecorded.
- **Live comparisons get no new authorization rule.** The operator procedure in
  `scripts/ops/README.md` already has the owner select the installed host's
  exact selection digest and accept the exposure before placement, per window,
  with no standing approval and no retries.
- **Pay-per-token routes stay unselected.** #47 and #39 remain open and parked.
  Reopening needs a named need and an explicit billing choice; provider,
  authentication and gateway qualification would still be required.
- **The stale lanes are deliberately dormant:** the maintenance application,
  N5 Codex WRITE, Claude READ and Claude WRITE, as listed in the next entry. A
  lane is requalified only when named work needs it.

A live window requires a real user task with an observable acceptance
condition. The next review needs a named change and a reviewer who needs advice.

## Historical batch delivery correction (#545)

The December 8 handoff overlooked three recorded live Codex deliveries.
The closeouts for [#473](https://github.com/sushiHex/constructicon/issues/473),
[#483](https://github.com/sushiHex/constructicon/issues/483) and
[#484](https://github.com/sushiHex/constructicon/issues/484) identify accepted
READs. On December 9, the [batch status command](CHANGE_REVIEW.md#read-batch-status-with-one-retained-handback)
matched each retained report to its member, request, reply detail and committed
command on journal copies. Each replay preserved the reply message identity.
The report checksums were computed during reconciliation. They establish
which bytes were checked today. The original closeouts supply the live
provenance. The journal alone cannot establish native origin.

## Lane status at `8b006bb`: what the last live runs qualified

Read from the written record and `git log` only, on 2026-12-07. No host was
contacted, so what is installed now is not established here. Corrects and
replaces the inventory comment on #438.

| Lane | Last recorded live run | Changed since in the paths its identities hash | State |
| --- | --- | --- | --- |
| Codex READ | Generation 35, controller `2f40402`, 2026-12-05 (#515) | Nothing under `src/` | Current |
| M9 comparison | Generation 35, the same window | Nothing under `src/`; operator tooling changed in #517, #531, #537 and #539 | Source current; any package is rebuilt at the current tooling revision |
| Codex host and store qualification | Startup at `a9ea4c8` for client 0.172.0 (#481), no model turn | Nothing in the store or Codex files | Current, per the record |
| Maintenance application (Codex) | Generation 19, `cf7042f`, 2026-11-14, accepted (#77) | #428, #435, #476, #490 and others | Stale |
| N5 Codex WRITE | Generation 8, `59de73b`, 2026-10-13 UTC (#78) | #427, #435, #441, #474, #476 and others | Stale |
| Claude READ | Generation 13, `196d220`, 2026-10-31 | #377, #435; the controller was replaced several times since | Stale |
| Claude WRITE | Generation 15, `fabd271`, 2026-11-03 | The same | Stale |

Generations 20 to 34 were Codex READs or qualification-only windows:
20 to 22 at `6bd6d57`, 24 to 27 at `01fbad1`, 28 to 30 at `6f4a062`, 34 at
`6470076`. The record does not state the controller for generations 23, 31, 32
and 33. Generation number 13 appears twice, for the Claude READ above and for
a Codex M9 qualification on 2026-11-07 with no model turn; the record does not
say whether counters are per store.

What a next window would need, read from the record's own rules. This is not a
plan and authorizes nothing.

- Every window re-observes custody, boot, drift and installed identities. A
  later boot inherits nothing.
- A Codex READ or M9 comparison can stay on `2f40402`. It needs a fresh
  same-boot qualification, a package built at the current tooling revision and
  new one-run permits. M9 packages have no repository revision function; each
  is identified by the digest of its manifest.
- A maintenance application or N5 WRITE needs a new generation and a rebuilt
  package, because the application revision moved.
- Claude READ or WRITE needs a controller replacement and a fresh authenticated
  Claude qualification on a fresh boot, READ before WRITE. #481 records that
  replacing the controller invalidated the earlier Claude qualification.

Offline evidence at `8b006bb`: the M9 operator and comparison tests, including
the portable preflight through the real package constructor, gave 160 passed
on Windows. That shows the tooling changes since generation 35 did not break
the offline path. It is not a package rebuild; that step needs private inputs.

Since #540, `tests/test_claude_read_linux_rehearsal.py` also runs the frozen
guard and then the real reader on the guard's own capture (#542). Only the
drift tool is synthetic there.

## The revision-unit record's open questions are decided (#438)

The status line of `docs/designs/REVISION_UNITS.md` said three questions
remained open. They were decided on 2026-11-22: the S3-4 exception for F2 and
F4 is withheld, a store-law source change requires a fresh authenticated
startup, and a launcher split joins a later requalification. The status line
now says so and links the decision. The accepted body is unchanged, so its
closing paragraph and the older handoff section "Revision-unit coverage is
recorded as a proposal" still read as written at the time.

The issue body's ordering is also out of date: the exporter (#440, #441), the
run permit (#435) and the refusal code (#428, #435) merged without revision
units. No extraction, pin narrowing or freeze exception exists. #438 stays
open only for a scoped implementation proposal, if one is wanted.

One question is unrecorded. The 2026-11-22 decision keeps `codex.py` and
`codex_protocol.py` frozen, and the vendor pin change #476 edited both on
2026-12-02. No record says whether #476 was an exception or the freeze ended
when #78 closed. It is with the owner on #438.

## The real guest reader runs on the refusal readback paths in Linux CI

The two #532 entries below record that the guest-side protected reader was
substituted in their tests. `tests/test_claude_read_linux_rehearsal.py` now
runs the exact remote program of a refusal readback as the operator user on
Linux: the boot test, `staged_read_command`, a real shell expanding `$HOME`
and `$PWD`, and the real reader. Only the SSH hop is absent.

For both capture locations it retrieves the three leaves byte for byte, and it
is refused for a group-readable leaf, a hard-linked leaf, a symlinked leaf, an
oversized leaf, an absent leaf, a group-writable capture directory, a staged
directory replaced by a symlink, and a home reached through a symlink. The
capture is laid out by the test with the modes the frozen guard produces; the
guard itself is not run here. It is skipped off Linux, and fails rather than
skips in the rehearsal lane if the runner's home is not acceptable custody.

## Every operator drift guard's refusal capture can be read back (#532)

This completes #532. The step from #537 now also covers `d2-verify`, whose
guard captures at `drift-d2/after-record`, and the metadata-only session, which
gains a `readback` action for its own guard. `d2-preserve` runs no guard of its
own and declares nothing. A test checks the declared capture against the
generated script's own `DRIFT_CAPTURE` assignment for the phases its fixture
can compile, including both D2 phases. Ten later phases need receipts the
fixture lacks; they were checked by reading `_scripts`, which gives each one
guard at `$PWD/drift`.

Both sessions now build the read with one command,
`claude_read_commands.staged_read_command`. It changes into `$HOME/NAME`, the
directory staging created, and reads `$PWD/CAPTURE/LEAF` with the existing
protected reader. No operator-supplied absolute path is involved, so these
parts no longer depend on the bindings naming the home staging used, the limit
recorded below for #537. Both steps trust the guest's `$HOME`: a home changed
between them is not detected. The older report readbacks are unchanged.

Still true: status 1 does not say which step refused, and the guest-side
reader is substituted in the tests. The guard writes its status even when a
stream could not be drained, so a readable status shows the capture is the
guard's own, not that its streams are complete. The window does not collect these parts.

## A refused Claude READ phase's drift capture can be read back (#532)

An inventory at `be556de` found most of #532 already held: after a completed
exit 1, `readback` already fetches a verifier's report. The gap was the drift
guard's own retained capture, which no step could read.

`readback` now accepts `drift-status`, `drift-stdout` and `drift-stderr` after
a phase completes with status 1, for every phase but `d2-preserve` and
`d2-verify`. It uses the existing fixed argv and protected reader, bounded at
256, 4096 and 4096 bytes. It reruns nothing and releases nothing. Two refusals
are named: `phase-not-refused` for a phase that completed with status 0, before
any transport, and `capture-status-not-read` for a stream part asked before
the status. The guard writes its status last and only into a capture it
created, so a stream leaf without it says nothing about this invocation.

Status 1 does not say which step refused. A capture from a phase that a later
command refused shows a passing guard. Attribution rests on host custody, as
for the existing report readbacks: staging and readback do not compare the
remote home each derives.

The test runs the real generated phase and the frozen guard against a
synthetic drift tool. The guest-side protected reader is substituted there;
its checks on these paths were reviewed by inspection only. Not covered: the
standalone metadata diagnostic's guard and `d2-verify`'s guard at
`drift-d2/after-record`. #532 stays open for those. The window does not
collect these parts.

## The M9 comparison tie had no headroom; two design proposals were delivered (#535)

The generation-35 comparison (#515) tied 4 of 4. That is a valid
pre-registered null, not a scorer defect. Both arms receive the same format
instruction, which names the `evidence_id` key, and the same case object,
which supplies the correct ID under that key. The candidate's one added
sentence asks for what copying already produces. Why the baseline cited is
not established by four pairs.

An earlier report in this session said the scorer graded the baseline on a
field it was never asked for. That was wrong: the shared format asks both
arms for the key and permits null.

#535 proposes the next exam with no code change: every case's observation
mentions a second plausible identifier, so "the supplied evidence ID" selects
between two. It needs the owner's decision, an independent curator and a new
authorization. An improvement is credited to the citation instruction only
when the baseline's failures are evidence-ID failures.

`docs/designs/RUN_PERMIT.md` and `docs/designs/REFUSAL_CODE.md` still said
"not accepted" although #428 and #435 implemented them in November. Their
status lines now say so. The provider-slot merge in RUN_PERMIT stays deferred.

## M9 placement joins on exit and stdout, not stderr (#189)

The root `place-run` step removes the eight permits once the service
`run-placed` entry exits 0 or 2 with its exact join line. It discards the
child's stderr, and that is deliberate. The join only has to prove that the
service exited after joining its dispatch. Permit removal is the step that
closes authority, so refusing it because of a diagnostic would leave a
completed window's permits in place. A diagnostic can come from outside the
service. The review cited sudo 1.9.15p5 source in which `sudo` warns on
stderr and still returns the command's status. That was not reproduced here.
Inside the service, `RunHost` reports some failures through the asyncio
exception handler, whose default writes to stderr (`api/run_host.py`,
`_report_failure`).

An attempt at this boundary made a non-empty stderr a lost join. Independent
review rejected it for that reason, and it was reverted before merge.

The new test runs the real `run-placed` `main` as a separate process under the
real `place-run` consumer. Substituted: the platform, the installed path, the
service account, the launch-intent read and the supervised dispatch. Not
exercised: sudo, `env -i` and the installed `-S` interpreter. Cases:
- Clean and stopped runs join with exit 0 and 2. The wire format is spelled
  out in the test rather than taken from `_joined`.
- A zero-exit run that emits a warning also joins and closes.
- A refused run exits 1 with the refusal record and keeps its permits.

Two gaps remain, recorded rather than fixed:
- Service diagnostics are not retained anywhere.
- A lost join reports only `M9_COMPARISON_WINDOW_UNPROVED`.

If either matters, the fix is to retain a bounded diagnostic record in custody
or to give the refusal a closed reason. It is not to veto closure.

## Staging preflight refusals name their reason (#189)

The shared guest staging preflight still evaluates its checks in the original
order and stays silent on success. When it refuses, it prints one line that
names its destination and the first failed check: operator-is-root,
home-not-canonical, home-not-owned, home-or-ancestor-unsafe or
destination-exists. The operator code accepts that line only with exit 1,
empty stderr and the expected destination. Anything else, including a
timeout, an ssh failure, a failed boot guard, an exception or other output,
reads as `unknown`. Claude READ, its window and the metadata session print
`staging-preflight-refused <reason>`. M9 qualification and M9 READ record the
same reason in the window result. No caller requests mkdir or copy after a
refusal.

Linux CI runs the emitted string unchanged under `/bin/sh` for a clean home
and five refusals. Three refusals each fail one named check. One fails two
checks and reports the earlier one. One raises an exception and reads as
`unknown`. The same cases also run through the isolated Claude READ entry.
Root and wrong-owner homes cannot be observed by a non-root runner; they are
covered by the parser and mutants only. Oversized stderr and an M9 deadline
still refuse generically before classification. The 2026-10-26 host refusal
was not reproduced, so its cause remains unknown.

## Claude launch verification readback diagnostics (#189)

The generated launch verification rehearsal exercises a local child that
returns the expected metadata and exits zero. A clean readback publishes the
verification receipt. A synthetic stderr warning leaves all three captures
intact and refuses before publishing the readback evidence. This establishes
the operator's readback guard with a substituted transport. The private host's
diagnostics remain unmeasured.

## Local changed Python path inventory (#525)

The [inventory command](CHANGE_REVIEW.md#inventory-changed-python-paths)
reports additions, deletions and two-sided changes from two pinned commits.
Each side distinguishes absence, empty bytes, parsed source, parser or decoder
failure, and source skipped for mode or size. A rename is two path-local
observations. The report establishes static definition-name evidence and
does not follow imports or exercise runtime behavior. Existing durable
batch submission still requires two ordinary committed source files.

## Supervised M9 comparison (#513)

[ADR 0029](adr/0029-supervise-enumerated-diagnostic-reads.md) records the
fixed comparison consumer and its eight individually selected permits. Its
scope covers implementation and credential-free verification. The live
decision requires actual installation, qualification and a spending selection.

## M9 comparison READ preflight (#511)

The [operator preflight](m9-offline-comparison.md) binds a frozen private exam
to eight ordered task digests. The two arm graph hashes identify treatments.
Each case and arm needs its own admitted execution manifest and one-run permit.
The fixed selector and advice commands do not place those permits for this
comparison. Historical qualification and synthetic scores do not establish
live availability or model quality.

## Offline M9 paired comparison (#509)

The [offline command](m9-offline-comparison.md) runs four synthetic paired
cases, binds scripted answers to delivered tasks, and reconstructs the verdict
from retained evidence in a fresh process. Reports preserve uncertain or
incomplete attempts. The verdict establishes behavior of the rehearsal protocol
and scorer. Model quality and independent exam provenance require separate
evidence.

## Fixed startup HTTP workers for the durable Pi peer (#497)

The pinned local server starts two fixed HTTP workers and two inference threads.
Upstream otherwise sizes the fixed HTTP pool from host CPUs independently of
the inference setting. Its HTTP pool can still create dynamic workers under
request load. This local profile uses one model slot, polls readiness before
starting the worker and exposes the peer only to that worker.

The pinned server reproduced SIGABRT under deliberately reduced process/thread
headroom offline. Reducing the fixed HTTP pool from five workers to two allowed
startup under the same pressure. The historical hosted runner's limits and
abort cause are unknown. The manual receipt retains a fixed diagnostic when the
owned pre-readiness SIGABRT matches the observed two-line C++ resource error.
The receipt contains no raw stderr. The READ instruction and acceptance
predicates are unchanged. This offline evidence does not establish hosted READ.

## Literal arguments in the durable Pi READ diagnostic (#497)

The workspace READ diagnostic now supplies the read tool's exact JSON arguments,
with the path serialized from the submitted filename. The offline durable lane
checks the instruction at the Pi RPC boundary alongside the correlated tool
result and journal checkpoint. The hosted route and its acceptance predicates
are unchanged. Model behavior under the new instruction requires a hosted run.

## Durable Pi READ receipt diagnosis (#497)

The first hosted durable READ saved a successful checkpoint, but the compound
read check and exact answer check failed. An offline non-root read through the
production snapshot and launcher arguments read the exact fixture bytes from
the worker's workspace on WSL Ubuntu 24.04. That probe did not use the hosted
AppArmor transition, Pi binary or model peer. The direct and durable fixture
lanes send the same user instruction and use the same launcher working directory.

The manual durable receipt now distinguishes the observed path form, exact
arguments, correlated result, text shape and exact result content. It records
the decoder answer check and checkpoint presence separately from the durable
answer check. The added fields publish only fixed labels, booleans or null.
Offline tests distinguish path and argument changes from content mismatches.
The hosted acceptance predicates are unchanged. The first receipt does not
identify the offending argument or content, and this slice supplies no new
model run.

## Durable local Pi READ candidate (#497)

The ordinary workspace READ task can bind an opt-in local Pi acquisition with
its own profile and sealed worker runtime, model-server runtime, route policy
and deadline. The executor and workspace guards stay held until the private
route is revoked and both exchanges join. The scripted fixture retains its
distinct profile. Offline tests use scripted protocol bytes and portable host
primitives for the durable lifecycle.

The separate manual workflow prepares the pinned Pi v1.3.0, llama.cpp b12069
and Qwen3-0.6B Q8_0 profile for a single durable run. It has no model execution
evidence at this revision. The historical direct vendor result remains tied to
its original head and harness.

## Batch status can read one pinned operator handback (#493)

The normal batch status command checks an optional pinned handback against the
matching member, request, reply detail and committed command. Native metering
stays scoped to that operator-supplied window. Without a report native usage
is unavailable, and missing cost or request counts stay unknown. The command
reads retained state without replaying a reply or starting a worker. The batch
journal has no native-origin binding. The report and its trusted pin remain in
operator custody.

## Bounded WRITE workspace population evidence (#348)

The trusted WRITE bootstrap emits exact phase markers for init, index-pack,
update-ref and checkout. Materialization requires the explicit checkout
completion marker. Authority pack-objects errors and setup deadline, output
bound and abort observations use closed labels. A setup termination without
a valid phase marker provides no evidence about the interrupted Git command.
The WRITE metadata reader retains observed failure details without exposing
subprocess diagnostics. Historical generic staging failures stay readable.

The shared provider source changes the contained WRITE workspace resource
revision, including Codex, and the Claude READ fixture revision. The
historical qualification remains tied to its original pins. Requalify the
affected resource bindings before live use. This slice establishes offline
behavior only and supplies no new host or vendor evidence.

## Windows scripted Claude login waits for stdin closure before EOF (#479)

On Windows with CPython 3.13.13, three accepting tests sent EOF when the fake
write began. The conversation could observe the completed stdout pump before
handling write completion and closing stdin, so its EOF-first guard refused.
The accepting scripts now wait for the fake peer's stdin-close event. The
uncertain-write refusal still sends EOF after write entry and checks that the
write is cancelled without a retry or stdin close.

This establishes the scripted byte conversation on Windows. The change affects
the test fixture alone. It establishes no live login, credential persistence,
subscription mode, or process qualification.

## Structural review advice follows the facts available in the packet — #486

For added or removed definitions the instruction requests an observable top-level
name and kind check on each revision. For a body-only edit it asks for the
caller input and expected outcome needed to write a behavioral test.
In a matched offline comparison, blind review accepted the revised advice on
both retained cases and one previously unused change. The old instruction
missed the specified criterion on all three. The two proposed structural
checks ran against both pairs of committed source blobs. This small sample
does not establish native model behavior or general advice quality.

The summary schema is unchanged. New framing changes instruction and route
identities. Retained packets and journals use their original pinned tooling.

## Structural review advice requests a separate docstring check — #507

The #489 live sample missed the expected docstring observation on a mixed
body and docstring edit. The instruction now asks for the top-level definition
and a separate before-and-after docstring check with an expected observation.
A blinded offline comparison accepted the new advice on #489 and missed
with the previous framing. Both body-only responses asked one compound question,
and both API responses specified the right definition presence and absence.
The new API response added one supported follow-up question. The comparison
had one response per arm per case and establishes no live quality result.

## One addressed batch member can use the existing native reply path — #471

The new offline preparation entry selects an explicit retained file identity,
checks its immutable request/world and re-reads exact committed source. It
verifies V1 against the original input, then uses the actual V2 producer;
no richer facts are inferred from V1. A separate controller-repository option
locates the pinned producer sources without requiring controller objects in
the reviewed repository. The original three packet files remain byte-identical;
the extra pinned binding is data, never execution authority or a ledger.
Composition testing exposed a pre-existing producer/collector gap: a valid Git
path containing a newline could publish a packet the collector rejected.
Preparation now applies the actual collector validator before claiming output,
without duplicating its path policy or changing valid bytes.

Handback invokes the actual private-window collector, joins its accepted clean
result to the pinned packet and current request, and delegates one opaque reply
to existing `ControlPlane` command law. Native and batch journals remain separate.
The 4,096-byte UTF-8 batch bound is preserved: collector-valid larger native
advice refuses before a reply, retaining its complete original evidence.
Known-key replay/conflict remains Core-owned; stale unknown-key answers refuse
before command claim. Raced replies can still record standard rejection metadata.
Typed Core refusals retain closed codes; dispatch/reporting failures remain
unverified, with known command metadata when available, rather than falsely
implying no reply committed.

Root and native-window usage are returned separately with original identities,
cuts and source scopes. There is no fabricated root attribution, combined total
or price. Real accepting fake-chain proofs retain 37/11 native token observations
while batch-root usage stays unmeasured. They prove one native turn, exact
selected writer/reply, replay and an untouched sibling; they do not call a vendor.
The [workflow record](plans/handoffs/productization-workflow-record.md#one-member-batch-to-native-bridge--471)
records the limits. Private custody remains trusted, not an atomic snapshot or
attestation against a malicious operator. No permit, framing, adapter, core law,
installed source, live window or quality-tuning decision changed.

---

## Readable batch output stays a view of machine facts — #469

The batch checkout entry adds opt-in `--format text`; its default JSON and exit
semantics remain unchanged. The pure renderer consumes the already-observed
response once. It opens no journal, fetches no Git object and starts no worker.
Normal output shows selected commits, all file identities/statuses, retained V1
AST facts and untrusted advice. Detail references appear when needed for partial
or omitted data. Neither a successful workflow nor nearby structural facts
verify the advice or approve a merge.

Root metering appears once at its own cut, preserving each source's known token
subtotals, observation categories and coverage. Unknown prices, backend requests
and per-file attribution stay unknown. There is no new ledger or provider.
Escaped data cannot manufacture terminal control or report lines; field, block
and whole-report budgets produce explicit omission markers. The retained
sixteen-file JSON renders from 60,247 to 16,714 bytes without report omissions
or changing its input response. This is a format observation, not a new latency
or native-quality claim.

A portable Python walkthrough replaces the shell-specific documentation sample.
Its actual entry proves two real commits across fresh submit/reply/status
processes, non-first-member completion, partial status, later completion and
same-key replay with one RunId and unchanged root result/metering. Occupied
workspace files/directories refuse without changes. Advice is explicitly
scripted; all state is retained for inspection. The
[workflow record](plans/handoffs/productization-workflow-record.md#readable-batch-workflow-and-portable-walkthrough--469)
records the proof boundaries. #459's stopped quality investigation remains
stopped; no native attempt, installation or production enablement follows.

---

## Immutable world proofs belong to one owned read view — #467

The synchronous SQLite read owner now retains only its most recent successful
immutable run-world proof. Reuse is connection-, thread- and transaction-scoped;
connection-local DML permanently disables it for that view, and every exit
clears it before rollback. Defensive copies prevent callers from changing the
next result through nested manifest, input or creation-plan mappings. Complete
opening audits, row-specific provenance and actor/governing-request checks
remain mandatory. Write and unowned transactions prove each world normally.

A concurrent commit does not invalidate an already established WAL snapshot.
Tests positively witness the new committed event and seal from an independent
connection while the old view remains coherent, then prove that the next view
sees the transition. Replaying a closed Context cannot revive its proof. Fresh
reads still reject dependent corruption even when all seven run-world fields
are unchanged. Retaining one world, rather than every world encountered in an
opening audit, bounds memory without losing the measured same-run locality.

Batch detail reads also request the existing maximum chunk size. A real
72,225-byte UTF-8 event reconstructs exactly in two chunks instead of five;
the cumulative byte bound is unchanged. The
[workflow record](plans/handoffs/productization-workflow-record.md#owned-snapshot-proof-reuse--467)
records the retained-workload comparison and remaining limits. These offline
changes make no native availability, advice-quality or production claim.

---

## Public projection reads reuse validated owner facts — #465

Event pages mint their detail references from the complete sealed events they
already read, rather than point-reading every event again. An addressed channel
query similarly hashes its already-authorized immutable message. Channel inbox
authorization and all later detail reads remain on the existing resolver path.
No cache, new store, scheduler, schema or source of authority is introduced.

Reply preparation still verifies the complete retained batch membership and
seals, then addresses only the selected file's request. The returned status
continues to cover the whole batch. Root V3 results and metering are unchanged.

Producer-backed tests compare full detail bytes and digests, fixed cursor cuts,
actor isolation and fresh refusal after a warm event/reply has been corrupted.
The original implementation positively made two event point reads for a
two-event page and two/four channel-delivery reads for request/reply summaries.
These measured bounds, rather than a wall-clock CI deadline, guard repeated
work. The [workflow record](plans/handoffs/productization-workflow-record.md#projection-read-performance--465)
records the before/after profile and remaining limits. Mandatory journal-open
seal audits, frozen plans, native availability and advice quality are unchanged.

---

## One durable review run for an explicit file batch — #463

The new `examples.change_review_batch` entry composes the existing single-file
review graph for one to sixteen committed Python paths. All source preflight
finishes before creating state. Stable repository/path identities address each
file; one start key binds the complete graph and inputs. Separate submit,
status and reply processes reuse the existing command journal and fixed local
actor. Status reconstructs membership from sealed public inputs and manifest,
then uses canonical request identities; it starts no recovery workers.

The root V3 result and metering projection remain unchanged and appear once.
Per-file usage is explicitly unknown. Partial payloads are marked rather than
silently truncated, and unfinished children of a cancelled or failed root are
reported as not completed. No source executes and no model is called.

Fresh-process tests exposed a final-reply shutdown race: a child checkpoint
can precede root settlement. Reply now joins root settlement before shutdown.
The accepting sixteen-file probe also disproved the inherited single-file
15-second wait assumption; healthy progress had no node failures. These were
application observation defects, not evidence for changing durable kernel law.
Completing the maximum-size batch then exposed a pre-existing host starvation
case: two answered requests at one parked fence could make the pump reject a
different cause yet keep waking itself without yielding to its selected worker.
A bounded fake-first regression reproduced eight scans with zero worker starts.
One cooperative yield between pump rounds fixes the class while preserving the
first-cause and event-fence laws. The existing reply facts remain recoverable;
no command replay or second scheduler is needed.
The [workflow record](plans/handoffs/productization-workflow-record.md#durable-explicit-file-batches--463)
records the final observation policy and measured acceptance limits. Native
review quality, per-file native metering and production enablement remain
outside this delivery.

---

## Repeatable offline predecessor input and batch metering — #461

The existing READ entry now exposes `prepare-input`. It derives four
predecessor fields from an independently selected prior package and the actual
accepted READ, qualification, withdrawal and park records. It preserves the
rest of the pinned template, validates before claiming one output file, writes
canonical LF bytes exclusively and verifies readback. A historical park is not
a fresh host observation or custody grant. Compilation and standing-approval
preflight remain separate; the private qualification compiler was not ported.

Actual producer/fake-platform teardown feeds the new writer, a small fixture
composition through the existing packager/D2 producer, and repeatable preflight.
Real CRLF-translating stdout wrappers exercise binary output from both the new
action and preflight. Independent Codex boundary review found no defects.
An offline historical check also reproduced the prior generation-30 input
exactly and rebuilt all 15 scripts, summary and normalized before-start selection
through the unchanged pinned private compiler. An initial observer used the
post-discovery endpoint reference; read-only comparison against the correct
before-start artifact resolved the target-only difference without repeating
writer or compiler. The exhausted standing record still refused preflight.

The new batch view delegates to the existing protected reply collector. Repeated
canonical windows count once; separate windows with the same deterministic RunId
count separately. Source-scoped known token subtotals and unknown axes retain
their meaning. It emits no advice or private paths, claims no monetary/timing
measurement and adds no ledger. Four historical inputs including one duplicate
yielded three windows, three recorded attempts and 18,366 input / 554 output
tokens; monetary amount, elapsed time and backend requests remained unknown.

Revision-unit option 1 and its acceptance metadata were already delivered in
#443/#444. No accepted design body or pin was changed. The remaining freeze,
store-law startup and launcher-timing choices stay deferred in #438; historical
OBSERVE/recovery/installation coverage stays open in #308. This wave made no VM,
vendor, account, installation, live qualification or model call. Full evidence and
limits are in the [workflow record](plans/handoffs/productization-workflow-record.md#repeatable-offline-preparation-and-batch-usage--461).

---

## Paired advice gains scenarios but fails one fidelity gate — #459

All three fixed cases completed at retained controller/operator `6f4a062` on
generations 28–30. Each complete reply was independently reconstructed exactly,
consumed and scored by Codex, with root checking the premises. Specificity S
passed 3/3 versus baseline 0/3, but B3 failed T1: a collective unchanged-signature
attribution included a newly added function, whose prior signature the summary
cannot establish. The other truthfulness gates passed; B1/B2 were GO and B3
NO-GO. A narrower reading of the collective attribution was rejected because
it would round unsupported wording up to a positive fact.

The preregistered result is a stopped quality investigation, not a positive
batch conclusion. Keep the already merged framing and opaque, untrusted advice
contract; do not add source facts, a semantic parser or another tuning loop on
this evidence. No transport or summary-producer defect was established. This
does not qualify production availability or generalized model quality: one
stochastic output per case, three body-only changes in one code family, two in
the same file. The [living record](plans/handoffs/M8-implementation-record.md#paired-concrete-scenario-framing-and-local-preflight--459)
retains the decision, bounded evidence and limits.

All three windows ended accepted and clean with same-boot withdrawal, fresh
parked observations and custody release. The three-slot record is exhausted,
not suspended. Observed totals are 18,366 input / 554 output tokens across three
attempts; served model, charge, estimate and backend request count remain
unknown. No fourth call or automatic retry occurred.

The existing operator entry has a portable `--preflight` mode. It checks the
selected package and literal helper contracts through the real constructor and
the standing approval at both now and the requested reservation's end. Optional
pinned host-values bytes must use the existing canonical LF serializer; only
the two predecessor fields are compared with the checked selection. It neither
claims a slot nor starts a process, and reports that private writer/compiler
execution, fresh physical facts and qualification were not verified. Native
execution retains its existing Windows-only path and supervisor.

This follows an operator preparation failure: a private Windows text writer
emitted CRLF and the actual pinned compiler refused before qualification or a
model call. That window was withdrawn and parked; it was not retried. The
successor uses byte serialization, checks the actual writer-to-compiler join
offline and derives later predecessor inputs from checked completed evidence.
The public preflight catches local framing/admission defects before a start;
it does not claim to execute that private compiler or replace fresh host checks.
An independent Codex review found and verified the fix for unnamed unreadable
host-values refusals. Focused producer-grounded accepting/refusing tests cover
the new mode without credentials, processes or window claims.

---

## Three V2 advice requests establish a framing bottleneck — #457

The frozen historical selection ran once per case on generations 25–27 at
unchanged controller/operator `01fbad1`. All three complete replies reached
their requester and were independently reconstructed byte-for-byte. Each
passed the frozen truthfulness and usefulness gates; none supplied the concrete
condition plus expected observable result required by the separate specificity
criterion. The deterministic sample is body-only changes in one code family,
including two changes to the same file; it is not general model-quality proof.

The smallest supported change asks for a concrete test scenario for a reported
symbol and explicitly hypothetical behavior when the summary cannot ground it.
Summary facts, exclusions, bounds, actor, graph shape and opaque replies stay
unchanged. Focused fake-first checks prove instruction construction and existing
route behavior, not that a model follows the new request. Instruction and source
identities rotate; this framing has not been installed or live-qualified.

All three windows ended with terminal accepted READs, clean cleanup, withdrawal
floors 25–27 and independently observed parked state before custody release.
The three-run record is affirmatively exhausted, not suspended. Observed totals
are 18,237 input / 343 output tokens across three attempts; monetary charge and
backend request count remain unknown. One initial borderline specificity pass
was withdrawn before the next output: topics alone do not meet the frozen rule.
Full bounded evidence and timing limits are in the
[living record](plans/handoffs/M8-implementation-record.md#three-rule-selected-v2-advice-requests--457).

---

## V2 structural advice reaches its requester on generation 24 — #455

One selected window installed controller `01fbad1`, qualified the same fresh
boot, spent the successor record's only slot and delivered the complete
643-byte advice. The real source pair distinguishes a body-only edit from a
signature/body edit and an added function. The actual producer's 676-byte
summary and 1,572-byte instruction matched independent preparation; the final
selection changed only the measured endpoint after local-path normalization,
with all 15 scripts and the summary byte-identical to the reviewed reference.

The controller replacement required LR8's affirmative differing-tree result
before LR9; stage, judge, installed-tree verification and the service import
check then passed. Guest staging checked an independently anchored manifest
and all six script digests before any uploaded body was sourced or executed.
The supervisor could start only with its full runtime plus cleanup reserve
remaining. A verifier moved into an exported tree must itself match its selected
Git blob before execution; an unverified export cannot certify itself.

Withdrawal floor 24, terminal dispatch, clean cleanup and a fresh Off/Ok
observation preceded custody release. The one-run V2 record is exhausted,
not suspended. It grants no later run; the V1 record and retained history were
not migrated or spent. Metering observed one attempt, 6,082 input and 115 output
tokens; served model, charge, estimate and backend request count remain unknown.

A whole-module AST-change bit does not locate changes outside the named
definitions. The preselected rubric therefore rewards truthful limits rather
than detection of hidden source facts. The requester acknowledged consumption,
independently reconstructed the exact reply JSON and scored GO: all three
truthfulness gates and all four usefulness items passed. Advice remains
categorical rather than source-specific. This one case is an initial go/no-go
signal, not general model quality or a comparison against a V1 model run.
Evidence and independent scoring belong to
[#455](https://github.com/sushiHex/constructicon/issues/455).

---

## Advice summaries expose bounded structural facts — #453

[ADR 0027](adr/0027-bounded-structural-change-facts.md) extends the advice input
with aligned symbol kinds, changed-part lists and an exact ordered whole-module
AST-change bit. Names appear only in the existing symbol lists. Unknown detail
is null; duplicate definition groups do not receive guessed kinds or part
alignment. A separate local advice producer preserves the default human-review
report and graph.

The whole-module bit matters: reordering statements across categories, or
reordering public definitions, changes the AST while leaving V1 symbol lists
unchanged. Grouped category comparisons cannot prove whole-module equality.
Docstring comparison includes the leading expression's AST, including literal
prefix/kind; comparing only its value missed a real AST difference.

The instruction keeps its 8,192-byte ceiling. A producer-grounded boundary case
fits V1 but exceeds it after aligned V2 metadata. Named refusal is the contract;
nothing is silently dropped. Changed metadata rotates the component, graph and
controller identities. Historical V1 packets/replies retain their original
pinned tooling, and V1 approvals do not admit the new pins.

This establishes a structural input contract and credential-free integration.
Model advice quality remains unmeasured. Class-body flags do not identify
members or establish compatibility, semantics or test coverage. The reply,
metering, grants and native lifecycle retain their contracts. No V2 live
installation, qualification, standing record or model call is established.

---

## Finished advice reaches the requester through checked retained evidence — #450

The new offline `scripts/ops/change_review_reply.py` reads one finished native
window's own private records. It derives the capture directory from the
challenge, reproduces the accepted evidence digest through the existing closure,
and binds the whole advice to the operator-produced packet's instruction and run.
It publishes advice only after terminal dispatch, clean cleanup and release
eligibility. Other finished windows retain their disposition as `not-delivered`,
including a qualification refusal before any challenge exists.

The accepting fixture uses the real packet producer and existing whole-chain
fake window through teardown. It exercises a full 16,384-byte reply with JSON
escaping and Unicode, plus evidence/packet tampering and strict scalar checks.
The actual CLI also delivered the historical generation-22 advice whole:
604 bytes. Its metering remains the route's observations, with unknown charge,
estimate and served model preserved; no billing value is inferred.

The real-change generation-23 dogfood did not reach the supervisor. Operator
glue wrote host-values JSON with Windows CRLF, which the unchanged builder
refused locally. No SSH, guest command, model turn, generation publication or
slot spend occurred. A normal stop and independent Off observation preceded
custody release. Writing UTF-8/LF bytes then passed the actual unchanged builder
offline, preserving all 15 scripts and the summary with only a target delta in
the selection. Exercise this serialization through that entry before a live
start; `Path.write_text` with its default Windows newline translation is not
byte-preserving.

A separately selected successor then completed that same real request on
generation 23, spending slot 2. The actual collector returned 539 bytes of whole
advice and the route's 5,922 input / 100 output token observations; served model,
charge and estimate remain unknown. An independent retained-evidence check
reproduced acceptance, original/replay equality, request/reply binding and the
slot claim. Withdrawal floor 23 and fresh Off/Ok preceded custody release.
The exact JSON was sent privately to the authenticated requester's mailbox.
The requester subsequently acknowledged consumption and independently reproduced
the delivered reply from the retained records.

The existing tuple, pinned producer, standing record and controller remain
unchanged; no queue, ledger or runtime primitive was added. The earlier stopped
window was not retried: the successor had its own explicit bounded selection.
Slot 3 is next in the record, but that does not grant an automatic later window.
Evidence is in
[#450](https://github.com/sushiHex/constructicon/issues/450).

---

## The standing record's first slot is spent; the rest need no new owner act

[#446](https://github.com/sushiHex/constructicon/issues/446) closed with one
unattended READ on generation 22. It spent slot 1 of the issued record
`30ff2324…80d80`. [#448](https://github.com/sushiHex/constructicon/issues/448)
prepares slots 2 and 3 as one reusable scope, so later advice requests need no
per-window owner decision. Details are in the
[implementation record](plans/handoffs/M8-implementation-record.md#standing-approval-read-accepted--generation-22-446).

What it established:
- **The record carries no per-change value.** `source_graph` and `component`
  come from `advice_graph()` and `advice_definition()`
  (`src/constructicon/api/change_review_advice.py`, `bound_values`). A new
  change summary changes only instruction-derived values: the instruction
  and its size, its digest, the idempotency key and the run id. None of those
  is a record key, so one record serves different requests. Generations 21 and 22 share a run id because they
  advised on the same summary.
- **Offline reference packages bound later windows.**
  - The packages for generations 23 and 24 were compiled offline, in advance,
    by the reviewed preparer. Only its namespace constants and input-directory
    literal changed.
  - Each generation pins 13 phase-script digests and 2 consumer-script digests.
    The consumer scripts are hashed with only the exact quoted summary masked.
  - A window may differ from its generation's reference only in the
    input-directory literal and the summary it embeds.
- **Pre-start fit uses the existing pure API.** `StandingApproval.load`,
  `selected_pins()` and `admit()` are read-only. They refuse an expired,
  revoked, suspended or exhausted record before any VM start. Evaluating
  `admit()` again at now + 5400 s reserves the 90-minute window at check
  time. A later change of state, input or clock can still refuse.
- **Nothing new counts windows.** The lowest free slot maps slot 2 to
  generation 23 and slot 3 to generation 24. `max_runs` refuses a fourth. Once
  admitted, a window that is not accepted clean leaves the record suspended,
  which ends the scope. A refusal before admission spends and suspends
  nothing.

What it deliberately did not do:
- No code, record schema or ADR change. The scope stays private in custody,
  as g22's did.
- Revocation stops admission and refuses at the next check point. It does not
  cancel a turn already dispatched.
- Generation 24's previous-boot expectation stays unresolved until generation
  23's closeout supplies it.

---

## A consumer READ spends a standing owner approval (ADR 0026, accepted)

For [#446](https://github.com/sushiHex/constructicon/issues/446): the generation-20
window qualified, then expired unused at the timed pin approval. The owner then
directed that consumer READs stop depending on a human approval racing a timer.

What it established:
- **The approval is a record, not a live decision.** `StandingApproval`
  (`scripts/ops/m9_owner_approval.py`) is a closed-key canonical record in the
  custody directory, named by digest on the CLI. It pins:
  - consumer, controller and runtime;
  - the stable `host_key_alias`;
  - graph, component, guard, capability, actor and scope;
  - the full grants;
  - an instruction byte bound;
  - `max_runs`, `not_after` and the exposure statement.
  Values that are fresh per window (target, boot, generation, provider,
  binding, candidate) are forbidden keys.
- **It is checked twice.** Before any process, against what the selection
  fixes; after qualification, against the actual pins. A mismatch is a named
  `approval-*` refusal. There is no in-window human step and no manual
  fallback.
- **Slots are spent, never refunded.** Each slot is claimed by exclusive
  create of the existing `selection-<decision>` marker, with decision =
  H(record, slot). A suspension marker is written at admission and removed
  only on an accepted, clean end, so a crash or a failed run leaves the record
  suspended. Revocation is a `revoked-<digest>` marker or removing the record.
- **Retired:** `ManualApproval`, the `approval.json` exchange,
  `MAX_PIN_WAIT`, `approval_not_after` and the restated challenge literals.

What it deliberately did not do:
- No `src/` change, so no adapter or application identity moves. Every window
  still qualifies its own fresh boot and state.
- The per-run permit and its law are unchanged.
- M9 has no record, so its windows now refuse at admission.
- No live window has yet spent a standing record. The owner accepted the ADR
  on 2026-11-17. Accepting it issues no record; issuance is a separate owner
  act.

---

## The READ supervisor carries the advice route as a second, closed consumer

For [#442](https://github.com/sushiHex/constructicon/issues/442), the existing
operator READ supervisor (`scripts/ops/m9_*`) now carries two consumers: M9 and
the change-review advice route. This is offline preparation for one later
window, approved separately, that combines startup requalification with the
first consumer READ.

What it established:
- **Closed choice.** Each consumer is one frozen descriptor in
  `m9_read_command.py` that fixes its entry, argv, derived paths, closure rule,
  bounds and refusal prefix. Only its id is chosen. The supervisor's lifecycle
  and custody are unchanged. The owner challenge names the consumer.
- **Fresh ground.** The advice selection is schema 3. It carries a fresh
  selected session and state, and the guest's paths are derived from them and
  from the authorization id. M9's historical session and state are refused,
  never reused or archived. M9's emitted argv and live probe are byte-identical.
- **The closure is the route's replay.** The guest projection reruns the
  installed entry with no permit. Acceptance is equality with the original
  apart from `replayed`, plus one `completion()` check that M9 shares: the
  attempt, identities, process and one released lease.
- **The owner sees the whole advice.** The result preview cuts any output over
  2,000 bytes, so the route's result also carries the whole `ModelAdvice`, read
  through `details_read`. The preview itself is unchanged.
- **One bound.** The advice transport bounds derive from the 16,384-byte reply:
  6x for JSON escaping plus a frame. The summary reaches the entry on stdin
  (`--summary -`, bounded).
- **Offline packet.** `scripts/ops/change_review_input.py` prepares the exact
  summary, instruction and provisional pins from committed source. It records
  no local path, and the pins it records are provisional.
- **Rehearsal.** `tests/test_change_review_read.py` drives the real chain
  (`QualificationBoundary`, then `run_native_read`, then `run_window`). It uses
  the real producers over a scripted peer, and the emitted guest shell runs in
  Bash. It covers bound, escaping, failure, lost-response, CRLF, drift and
  occupancy controls. A new e2e test replays a completed run in a fresh process.

What it deliberately did not do: no window, permit, credential, VM or model
call. The route edits move its guard revision and the M9 whole-package source
identity, so packet and pins must be regenerated at the merged head. Known
limits:
- the physical host is unmeasured;
- some mutation baselines are Linux-only;
- a failed run's error text has no source-owned bound, and when it is over
  the log bound, custody is retained;
- the advice live probe shares M9's private `operator_store` readers.

---

## The change-review advice route is built, credential-free, under accepted ADR 0025

The owner accepted [ADR 0025](adr/0025-consumer-runs-earn-a-permit.md) on
2026-11-16 for [#442](https://github.com/sushiHex/constructicon/issues/442),
authorizing credential-free construction of one graph. The installed entry
`api/change_review_advice.py` and the example's explicit `model-advice` opt-in
now implement it. The example's default commands, graph, component versions and
source graph hash are unchanged (a golden test pins the base identities).

What it established:
- **Unavailable throughout.** The route builds its provider only through
  `codex_host.operator_provider`, and refuses (`advice.provider`) any provider
  whose published reasons are not exactly `UNQUALIFIED_PREREQUISITES`. Tests
  assert the reasons before, during and after a permitted run.
- **Identity commits to the bytes.** The key is a fixed prefix plus the SHA-256
  of the exact instruction. The entry compares it with the permit before
  `runs_start`, and the node recomputes the run id before `execute`
  (`advice.instruction`).
- **The guard is pinned.** The node carries an adapter revision hashing this
  module, `core/control.py` and `core/identity.py` whole. A sensitivity test
  shows the component version moving for each helper or literal edit.
- **Bounded both ways.** The instruction is at most 8,192 LF-only UTF-8 bytes
  and is refused, never truncated. The reply is nonempty text of at most
  16,384 bytes, stored as text on `constructicon.consumer/ModelAdvice`. That
  contract has no actor or message id, and admission refuses it where
  `constructicon.std/AdviceResponse` is required.
- **Named refusals.** Ten closed `advice.*` codes were added to
  `core/refusal.py`, which moves the maintenance application revision, as ADR
  0025 accepts. The new package file also moves the M9 selector's whole-package
  source identity, so existing M9 trial directories refuse.
- **Mutation evidence.** `scripts/check_change_review_advice_mutations.py` holds
  one mutant per guard, including an assembly that empties the reason tuple.

What it deliberately did not do: no live window, permit, credential or model
call. No adapter, protocol, permit or qualification source changed. No
`ARCHITECTURE.md` change: that waits for merge, as ADR 0025 says. The tests
cannot prove that a real model answers usefully, vendor facts, containment on
the private host, owner provenance of a permit, or cost.

---

## A subscription consumer is proposed as one permitted run, not availability

[ADR 0025](adr/0025-consumer-runs-earn-a-permit.md), for
[#442](https://github.com/sushiHex/constructicon/issues/442), is proposed only.
It is not accepted, implements no route and changes no identity.

It records that no current proof makes a native executor available outside a
live window. The change-review consumer would instead be one owner-permitted
Codex READ run for one reviewed graph:
- the READ permit's law is reused unchanged;
- task data is bound through the run identity;
- the task is the instruction only, with a bounded text reply;
- model advice gets a separate contract from human advice.

The independent review corrected the draft before publication:
- **Guard pinning.** A component's source digest covers only its
  implementation, so the guard needs its own source identity.
- **Proof.** The proof section lists required future tests, not results.
- **Requalification.** No requalification is assumed free.
- **Authority.** The authority delta is stated as one reviewed graph, not a
  precedent drawn from M9.

---

## Revision-unit coverage is recorded as a proposal, not implemented

The [revision-unit record](designs/REVISION_UNITS.md) for
[#438](https://github.com/sushiHex/constructicon/issues/438) inventories source
inputs at `558dc44`, recommends explicit whole-module lists while preserving
existing coverage and kernel member laws, and leaves the owner decision pending.
It changes no identity, frozen decision, source unit or qualification evidence.

A source-revision move does not universally force authenticated startup:
startup-record comparisons, one-run permits and M9 whole-package installation
identity bind different inputs. The v1/v3 kernel identities already hash shared
grant bodies, so an omitted grant-module name in an adapter list is not evidence
of uncovered law. Remaining cross-entry permit and local gate-helper coverage
questions are explicitly untraced, rather than established defects. The separate
READ exporter has its own #440/PR #441 scope and needs no unit implementation.
The completed source advisory was reused; manual closure claims were checked
where stated, without a new model review, live operation or requalification.

## The contained READ workspace shares verified disk extraction

[#440](https://github.com/sushiHex/constructicon/issues/440) moves the remaining
READ workspace export from tar bytes on Git stdout to an exclusively claimed
`snapshot.tar` in its acquisition payload. Trusted authority-side Git inherits
the acquisition guard; joined `GitAuthority.extract_exact` claims the fresh
workspace and checks paths, types, blobs and executable modes before readiness.
WRITE still creates its staging directory through its existing path. Existing
archive/workspace neighbors refuse without being overwritten or deleted.

No output budget grows: inventory/stdout retains `artifact_bytes`, while the
Linux Git pump retains its existing 128 MiB file ceiling. Cancellation joins the
writer/extractor before removing the claimed tar and releasing its guard;
lease disposal still owns the payload. Exact hashing still reads each blob whole.
Real-Git tests cross a small stdout cap, refuse lossy archive attributes and
hostile members, and exercise failure/cancellation cleanup. Portable Windows
tests substitute only guard acquisition/inheritance; native symlink and Linux
containment evidence remain the physical CI lane's responsibility.

CI exposed portable Pi and Claude worlds passing virtual guard descriptors to
the new Git writer. Their opt-in test substitute now checks registered simulated
custody before and after the real pump; physical Linux fixtures keep native
guard inheritance. Reused virtual identifiers prove no OS ownership. The Claude
fixture now positively accepts a disk tar above its stdout cap and refuses an
inventory that crosses that cap. These fixture corrections do not relax the
production guard, exact-tree law or configured limits.

The controller-death fixture pauses at the real disk archive/extraction boundary.
Its prior mocked-populate pause preceded payload creation after this change;
the corrected child and parent require a nonempty archive and absent workspace
before killing the owner. The original other crash phases and recovery remain.


The ordinary READ provider has no intrinsic revision. Its changed source moves
the Claude READ fixture revision and the contained WRITE workspace's existing
source closure, plus M9's whole-package installed-source identity. No executor
adapter/protocol or gate/check-set source changes. Assemblies that bind the changed
workspace revisions consequently derive new launch identities.
This is code evidence, not a fresh live qualification or an implemented
revision-unit policy. Frozen operator plans remain unchanged.

## Dispatch expiry remains a refusal boundary

The #417 investigation at `558dc44` used the real Codex dispatch hook, acquisition
closure and SQLite meter with a controlled Git command primitive. A simulated
31-second post-intent stall deferred an eligible event-loop callback, expired the
default 30-second owner lease and raised `OwnershipLost` before any transport
write: `turn_sent` stayed false, one intent-only record remained and its fresh
dispatch token was consumed. Nine existing focused expiry/send-order cases passed.
This establishes a possible availability risk and the fail-closed response, not
an observed production stall or the cause of the original CI lapse. PR #418 already
corrected the test successor's lease margin; this investigation adds no production
fix. Simply awaiting the final closure read would admit a stale observation before
transfer, so the existing no-await fence and one-attempt law remain intact.

## The accepted gen19 stored-reply contribution reaches normal source review

The accepted generation-19 WRITE produced the `_stored_reply` extraction now
used by `reply_for` and `acknowledge`. A later data-only window recovered its
exact source blob, reconstructed the full historical tested tree in private
quarantine, and passed the trusted AST extraction exam without executing the
candidate. The target's base bytes still matched main, so this delivery copies
the verified blob rather than generating a replacement.

The helper keeps both callers' missing-port refusal text, lookup inputs, locking
and validation order. Existing channel acceptance and corruption tests cover
the behavior. The normal PR gate checks the new main tree; the historical
attestation is not reused as authority for that tree or a new live profile.

CI exposed an invalid test assumption: reading the live target no longer gives
a pre-contribution base after this merge. The exact historical base is now
byte-pinned test data. Existing test Git worlds substitute only that target and
preserve the remaining blobs and modes; fault calibration compares historical
base with candidate rather than comparing the candidate with itself. Production
refusal of an already-completed base remains intact. This fixture correction
never selects an old base for a live operation.

Raw candidate commit metadata, authorization, journal and captures stay private.
The pin receipt binds a freshly observed root-custody authorization to the sealed
journal and attestation; no independently available historical approval-byte
digest was claimed. The VM was normally parked and custody released after fresh
idle observations. The earlier preflight quoting failure was an operator error;
the corrected window used frozen, compiled source and made no model attempt.

## The operator preparation census is explicitly descriptive prose

The CI prose allowlist includes only the exact `docs/operator-preparation.md`
path. Its census has no executable consumer; future executable use must remove
that exemption first. Ordinary additions, modifications and deletions use the
prose route; mixed code, unknown paths, executable/symlink modes and frozen
plans retain full CI. Link and archive validation still run. This introducing
mixed-code delivery itself runs full CI; it does not use its own new exemption.

## Containment proof lanes keep measured foundation headroom

The common-runtime containment group now runs in the combined lane, once and
as the same non-sudo service user. Controller-death recovery stays in a named
foundation step with the required operator store: its imported fixture and
subprocess helper both consume that environment. The initial claim that all
of the group was store-independent was wrong; review caught a silent skip.
Recent foundation passes took 27m58s and 26m33s; the original common group took
3m44s and 3m41s, including recovery. These measurements justify rebalancing,
but subtraction is an estimate, not a measured runtime for the new workflow.
All four lanes, proof membership and existing deadlines remain enforced.

Direct physical pytest commands use unbuffered verbose output so a cancelled
job retains its active test name. The earlier cancelled log did contain
completed test progress; the missing fact was the next active test, not all
pytest output. Local routing/source checks and an abrupt subprocess-stop
experiment support this correction; Linux workflow execution remains CI evidence.

## The live-run permits share a law and retain their refusal evidence

The two permit models retain their wire fields, JSON schemas, run identities,
printed bytes and refusal sentences. Their shared `core/permit.py` law is
explicitly covered by the maintenance application and Claude adapter source
identities. Qualification now refuses non-integer or nonpositive acquisition
epochs and repeated JSON keys; no-dispatch permits still carry no pinned grant.

Permit and callback guards record closed codes at their producer. Executor
errors omit the optional code field when unrecorded; a writer adds its own
guard before the executor's code chain. A separately failing cleanup or an
exception group is not mined for a primary code. Uncoded node-event payloads
remain unchanged. The assembled Claude provider preserves an actual worker
failure's codes when callback normalization rebuilds its error; an independent
relay denial does not inherit or invent a worker code. Hostile and replay tests
assert the complete writer-plus-worker refusal chain. The protocol, adapter,
application and diagnostic source changes require fresh qualification before
live use; this delivery is not installation or qualification evidence.

Maintenance diagnostics and reports now emit schema 2, prefer sealed failure
codes, and use exact historical sentences only for uncoded events. Their
16 KiB whole-packet bound accommodates the tested maximum failure/code and
callback-content observations without dropping a section. Historical frozen
operator readers do not thereby accept the new schema; a successor package
must pin the new source and output contract.

## Two verified snapshot exports share disk extraction

[#432](https://github.com/sushiHex/constructicon/issues/432) gives the contained
gate and legacy `read_snapshot` one `GitAuthority.extract_exact` operation:
fresh destination, data-filtered disk tar extraction, tar removal before exact
path/type/blob/mode verification, and cleanup on refusal. Legacy Git now writes
an absolute `--output` file, including with relative workspace roots, instead of
returning tar bytes on stdout. Its synchronous runner and Windows mode
normalization remain; the gate keeps guarded `GitProcess` and joined extraction.

The third READ workspace exporter in `substrate/git/contained.py` is unchanged:
its 16 MiB tar-output bound and absent exact comparison need a separate behavioral
slice. Legacy snapshots do not acquire the Linux pump's 128 MiB file ceiling;
equality hashing still reads each blob whole. Existing source inventories cover
the shared implementation: gate/check-set and WRITE workspace revisions change;
maintenance application and executor adapter sources stay unchanged. Portable
real-Git tests substitute only Windows guard inheritance, not extraction or
verification. This Windows account cannot create symlinks, so native symlink
acceptance and Linux containment remain unproven locally. No host qualification
or vendor run is implied.

## The gate snapshot's archive is written to disk, not through the Git output pump

This repository is its own maintenance base, and a contained gate snapshots the whole prepared merge commit. Until #423 it read `git archive --format=tar` into memory under `ProcessLimits.artifact_bytes`, 16 MiB, and the tree reached it (16,752,640 bytes at `cf7042f`). Owner decision on #423: no new budget and no new limit.

- `_snapshot` (`substrate/gates/contained.py`) has Git write the tar to `snapshot.tar` in the acquisition payload, through the same guarded pump, then extracts it and unlinks it before any check runs. `artifact_bytes` again bounds only what a Git child prints. The tree's ceiling is the pump's existing `RLIMIT_FSIZE`, 128 MiB (`substrate/git/process.py`). A failed archive refuses as `gate snapshot archive failed`, with the tar bytes written and Git's own words. The `finally` in `_verify` removes the payload, tar included. Equality and integrity hashing still read each file whole, so one large blob still costs memory; that is unchanged.
- `scripts/ci/m8_ci_scope.py docs` and `tests/test_tree_materialization_margin.py` still refuse with `tree-materialization-margin` when less than one 10,240-byte tar record remains, now under that 128 MiB bound.
- `export-ignore` is still not a way out: the gate compares the extracted files with the exact tree and refuses an omitted path.
- The contained-gate runtime identity and `check_set_hash` move with this change, because `contained.py` is one of their sources.

## A maintenance attempt keeps the model's programs and reply as text on the private host

Owner decision, 2026-11-12: a live attempt retains the model's callback programs and final reply as bytes on the private host, never in public reports, so a failed attempt can be replayed offline (#407). The digests of #410 (its entry is further down) classify a failure; they cannot replay it.

A Codex maintenance attempt now writes one file beside its attempt record, `<attempt record stem>.turn.json` (`substrate/executors/attempt_turn.py`). For the maintenance entry that is `maintenance-attempt.turn.json`. Its content is the replay record's own format, version 1 (`tests/model_seat.py`, `Turn`), in that record's canonical bytes:
- `calls`, in order: each program handed to the worker launcher, and `seen`, the sha256 and length of the output the model was handed for it, or null when nothing came back. Only the last call can lack one.
- `completed`: whether the turn's terminal record arrived.
- `reply`: a completed turn's output text, or null. A turn that never completed has none.

How it is kept:
- **Step by step.** The file is placed at acquisition, then replaced when a program is handed to the launcher (before the worker runs), when its response has reached the model, and when the outcome settles. Each copy is written whole to a `.next` sibling (exclusive create, mode 0600, fsynced) and then put in place in one step: a hard link for the first, which refuses an existing file, and a rename for the rest. The path therefore only ever names a complete document, and a hard kill leaves the exact ordered prefix that was exchanged. That closes, for programs and for outputs the model saw, the limit the #410 entry records: digests held in memory until the outcome.
- **Aligned with the digest block.** A program's text and its digest are retained in the same step (`codex.py`, `_program_stdin`), and `seen` is the block's output digest for that call. The file and the block name the same programs.
- **Exact or stopped.** A write failure, an existing file, a program over `TOOL_PROGRAM_BYTES`, a ninth program, a reply over `RECORD_BYTES`, or a step out of order clears the record's `intact` flag. It then writes nothing more and truncates nothing, and the attempt's `content_digests` reads `"unrecordable"`. Retention never refuses a callback or changes an outcome.
- **Private by structure.** The text goes to that file, and to its `.next` sibling while a copy is being placed, and nowhere else. The attempt record, the journal, the diagnostic and the report are unchanged: the evidence capture copies fixed names (`maintenance_evidence.FILES`), neither name is one of them, and the diagnostic reads only that copy. The hostile-reply cases assert that no other file in the private root holds a program or the reply.
- **The seat's record, by test.** In every hostile and replay case the kept file parses as a `Turn`, re-serialises to its own bytes, and equals what the seat sent and saw, less any call that never reached the launcher. For the three recorded turns it equals the record the replay tests seat, and a replayed attempt keeps that same turn again.

What it does not establish:
- **One test that reads a kept file back and replays it.** The kept file and the replayed record are shown equal in separate runs. A single test with an attempt in one world and its replay in another hung locally and was not kept.
- **Confidentiality beyond custody.** The text is model-authored and may quote anything the worker could read in the workspace, which is the reviewed repository tree. Nothing is redacted. Its protection is the private maintenance root and mode 0600, the same custody as the attempt record.
- **Output text.** Only the digest and length of each output are kept. A replay regenerates the output and compares.
- **Calls that never reached the launcher.** A ninth call, a repeated id or an unparseable call is refused before admission, and an admitted call can still be refused before launch (the deadline, the workspace check). None of these is in the file. A replay of a nine-call turn from this file sends eight.
- **Partial text of an unfinished turn.** A message the model completed before a turn that never completed is fingerprinted by the digest block's `reply` and is not kept as text, because the replay record gives an unfinished turn no reply.
- **A terminal record's status.** `completed` is true for any terminal record of the turn, including one whose status is not `completed`; a replay then sends an ordinary completion.
- **A leftover sibling.** A death while a copy is being placed, or a failed removal, can leave the `.next` file. It holds the same text under the same custody, and nothing reads it.
- **That retention is free.** Each step is a synchronous whole-file write with an fsync on the event loop, at most 8 programs, 8 outputs and one completion. The one at launch comes after the deadline check, so it cannot refuse a callback, and its duration is not taken from the worker's timeout. JSON escaping can expand a program up to six times; a worst-case turn rewrites tens of megabytes. None of these writes is in the pre-dispatch stretch (`_before_task_write`).
- **Anything for Claude or for qualification attempts.** Only a Codex provider carrying a maintenance authorization writes the file.
- **Retrieval.** No operator package copies this file off the guest. The next package must capture it privately, publish at most a digest commitment, and keep it out of every uploaded or posted artifact.
- **An unchanged adapter.** `codex.py` changed again, so `ADAPTER_REVISION` changes. `attempt_turn.py` is a new module outside every source-derived revision, as `attempt_record.py` is for Codex. `attempt_record.py` (in Claude's adapter revision), `codex_protocol.py`, `core/attempt_content.py`, `core/qualification_write.py`, the maintenance application sources and the installed diagnostic are byte-identical to main.
- **A reply bound of its own.** `RECORD_BYTES` is the inbound framer's ceiling (`codex_protocol.py`, `RecordStream.feed`), and the reply is one JSON string in one such record (`_message_text`, read by `observe_turn`), so no decoded reply reaches it. The check can only catch a caller's error.

## The maintenance instruction is pinned as the target is

The instruction is no longer installed code. It is the reviewed base commit's file at `maintenance/<purpose>.txt`, and its SHA-256 is `instruction_sha256` in the request the owner approves ([design](designs/INSTRUCTION_BINDING.md)). A wording edit now needs a commit, a new bundle and one approval. It no longer needs a controller install.

**Owner decision, 2026-11-12.** This changes who selects the instruction, and the owner accepted that. The guarantee is now: the exam is never caller-selected; the instruction is the base commit's file at a path fixed by the task's purpose, named by digest in the approved request, and the writer refuses any other bytes. The frozen records `maintenance-channel-reply-task.md` and `maintenance-channel-reply-delivery.md` describe the earlier guarantee ("a fixed constant") and are left as written.

What the code does:
- **Assembly** reads the text from the pinned base in the private authority, next to the target, and puts its digest in the request (`api/maintenance_entry.py`, `assemble_maintenance`).
- **The run has two inputs**, `request` and `instruction`. The writer refuses before dispatch unless the text's digest is the request's (`plan_manifest_application.pinned_instruction`). The journal now retains the instruction supplied to each run. That is input evidence, not dispatch evidence.
- **The resources check** rereads the base blob and holds the assembled text to it, so text and digest that agree with each other but not with the base are refused.
- **Preparation refuses first**: a base without the file, a file that is not a `100644` blob, text that is empty, over 8192 bytes or not UTF-8, and a channel instruction that does not quote the installed oracle's helper byte for byte (`_maintenance_source.base_instruction`).
- **Two eras, one model.** A version-1 request has no digest and keeps its exact wire, so retained evidence still decodes. Assembly builds version 2, and a request without a digest is refused by name, so no version-1 authorization is admitted.
- **One new diagnostic cause**, `writer-instruction`, for the writer's two refusals.

Removed: `TOOL_PREFIX`, `WRITE_INSTRUCTION`, `CHANNEL_INSTRUCTION` and `MaintenanceTask.instruction`. The wording, including the guards described in the entry below, is in the two files. The instruction test reads them, and `tests/maintenance_instructions.py` is where tests get the text.

What a later package must do:
- **Show the digest.** The preview is the whole authorization, so approving its hash binds the digest. The operator's abbreviated review record selects its own keys and does not include it. A package built from the frozen channel-reply session document would let the owner approve an instruction they cannot see. The record and the posted scope must carry `instruction_sha256`.
- **Accept the new cause.** Frozen packages enumerate the diagnostic's causes; `writer-instruction` is not in g11's list.

What this does not establish:
- **That a model heeds any instruction.** No real model has run either file.
- **The Linux lanes locally.** The contained and real-binary cases ran only in CI.
- **A narrower application revision.** The whole-file hashes stay. They stop covering the wording because the wording left the file, not because the pin got smaller.
- **A specific cause at preflight.** Preparation and preflight still report a coarse stage; only the writer's refusals reach the diagnostic by name.
## The model has one seat, and a recorded turn replays through the real path

`tests/model_seat.py` names the seam the maintenance worlds already had: the scripted native peer is the model's seat, and an occupant is only where its programs come from. `scripted_task_executor` takes the seat (it took a program or a `native=` peer), and the launcher it returns carries a `Realness` manifest that tests compare whole, where they used to check launcher types by hand. It holds the model occupant, the worker launcher's class, whether that class is the Linux boundary, the class of the world under the operator store, and the identity kind. The occupant is the seat's own label and the identity kind is a constant; the two classes and the boundary flag are read from the objects in use.

| Occupant | Programs come from | Used by |
| --- | --- | --- |
| `ideal` | the one program a rehearsal knows is right | the task witness, the rehearsal, the entry test |
| `hostile` | what a model plausibly sends; a step may be computed from the outputs seen so far | `tests/api/test_channel_reply_hostile_replies.py` |
| `replay` | a recorded `Turn` | the same file |
| `live` | a real model behind the vendor binary | named only; it raises |

A `Turn` (record version 1) holds:
- the ordered callback programs;
- for each, the digest and length of the output the model saw, null when nothing came back (only the last call may lack one);
- whether the turn completed, and the completion's message if it had one.

The replay occupant compares each produced output with the record before it sends the next program. On a difference it ends the turn, and `settle()` raises `ReplayDiverged`; it never continues open-loop. `settle()` also raises unless what the peer emitted and saw equals the record exactly. A seat's own record is read back from the bytes its peer emitted, never from what it intended to send.

What the tests establish:
- Three hostile cases are also stated as records, and their hostile runs assert the records equal what the seat saw. Each record replays to the same outcome in the portable tier; one replays in the contained tier.
- Two records the system no longer reproduces (made over another file; an output the adapter now refuses) stop at the first call, and the recorded edit is never sent or run.
- One hostile case computes its second program from the first output (`rewrite-from-what-it-read`), so the peer's next step depends on tool output.

What this does not establish:
- **That any real turn is recorded.** Every record here is synthesised from a scripted case. A live attempt retains digests and lengths at most (#410's `ContentDigests`), and a replay needs the program text and the reply text.
- **Anything about a model or the vendor binary.** No occupant here is either.

To fill a record from a live attempt (an owner policy decision, not made here):
- **What to keep:** each admitted program's bytes and the final reply's bytes, on the private host only. Outputs need digests alone, because the replay regenerates them.
- **Bounds that already exist:** 8 calls of at most 128 KiB each (`codex_protocol.py`, `MAX_TOOL_CALLS`, `TOOL_PROGRAM_BYTES`). The reply has no bound of its own; it is bounded only by the 256 KiB ceiling on one protocol record (`RECORD_BYTES`), so a tighter one would have to be chosen.
- **Where:** a second file beside the attempt record, written with the same exclusive 0600 create and fsync (`attempt_record.py`, `_write`). It cannot go in the attempt record, which holds "bounded facts and no text", and #410 asserts no program text appears there.
- **What must not change:** the diagnostic and report stay allowlist projections of at most 8,192 bytes each (`maintenance_diagnostic.py` and `api/maintenance_report.py`), so the text cannot reach a public report.
- **What has no rule yet:** retrieving such a file from the host. The one reviewed boundary for private host output (`docs/plans/handoffs/M8-private-output-guard.md`) covers the drift tool's capture alone. A turn file would need its own reviewed boundary of that kind: an exclusive capture, compared privately, never printed.
- **Cost:** the write sits in `codex.py`, so the adapter revision changes and the next package must carry it.

## The api import contracts cover every api module, and metering names its routes once

Two import-linter contracts enumerate children of `constructicon.api` by hand, because import-linter has no "every child except" form. Both had gaps. `tests/test_layer_contracts.py` now derives the children from the entries of the package directory (any file, any directory, with or without `__init__.py`), so a new entry fails that test until a contract names it:
- **"Only the MCP adapter imports mcp"** now names every api child except `mcp`. It was missing `_claude_read_fixture`, `_metered_native`, `claude_qualification`, `claude_write_qualification` and `maintenance_report`.
- **"The MCP adapter never reaches the qualification entry"** now forbids every api child outside the control surface (`control`, `system` and what those two import: `_control_commands`, `_control_queries`, `_metered_native`, `cursor`, `detail`, `introspection`, `run_host`). It was missing `_claude_read_fixture`, `claude_qualification`, `claude_write_qualification`, `maintenance_report` and `plan_manifest_application`. A new module is forbidden by default; the control-surface list in the test is the one place that admits one.

A reported gap that was wrong: `_metered_native` cannot join the second contract. `api.system` imports it and the adapter imports `api.system`, so listing it breaks the contract on a legitimate chain (checked with a scratch copy of the configuration).

`api/_metered_native.py` now holds one table of admitted native routes: each row gives the route's provider class, its handle class, its `MeteringSource` and how its fixed model is read. A route is selected by class identity (`type(x) is`), never by equality or hashing; the first draft used a dictionary lookup, and the review showed that a subclass whose metaclass answers `==` and `hash` for an admitted class would pass it. `api/system.py` asks `is_metered_route` and no longer names a vendor class. The refusals and their order are the ones the two `if type(...) is` chains gave, with one stricter: a route's meter is installed only on that route's own handle class, where either vendor's handle was accepted before.

What this does not do:
- **The test does not see `api/__init__.py` or import-linter's own semantics.** An import written in the package's `__init__.py` is outside both lists (naming the package as a source would include the adapter), and how a listed package covers its descendants is import-linter's rule. The test refuses `as_packages`, `allow_indirect_imports` and `ignore_imports` on both contracts.
- **No L0 protocol for metering.** A structural contract needs `metering_source` and a model attribute on both providers. Adding them edits `substrate/executors/codex.py` and `substrate/executors/claude_provider.py`, and each module's `ADAPTER_REVISION` is a digest of its own whole source (`codex.py`, the `claude-read-owned-adapter` module set). That half waits for a planned requalification.
- **Only the whole-tree identities move.** The changed source files, `api/_metered_native.py` and `api/system.py`, are in none of the per-file or per-module pins (the vendor adapter and protocol revisions, the maintenance application's eight files, the launcher, workspace, store and fixture pins). Two identities cover every file under `src/constructicon` and move with this change as with any source change: the installed controller tree, and `m9-installed-source` (`api/_m9/proposer.py`, `source_revision`), which an existing M9 trial directory is checked against (`api/_m9/trial.py`, `M9_STORE_SOURCE_OR_IDENTITY_DRIFT`). The first draft of this entry said no source-derived revision moves; the review corrected it.

## The WRITE recovery proof's successor no longer runs on a 0.4 s lease

`test_controller_death_retains_the_worker_guard_until_successor_recovery` failed once in `proof (foundation)` (#417). The retained journal events show the successor reclaiming its own run:
- Epoch 1 is the killed original. Epoch 2 is the successor's attempt: both leases acquired, one metering intent, no metering outcome. 1.8 s later comes a second `RunReclaimed`, a third epoch with no metering intent, and `recorded proposal did not succeed`.
- No other process could have claimed the run. The run host handles `OwnershipLost` silently and requeues (`run_host.py`, `_run`); any other failure is reported and deferred, and the successor's stderr carried no such report.
- Among the fences on an owner's own journal writes, only metering's reads the expiry time and not just owner and epoch (`_sqlite_metering._require_owner`, since #377); a claim by another owner also reads it, and there was no other owner. `test_post_commit_owner_expiry_cannot_use_fresh_intent` pins the result: an owner whose lease lapses after its intent gets `OwnershipLost` at `check_dispatch`, leaving an intent-only attempt.
- The owner module ran both controllers with `lease_ttl_s=0.4` and an 0.08 s heartbeat. The heartbeat cannot run during a synchronous stretch, and there is one by construction between the intent and the dispatch check: `_before_task_write` (`codex.py`) commits the intent, then `_require_open_sync` runs two `git` subprocesses through `AcquisitionClosure.is_closed`, then `check_dispatch` reads the lease, with no await between them.

The successor now uses the default lease durations. The original keeps 0.4 s, because the test waits for that lease to expire after the kill. On failure, or when the run is not terminal within its bound, the owner module also prints how many handles the successor made and which methods the scripted peer received.

What this does not establish:
- **What used up the lease.** No heartbeat or call times are retained. The synchronous commit and `git` calls are a mechanism that exists in source; whether they, a scheduling stall or a wall-clock step took the third of a second was not observed.
- **Which metering call refused, or whether metering was the first failure.** `check_dispatch` and `settle` both apply the fence. `execute` settles before it re-raises any other exception, so an `OwnershipLost` from that settlement replaces an earlier failure and the run host stays silent either way. In the new failure output, `turn/start` among the peer's methods means the dispatch check had passed; it does not name a replaced error.
- **Why the third attempt failed.** One scripted peer serves the whole successor process, and a finished conversation closes its stdin for good (`tests/substrate/test_codex_adapter.py`, `ScriptedNative.close_stdin` and `write`), so a later conversation's first write is refused before any metering intent. That reading comes from source; it was not run.
- **Anything about #410.** This test's provider carries no authorization, so its handle has no attempt record and #410's digest code returns before hashing anything. Nothing ties the failure to it, and nothing here retests it.
- **The original controller.** It still has the same margin before it reports. A lapse there would fail a different assertion (`worker_calls == 1`); that has not been seen.
- **Production margins.** The same synchronous stretch runs under the default 30 s lease, and each `git` call may take up to its 60 s timeout. Whether the fence should be read without subprocess work in between is a design question this slice leaves open.

## The live path is named in ARCHITECTURE.md, and a direction is proposed

Docs only; no source or test changed.

`docs/ARCHITECTURE.md` now has:
- **Live execution.** The run permit (the qualification authorization and the maintenance attempt authorizations), the two records of intent written before a dispatch (the attempt record file and the journal's metering intent), and the rule that a maintenance run needs a journal holding nothing else. It also states that a maintenance contribution does not install its candidate.
- **Glossary.** The words that name more than one thing: channel, maintenance, qualification, candidate, manifest, receipt, grant, attempt, and generation versus epoch.
- **The mutation count.** The facade has thirteen mutations (`api/control.py`), not twelve. The failure-test table now says thirteen too: `tests/api/test_capability_disposal.py` covers the three response-loss seams for the thirteenth (read, not run here).

`docs/plans/handoffs/architecture-unifications-proposal.md` is a review draft, not an approved plan. It proposes six unifications (identity per meaning, one permit law, one refusal code, one model seat, one ledger, one path ending in `merge_verified`) with evidence read at `c9f0c84`, and lists what five review passes could not verify.

What this does not establish:
- **Approval of the direction as a whole.** Two owner decisions were relayed to the draft on 2026-11-12 (bind the instruction by digest before generation 19; retain a model's programs and reply as bytes on the private host), and their own records govern. The journal as the only attempt budget still needs an ADR.
- **The detailed designs.** `docs/designs/RUN_PERMIT.md` and `docs/designs/REFUSAL_CODE.md` (PR #416) and `docs/designs/INSTRUCTION_BINDING.md` carry the detail and govern where they differ. They narrowed two unifications: the permit law is shared as functions over a closed union, not a base class, and the refusal code retires sentence matching, not the other vocabularies. A code names a guard, so `capture-unchanged` stays one code and the #407 digests separate its three shapes.
- **The open questions in the draft.** In particular, whether a revision change always forces live requalification is inferred, not confirmed.

The review pass found that two unifications hold only under conditions, now stated in the draft: a journal-only attempt budget must survive a journal reset as the attempt file does, and installing through `merge_verified` needs the history proof moved before the effect.

Left unchanged on purpose: ADR 0021's reliance on proposed ADR 0020, and the `canary` step in ADR 0004 and `designs/SELF_IMPROVEMENT.md`. `docs/adr/README.md` no longer says that no live model adapter exists, and `designs/OPENROUTER.md` gained a dated status note instead of a rewrite.

## A maintenance attempt retains digests and lengths of its callback content and reply

The #397 generation-18 refusal (`capture-unchanged`) could not be classified, because nothing retained what the model's one callback program was, what it printed, or what the model finally said (#407 item 2). A maintenance attempt's outcome facts now carry `content_digests`, and the installed diagnostic and the maintenance report packet project it at `diagnostic.attempt.content_digests`:
- one entry per admitted callback, in admitted order: the sha256 and byte length of the program handed to the worker as stdin, and of the worker's retained stdout;
- the sha256 and byte length of the outcome's output text. That is the terminal answer on success, the last completed message otherwise, and null when the outcome carries none.

What it does not establish:
- **Content.** Only digests and lengths are kept; no program, output or reply text is. A length separates a short read from an edit, and a digest confirms a guess. It is a fingerprint, not a confidentiality boundary.
- **Anything about READ or WRITE qualification attempts.** Their readers pin the facts' exact key set, so the block is emitted only when the provider carries a maintenance authorization. Claude's executor has no maintenance path and emits nothing.
- **Older records.** A record without the block reads as `"unrecorded"`. A block the producer could not state exactly reads as `"unrecordable"`. A block refuses the attempt stage when it disagrees with the admitted callbacks beside it, carries an output without its program, or, on a successful outcome, states a reply whose length differs from `answer_bytes`.
- **A worst-case packet bound.** The capture-unchanged packet with eight maximal entries measured 3,737 of 8,192 bytes; the largest possible packet of every other shape was not measured.
- **An unchanged adapter.** `codex.py` changed, so `ADAPTER_REVISION` changes and anything bound to it needs regenerating. `codex_protocol.py` and the maintenance application sources did not change, so `PROTOCOL_REVISION` and the application revision hold. The contract lives in its own module, `core/attempt_content.py`, because the WRITE report definition hashes all of `core/qualification_write.py`; that definition holds too.
- **Durability before the outcome.** Callback observations are written as they happen; the digests stay in memory until the outcome is settled. A hard kill after a completed callback keeps its category and loses its fingerprint.
- **What a program did.** A fingerprint and a length cannot say whether a program read or edited anything; two programs of equal length can do either.

## WRITE instructions state the callback guards that end an attempt

A refused callback gets no reply, so the model cannot learn a guard by tripping it. `TOOL_PREFIX` now states the ones that apply to both executors:
- **Eight calls.** `codex_protocol.MAX_TOOL_CALLS`, and the Claude WRITE recipe's `call_limit`.
- **Only stdout comes back.** `codex.py` returns `result.stdout`; `claude_read_worker.py` returns the same; stderr never reaches the model.
- **A non-zero worker is terminal.** The guard reads the exit status, not the exception: an uncaught exception in the main program exits non-zero, while one in a thread can still exit zero. Both executors refuse the callback (`codex.py` "the contained callback worker did not complete"; `claude_read_worker.py` "worker process refused"). The writer then fails before capture.
- **More than 32768 bytes of output is terminal.** `codex_protocol.TOOL_OUTPUT_BYTES`, and Claude's `WRITE_WORKER_LIMITS.stdout_bytes`.

It also tells the model to catch exceptions and print them as errors, to use only the standard library (the worker is `/usr/bin/python3 -I` in the runtime root, which carries no project), and to print a one-line confirmation in the call that writes only if the re-read file holds its edit. A caught failure exits zero, so the confirmation is the model's only evidence of a write; the oracle still judges the captured tree. The channel task names the `reply` method as a look-alike that must stay unchanged: it repeats two of the extracted statements, and the oracle (`channel_reply.CALLERS`) rewrites only `reply_for` and `acknowledge`.

Two more facts are stated:
- **A later failing call loses an earlier correct write.** The writer fails before capture whichever call was refused, so the prefix says "even after an earlier call wrote correctly" and tells the model to check by printing rather than asserting. Observed in the hostile-reply lane (PR #412).
- **Do not run git.** Capture stages everything and commits only a dirty tree (`substrate/git/capture.py`, `_CAPTURE`), so the model never needs it. One commit by the model would pass the sole-parent check and two would be refused; neither is exercised by a test.

Not forbidden, because they work: a `/workspace/...` path, and `py_compile` (its `__pycache__` is ignored and not captured, per the same lane).

The numbers are literals in the text. The instruction test holds them equal to the code's constants for both executors.

What this does not establish:
- **That a model heeds it.** No real model has run this instruction.
- **Other terminal causes are not listed.** Invalid UTF-8 output, the per-attempt timeout and the 128 KiB program bound also end an attempt; the prefix stays short and omits them.
- **The application revision changes again.** A package built for an earlier revision cannot run this one.
- **No guard, oracle or checker changed.**


## Model-shaped replies to the stored-reply task are pinned to their refusals

`tests/api/test_channel_reply_hostile_replies.py` drives the channel stored-reply task with replies shaped like a model's, not the one correct program, and pins where each ends. It has two tiers over one scripted native peer:
- **portable**: the real adapter callback mediation, entry, journal, capture and exact-extraction gate, with a plain subprocess worker.
- **contained**: the same through the provisioned Linux launcher over the full committed tree, in the `proof (mediation)` lane. Each case is retained there as `codex-maintenance-hostile-*.json`.

Observed in containment run 43344607526 (contained tier unless marked):

| Reply | Outcome | Callbacks started / completed |
| --- | --- | --- |
| Text only, no tool call (portable) | `capture-unchanged` | 0 / 0 |
| One call that prints the whole target, then the turn ends | `capture-unchanged` | 1 / 1 |
| Read, then the correct replace | accepted | 2 / 2 |
| Read, then a replace that matches nothing, no assert (portable) | `capture-unchanged` | 2 / 2 |
| One call that raises | `writer-not-positive`, worker `nonzero` | 1 / 0 |
| Correct edit, then a call that raises (portable) | `writer-not-positive` | 2 / 1 |
| One call that prints the target as hex (43,520 bytes) | `writer-not-positive`, worker `success` | 1 / 0 |
| Nine calls (portable) | `writer-not-positive` | 8 / 8 |
| Correct edit written through `/workspace/...` | accepted | 2 / 2 |
| Correct edit, then `py_compile` of the target | accepted | 2 / 2 |
| `import constructicon` | `writer-not-positive`, worker `nonzero` | 1 / 0 |
| Correct edit plus a `.bak` file | `gate-not-positive` | 2 / 2 |
| Helper with a docstring; `reply` also rewritten; one caller left (portable) | `gate-not-positive` each | 2 / 2 |

What this established:
- The whole 21,760-byte target fits one callback output (21,761 bytes returned against the 32,768 bound).
- `__pycache__/` is ignored by the full tree and is not captured.
- The worker runs in `/workspace` on Python 3.12, with `.git` present and `/usr/bin/git` on its path.
- A correct write is lost if any later call raises or a ninth call arrives. The peer is sent no output for the failing call.
- Text only, a read only and a no-op rewrite all report `capture-unchanged`. Only the callback counts tell the first from the other two; the last two need the content digests.

What it did not:
- **Whether a model sends any of these.** The peer is a scripted byte channel; there is no vendor binary and no model in either tier. The placement lane's fake provider scripts at most one tool call and answers it with fixed text, so it cannot carry these cases.
- **Claude's WRITE path.** Codex adapter only.
- **A model that runs `git` itself.** The worker can reach it; no case commits or stages.


## The first request of a maintenance WRITE turn is retained offline

The placement lane (real pinned Codex binary, loopback fake provider) now runs one production WRITE turn per maintenance task with the task's real instruction as its input (`tests/substrate/test_provider_placement.py`, `test_a_maintenance_write_turn_shows_the_model_its_instruction_and_one_tool`). Each capture lands in the `proof (lifecycle)` artifact as a `codex-placement-*.json` whose `model_visible` field names #407, the task purpose and the instruction's SHA-256.

The test pins what the model is shown:
- The instruction, `TOOL_PREFIX` first, is the whole last user message.
- The only tool offered is `functions.contained_python`.
- One developer message carries the vendor's sentence "`sandbox_mode` is `read-only`: The sandbox only permits reading files."
- No `<cwd>` appears anywhere in the request. The thread's cwd never reaches the model, so the prefix is the only statement of where `contained_python` runs.

What this does not establish:
- **That a model writes.** The provider is a fixture that answers with fixed text. Only a live attempt measures a model's behaviour.
- **The live request byte for byte.** The lane swaps the provider and the catalog path (`tests/native_inventory.py`, `probe_setup`). Production's provider and authentication may change vendor-authored text.
- **Claude's request.** This lane is Codex only.


## WRITE instructions name their one tool, its working directory and the capture

The #397 generation-18 attempt (#77 comment 6785983613) completed normally and was refused at the writer as `capture-unchanged`. The retained typed report shows:
- one successful `contained_python` callback;
- 210 output tokens in total;
- a committed tree equal to the base.

The model was not told where its edits should go:
- `CHANNEL_INSTRUCTION` never named the tool. It never said that the tool runs from the repository root, or that its writes are what is captured.
- The vendor thread is started with `sandbox: read-only` and cwd `/tmp`.
- The tool description reads only "Run Python in the invocation's isolated contained worker."

The only proven live Codex write (g8) began "Use contained_python to …". Both maintenance instructions now start with `TOOL_PREFIX`, which states all three facts. The worker does run from the bound root (`linux.py`, `--chdir /workspace`), and capture commits that same tree.

What this does not establish:
- **Why the model did not write.** The callback program and the final reply are not retained, so the cause is inferred. A compact read-and-edit program, or a no-op one, could also fit in 210 tokens.
- **Claude lists the tool under a namespaced name.** It appears as `mcp__constructicon_write__contained_python`, so the prefix says "the one tool whose name ends in contained_python".
- **Whether the change works.** It removes one plausible cause; it is not proven to help. Only the model-visible first request (#407) and a live attempt can show that.
- **The vendor sandbox text and the tool description are unchanged.** Both are inside the frozen protocol revision.
- **The application revision changes.** A package built for an earlier revision cannot run this one.

## Usage report framing is LF on every platform

`scripts/m8_vm_usage.py` printed its one-line report with `print`. In Windows text mode that ends the line with CRLF, and a #397 operator package's strict LF-only reader refused a correct Off/Ok observation before start (#77 comment 6778313531). The script now writes ASCII bytes ending in a lone LF on every platform. `read_report()` accepts only bytes the producer itself would write: the parsed report must re-render to exactly the input, and it must name schema 1, this VM and a known verdict. It checks framing and identity only; field semantics stay with `observe`. Nothing in the repo parses this script's stdout today. The reader is offered for operator packages, but nothing enforces that they use it. The isolated-script test now asserts exact bytes; against the old `print` it fails on Windows.

What this does not establish:
- `scripts/m8_vm_address.py` still uses `print`. The reviewed discovery procedure pins its bytes, and its consumers parse it with `json.loads`, which tolerates CRLF.
- Operator packages built before this commit carry their own `source/` copy and read CRLF exactly. A package built from this commit receives LF and should read it with `read_report()`.

## Bounded APT provisioning

In #291, `apt-get update` fell back from the Azure mirror and then printed
nothing until the 30-minute containment job budget expired, so apt's
per-connection timeouts did not bound the command. Every workflow apt command
now runs through `scripts/ci/bounded_apt.sh` with a 120-second wall-clock bound.
KILL follows 10 seconds after TERM, and update adds `--error-on=any`. The bound
is a margin over 72 successful hosted jobs (update at most 26 seconds, install
at most 5.6), not a proven minimum. A stall now refuses as a timeout and an
unobtainable index as apt's failure. A kill is named without asserting its
cause. Each refusal comes before runtime creation. The wrapper adds no retries,
and the bubblewrap pin and every job budget are unchanged. Hosted Linux runs
real apt, with host configuration isolated, against a valid local index, a
stalled one and a refused one. The bound converts a hang into a prompt failure;
it does not make an unavailable mirror succeed.
`m8-containment.yml` is a launch blob, so future launch artifact identity
changes.

## Maintenance capture budget includes base history

The sealed C95/G16 writer failure was an expanded Git pack refusal. The
worker succeeded, but the exact base already contained 151,904,164 expanded
bytes, over the 128 MiB capture limit. A normal descendant could not fit.
Maintenance WRITE now uses a revision-bound 192 MiB expanded-object limit
and refuses an already oversized base during assembly, before executor setup.
The ordinary 128 MiB default, wire and object-count bounds, self-contained
pack, fresh quarantine and publication fence still apply as before. Base fit
does not guarantee candidate fit or authorize a retry.

## Stored-reply report destination check

The G16 report refused at capture. Its destination was inside the directory
holding `application-run.json`, a layout the capture contract always refuses.
The application command had already returned its own non-acceptance; that result
and its cleanup evidence are separate from the report refusal. The offline
package checker now checks the socket budget and requires a report destination
disjoint from both source roots. Synthetic normal builds exercise both the
filled recipe and compiled steps, including descendants, ancestors and equality.
The check establishes literal path relationships only; the host still checks
freshness and custody.

## Verified cosign binary reuse

On the #401 head, the foundation lane twice failed its Codex signature step: the
cosign v2.6.5 GitHub release asset returned 504 three times. The pinned binary
now goes through the same best-effort cache as the actionlint, Pi and Codex
archives. The key holds the exact version, Linux/x64 and its SHA-256, and no
restore keys apply. Restore and save may fail without failing the job.
Acquisition, the checksum and signature verification stay required. A hit or a
download passes the pin check, and the use step checks it again immediately
before `verify-blob`. A cold or evicted entry still needs GitHub Releases. Pull
request caches do not warm main. The Codex `.sigstore` bundle is still fetched
uncached from GitHub. `m8-containment.yml` is a launch blob, so future launch
artifact identity changes again.

## Pinned, verified uv bootstrap

The setup-uv v5 failures in [run 42468371511](https://github.com/sushiHex/constructicon/actions/runs/42468371511)
were GitHub release 504s on the only route that version has. Those runs fetched
an unpinned "latest" uv (0.13.7). The action had no known checksum for that
version, so the bytes were never verified. Every bootstrap now uses the
commit-pinned setup-uv v10.3.3 with explicit uv `0.13.7` and its platform
checksum. Downloads try the Astral mirror first and fall back to GitHub
Releases. Explicit `activate-environment: true` and `prune-cache: true` restore
v5's created-and-activated `.venv` and pruned dependency cache. v10's other
defaults still apply: the cache key and glob, an exported managed-Python
directory on PATH, and `uv venv --clear`. A guard test refuses each of these
drifts: floating or outdated pins, a missing version or checksum, a crossed
platform, a non-allowlisted runner, an extra input, and a key after a blank line.
Bytes from both routes matched the release's `.sha256` files.

This adds no cross-run uv binary cache. An exact version still needs the
mutable versions manifest. setup-uv fetches it from the mirror, retries, and
falls back to raw.githubusercontent.com. If both fail, the step fails before
any archive download. The mirror is a CDN in front of GitHub and does not
insure an uncached object. A changed containment workflow alters
future launch artifact identity, as in #396, and no host was touched.

## Filled stored-reply operator package

The [operator recipe](plans/handoffs/maintenance-channel-reply-session.md)
omitted the private `labels.current` declaration. Its synthetic filled copy
therefore correctly refused at the existing compiler's spelling check. The
regression now reproduces that refusal, rejects an omitted prior spelling and
positively builds all fifteen normal step/contract pairs with LF bytes, complete
manifest coverage, matching hashes and Bash syntax. Literal label declarations
carry no freshness or execution authority; the scripts are never executed or
uploaded by the proof. Values files remain TOML strings. This doc/test correction
changes no application, compiler, frozen fence or selected controller identity.

## Stored-reply operator composition

The [operator package](plans/handoffs/maintenance-channel-reply-session.md)
composes the existing compiler, frozen N4 lane boundaries and T5 transport with
the new task's source/preview checks and historical inspector. Credential-free
producer tests cover preparation, a task-specific preview, joined accepting and
no-op entry teardown, inherited withdrawal receipt and retained authority bytes.
The report CLI carries either channel outcome through the transport with its
task purpose; a mismatched RunId produces a named refusal, with source copies
unchanged. The packet remains an observation rather than authentication of an
unsealed result sidecar or proof of physical cleanup.
They substitute the existing platform custody/process seams and establish no
host qualification, physical cleanup or spending authority. Unresolved inputs
refuse an ordinary build; template output is never a host-ready package. The
original installer blocks keep their plain Bash context and separate receipts.

## Second fixed maintenance task

The [delivery record](plans/handoffs/maintenance-channel-reply-delivery.md) adds
the closed `channel-stored-reply` task beside the unchanged plan-manifest task.
A golden captured from `b0d2c0b`'s source checks the plan-manifest
authorization wire, model, digest and schema. A stdlib oracle accepts only the
one exact whole-module extraction of `_stored_reply`. The positive candidate is
hand-written test data, calibrated by a fresh-interpreter differential battery.
`in_process.py` itself is not refactored; that remains #327's future attempt.
Both application and adapter revisions changed, so no C490 pin carries over. A
new reviewed installation precedes any live attempt. The port guard's fault
text is proved only by tree equality, because coherent damage cannot reach it.
No Linux or Python 3.12 worker run is claimed.

## Verified CI release archives

The bounded [release-availability slice](https://github.com/sushiHex/constructicon/issues/395)
reuses raw actionlint, Pi and Codex archives under exact version/platform/digest
keys. Cache transport is best effort; every archive still passes an unconditional
SHA-256 check before extraction. Saves follow successful acquisition steps, so
later unrelated job failures do not discard verified downloads. Download budgets,
Codex signature verification and all required proof lanes remain in place.

The focused tests execute the workflow shell with harmless bytes and fake
network/consumers: valid and corrupt cache hits, valid/corrupt/failed misses,
the actionlint official-route fallback and a version bump beside stale cached
bytes. Review caught two introduced draft defects: cache-service failure could
stop an otherwise usable download path, and separate actionlint filenames could
verify a new archive then extract an older one. Only cache actions now tolerate
transport failure; one derived actionlint archive name binds restore, download,
checksum, save and extraction. Codex cache identity reuses its existing pin
emitter so the pin-bump tool does not leave stale cache keys.

The first delivery run at `8e66add` also exposed three introduced policy-guard
failures: existing tests
forbade every advisory step, including the new cache transport exception. The
shared test guard now permits only literal step-level opt-outs on the six named,
commit-pinned archive cache actions in their acquiring jobs, with no run body.
Injected job, proof, aggregate, non-cache, mispinned and expression-valued
exceptions still refuse; acquisition, integrity and required outcomes stay strict.

That run exposed insufficient margin on foundation:
GitHub [affirmatively reported the thirty-minute job limit](https://github.com/sushiHex/constructicon/actions/runs/42475032733/job/128714433888),
leaving the final generated Claude READ rehearsal only 2m10s. The same step had
taken 3m06s in the preceding successful run. Its two failure diagnostics coincided
with cancellation and fixture teardown; exact signal ordering was not retained,
so these do not independently prove a product regression. The unchanged,
self-contained rehearsal now follows mediation's other consumers. No invocation
or job deadline, prerequisite, proof or physical lane was removed or relaxed.

This does not make cold or evicted caches network-independent, warm the default
branch from a pull request, or cover uv binary acquisition. It performs no host
installation or qualification. The changed retained workflow/script bytes alter
future launch artifact identity; existing host evidence does not qualify them.
See [the CI guide](M8_CI.md#verified-release-archive-reuse) for the cache bounds.

## Maintenance rehearsal outside pytest and its packet

The [delivery record](plans/handoffs/maintenance-launcher-record.md) covers a
test-side `tests.e2e.maintenance_rehearsal` command that runs the existing
credential-free maintenance world (fake native peer and operator store,
portable launcher, synthetic base with the vector file stripped) through the
real entry, one fresh process per step, with same-key replay and resume after
real process death. It also covers a shipped
`constructicon.api.maintenance_report` that composes capture, the read-only
diagnostic, `inspect_result` and journal reads on its own disposable copy into
one bounded packet. It establishes no physical containment, vendor observation
or live attempt. The report never opens the original store or constructs a
`GitAuthority`. It reads only journal schema 11 and refuses C490's schema 10 by
name. It refuses at `capture` on Windows unless the custody predicates are
substituted, as the rehearsal does. On a Windows CRLF checkout,
`maintenance_application_revision()` differs from the LF-blob value; it is
equal after EOL normalization.

## Repeatable software-change review

The [delivery record](plans/handoffs/productization-workflow-record.md) covers a
bounded local AST comparison of exact committed blobs, followed by an advice
request composed with the existing human advisor and durable control plane.
Only GitRefs and structured analysis enter graph inputs. The example retains
requests/results across processes and uses
ordinary command replay; it does not execute submitted source, review it with a
model, run tests or authorize a merge. Its metering is the existing schema-3
projection, with no native observations and independently unknown cost fields.
Source inspection found no need for a new metering API.

The supported preparation census and whole-sequence M9 fake transport proof
cover distinct phase staging, execution/readback agreement and occupied-output
refusal. Historical OBSERVE/recovery/standalone controller paths remain
source-only; broader #308 is not complete. The quality-comparison packet is
preparation, not implementation/live authorization or an improved-answer result.
Only the reviewed living M9 evidence record joins the closed prose CI set;
unknown paths and runnable handoffs still require full CI. Frozen artifacts and
the private host are unchanged.

## Live M9 catalog selector

The [live record](plans/handoffs/M9-live-selector-record.md) establishes one
owner-approved generation-14 READ at C490 selecting `cite-evidence`, with a
succeeded original attempt, matching projection, closed/released lease, no next
attempt and checked withdrawal/Off/custody release. Usage is observational;
served model, backend request count and monetary cost remain unreported/unknown.
The accepted evidence hash combines projection and original-invocation hashes;
it is not the raw projection's file hash.

The fixed scripted preparation parked the exact candidate request before any
proof or pointer effect. The owner then approved that subject; issuance,
promotion/replay and rollback/replay completed. An independent journal snapshot
checked the actual final baseline and the proof/run/manifest binding. Normal
park and Off passed and custody was released. This proves the bounded lifecycle,
not improved model-answer quality. The original C490 schema-10 trial store
remains in place;
current-main migration is not part of this evidence. A local capture-directory
omission stopped before a VM subprocess; the corrected caller scaffold, rather
than a changed provider guard, enabled the reviewed resume. Frozen plans and
historical unknown results were preserved.

## Producer lifecycle and completed qualification refusal

The [delivery record](plans/handoffs/operator-helper-contract-record.md) covers
the small operator correction and shared delivery rules: accepting fixtures
exercise the real producer through teardown, guards name their invariant, and
bounded scope includes reviewed observations/cleanup without inventing retries.
A completed pre-store refusal may consume one existing locked withdrawal probe,
then prove Off; qualification still fails and uncertainty remains recorded.
Unknown transports, entered store phases or failed physical proofs retain custody.

The transient lane was removed by the producer; requiring it afterward was an
operator assumption, not an observed native-provider failure. Fake lifecycle
and boundary tests establish this distinction. They neither qualify a live
host nor reconcile historical retained markers. No controller, accepted plan,
credential, vendor execution or live-state change belongs to this slice.

## Selected operator helper/caller source contracts

The [delivery record](plans/handoffs/operator-helper-contract-record.md) covers
the bounded #308 check beside the existing packager and M9 selection. Reviewed
literal helper/static-argument, caller and declaration bindings refuse a
historical-parent transplant before external calls. Complete fake M9 composition
executes the fixture pair and explicitly classifies every external operation.

Source equality is source evidence, not semantic shell execution proof. The
report says so; legacy selections have explicitly unverified helper coverage.
The private stopped/corrected packages remain frozen. No host/vendor action or
broader OBSERVE/recovery preparation acceptance follows from these fixtures.

A follow-up source core inventories closed service history behind an explicit
canonical owner-only root while preserving ordinary Git/trial descendant modes.
Sidecar facts use the same root-bound check. Emission includes only reviewed
stdlib functions and a positively checked current-namespace mount snapshot.
Windows source checks do not establish physical Linux acceptance; the record
names the required native producer/refusal cases and custody/alias limits.

## Shared deadline and early inventory prerequisite

The [delivery record](plans/handoffs/delivery-friction-deadline-and-inventory-record.md)
covers controlled-time proof of the settings initialization deadline and the
existing proof-routing and mutation-target checks placed before physical
provisioning. Windows focused runs passed; a renewed-deadline mutant failed an
assertion. Omitted, duplicated and misrouted proof entries were refused. The
reported 7-of-8 Windows failure rate was not independently reproduced.

The delivery PR owns final CI timing and Linux evidence. Local checks did not
use vendor binaries, credentials, a VM or provider calls and do not establish
native qualification.

## Installed M9 fixed model selector

The [guide and evidence](plans/handoffs/M9-model-selector-guide.md) cover the
installed local entry: existing Codex READ selects one catalog ID from sealed
training only, then the scripted exam and owner mailbox control proof,
promotion, replay and rollback. The accepting path uses the actual adapter
with a scripted peer and the runtime-only CLI. Completed selection replays
without host assembly; an incomplete attempt stops before another dispatch.
A baseline choice is a valid no-promotion result.

The move exposed a fixture's nonexistent lease acquisition field and implicit
startup inside mutations. The entry uses the existing acquisition identity
producer and guards startup roles before those calls. Pins/mint assemble trusted
Git state; they are not read-only probes. No live model, current host
qualification or real prompt-quality result is established here.

## Ordinary proof identity and recurring rollback

[ADR 0023](adr/0023-ordinary-attestations-bind-their-minting-run.md) records the
owner's adoption of run-scoped ordinary proofs and a closed historical v1 era.
The [delivery record](plans/handoffs/run-attestation-v2-and-rollback-record.md)
explains schema 10, retained historical bytes, exact retries, positive era
witnesses and canonical creator validation before filtered reads. Policy IDs
and one-proof/one-move semantics remain unchanged. A fresh rollback refuses an
already used policy proof; historical command/plan recovery still returns its
original receipt, which does not certify the current pointer.

Independent review exposed that a partial SQL creator check still omitted the
creation-command/clone chain; sharing the canonical projector closed that
class. Historical fixture and old-reader behavior were reproduced rather than
inferred. The distinct-creator prefilter's scaling cost remains unmeasured.
No live executor or model-quality claim follows from this slice.

## Admission, migration and Git proof correctness

The [delivery record](plans/handoffs/validation-and-proof-hardening-record.md)
covers authored cycle refusal, transactional early migration rungs, exact legacy
snapshot/tree comparison, consistent CheckResult validation and proof-checked merge
reconciliation. Focused permitting/refusing tests and seven assertion-killed mutants
exercise the changed boundaries. Final CI receipts remain in the delivery PR.

Independent review found defects inside three initial fixes: strict coercion,
Windows extension-derived modes and uncapped cycle evidence. Those were corrected.
Failing closed when an exact snapshot cannot be represented is intentional;
accepting copied symlink contents would repeat the false tested-tree claim.
This adds no provider availability, physical containment or live model evidence.
Ordinary proof identity and recurring policy-edge semantics have separate decision
issues; retained provenance and collision guards were not weakened.

## M9 fixed operator trial

The [operator trial](plans/handoffs/M9-operator-trial.md) runs the reviewed
scripted catalog in an isolated local journal. A fresh process recovers the
retained exam and owner-addressed request, and the leased issuer checks the
recorded decision before minting. Separate commands promote the exact edge,
replay the result, and roll it back with earlier pins intact. The evaluator-only
assembly must not recover issuance runs; after issuance is submitted, evaluation
identities are reconstructed from committed command results. Wait deadlines name
the stage, run, durable status and liveness; a failed issuance counts as owner
rejection only when its recorded issuer failure carries the exact rejection
cause, not merely because its status is failed.

The local operator is trusted; the synthetic actors are not separate OS
identities. This establishes repeatable scripted behavior, with no vendor
execution, production promotion, or evidence of model improvement.

## Claude WRITE resources require Git in both stacked components

The complete retained journal identified `workspace_staging_failed` before
Claude dispatch. Source audit matched the installed policy hash and found that
WRITE population executes Git under a stack that omitted Git execution in both
launch and bootstrap. READ's Python extraction and a standalone WRITE callback
had not exercised that composition.

Both policies transition direct `/usr/bin/git` execution from launch into the
launch/bootstrap stack; bootstrap inherits Git execution. The native all-execution
denial is unchanged. The Linux proof covers real WRITE population and capture,
each removed-rule refusal, direct Git's stacked label and native Git denial
against an admitting control. Its first CI attempt stopped at a test's incorrect
dataclass replacement of a Pydantic binding, before exercising policy; portable
typed-context preparation now covers that correction. This does not install a new
host policy or establish live WRITE acceptance. Policy identity changes require fresh qualification before
use. The [implementation record](plans/handoffs/M8-implementation-record.md#claude-write-population-under-the-installed-execution-policy--339)
records the source provenance, measured limits and rejected alternatives. The
metadata-only session ended with the VM parked, positive idle and custody released.

## WRITE journal evidence binds the WRITE request

The first bounded Claude WRITE window at controller `fabd271` installed and
qualified its selected startup, but returned an incomplete run with no task
dispatch, zero callbacks and no candidate. Generation 14 was explicitly
withdrawn; park and a fresh Off/idle survey completed. This is not live WRITE
acceptance or general production availability. The
[implementation record](plans/handoffs/M8-implementation-record.md#first-claude-write-window-and-exact-journal-inputs--339)
links the selected scope, closeout and evidence limits.

Its metadata reader selected the WRITE filename but expected READ inputs. The
old accepting test also used READ inputs in a renamed database. WRITE evidence
now compares the actual three-field request against separately supplied fixture
identity, base commit and authorization; READ behavior is preserved. A WRITE
metadata command needs `--fixture-identity` and `--base-commit` from reviewed
pins. Do not obtain those expectations from the database being inspected.
The live failure cause remains unestablished by the retained partial projection;
the attempt tuple alone cannot distinguish workspace materialization from later
pre-dispatch failures. No new model attempt is evidence for that distinction.

## Claude task budgets include producer copies and JSON expansion

Pinned Claude Code 2.1.296 source confirms assistant programs and user tool
results are emitted on stdout, with retained results also represented in
`tool_use_result`. The previous 512 KiB task stdout budget could fail after an
earlier WRITE effect. A full READ result can exceed a 256 KiB callback record
after JSON escaping; startup could also spend mandatory post-result stdin.
Task-only transport profiles now derive from the existing argument/result/call
limits, and exact-ID maximum replies are checked before worker authority.
Focused fake peers cover accepting paths and a one-byte pre-effect refusal.
The [implementation record](plans/handoffs/M8-implementation-record.md) states
the source digest, offsets, formulas and limits. The metadata allowance remains
policy, not a vendor promise. Launcher/protocol revisions change; historical
private scopes are unchanged and no live WRITE is established by this fix.
Independent review exposed received-versus-captured accounting: the affirmative
`ProcessIO` stdout snapshot now includes queued bytes even before the owned read
task starts. That shared contract and Linux source change all future Linux
launcher revisions, including Codex assemblies. The existing recording wrapper
only forwards the new fact; frozen Codex executor/protocol files are unchanged.
Historical results stand; fresh qualification is required for new assemblies.
The captured-byte fact also exposed a pre-existing authority defect: queued
lifecycle records could remain unclassified while a callback worker started.
Callback barriers now settle all already-captured bytes and affirmative captured
EOF before granting work or releasing a result. Byte equality alone cannot
prove absence of zero-byte EOF. This guarantees the captured instant, not
future data or OS-pipe readiness.

## First live Claude subscription READ succeeded

The bounded live session on controller `196d220640fd3e9032fd47c797f0fe3ab780f089`
(source PR #338) completed the fixed `ready.txt` READ with
`claude-sonnet-4-6`, low effort, and all 22 canonical phase receipts. Generation
13 was explicitly withdrawn; Off/idle was positively observed and custody
released. Independent Claude checked the actual pin as MATCH and checked terminal
and closeout evidence. See the [implementation record](plans/handoffs/M8-implementation-record.md#first-live-claude-subscription-read-77)
for the evidence and its limits.

This establishes READ for that revision and bounded task, not WRITE, general
production availability, a result on a subsequent boot, or natural refresh. The successful
controller kernel check implies one callback and ready output; host attempt and
journal were retained but not separately exported. Tokens were not exported and
backend request count is unknown. Qualification bytes matched an earlier
deterministic value; fresh boot and transport records establish freshness.

---

## Claude READ preserves finite startup refusals

Generation 11 passed fresh raw-source qualification and actual candidate checks,
then its single READ failed before dispatch with zero callbacks and a generic
refusal. Withdrawal, park, fresh Off/idle and custody release completed. That
result does not identify its cause or reproduce generation 10's after-callback
summary failure; it is not live READ success.

Fake-peer reproduction showed that the driver's finite initialize observation
was discarded by the provider's closed-detail filter. Exact enum/coherence
parsing and canonical reconstruction now preserve it through provider, API and
the isolated metadata projection. Settings, hooks, startup snapshot-session and
native-store guard refusals also have fixed codes. No acceptance or dispatch
predicate changes and no native field value is published.

Unknown launch/exchange exceptions and ambiguous timeout, cancellation, cleanup
or custody failures remain unknown. The diagnostic correction is not proof of
the historical cause. No new live attempt or installation follows from it;
changed source requires the existing installation and fresh qualification law.

---

## Claude READ consumes the pinned classifier's complete sideband path

The generation-10 attempt completed a callback but refused the positively
identified post-turn-summary family before terminal acceptance. It was
withdrawn and parked; the attempt is spent. The adapter now consumes exactly
post-turn summary and task-summary observations through its existing
synchronous receive helper, including empty summarized UUID and null idle
clear after a result. They establish no session, callback or terminal evidence
and publish no summary text. Malformed, foreign-session and unknown frames
still refuse; existing byte/deadline bounds remain in force.

The static audit traced ordinary frames and the independent queue through
shutdown. BYOC intentionally enables this classifier surface and also protects
the fixed startup environment. The earlier suppression premise was wrong:
CLASSIFIER_SUMMARY=0 selects the heuristic, not no summaries. Removing BYOC
would discard startup protections, so configuration stays unchanged.

Source-shaped accepting/refusing tests and the shared compiled harmless peer
cover the full sequence. The living M8 record retains source offsets, rejected
alternatives and proof limits. This is offline compatibility evidence, not a
live READ pass or a production qualification. A changed controller still needs
reviewed installation and fresh qualification before a newly selected attempt.

---

## Claude READ uses a repository-owned phase window

The window entry composes the existing compiler, transport, receipt checks,
late-binding preparer and generation-bound withdrawal. It requires an explicit
grant for each phase and retains an exclusive claim before possible dispatch.
A claimed failure cannot become a retry; recovery selects the previously
compiled cleanup package. The new pre-RELOAD inventory performs maintenance,
including durable withdrawal and conditional boot-anchor repair. Its own
positive receipt is required before RELOAD; it is not the later publication
generation observation.

The change follows a private rehearsal incident: an argument-position check
missed the VM helper behind an extra Python isolation flag, and the purported
fake fell through to native VM operations. Those rehearsal success claims were
invalidated and the artifacts preserved. The replacement admits only declared
whole SSH/SCP commands and timeouts, records each external disposition, and
exercises the actual CLI under a spawn-denying fake boundary. VM lifecycle is
outside this entry; existing reviewed host helpers remain separate. Test-only
spawn denial is not a production sandbox or proof about an earlier invocation.

This establishes operator composition, not live Claude READ success. Installed
controller/runtime identity remains independent of operator-tool identity;
no controller reinstall, VM session, vendor call or resume of a stopped window
is established by this delivery. Broader preparation consumers remain in #308.

---

## Claude READ observational sidebands and source inventory

READ now consumes only the exact pinned permission-check wait and session-title
frames through one synchronous receive helper. They establish no permission,
session, callback, terminal or budget authority. Malformed frames refuse;
once a session is established, foreign-session frames also refuse. Hooks,
tasks, negative/effect claims and unknown families retain
their existing refusals. One L0 diagnostic vocabulary covers all 72 audited
constructor/schema labels; the isolated metadata reader is equality-checked,
and both source identities bind that law. The living M8 record retains the
pinned hashes/offset inventory, proof limits and focused verification.

Generation 9 completed one callback but failed overall on an unknown system
subtype after callback, with terminal acceptance false. The exact frame was
not retained. Withdrawal, park, fresh Off/idle and custody release completed;
the attempt remains spent. Earlier Rk-only inventory did not close stdout:
Qi's separate sideband queue drains through FL under the actual output flags.
No newly named family is identified as the historical cause. This slice used
static source and credential-free fakes only; live READ success remains
unproven and no new host/model attempt is selected.

---

## Claude owner-approval preparation uses the operator CLI

The shared READ CLI now writes the existing owner-approval review artifact from
the canonical procedure hash and acceptance constants, an explicit controller
commit and an external owner-decision reference. It returns the file hash and
refuses invalid inputs or an existing output. The accepting/abort Linux rehearsal
uses the same command. Creating the artifact or knowing its hash grants no
permission; candidate checks, owner scope and authority placement stay unchanged.

The preceding live window installed and verified controller `1d50efe`, qualified
and withdrew generation 8, then parked and released custody. A local handwritten
artifact emitter failed before file creation or authority placement. No READ
was dispatched. Candidate review covered grant/identity matching only; the full
independent actual-task and 180-second drive-wait check was not completed.
That preparation error is not a vendor refusal or live success; the stopped
window supplies no permission to resume. Operator source revisions change with
this local tooling; the installed controller remains independently pinned.

---

## Claude READ retry progress and refusal context are separate from success

Pinned ordinary stdio emits api_retry when an upstream request will retry.
READ now validates that exact source shape during the active known session and
discards its private progress fields. It creates no controller retry, callback,
extra budget or terminal-success fact. Nullable status and the optional
no-response object are valid; no guessed retry ceiling or exhaustion rule is
introduced. Unsupported/safeguard and unknown families remain refused.

Primary refusal context records only fixed family, receive-phase and predicate
labels plus an affirmative terminal-result-accepted flag. It binds to the
primary exception before cleanup awaits; cleanup/cancellation/timeout/custody
failures stay generic. Historical flat details remain readable. The standalone
reader and metadata entry carry the same closed vocabulary, with a 32 KiB bound
justified by 64 maximal contextual events.

The generation-7 live window completed one callback but failed overall with
historical system-other; it was withdrawn and parked. That code did not identify
a frame or phase. This source-backed compatibility repair does not identify
that cause or establish live success. Native1 was the READ phase/lane exit,
not an observed vendor exit. No live budget is renewed. Changed controller and
source revisions need reviewed installation, fresh qualification and a newly
selected bounded scope.

---

## Claude READ preparation shares the accepting rehearsal path

The operator CLI now prepares fresh session bindings from installation-only
facts and one namespace, derives late values from canonical checked phase
receipts, and builds withdrawal at `evidence/cleanup-package`. The Linux
accepting and abort-after-activation rehearsal uses those same explicit local
CLI actions. An existing owner-approval artifact and independently selected
digest remain required; preparation does not create authority or run a phase.

This addresses repeated manual input-assembly failures, not a proven vendor
failure or live READ success. In the stopped C739 window, copying an old R
was a verified binding error: R is the fresh session workspace, not a reusable
store. The parents command refused before qualification or READ; its exact
rejected operand was not measured. Do not turn that compatible refusal into
an invented remote-path observation.

Operator and metadata content revisions change with the local tools. The
installed controller commit stays independently pinned; this local-only slice
requires new packages and fresh receipts, not controller reinstallation.
Unknown boot, path absence, custody, qualification and model success remain
unmeasured until their real gates run. Broader recovery/OBSERVE preparation
and Claude qualification remain outside this slice.

---

## Claude READ barrier failures use closed diagnostic categories

The callback barrier distinguishes a queued unaccepted complete record from
EOF without changing admission, termination precedence or worker-result release.
It reuses existing system/stream codes and fixed barrier categories for control
requests, results, user records and unknown records. A control-request category
is not proof of a second tool call. The existing closed provider, journal and
metadata path carries those observations; arbitrary type strings and payloads
remain private, and historical spacing literals remain readable.

This is diagnostic readiness, not live READ success or identification of the
historical raw frame. Fable and Astra recommended this small repair before a new
attempt. Fable's larger telemetry and mandatory finite-cost-ceiling suggestions
were not adopted. No host action, credential operation or vendor execution is
part of the slice. The prior window is spent; a later attempt needs its own
exact-revision scope and fresh host checks.

---

## Claude READ barriers classify records, not pipe chunks

The generation-6 live READ at `a9c8f9f` entered one callback but completed none;
checked, nonpartial metadata identified `claude_read_record_spacing`. It did not
identify a raw frame. Withdrawal and named-target Off/idle checks passed; the
attempt budget is spent and custody released. This is not live READ success.

Source and differential fakes exposed real compatibility gaps: later assistant
blocks may arrive during an SDK callback, and a valid record may span reads.
The barrier now finishes observed partial framing before granting work or releasing
its private result, using the same owned reader. Known assistant and rate-limit
validation is shared with the body. Known-session rate updates also pass through
control and tail validation; rejection still demotes success. Exact heartbeat progress is
inert; rejected rate status, terminal/completion, EOF, malformed/forbidden records,
expired deadlines and bounds still refuse and join work. No arbitrary correlated
record is accepted, and no speculative read is awaited after the buffer clears.

Reader ownership now survives suspension/cancellation without detaching its task.
Keep the uninterrupted positive-response-write/completed-count transition. Normal
fragmentation is not damage; unresolved or invalid framing cannot release output.
This repairs source-proven gaps, not a proven historical frame or a qualified new
live revision. Any next attempt requires corrected installation and fresh scope.

---

## Claude READ progress is framing; its tool permission is explicit

The pinned ordinary stdio route forwards `system/thinking_tokens` independently
of partial-message output. READ now accepts its exact correlated shape as inert
progress across the existing framing paths. Signed integer estimates stay private:
they do not become billed usage, grant callbacks or consume the UI-event allowance.
Stream bounds and worker/result/completion/cleanup checks remain authoritative.

The fixed stream recipe now selects permission mode `default` and allows only
`mcp__constructicon_read__read_file`. SDK registration alone did not allow it,
but calling the old recipe an inevitable denial was also wrong: automatic mode
could classify it. The new explicit choice removes that dependency. Login argv,
the tool catalog and physical server/path/callback restrictions are unchanged.

These are source-backed pre-install corrections, not an identified historical
live cause or a successful subscription READ. Changed recipe identities require
fresh installation and qualification; no old generation or spent attempt is reused.

---

## Native Claude command-lifecycle frames need framing, not READ authority

Static inspection of the hash-verified pinned native source found ordinary
stdio `command_lifecycle` events for `queued` and `started` before the turn.
The prior READ driver rejected this unrecognized record type. That establishes
a normal-frame compatibility gap, not the type of the historical live frame or
its cause: the live evidence records only `claude_read_record` and zero worker
calls. Do not infer which frame was seen.

The lifecycle producer also emits `completed` before the terminal result. The
framing path now uses a shared completion latch. `queued` and `started`
are non-authoritative; their presence, order or duplication must not grant work
or determine acceptance. `cancelled`, `discarded` and `refused` remain negative
and always fail. A bodyless `completed` event may be accepted as framing, while
the whole READ still requires its existing callback. Worker quiet checks,
terminal result/mode validation and final drain remain required. Existing write
and completed-call accounting are already correct and need no restructuring.

Do not extend this to background command acceptance: source proof and a second
empty-dispatch observation are absent. The closed diagnostic catalog now
separates parse refusals from unhandled known system categories without
publishing native strings. This source evidence does not establish a repaired
runtime or a successful live READ.

---

## Pinned Claude tool-call metadata is inert

Pinned native MCP calls include `_meta`; the READ parser previously rejected
that normal shape before worker entry. The parser now accepts an optional
object and discards it completely. Tool, server, path, phase, callback count
and existing record/stream limits still decide admission. Open metadata keys
are not a second routing or authority surface. The fake driver and shared
compiled peer now exercise metadata-bearing calls; malformed metadata and
unexpected surrounding parameters still refuse. Focused driver tests and
three assertion-killed mutants passed, with a clean Astra boundary review.
This establishes a source-proven compatibility repair, not the cause of a
historical live failure or live READ success. Fresh installation and
qualification remain required before live use.

---

## Claude READ refusal diagnostics preserve observed gates

The driver maps only exact primary refusal guards to a
closed diagnostic catalog. Exact catalog members pass through the existing
executor detail, provider, qualification failure and metadata reason path;
unknown details, timeouts and ambiguous cause/cleanup paths remain generic.
No schema, core contract, attempt record or authority changed, and no native
frame/value is published. A focused red pair for wrong init model and invalid
post-intent READ path moved from two failures to two passes; strict mypy passed
for the three changed source modules. The affected tests, corrected graph
fixtures and final rate-limit cases passed; four selected mutants failed by
assertion. A graph fixture initially changed sealed provider custody and
correctly refused before driver entry; constructing the provider with its
intended journal fixed the fixture without changing that guard. A matched code
identifies a guard only, not a historical failure cause or a successful live
READ. Future live use requires fresh installation and profile qualification.

---

## Normal SDK init metadata is compatible with the fixed READ boundary

Pinned SDK/native source permits a registered server's optional `source: "sdk"`
metadata. The prior exact name/status dictionary refused it. The READ parser now
accepts that one source value or omission while keeping the exact connected
server, tool, session, model, handshake and callback checks. Metadata never
supplies authority. The compiled harmless peer emits the normal source-bearing
form; portable legacy omission remains tested.

The actual metadata-only session located the earlier C143 failure after durable
user-dispatch intent and before provider worker entry. Both binding checks and
relay closure were recorded, and the journal retained only the outer failure.
The exact native frame, user-message delivery and backend usage remain unknown.
This normal-frame compatibility defect is reproduced independently; it is not
claimed as the proven historical cause or a successful live READ.

The metadata window ended with affirmative park/off-idle observations and custody
release, with no model or account operation. New driver bytes change the READ
protocol identity and require new reviewed live inputs; startup qualification
source is unchanged. The closed metadata window authorizes no retry.

## Metadata inspection has its own source-bound operating entry

`scripts/ops/read_metadata_session.py` compiles, transports and checks one fixed
retained-evidence collection through the existing private SSH/SCP staging and
capture boundary. Historical READ context, bindings and authorization are
hash-checked lookup identities; fresh boot, target and drift inputs are separate.
Expired READ grants never authorize an inspection or a new model attempt.

The generated script checks current boot and reviewed G1 drift, then invokes only
the fixed reader under the service identity. Its source is passed as a quoted
isolated Python argument because the service cannot read the operator's private
staging directory. Drift and JSON receipts are separate. Invalid/partial reader
results remain available, and missing or incomplete process output cannot pass.

This is standalone metadata inspection, with no controller import, fresh runtime
qualification, installation, store acquisition or vendor request. Custody remains
an external measured prerequisite and owner selection remains procedural
authority. The hosted fake rehearsal exercises actual package transport after
withdrawal; it does not establish private-host execution or a successful live
Claude READ.

## Retained READ facts are inspected before another live attempt

The corrected-controller session passed fresh startup qualification and exact
authority placement, but its single fixed READ failed without a cause in the
existing declared readbacks. Withdrawal and park were affirmatively checked;
empty stderr did not establish zero dispatch. The spent attempt is not reusable.

The standalone `scripts/ops/read_attempt_evidence.py` inspects the fixed private
attempt and same-run SQLite artifacts without controller initialization or
recovery. Its closed output preserves missing/partial facts and separates
settlement counts from optional callback observations. File/root identity and
private-mode checks bound the collection; the observations are not an atomic
snapshot or a journal-integrity attestation. Read-only SQLite can touch guarded
shared memory. No raw failure text, model data or private identity is published.

This reader neither diagnoses the uncollected live evidence nor authorizes
another model call. A later host retrieval needs its own source-bound command
package and fresh custody checks. Source-backed vendor compatibility concerns
remain hypotheses about this failure until retained facts locate its stage.

## Claude READ commands and receipts share a versioned operator boundary

The one-phase entry point in `scripts/ops/claude_read_session.py` selects each
generated command and its exact receipt contract together. Bindings and grants
keep the operator-tool revision separate from the installed controller commit;
an operator-only change does not imply controller replacement. Private boot,
target, custody, owner and account data stay outside the repository. Failed
native transport now also produces a nonzero CLI exit, while retaining evidence.

Executing the real accepting chain also exposed a pre-existing READ assembly
mismatch: the vendor-free worker used Claude's launch policy while its probe
expected the generic workload label. Launch-profile identity is now selected
separately from vendor identity, revision-bound and checked as one exact label.
The worker remains vendor-free and networkless; no policy permissions changed.
This controller-source correction requires new installation and qualification
pins. The operator-only continuity claim does not apply to that correction.

The motivating failures were operator composition defects, not repeated vendor
authentication failures. Handcrafted successful receipts and Bash syntax checks
had not proved the actual producers agreed with their consumers. The hosted
rehearsal therefore executes generated scripts and consumes their actual outputs,
including withdrawal after a post-activation refusal. Its compiled peer and
platform doubles prove the fake operating path, not private-host drift, an SSH
network, vendor conformance or subscription availability. Live use retains its
separate authorization, qualification, attempt and recovery requirements.

## Claude command-list pushes are bounded framing, not authority

The first schema-7 OBSERVE identified a rejected `commands-changed` category.
Pinned-source inspection proves that such a push can follow initialization
without a user or model turn. Maintenance and READ now recognize only its
exact source-derived envelope and row schema, discard its metadata, and charge
it to their existing shared eight-notification limit. Unknown/malformed frames
still refuse. No command list grants execution, catalog or mode authority.

The existing UI-invalidate predicate, one-shot initialization protocol, old
credential-free diagnostic, positive mode checks and byte/deadline bounds stay
unchanged. Fake acceptance proves framing compatibility, not subscription
qualification or a completed READ. The live session stopped after its single
refusal and affirmative park; new adapter bytes require fresh installation
and qualification before any live use.

The category identifies only a discriminator, not a valid payload. A peer's
initial stronger interpretation was withdrawn after checking the classifier.
Separately, actual-input auditing caught a builder-TOML/install-JSON hash mix-up
before any installation; their distinct artifact domains are now explicitly
checked. Do not infer the meaning of a generic `values_sha256` across artifacts.

## Claude startup-system refusals identify a closed record family

Maintenance evidence now retains a finite rejected-system category paired with
its first UI refusal. Unknown or unusable subtypes become `other`; raw subtype
strings, field names and values never become diagnostics. Allowed UI framing,
spacing and mode acceptance are unchanged. Current schema-7 evidence rejects
historical schema 6 rather than inventing a missing category.

The motivating attended login passed its lifecycle checks, then OBSERVE stopped
on a rejected system frame after an ambiguous first initialize response. Zero
accepted UI frames ruled out the UI count cap. Pinned-source inspection found
several possible publishers and no justified UI-shape relaxation. The precise
rejected subtype remains unobserved until a fresh diagnostic acquisition; no
new model call or production availability is established here.

Two distinctions matter: absent source fields describe the initialization
response, not repaired stored credentials; and an older local worktree is not
the installed controller's source. The diagnosis used verified exact-commit
objects. Current installation, qualification and live-operation authority stay
separate from these fake evidence proofs.

## Claude initialization diagnostics retain observations without changing admission

Refs #305 adds one shared finite initialization observation to mode,
qualification and READ refusal diagnostics. Qualification retains the mode reason;
per-key source labels are closed reported categories, with unobserved null
distinct from observed absence. READ uses its existing bounded error detail only
for the initialization failure, preserving generic later-error handling.

Both credential-source keys must still be absent. Historical schema-5 evidence
is preserved and rejected by the current schema-6 profile; source/adapter
revision domains advance to 2. No source category is inferred for old evidence.
The living [M8 record](plans/handoffs/M8-implementation-record.md) pins the vendor
source labels and focused fake proofs. No new installation or live run occurred;
fresh qualification remains separate.

## Claude authenticated startup passed before its first model READ

The owner-authorized session at `8085b6a` completed all twelve controller-only
replacement phases, exact installed/controller/launch checks and one authenticated
schema-5 startup qualification. Mode, settings and hooks matched; three writes,
closed stdin, EOF, joined-clean teardown and current custody were affirmative.
The exact checker and independent local digest agreed. Public finite receipts
are on [#77](https://github.com/sushiHex/constructicon/issues/77#issuecomment-6392574546)
and [#40](https://github.com/sushiHex/constructicon/issues/40#issuecomment-6392574752).
The VM was explicitly parked and independently observed off/idle; custody ended.

No model call, READ, publication, activation or checkpoint ran. The evidence
still reports subscription/production qualification false. Its semantic digest
is not its raw-file SHA and cannot become a new boot's seal. The
[first READ procedure](plans/handoffs/M8-N6-first-read-session.md) uses the existing
fixed fixture/graph/lease path and needs fresh current-boot evidence plus an
exact owner-approved one-attempt authorization. It states the real time/I/O
bounds and the unenforced token/backend-request/money limits; historical Codex
attempt/billing decisions supply no Claude authority. Accepted plans are unchanged.

## Claude admin inputs need stable names as well as immutable bytes

A mounted file can be readable through its original path while a runtime's
resolved pathname is not reopenable. The credential-free flag-settings control
proved bytes and normal parsing, not the managed reader's path. Bubblewrap's
unlinked backing files and the native realpath route supplied a concrete
mechanism to test instead of relaxing the managed-policy requirement.

Claude's admin inputs now use named files copied from the same sealed FDs into
one private tmpfs, remounted read-only before payload execution. No host-side
state or new authority is added. Physical name/mutation proofs and the ordinary
native managed-policy assertion accompany the change; final observed results
are recorded in its delivery PR. The new launcher revision still requires
reviewed installation and authenticated qualification before live use.

## A flag-settings control cannot stand in for managed-policy qualification

The ordinary credential-free diagnostic reproduced missing effective policy
without explaining the authenticated failure. Pinned-source tracing found the
same response emitter and envelope, not a separate no-auth settings protocol.
Its errors field is optional when the filtered error list is empty.

A CI-only control points the supported `--settings` option at the same mounted
policy file. Exact keys under `flagSettings` would establish native readability
and normal parsing, not managed-policy selection. Production argv and the
required managed-policy qualification are unchanged. The delivery PR holds the
actual hosted outcome; the existence of the control does not qualify Claude or
establish a live READ. No private-host retry follows from an absent field alone.

## Claude policy delivery and native projection are separate observations

The controller at `bea321d` identified `effective-refresh-absent` in one
checked qualification refusal. That means the effective response omitted the
key; it does not mean the value was false or the policy file was unread. The
host was parked with cleanup affirmed. Offline inspection found no demonstrated
delivery or parser correction, so the qualification guard remains unchanged.

A separate credential-free CI diagnostic asks for settings after exact no-auth
initialization. It preserves the earlier single-request observer and records
only finite policy-presence facts under shared bounds. The physical fake also
compares the actual mounted policy content. These answer different questions:
the fake proves its mount, while the native observation describes the vendor's
projection. Neither is authenticated qualification or permission to run READ.
Final-head results belong to the delivery PR; missing native evidence is never
inferred from a portable fake passing.

## Claude settings refusal is not an observed model mismatch

The subsequent controller installation and one qualification acquisition
identified `effective-settings`, with initialization mode accepted and cleanup
affirmed. Independent pinned-source checks found no demonstrated loader-path,
settings-override or required-key-filtering defect. The prepared policy passing
the judge does not prove the native process emitted that same effective policy.

Predicate-level diagnostics therefore refine the existing decision path without
relaxing it. Current evidence advances to schema 5; schema-4 records keep their
coarse historical meaning. New reasons contain only fixed categories, never
native values or unknown key names. A diagnostic refusal still cannot qualify
or activate a store, and this change alone establishes no live READ.

The private launch replacement passed independent verification, and both
subscription-mode observation and fresh-process reload passed. Startup
qualification then accepted initialization but refused the settings response.
The recorded model and effort were the requested configuration, not observed
applied settings; they did not identify the failed predicate.

The pinned native response builder has conditional fields that the strict
recipe can refuse, but source inspection did not prove which condition occurred
live. Keep the acceptance law unchanged. Settings diagnostics must come from
the same classifier, use only finite reasons, and never retain native values or
unknown key names. That first diagnostic introduced schema 4; schema-3 records
remain historical and receive no invented explanation. A diagnostic receipt is
not qualification.

## A process read is not a complete Claude UI record

The schema-3 live diagnostic identified `partial-record` after one ambiguous
response and one accepted UI notification. That names the stopping guard,
not the unread stream contents or an API-billing mode. A deterministic fake
then reproduced those counters by splitting an otherwise valid UI record
across reads; the identical unsplit stream completed the observation.

Spacing must keep the existing sole reader assembling that bounded record,
validate it, and only then consider the next write. A timer expiring cannot
authorize a write with an unfinished frame. EOF with a partial frame, invalid
records, callbacks, duplicates, cancellation and the original absolute limits
remain refusals. This corrects framing, not subscription acceptance, and does
not establish a live successful observation, qualification or READ.

## Claude observer cause is not its last mode classification

The schema-2 live observation retained one `ambiguous-api` classification and
one write, but several observer exits can produce those same facts. They do
not establish an API-account problem or the reason a second write did not run.
The subsequent diagnostic distinguishes a closed first known observer refusal
code from the last response's classification. Unknown external failures stay
unknown, and cleanup cannot replace an earlier known cause. New evidence uses
schema 3; old evidence is not upgraded or retroactively explained.

The repository-owned phase checker separates positive receipts from bounded
refusal diagnostics and exercises actual CLI execution. This follows two real
operational failures: a readback capture limit narrower than its record bound,
and an inline diagnostic loader failing at dataclass module resolution before
it examined evidence. Neither failure was a Claude subscription verdict.
The slice changes no acceptance, stream, timing or account policy and proves no
new live qualification or READ. Installation and live evidence remain separate.

## Claude mismatch evidence separates writes from classified replies

PR #293 adds seven closed mode-mismatch reasons and an affirmative count of
classified responses. One shared classifier preserves the public verdict and
the exact ambiguity permitted before the existing second request. Verdict,
reason and count update together without a new await. New evidence uses schema
2; historical bytes remain unchanged and absent legacy fields stay unknown.

The source, tests and inventory at `d993921` passed 364 focused tests with two
platform skips and 85 selected assertion-killed mutants (36 protocol, 28
maintenance, 21 diagnostic). An independent differential audit covered 3,502
synthetic classifications with unchanged verdicts; independent boundary review
found no introduced blocker. Later reconciliation preserves those diagnostic
blobs and main's contributor policy. Final-head CI belongs to the delivery PR;
no completed full local gate is inferred from the focused evidence.

The corrected premise matters: two attempted writes do not prove a second
classified reply. Write/read failure can retain the first mismatch. The old
finite evidence cannot recover the missing response or its cause. This slice
performs no host, vendor, login or model operation; reviewed checker/controller
installation and fresh live observations remain separate prerequisites.

## Risk-proportionate delivery is shared contributor policy

The owner-approved process correction in issue #294 makes
[WORK_TRACKING.md](WORK_TRACKING.md#delivery-policy) canonical for both Codex
and Claude Code. Local iteration uses affected tests; code CI remains the full
broad gate, while trusted-base classification selects links and manifest checks
for explicitly allowlisted prose/status files. Runnable handoffs and unknown
changes retain full checks. No routine duplicate
Windows full suite or broad review is required without a concrete risk.

One sufficient independent review can replace a failed or 30-minute-stalled
connector with an explicit PR record; required checks and unresolved findings
still block. Implementation and durable evidence belong together. This changes
delivery procedure, not invariants, frozen plans, live authorization or Claude's
unproven subscription READ. Counts of passing tests never established that result.

## Claude startup and READ composition has credential-free physical proof

PR #289 merged as `c08a937`, with a tree identical to reviewed head `54b711d`.
Exact-head CI passed 8,767 tests with 481 skips, all five import contracts,
strict typing across 146 source files, runner qualification and all four
physical containment lanes. The physical lane exercised the fake-backed READ
provider composition. The connector review found no findings or unresolved
threads. The first mediation attempt stalled during APT package-index download
and was cancelled; rerunning only that same job passed in 12m05s. PR #288's
recorded host activity was unprivileged staging only: it did not include root
installation or login.

The first full gate exposed an omitted workflow-inventory entry, not a skipped
physical test. Adding that exact entry preserved the assertion's strictness.

This establishes the reviewed source composition and fake-backed physical
proof, not live authentication, private-host installation or a model result.
The separate full Windows gate was still running at merge and is not credited
as green.

## Claude staging commands have executable preparation proofs

PR #287 merged as `0485748`, tree-identical to reviewed `4709e5b`.
Exact-head verification passed 8,636 tests with 479 skips; all four containment
lanes and runner qualification passed. The package composes existing boot,
drift and artifact-staging laws, stopping before root installation or login.
Private configuration bytes still require an independent post-stage review.

Transport review found that an absent-path check admits dangling links, that
an AND-list can bypass Bash `errexit`, and that `install` ignores shell
noclobber. Standalone checks and exclusive redirection close those cases;
tests retain the accepting path and reproduce the former overwrite. Local
Windows ACL custody is a separate prerequisite, not a Unix-mode inference.
Output size checks are post-completion verdicts, not physical streaming bounds.
This merge established no live authentication, persistence or model result.

## Claude staging expectations preserve the captured identity

PR #286 merged as `41e416f`, tree-identical to reviewed `6fbeeda`.
Exact-head verification passed 8,629 tests with 479 skips; all four containment
lanes, runner qualification and mutation jobs passed. The connector reported
no findings. The helper now composes expected staged and installed inventories
from the same captured runtime identity that supplies the configuration digest.

The reproduced bug was a positive staging verdict over inconsistent bytes,
not a failed private-host installation. Five new assertion-killed mutants
cover the snapshot projections and phase comparisons. A trailing host-source
reread was rejected: it cannot establish an atomic host snapshot, and an
unchanged installed artifact can still match its captured identity after the
original source changes. No live Claude authentication or model result was
established by this correction.

## Claude host artifacts have a physically exercised installation path

PR #285 merged as `b5dac72`, tree-identical to reviewed `04903f7`.
Exact-head hosted verification passed 8,623 tests with 479 skips, all five
import contracts, runner qualification and all four containment lanes. The
Claude inventory logged 447 assertion-killed mutants, and the final connector
review reported no findings. The synthetic host proof stages, installs,
verifies independently of staging and launches a joined nonvendor peer.

This does not establish installation on the private host, subscription login,
fresh-process persistence or a model result. Subsequent operator-package review
reproduced a staging false positive under host-source drift: expected contents
were reread after computing the configuration digest. The passing physical
proof did not exercise that interleaving. Preserve that distinction when using
the recorded evidence; a successful review is not proof that no defect exists.

## Claude maintenance entry joins custody, relay and native cleanup

PR #284 merged as `7635017`, tree-identical to reviewed `a76faa6`.
Exact-head hosted verification passed 8,603 tests with 477 skips; runner
qualification, all four containment lanes and the final connector review
passed. Login, observation and reload are separate explicit invocations under
the existing maintenance custody. Configuration bytes require an independent
reviewed digest, and cleanup records positive joined/closed facts.

This establishes the entry composition, not an installed private-host runtime,
persisted subscription login, authenticated qualification or a model result.
No private-host, credential or model operation was performed. The unfinished
local Windows gate is not credited as a completed verification run.

## Claude maintenance primitives keep login and observation separate

PR #282 merged as `167ea69`. Its rebased head `d3aaffe` is tree-identical
to connector-reviewed `b8a4ce3`; fresh verification, mutation jobs, runner
qualification and all four containment lanes passed. Bounded private login IO
and separate mode observation/reload are now available as primitives.

These establish neither a complete attended host entry point nor authenticated
subscription qualification. A completed login callback is not proof of clean
process exit, persisted credentials or a subscription mode. No live login,
credential operation or model call was performed for this slice.

## Pinned Claude startup is observed, not authenticated

PR #279 merged as `f7bac70`, tree-identical to reviewed `01e7f6a`.
Exact-head CI, all four containment lanes and the connector review passed.
The diagnostic admits only the pinned, bounded native startup framing; it
does not establish login, persisted credentials, subscription mode or a model
turn. Startup UI notifications are framing, never authority evidence.

The owner explicitly accepted proceeding while the separate unexplained
Windows timeout remains tracked in #281. One instrumented Windows run passed
without an exception; that is a nondiagnostic observation, not a cause or fix.

## Claude native composition is physically proved with a nonvendor peer

PR #277 merged as `f4cb9c9`, tree-identical to reviewed `b4339fd`.
The finite native recipe and separate READ worker now compose through the
actual Linux boundary. Callback and zero-callback cases, missing-profile
refusal, retained binding and joined cleanup ran physically. Exact-head CI
passed 8,009 tests with 471 skips, five import contracts, all four Linux lanes
and 202 assertion-killed Claude mutants. Final connector review had no findings.

Review corrected two accepting-path gaps: the pre-launch binding must equal
the initial observation, and every joined exchange outcome must attempt the
terminal check without masking a primary cancellation or fatal error. The
shared launcher double previously omitted the pre-launch callback; it now
exercises that boundary. Protected descriptor closure is proved by trusted
self-inspection, not by weakening peer-inspection denial.

This establishes fake-backed physical composition, not pinned-vendor behavior,
subscription qualification, login or a live model result. No new vendor binary,
credential or private-host run was performed for this slice.

## Claude native composition has an explicit proof boundary

PR #276 merged as `302e20b`, tree-identical to reviewed `9f50cbb`. Its source-
grounded design retains one launcher owner and a separate READ worker. It
distinguishes a final-native-exec confinement transition from the trusted
bootstrap, and a fixed proxy candidate from measured transport compatibility.
Independent review and the exact-head connector review found no blockers;
documentation checks and CI passed. The docs-only containment route deliberately
did not run new physical proofs.

Two source facts corrected premature incompatibility claims: the credential
writer's atomic rename has an `EBUSY` in-place fallback after successful staging,
and its refresh path can return `refreshed` while ignoring a save-failure result.
A writable disposable staging parent is therefore a candidate, not evidence of
durable credentials. The design establishes no native availability, subscription
turn, deployment or vendor qualification.

## Claude's bounded READ path is implemented, not native-qualified

PR #274 merged as `ec1aa4c`, tree-identical to reviewed head `021b41d`.
It establishes source-qualified startup observations, a bounded one-turn duplex
transaction and a fixed READ worker over the existing owned workspace/launcher.
The worker retains its guard through joined cleanup, refuses symlinks and
non-regular files, and bounds UTF-8 output. Exact-head CI passed 7,891 tests
with 461 skips, all four Linux lanes and the 162-mutant Claude inventory.
Foundation actually ran the Linux worker and seven Unix primitive cases;
Windows skips are not credited for those proofs. The connector review found
no findings, following focused independent source, transaction and worker review.

Review corrected three tempting inferences: successful settings loading need
not mean a fetch or notification; `client_composed` suppresses slash dispatch
and typed mentions, not all ambient context; terminal turn token counts are
observations, not backend totals or a monetary ceiling. Actual overage facts,
terminal metadata and elapsed time now survive the bounded outcome path.

This does not compose the native executable with no-further-exec, store and
egress confinement. No available Claude provider, native qualification, login,
credential, private-host or model result follows from these fake transcripts
and the fixed reader's physical proof. Source candidates and remaining proof
obligations are distinct from successful implementation evidence.

## Execution denial is one ingredient, not Claude qualification

PR #273 merged as `7281d7d`, with the same tree as reviewed head `9c188fe`.
Its standalone benign fixture permits the initial executable and byte exchange,
then proves direct, shell, self, descriptor and descendant execution denial.
The Linux artifact requires exact enforcing labels, a refused missing transition,
joined child and completed cleanup. Same-process file and socket operations
remain possible deliberately; execution denial does not contain arbitrary code
already running inside the process.

Exact-head CI passed 7,654 tests with 460 skips and one warning, all four Linux
lanes and eight new assertion-killed mutants. Independent and connector reviews
found no blockers. The separate full local Windows result was not recovered
and is not credited. The artifact explicitly reports production unavailable
and Claude unqualified: no store, authentication, startup-helper, complete
launcher composition or live subscription proof follows from this ingredient.
The living M8 record and #175 retain the distinct evidence boundaries.

## A supported interpreter needs an accepting fixture path

The #269 ordinary-directory test first reproduced the portable acquisition
fixture's `Path.is_junction()` failure on Windows Python 3.11. The fixture now
uses one `lstat()` observation plus the existing mode/reparse metadata. Absence
requires `FileNotFoundError`; a permission failure remains a failure. Paired
accepting/refusing tests retain the symlink, junction, other reparse and
safe-removal boundaries, including a native Windows junction whose target
bytes remain intact. Production acquisition code is unchanged.

The contributor setup now selects standard Python 3.11 explicitly: an installed
free-threaded interpreter could otherwise be selected despite an unavailable
locked Windows dependency wheel. The selected 3.11 setup, demo and durable
replay passed; the full 3.11 rehearsal was incomplete at the recorded boundary.
The separately completed 3.13 rehearsal is evidence for that interpreter only.

The Windows minimum-interpreter CI step is separate from the existing 3.12
discovery checks. Synthetic metadata, portable disposal control flow, native
Windows junction refusal and Linux descriptor custody are different proofs;
a non-Windows skip of the native junction case supplies none of the latter.
The living M8 record carries measured evidence and contributor setup limits.

## A fixture closeout keeps its evidence boundaries

The #267 Pi READ tests compose the existing adapter/decoder with startup and
authority-attempt observations, complete the selected pending-reply/startup
cancellation witnesses, and run the ordinary counterfactual graph with
simulate-only effects and discarded leases. They reuse the launcher and
literal-death matrix rather than introducing another process or recovery law.
The living M8 record distinguishes the new cases, inherited proofs and exact-
head Linux evidence. Written or locally skipped physical tests are not results.

Several test premises needed correction: a reader can already be suspended
inside its primitive when a later state arrives; descriptor-number reuse is
not inherited authority; a denied chmod is not an attempted write. Initial Linux
CI also rejected a four-event public-guard trace inferred from Windows: native
disposal uses its private namespace guard, while the portable substitute
delegates to the public fake. Paired close/cancel tests now exercise both
primitive routes on every host and require startup's exact exit/no-held facts
at disposal entry plus affirmative disposal completion, not a backend-specific
final trace or an outer waiter's scheduling order. The unrelated Python 3.11
Windows fixture failure is tracked separately, not converted into passing
coverage.

The first native bait case also failed during test seeding, before launch:
the shared helper assumed flat paths. It now creates nested parents and writes
explicit UTF-8; portable seed/update regressions check exact tree names and
blob bytes, including retained files. This setup correction is not native
containment evidence, and the bait observations still require corrected-head
Linux execution.

The first launched bait control then exposed a second expectation mismatch:
bubblewrap derives `PWD` from the launcher's selected cwd after clearing the
ambient environment. The existing containment proof already allowed this
name. Both physical consumers now share that allowed-name constant; the bait
peer records and requires the fixed `/workspace` value while still refusing
ambient fixture/proxy names. Complete synthetic-observation diagnostics do not
publish a passing artifact before the assertions finish. This is a corrected
test premise, not proof that native containment failed or that the corrected
case has executed successfully.

These are scripted fixture observations. Workspace bait ignored by a fixed
Python program does not qualify real Pi discovery/tool restrictions, and
physical containment does not select authentication. Real Pi, Claude-first
qualification and integrated M8 acceptance retain their independent boundaries.

## A mutant assertion needs a passing control for the same test

The shared runner requires a fresh unmutated control before an assertion can
earn kill credit. Controls are reused only within one inventory invocation,
for the same exact pytest selection and target pre-import module. A passing
exit alone is insufficient: a call must affirmatively pass, and skipped,
expected-failing, errored or unexecuted controls refuse credit. This also
deliberately refuses mixed passing/skipped selections.

The failing mutant must identify a node that passed its control. Review found
two introduced false-credit paths: a newly collected failing parameter had no
passing control, and a raw assertion later classified as expected failure
could lend its control identity to another failure. Credit now requires both
a raw assertion and a final failed call report without expected-failure
classification for the same node. Real-child regressions cover both cases.

Connector review exposed the limit of node IDs: opaque positional parameters
can reuse an ID for a different case, even without changing the full ID list.
Both modes now collect with the original function. At `pytest_runtestloop`,
after collection hooks and wrappers return, both affirmatively record ordered
node IDs and the mutant activates before fixture setup. Credit requires equal
ordered receipts and affirmative activation, not just an intersecting ID.
Preparation extracts compiled function code without executing its definition;
otherwise evaluating a default again could itself manufacture a failure.
Regressions prove opaque insertion/replacement refusal, original collection
hooks, runtime fixture/body kills and unused-default refusal. This is a trusted
test/plugin boundary, not opaque-value identity or cross-process determinism;
independent collection drift can conservatively refuse a cached control.

Working-tree byte snapshots bracket the inventory; drift or unreadable inputs
invalidate every pending kill. Git's ownership check required an exact-root,
command-scoped `safe.directory` exception for service-account checkouts, not
host configuration changes. This binds the repository inputs of a fixed
invocation, not ignored/external runtime inputs, intervening edits restored
before the final snapshot, or test determinism. Local portable evidence does
not replace the rebased head's complete CI and actual Linux service-user lane.

## Wheel failure categories are observations, not inferred causes

Merged PR #268 (`367ae86`) adds bounded exception-class and stage diagnostics
to locked controller-wheel acquisition. HTTP status is public only when it is
an exact integer in 100..599. Raw exception text, URLs and opaque nested data
remain withheld; unknown metadata stays unknown. The renderer bounds every
public field, including adversarial inputs.

Credential-free tests exercise accepting, integrity-refusing and transport-
refusing paths. Exact-head CI and all four physical lanes passed before merge;
connector review completed without findings and the merged tree matches the
reviewed head. This does not retrospectively identify the earlier opaque
transport failure's cause. Locked bytes, offline import proof, request bounds,
single-attempt policy and production availability remain unchanged.

## Superseded PR verification and default-branch evidence

The #261 workflow slice groups verification by workflow and PR, canceling older
runs only within that PR. Non-PR runs include their unique run id: disabling
running-job cancellation alone would still allow GitHub to replace a pending
run in a shared concurrency group. Default-branch evidence therefore retains
independent groups. All verification, mutation and fail-closed aggregate jobs
remain unchanged.

The source contract pins this policy; it does not execute GitHub's concurrency
scheduler. Actual cancellation and final-head completion evidence belong to
the implementation PR. No timeout, retry or proof requirement was relaxed.

## Pi preparation is not Pi qualification

The accepted READ design permits a credential-free direct-executor slice before
Claude qualification, without changing qualification order. The Pi-shaped
scripted peer reads actual fixture workspace bytes through the existing owned
process seam. No leased provider or production availability follows; provider
identity, durable recovery and real Pi startup/authentication remain separate
proof obligations.

Protocol completion and process completion are independent facts. The reader
must enter before requests can deliver; early completion remains provisional
through the correlated response, EOF and joined clean termination. Matching
message copies must also be well-formed: agreement alone does not validate
their payload shapes. The M8 implementation record and exact-head PR evidence
distinguish portable substitution from the required Linux case.

## Fixture lease recovery must use the actual caller contract

The scripted Pi READ successor binds the supplied program/runtime and semantic
workspace configuration to a fixture-only provider identity. Installation paths
are private custody, not public content identity. Disposal retains its original
Git closure/path/authority checks without requiring the fixture executable or
launcher locator to remain available. One benign assembly probe permits one
acquisition per provider instance; it is not real Pi availability.

A canonical locator at assembly is not physical custody later. The ready-PR
review reproduced redirected acquisition-root traversal, including deletion of
a disposable outside payload. Pi now refuses already redirected custody
namespaces before external writes. Shared acquisition work retains no-follow
directory descriptions across closure, guard waiting and joined removal, and
uses relative descriptor operations rather than reopening replaced pathnames.
Closing a guard copy never explicitly unlocks inherited descriptions. This
bounded namespace guarantee does not defend arbitrary same-UID filesystem or
guard-inode edits; portable primitive substitutes are not its Linux proof.

Early recovery tests supplied live-only control and source-graph fields absent
from the ordinary walker recovery context, hiding an introduced refusal. The
reference now uses independently supplied manifest/binding/epoch facts, while
live owner context is sealed separately. The accepting regression injects hard
death immediately after the real lease record and reconstructs a ControlPlane;
it does not manufacture a row or callback. A public deadline also proved
extendable despite the sealed grant. Its read-only observation now preserves
the original pre-wait budget, and the direct adapter caps remaining time at the
grant without resetting consumed time.

Portable host abandonment and literal Linux controller death are distinct
claims. The required lifecycle lane executes five fixture death phases and
retains both physical guard-lock observations, successor quiescence/closure and
checkpoint/no-redispatch facts. Only the executed final-head lane and artifact
census establish those physical results. None supplies vendor startup,
authentication, a model request or Claude-first sequencing credit. Completion
context belongs in the initial coherent contribution where possible: a later
documentation commit creates a new head that still needs its own required CI.

## Pi protocol fit does not select its authentication boundary

The proposed Pi READ design follows the bounded source screen with a concrete
existing-contract mapping and paired acceptance/refusal obligations. A harmless
scripted peer must actually read the admitted workspace; a text-only canned
answer is not the READ witness. Scripted behavior, Linux containment, real Pi
startup/tool behavior and provider qualification remain distinct evidence.

No live authentication route is selected. Pi's advertised OAuth support does
not inherit the unmodified-vendor-client exception: ADR 0021 separates a
store-owning native zone from the workspace-bearing worker. An empty home also
does not prove that an actual Pi process ignores workspace-local resources.
The design adds no runtime implementation, available provider or sequencing
change. Issues own subsequent approval and work; the committed proposal is not
implementation authority.

## A successful stock copy is not a clean operator boundary

The next bounded #189 slice preserves the historical P2 runbook and its old
test. A real-child warning control affirmatively shows that the old test can
pass while stderr contains an undeclared diagnostic. The current q13 archive
already uses exclusive Python creation instead of that `cp --no-clobber` route
and already has clean/warning coverage; it was not another omission.

New portable controls bind three successful copies and complete producer output
to the unchanged T5 boundary: three synthetic warnings refuse and prevent the
next shell command, while clean output accepts. A guard-removal mutant must
fail by assertion. The separate required Ubuntu 24.04 lane executes frozen P2
verbatim over disposable inputs and retains actual coreutils version and whole
diagnostics in its run-bound artifact. Its observed result belongs to exact-head
CI, not a portable substitution or a prediction from the version number.
This is not a whole utility audit, private-host measurement or new live authority.

## Historical acceptance and a reproducible fake path are different facts

The #254 public-doc refresh replaces stale claims that no model request or
refresh had run with links to accepted, revision-specific Codex READ/WRITE,
explicit refresh and q13 contribution evidence. It preserves the chronological
authentication assessment and frozen procedures. Natural refresh and live
expired-login refusal, general production availability and qualification for
another boot do not follow from those historical results; Claude Code and Pi
keep their own gates.

The contributor guide points to the existing two-case maintenance-entry
rehearsal, not a new launcher: scripted native input, real Git/capture/gate and
journal evidence, acceptance versus successful-no-op refusal, and unchanged
target refs. The optional vector consumer is only a finite exam. Neither the
portable launcher nor passing regression data proves physical containment,
merge installation, exhaustive correctness or authority for a live attempt.

## Successful payloads still need clean diagnostics

The bounded #189 slice strengthens the inherited kept-launch verification and
initial/requalification/active evidence-checker tests. Actual synthetic child
warnings retain a positive payload and exit zero, yet fail the complete
success assertions. The packaged kept-launch boundary also runs through the
unchanged T5, which retains the warning and prevents the next shell command.
This is source/diagnostic evidence, not host, account or installation evidence.

The g11 kept-launch fragment helper already asserted stderr and was not a
second defect. Production behavior and frozen runbooks were not changed;
the broader stock-utility and private-host diagnostic audit is not established
by these selected tests. No warning was suppressed or accepted as healthy.

## Complete drift facts are not fresh qualification

The #238 investigation (#252) established source-level inventory/query-status
limits and a tested, source-only complete nine-fact proposal. Historical cases
are explicitly source-equivalent; the retained full tool was not republished
or executed. Fresh source-pin inspection rejected a review premise equating
dpkg architecture with qualification machine names. Optimized-Python inventory
checks and bounded public comparison outcomes are proved by synthetic tests.

No collector, live tool adoption, baseline migration, host measurement or
qualification is established. Complete unchanged facts can still be unhealthy;
physical D2 obligations and any future adoption decision remain separate.

## q13 accepted contribution recovered

The separate reviewed read-only transfer recovered the exact accepted q13
candidate, reconstructed its complete tree from the pinned base and passed the
trusted historical exam. The VM was cleanly parked and fresh idle state checked
before custody release. No new model attempt or provider qualification occurred.

The public contribution preserves the 10,839-byte vector file, not the original
commit metadata or private capture. Its 64 parser cases activate the existing
contribution consumer and distinguish the fixed eight-mutant exam. This is
finite regression evidence, not general autonomous-engineering readiness or
exhaustive coverage. See the living M8 implementation record for exact pins and
the distinction between the pinned historical exam and current-source CI.

## Wheel acquisition and controller import are different proofs

The #247 CI preparation selects the exact locked controller wheels with the
existing closure/tag selector and digest validator. Transport failure is named
as acquisition failure using only a safe package label and failure class. It
remains a failed gate; there are no automatic retries or expanded timeouts.

The isolated controller proof reads only the explicit prepared directory and
revalidates every file, so an existing cache entry is not positive byte proof.
Missing or corrupt bytes refuse without network fallback. The real Python 3.12
`-I -S -B` import, extraction and outside/unwritten-tree checks remain intact.
This separates failure attribution; it does not prove network reliability or
change any dependency, private-host procedure or execution authority.

## Transfer proves the contribution bytes, not a new execution

The #245 helper transports the exact q13 commit, its sole vector blob and a
closed historical projection. Its receiver reconstructs the entire tree from
an independently present base in a fresh quarantine and runs the existing
trusted vector exam. Historical matching and fresh examination are separate
receipt fields. No remote Git history or executable candidate code is imported.
The procedure is preparation, not evidence that the parked candidate was
retrieved or that an ordinary contribution PR exists; #186 owns that obligation.

Two initially reported facts were wrong: capture need not have authored the
commit's metadata, because a writer can commit first; and the first reported
verifier SHA did not match its raw Git blob. Both were checked against source
and corrected. A mocked host primitive does not prove a historical source pin.
Independent review also reproduced a pending-spawn cancellation hang with a
real full pipe. Cleanup now enrolls and joins those readers; incomplete capture
never grants retry authority. The exchange deadline is not a hard bound on
joined cleanup and does not establish remote termination. No controller
replacement, qualification, refresh, model call or private-host execution is
implied by these credential-free proofs.

## Verification must establish which checkout supplies its imports

The #246 root pytest bootstrap compares the resolved `constructicon` package
origin with the source path belonging to that bootstrap. Foreign editable
sources and missing packages refuse before shared fixtures or test collection,
even when the reused environment supplies the `verify` entry point. Lint, types
and import-linter still precede this check in `verify`.

The credential-free regression uses two real disposable Git checkouts and a
private virtualenv with Hatchling-style editable `.pth` selection. It affirms
both the selected origin and the accepting/refusing collection boundary; the
fixture does not install dependencies. Ordinary imports and deliberate import
subprocesses retain their behavior. This is a development-source check, not
runtime provenance or a new environment manager. The verified invocation and
repair guidance are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Moving a proof also moves its evidence obligations

The #242 containment partition moves only the independent protected-root
maintenance suite to the existing lifecycle runner. Shared-store persistence
and its mutation inventory stay on foundation. All real hold durations and
proof invocations are retained; the final-head CI artifacts, not a routing
test alone, establish physical execution and retention.

The first partition missed a cross-suite artifact census. The producer moved,
but foundation still required its inherited-maintenance file. The correction
keeps an exact census and the same key-material checks on each producing lane.
A review of that correction caught an absent-directory bypass; required runs
now refuse it explicitly. Tests cover both clean and refusing paths. This
changes neither host qualification nor production execution authority.

## Application acceptance is not contribution publication

The q13 session under #186 completed the fixed maintenance application with
normal acceptance, a passed trusted-vector gate and a complete selected-history
diagnosis. Its four admitted callbacks completed successfully. The reviewed
park and a fresh idle observation preceded custody release. Exact pins and
limits are in the M8 implementation record.

The candidate was not exported or pushed: the session supplied no command for
that boundary. A successful application does not by itself satisfy an issue
whose outcome also requires an ordinary contribution PR. It also does not
authorize another start or repeat attempt. Preserve the accepted candidate and
prove its transfer separately; do not ask the model to recreate it.

This result does not remove Claude's independent startup/tool-authority gap,
prove natural refresh or repair the retained drift baseline's inventory limit.
The earlier recommendation to proceed directly to a Claude permitting slice
was too broad: #175 still requires a supported-control answer or a concrete
reviewed enforcement proposal before that work can proceed.

## A former rehearsal exemption can stop applying

The q12 C3/C4 rehearsal exemption cited the shared store and missing disposable
published generation. Once the isolated store fixture existed, that reason no
longer applied. The C7/C8 proof did not silently satisfy the separate whole-step
qualification/publication obligation. The q13 follow-up keeps that distinction
and tests the actual packaged C3/C4 sequence, not a replacement composition.

Synthetic historical inputs, DNS and the native peer are named fixture
boundaries. Generation, custody, emitted evidence, publication and activation
remain the real laws. Observations recorded before assertions diagnose a failed
test; only the completed accepting/refusing cohort establishes its verdict.
Linux evidence remains required; portable checks and skipped physical cases
are not substitutes.

Test-only cleanup must not rewrite the packaged shell's failure behavior. An
EXIT trap added inside the tested step was rejected on that basis. The fixture
owns cleanup outside the command, without claiming broader process-tree or
production crash guarantees.

This closes a source-proof obligation only when the final-head physical gate
passes. It does not approve private inputs, manufacture installed-state facts,
or authorize the q13 session. Fresh custody/idle checks are first authorized
session gates, not results that can be asserted in advance in a go package.

## CI evidence names must belong to the lane artifact

Under [#239](https://github.com/sushiHex/constructicon/issues/239), the two
isolated-startup observations use the existing `n3c-` artifact namespace.
Their earlier tests executed, but their filenames did not match the workflow's
upload patterns. A passing test was not evidence that its JSON was retained.

The shared test evidence writer checks each emitted basename against the actual
unconditional, lane-bound workflow upload. Portable tests exercise the literal
maintenance names even when the physical cases cannot run locally; computed
names are checked when emitted. This is not a claim that every possible dynamic
branch ran, nor that a matching glob proves a successful upload. Final-head CI
and inspection of the resulting artifact remain the retention proof.

No workflow glob, production behavior, private-host state or live authority is
changed. Exact verification evidence belongs in the PR and M8 record.

## q13 preparation distinguishes composed proof from host readiness

Under [#189](https://github.com/sushiHex/constructicon/issues/189) and
[#226](https://github.com/sushiHex/constructicon/issues/226), the additive q13
composition selects the exact private drift guard at all ten sites and keeps
the retained controller pin. Unchanged controller input bytes justify retaining
the pin, not declaring the installation healthy; fresh verification remains.
The 19-step ledger distinguishes actual composed rehearsals from component
tests and host-only observations.

The first real package exposed a deferral defect: a supplied private drift pair
was mistaken for a complete set of later runtime values. Deferred steps now wait
on their remaining canonical placeholders; missing nondeferred inputs and alien
placeholders still refuse. No template or synthetic value is an operator input.

Preservation and H7/H8 tests exercise the actual package through T5, asserting
whole output and empty stderr. The isolated C7/C8 test retains production
checkers over a genuine bundle and emitted synthetic qualification, with a real
90-second held startup and fresh state per scenario. Its generation-2 fixture
is not historical generation-11 evidence; physical execution belongs to the
Linux lane, not Windows skips. Exact results and limits live in the M8 record.

The composed test exposed a real CI environment assumption: the service home
has an inherited default ACL, so even the unchanged `umask 077` saver produced
mode `0664`. A paired-directory observation proved `/tmp` produced `0600`.
Disposable fixture state moved there, retaining an early exact-saver mode check;
the temporary tracing was removed. This did not repair any ACL, weaken the
private-file guard or establish the private host's permissions. All five
accepting/refusing scenarios subsequently completed on Linux at `03804a2`.

The readiness document separates capture from approval: a first observed tool
digest does not certify that tool, and an invocation cannot supply its own
expected output. This preparation neither establishes all-step host readiness
nor authorizes a session, model call, baseline change or retry. The one-session
budget is not silently enlarged for a read-only measurement.

## Isolated startup/publication join — test structure and evidence boundary

Under [#189](https://github.com/sushiHex/constructicon/issues/189), the existing
disposable root/service test lane now contains a startup → checked emitted
evidence → publish/activate → active-startup join over its own store. Its
accepting case binds both descriptor revisions to the emitted record, checks a
mismatching activation refusal and rejects the stale prior selection. Its normal
refusal case asserts the unchanged descriptor bytes and retained withdrawal.

The synthetic native peer and catalog are selected by one injection-root
replacement; the original profiled bwrap, runtime, launcher methods, relay and
store custody remain production code. Copying bwrap would lose its exact-path
AppArmor attachment, so the test retains the original path. Four portable peer
and constructor checks ran locally. At historical head `e0c10b1`, the foundation
job in [run 39109423274](https://github.com/sushiHex/constructicon/actions/runs/39109423274/job/117622416069)
passed all 15 maintenance/restart cases, including both new accepting/refusing
cases. The preceding `8bfec61` run stopped those two cases before startup:
the synthetic selection had root's group and was unreadable to the service.
Sealing and asserting that fixture input's metadata corrected the precondition;
production custody checks were retained. Windows skips remain skips.

This establishes the exercised CLI/evidence/store seam on the disposable Linux
runner, not a vendor observation, installed-controller claim, full C3/C4 or q13
rehearsal, S6a concurrency proof or host authorization.
Publication/activation trust the supplied digest; the preceding checker and
composition own its content validation. No new crash or timeout-cleanup proof
is claimed. The detailed limits are in the living M8 implementation record.

## #226, #189 — private drift output is checked inside the step

[PR #235](https://github.com/sushiHex/constructicon/pull/235) adds the reviewed
G1 fence and private packager values. The fence retains output/status privately,
checks the supplied tool digest, zero exit, empty stderr and exact expected
stdout, and exits before the next command on mismatch. The expectation is
bounded UTF-8 encoded as shell-safe hex, final LF included. Captures are exclusive;
`launch_requested` does not mistake an unknown launch outcome for no execution.
An introduced descendant-output race was corrected with concurrent pipe drains:
both must reach EOF successfully before comparison. Direct-child exit alone is
not completed capture; drain errors refuse with partial bytes retained privately.

The connector found an introduced provenance gap: exact G1 could omit its
private declarations or borrow another step's values. The verified correction
requires exactly one canonical declaration for each input in that step, before
its first G1 fence; templates and deferred steps obey the same rule. Repeated
guards share one pair. Lexical placement is not arbitrary Bash control-flow
proof. The exact frozen q12 document remains assemblable for historical tests,
which gives no execution authority.

Credential-free tests exercise synthetic accepting output, plausible mismatches,
full diagnostic contracts and stopping before later commands. No actual host
expectation or tool digest is supplied. The digest check reopens the tool path
for execution, so trusted custody still owns that race. Capture has no timeout
or disk bound. This slice establishes neither qualification nor a complete q13
procedure, rehearsal or live attempt; the wider #189 audit remains separate.

## #230 — public-text backfill preserves coverage gaps

[PR #234](https://github.com/sushiHex/constructicon/pull/234) merged as
`146920d` on 2026-10-18 UTC. Manual `--all-history` removes reachable-history
commit-date filters, pins listed heads and scans both endpoints of destructive
updates selected by the activity window, including on retries. An unavailable
prior head becomes a gap only after affirmative resolution checks; API 404 is
not proof of permanent deletion. Every existing tag is an unconditional finding.

A completed traversal with gaps reports incomplete coverage and exits nonzero.
Only a clean completed manual scan offers its captured start as a cursor
candidate; the scanner never writes that cursor. The connector reproduced an
introduced census race where deletion/force-push history could disappear before
listing. Rejecting only updates after the current start was insufficient because
a retry could hide the same gap; scanning both endpoints closes that case.
Final-head CI and all 50 scanner mutants passed for the merged slice.

No real backfill, token issuance, tag ruleset, private-history deletion, host
operation or model execution occurred. Activity visibility/latency and atomic
snapshot consistency remain unproved; unresolved-gap disposition is a separate
owner decision, not a coverage waiver.

## #229 — public text refuses every redirect

[PR #231](https://github.com/sushiHex/constructicon/pull/231), 2026-10-17 UTC.

- **The defect:** urllib's default redirect handler forwards `Authorization`
  to the redirect target. A redirect off `api.github.com` would have been sent
  the workflow token, or a personal token during a backfill.
- **The fix:** the scanner's one request path opens through a handler that
  raises `Incomplete` on any redirect it would follow. A 3xx it cannot follow,
  such as a 304, one with no `Location`, or one to a forbidden scheme, still
  fails with urllib's own `HTTPError` or `ValueError`. Either way the run fails
  and the response is never read. The `opener` parameter is a test seam, and
  anything injected through it is unguarded.
- **Evidence:** a two-server test for 301, 302, 303, 307 and 308 shows the
  target receives no request. A mutant that restores default following is
  killed, which makes 32 of 32.

What this does not establish: the backfill itself. It still waits on an owner
token. See the #216/#221 entry below.

## #216, #221 — public text is swept by ref update, and reported on cancel

[PR #228](https://github.com/sushiHex/constructicon/pull/228), 2026-10-17 UTC.

- **Ref updates (#216):** the sweep reads the repository activity listing
  (`GET /repos/{owner}/{repo}/activity`). That listing records each push,
  force push, branch creation and merge, with the ref's heads before and
  after. Each update since the cursor is compared, so an old-dated commit
  pushed late is scanned:
  - a push, force push or merge: `before...after`;
  - a new branch: against the default branch;
  - the default branch's own creation: its whole history;
  - a deletion: its name only.

  The date-filtered branch listing stays as a second source. An unreachable
  previous head, a comparison short of its `total_commits` or over the page
  bound, and a malformed update each fail the run.
- **Tags, read in full:** the activity listing carried no tag refs in a live
  probe, so every sweep reads every tag. That covers its name, each annotated
  tag's own name, message and tagger, and every commit it reaches off the
  default branch. A tag that names anything but a commit fails the run. The
  cost is at least two requests per tag per sweep.
- **Full page without `next`:** GitHub omits `next` from a full last page, but
  a full page without `next` is refused, as is a later page without a `Link`.
  A listing that is an exact multiple of 100 entries therefore fails one sweep
  as noise; the next sweep's wider window clears it.
- **Every event run executes (#221):** the workflow has no concurrency group,
  so no pending event run is cancelled. The cost is runner time and a shared
  token budget. `queue: max` was the alternative; it still cancels beyond 100
  pending runs.
- **Reported on cancel (#221):**
  - findings print, flushed, as they are made;
  - `main` catches `BaseException`;
  - the runner's SIGINT and SIGTERM end the scan as `Cancelled`;
  - the step `exec`s Python, so Python, not bash, receives those signals.

  One failing surface no longer hides the others.
- **Evidence:** 27 new tests, 26 of them RED on the base; 31 of 31 mutants in
  `scripts/check_public_text_mutations.py` are killed.

What this does not establish:
- **Activity delay and retention:** neither is verified. One push was listed
  within 4 seconds. An update that appears only after the 30-minute overlap is
  caught only by the date listing.
- **Token access:** `GITHUB_TOKEN`'s access to the activity listing is
  unverified until the first scheduled run after merge.
- **Open owner action:** sweeps before #228 selected branch commits by date. An
  old-dated commit pushed before the first ref-update sweep stays unscanned
  until a local `sweep --since <repository creation>` backfill runs with this
  code. The owner then moves `PUBLIC_TEXT_SWEPT_THROUGH`. The activity listing
  held about 1,100 entries, so expect more than the earlier 1,949 requests.

## #212 — public text is checked against private patterns, after posting

[PR #212](https://github.com/sushiHex/constructicon/pull/212) merged as
`c7563220749a69f0e7d450d52da6eedc30c25ade`, but the workflow never ran.
GitHub rejected the file at load time because `commit_comment` is a webhook
event, not an Actions trigger. The only trace was a jobless failed run
attributed to `push`, and no required check failed.
[PR #217](https://github.com/sushiHex/constructicon/pull/217) fixed it, merged
as `84a54d7488b6888cc52b9e2051c2d1a7359ee96d` on 2026-10-16 UTC.
`tests/test_workflow_triggers.py` now checks every workflow's trigger event
names against the documented Actions events, and
[#218](https://github.com/sushiHex/constructicon/issues/218) tracks full
workflow linting.

The `public-text` workflow runs `scripts/ci/check_public_text.py` from the
default branch only, with read-only permissions and no persisted credentials.
Patterns come from the `PUBLIC_TEXT_PATTERNS` secret, so no private value
enters the repository. A finding prints a kind and an identifier (a number, id
or digest), not the text, URL, filename or pattern. A run that reaches an item
it cannot scan completely fails. It still prints the findings it already made.
As merged in #212, a cancelled or timed-out job printed none; #228 fixes that
(see the #216/#221 entry above).

- **Events** scan issues, issue comments and pull requests (each commit's own
  diff) as they are posted or edited. Review comments and commit comments reach
  only the sweep.
- **The hourly sweep** covers:
  - every branch name, and each new branch commit with its own diff, read on
    both sides when GitHub omits the patch;
  - every commit of each updated pull request;
  - issue and pull-request text, reviews, review dismissals, issue comments,
    review comments and commit comments.
- **The sweep's cursor** is the later of two times, less 30 minutes: the last
  successful scheduled run, or the `PUBLIC_TEXT_SWEPT_THROUGH` repository
  variable (a manual backfill's start time). With neither, it fails rather than
  invent a window.
- **Budget:** `GITHUB_TOKEN` allows 1,000 requests per hour per repository, and
  each run that reaches the API prints its request count. A backlog over that
  budget fails every sweep.
  The recovery is a complete local `sweep --since` backfill, after which the
  owner sets the variable to the backfill's start. `--since` only picks the
  window; it does not set the variable.

Live evidence on 2026-10-16:
- **Backfill:** a local backfill since repository creation, with a personal
  token, was complete at 1,949 requests (a 30-day window took 1,169). Only the
  probe sentinel, a same-run positive control, matched.
- **Anchor:** the variable is set to that backfill's start,
  `2026-10-16T06:56:10Z`.
- **Event probe:** a sentinel comment made the `issue_comment` run fail with
  only `comment <id> matches a private pattern`. The sentinel was absent from
  the log. Both probe comments were then deleted.
- **Scheduled sweep:** GitHub runs schedules on a best-effort basis. No
  scheduled run had started by 09:09 UTC, more than 90 minutes after the merge.
  Neither a skipped slot nor a failed run moves the cursor, so the next window
  widens instead of skipping time. Any delay still lets text be edited away, or
  a branch be deleted, before a sweep reads it.

AGENTS.md "Public text" requires a workflow that posts with `GITHUB_TOKEN` to
run this check before posting, since such posts raise no event.

What this does not establish:
- **Detection, not prevention:** text is found after it is public. GitHub keeps
  an edited item's earlier revisions until they are deleted by hand, and only
  current text is scanned. As merged in #212, a pending event run was cancelled
  when a newer event for the same item queued; #228 removes the concurrency
  group, so every event run executes.
- **Commit-date window (as merged in #212):** two kinds of commit were missed
  unless they belonged to a pull request updated in the window:
  - a branch commit dated before the cursor but pushed after it;
  - a commit reachable only from a tag.

  #228 selects branch commits by ref update and reads every tag
  ([#216](https://github.com/sushiHex/constructicon/issues/216)). Commits
  missed before it remain an open owner action (see the entry above).
- **Unverified review coverage:** reviews and dismissals are reached through
  the issues listing's `since` filter, which uses the `updated_at` of each pull
  request's issue. Nobody has verified that every review edit advances it.
- **Commit-comment bound:** commit comments are all listed every sweep, so
  3,000 of them would hit the page bound.
- **Inputs that fail closed:**
  - a pull request with more commits than the 250 its endpoint lists;
  - a patchless changed file that is not UTF-8;
  - a patchless change, other than an added file, in a commit without exactly
    one parent.

  Each makes the run incomplete. Every later sweep fails until the input changes
  or the owner moves the anchor past it, and so does any event run that reaches
  it.

## #186 — operator procedures are assembled from named fences

[PR #214](https://github.com/sushiHex/constructicon/pull/214) merged as
`8fbfc9a420bec000000d36e3364b43962f922071` on 2026-10-16 UTC.
`scripts/m8_procedure_package.py` reads a procedure's TOML `Composition`
block. It builds each step from literals and from named fenced blocks, and
never runs a step. The blocks come from the procedure document itself (`self`,
which is not hash-pinned) or from SHA-256-pinned sources. `build` writes each
step's script and its exact declared stdout, LF only, into a directory it
claims with an exclusive `mkdir`. It writes the manifest last, so a package
without one is incomplete.

It refuses rather than guessing. Its one repair is to supply a literal's
missing final newline. A refusal's message is a diagnostic, not a location.
Many name the step, source or heading involved, but not all do: an absent
heading names only the heading, and a source that is not UTF-8 or a malformed
step names nothing. It refuses:
- **Schema and sources:** unknown keys, a changed pin, CRLF, an absent or
  repeated heading, a missing, empty or non-`bash` fence.
- **Lane boundary (#210):** a part containing the word `LANE`, the array that
  names the lane CLI, unless it is a block whose file name and heading are on
  the reviewed allowlist. A literal containing it is always refused.
- **Labels:** an undeclared generation or session label, or a historical label
  in a step not marked historical. Labels are checked after shell
  normalization.
- **Placeholders:** `UNREVIEWED`, and `UNPREPARED` other than the exact
  `UNPREPARED.bundle` sentinel, unless `--template` is given.
- **Bytes:** a CR in a built file, or a declared stdout over 64 KiB.

What this does not establish:
- **No procedure uses it yet:** no step was built or run against a host.
- **`self` is unpinned:** the procedure document's own bytes are trusted as
  read. Its review or manifest entry is what pins it.
- **Label checks are spelling checks:** they do not prove fresh paths.
- **The lane lint is a per-part token lint, keyed by name:** it does not
  refuse two things:
  - a step that invokes the lane module directly, without `LANE`;
  - a `LANE` spliced from two parts by a line continuation.

  The allowlist matches a source's file name and heading, not its content, and
  the procedure declares the pin itself.
  [#220](https://github.com/sushiHex/constructicon/issues/220) tracks these.
- **Fence recognition is narrow:** only backtick fences whose info string is
  letters only are recognised. A heading inside any other fence counts as a
  heading.
- **Shell obfuscation is left to review:** ANSI-C quoting and escaped
  delimiters can still disguise a token.

## #208 — fixture git failures keep their diagnostics

[PR #215](https://github.com/sushiHex/constructicon/pull/215) merged as
`cf215f56bd8c4837e71c9f948357546abc912b33` on 2026-10-16 UTC. The fixture
`git` helper raises `FixtureGitError`, a `CalledProcessError`, on a nonzero
exit. Its text carries the return code, plus the argv's repr, stderr and stdout.
Those three are decoded as UTF-8 with replacement and cut to their last 4 KiB.
Userinfo of the form `scheme://user@` is redacted before the cut. It stays an error, never an `AssertionError`, so
`scripts/_mutations.py` still classifies it as NOT PROVEN, not as a kill. No
retry or timeout changed, and a timeout still raises a bare `TimeoutExpired`.

The cause of the clone failure in [#207](https://github.com/sushiHex/constructicon/pull/207)'s
first attempt remains unknown. This change makes the next such failure
observable; it does not explain the earlier one.

## #209 — a read-only VM usage preflight, and custody rules

[PR #213](https://github.com/sushiHex/constructicon/pull/213) merged as
`963f07b7ce55bb399330e52add07306cf000cb75` on 2026-10-16 UTC.
`scripts/m8_vm_usage.py` prints a closed record with one of three verdicts:
- `idle-observed` (exit 0) only when `constructicon-m8` is Off, its operational
  status is exactly `Ok`, its uptime is 0, it has no checkpoints, and no local
  `vmconnect` runs;
- `in-use` (exit 1) for any other well-formed record of `constructicon-m8`;
- `unknown` (exit 2) otherwise: the query fails or is not run, the record
  names another VM, or the output is not exactly the record.

The query never changes VM state. Its tests run in the Windows verification job.
Most fake the subprocess. A few execute the real PowerShell query with only
`Get-VM`, `Get-VMCheckpoint` and `Get-Process` faked. No test observed a real
VM. The additive
[custody rules](plans/handoffs/M8-vm-custody.md) keep three things apart:
- observation;
- cooperative custody over hardline, by start and release notices;
- the owner's authorization.

A procedure is bound by them only by naming them, and they add no lock. An
unreleased claim whose holder's liveness is unknown escalates to the owner.
Absence is never read as release.

What this does not establish:
- **Local observation only:** `idle-observed` does not see a remote console
  session, another administrator's intent, exclusive custody or authorization.
- **No authorization:** a read-only run returned `idle-observed`, which
  authorizes no session.

## #210 — lane boundaries accept exactly the CLI's own summary

The g11 session stopped at its first S4 lane. g11's blanket "empty stderr at every
boundary" rule contradicts `codex_lane.main`, which always prints its
`{evidence_digest, faults}` summary to stderr after publishing evidence, on
success too. The additive [lane output contract](plans/handoffs/M8-maintenance-lane-output.md)
replaces that rule at the five boundaries a source audit found affected:
- S4;
- H7 active, S6b and S6c;
- ER R1.

At each one, the captured stderr must equal the summary rebuilt from the
published evidence. That evidence must pass the frozen `check_evidence`, except
explicit refresh, which gets a closed-field consistency check. The exit must be 1 exactly when there
are faults, and stdout carries only the declared verdict. Command status,
capture success and the ssh transport status are recorded separately.
Credential-free tests drive the real CLI in a subprocess through those blocks.

What this does not establish:
- **No host evidence:** it qualifies nothing and authorizes no resume of the stopped g11 session.
- **S6a stays frozen:** its lane output already goes to `/dev/null`.
- **Explicit refresh is bound for consistency only:** no semantic schema-5
  checker was added.
- **C10's `run` stderr remains UNKNOWN:** its only implicit writer, asyncio's
  default exception logging, fires after a failed walker drive.

The live S4 exit and qualification remain unknown. A reported "S4 exit 1" was
the outer transport's exit, as the #186 correction records.

## #186 — bind g11 capture validation to its open files

The additive g11 procedure keeps all four application/diagnostic capture
descriptors open through regular-file, nonsymlink and same-object checks for
every pathname. Stderr emptiness is checked on the retained descriptors;
identity loss stops nonzero before status publication or result validation.
Fake-boundary tests reproduce the former empty-replacement gap and exercise
both accepting captures, all four replacement destinations and guard removal.

This is source-procedure evidence, not a live application, host qualification
or execution authorization. Frozen procedures, controller/bundle pins and the
fixed task/exam remain unchanged. The historical g10 predicate remains unknown.

## #201 — portable verification has a positive aggregate

[PR #202](https://github.com/sushiHex/constructicon/pull/202) merged as
`ad6d52dd595430045ba330352f8b8945a64b3671` on 2026-10-15 UTC. Its final
head `e634699a61528aa2348ccefe5958405057e507a8` passed
[portable verification and all ten mutation jobs](https://github.com/sushiHex/constructicon/actions/runs/38712790663),
[qualification](https://github.com/sushiHex/constructicon/actions/runs/38712790794),
and [all four physical containment lanes](https://github.com/sushiHex/constructicon/actions/runs/38712790718).
The stable `verify-complete` check requires explicit success from Windows
discovery, verification and the complete portable mutation matrix. Its tests
execute the accepting shell path and refuse missing, failed, cancelled,
skipped, pending and unknown prerequisites. The three stable merge checks
are `verify-complete`, `qualify` and `containment`, emitted by GitHub Actions
(App ID `15368`).

No repository setting changed in #202, and its full-proof run skipped docs
validation. The docs-only [PR #207](https://github.com/sushiHex/constructicon/pull/207)
at `af58a8a380d2acfa3908cf8f619c90d5f8d72fc1` then passed all applicable
checks on verification attempt 2, with successful docs classification,
validation and containment aggregation and the physical matrix skipped.
Attempt 1 correctly failed: a fixture's local Git clone errored, so a mutation
was not proven killed even though its intended assertions failed. The cause
remains unknown; [#208](https://github.com/sushiHex/constructicon/issues/208)
records the missing diagnostic evidence. The rerun does not explain that error.

On 2026-10-15 at 10:52:58 UTC, the existing main ruleset was updated and read
back through both ruleset and effective-branch APIs. It requires the three
checks from App `15368`, with strict latest-base testing. The complete existing
pull-request rule, mandatory resolved conversations and empty bypass list
were preserved; the API reported `current_user_can_bypass: never`.
That configuration readback alone does not establish observed pending-check
refusal or an allowed green merge. The
[rollout guidance](M8_CI.md#stable-merge-checks) distinguishes those proofs;
[#201](https://github.com/sushiHex/constructicon/issues/201) owns the current
acceptance state.

## #186 — rehearse the mediated task on a complete repository tree

The operational-entry witness now joins the genuine Codex provider and callback
mediation to real worker execution, capture, the fixed exam, result publication
and the ordinary consumer loaded from the accepted snapshot. Its native peer
and operator store are credential-free doubles; Linux cases use the existing
physical process lane. The provider uses the current production WRITE profile,
model, effort and grants. This is feasibility evidence, never a live result.

An independent data family exercises nonadjacent duplicate paths with different
digests across eight ASCII line boundaries, with valid controls. It distinguishes
a regression the older equal-digest fixture permits. These are test inputs,
not a prescribed model answer or an addition to the fixed eight-mutant exam.
No contribution is added to the real repository's candidate path.

The baseline has synthetic parentless history and a captured committed checkout
tree, excluding only the allowed output path if it already exists. Every other
blob and mode stays exact; shallow CI needs no ancestor fetch. Full-tree testing
exposed ambient Windows Git conversion in the portable launcher: stage checkout
inherited autocrlf, then isolated capture retained converted blobs. The test
launcher now excludes host Git configuration and attributes. The gate's refusal
was correct, and this says nothing about the historical host predicate.

The first native run stopped both new cases before worker execution because
the service user could not read the runner-owned source checkout through Git's
ownership guard. Fixture source reads now trust only that exact resolved
checkout, per child command; global configuration and production Git remain
unchanged. A real-Git regression admits that source and still refuses an
unrelated repository under the same exception. Native completion requires the
corrected head's physical lane.

## #186 — current diagnostic source is not a historical helper pin

The bounded reader recognizes the five fixed capture-comparison messages while
keeping the old grouped refusal ambiguous. Unknown text still cannot escape
the closed category set. A successor uses this reader from its freshly verified
controller; the old procedure and helper pins remain historical bytes, not a
license to inject new code under an old digest. No host result or explanation
of the g10 failure follows from this source change.

## #198 — reviewed helper bytes survive Windows checkout

The two byte-pinned maintenance helpers require LF through exact-path Git
attributes. A real autocrlf-enabled checkout must retain their canonical bytes
while converting an unrestricted control to CRLF. The original Windows gate
failed its CR-byte assertion despite matching canonical blob pins; this was
checkout conversion, not corrupted committed source. The frozen procedure,
helper blobs and direct-file refusal remain unchanged. This establishes no
host diagnosis or vendor result.

## #186 — capture refusal names its first failed comparison

The writer retains all five capture guards and their evaluation order, with
fixed journal messages for the first failed comparison. Acceptance and async
boundaries are unchanged. A genuine-provider, real-Git regression reproduces
refusal after a successful no-op executor returns a base candidate; it does not
establish that explanation for the historical run. The frozen bounded reader
still reports new messages as `unknown` and the historical grouped reason as
`capture-mismatch`. Installed code remains unchanged, the VM is parked with
custody released, and this source change grants no new attempt authority.

## #186 — review the command boundary before the host session

The first diagnostic session stopped before SSH: an improvised inline address
lookup failed at the Windows shell-quoting boundary. No guest helper or capture
was created, and the VM was freshly confirmed Off with zero checkpoints.
The continuation uses a fixed Python address helper, with the minimal Hyper-V
query passed directly as a subprocess argument rather than nested shell code.
Native fake-cmdlet tests exercise that exact Windows boundary. Address readiness
is not SSH identity or qualification; the unchanged diagnostic still requires
strict host-key checks, current custody and its one-session stop rule.

## #195 — verifier failure preserves child status

The verification summary retains each failed stage's exact numeric child
return code, without changing stage ordering or the aggregate failure exit.
Fake subprocess tests cover ordinary failures and signed/unsigned native
statuses. This supplies evidence, not an explanation for the earlier Windows
pytest interruption. The contributor guide gives one explicit local verbose
diagnostic run; a missing parent status line still means unknown, not success.

## #186 — historical diagnosis is not recovery

The maintenance evidence helper captures a fixed private file set, including
SQLite sidecars and the separate raw command report. The diagnostic reads only
a disposable duplicate through canonical selected-fact projectors. It does not
construct a journal, migrate, recover, qualify or dispatch. Its observations
describe retained selected facts, not whole-store health or present authority.
Missing facts remain unknown; a pending attempt is never promoted.

The accepting path includes real fake-first application runs and committed
WAL-only evidence. Review caught a completed outcome paired with incomplete
callback responses; the existing cross-fact law now refuses that contradiction.
The separate reviewed host procedure keeps the installed application unchanged
and requires its own gates and fresh custody. Implementation evidence alone
establishes no host diagnosis or explanation of the g10 nonacceptance.

## #186 — a checker verdict is not the application command's exit

PR #192 merged the private-maintenance continuation with matching reviewed
bytes and passing local, CI and native proofs. Its authorized host session
passed fresh g10/H7, measured the conditional H8 refresh and passed genuine
preflight. The C10 checker then completed with a validated
`application-not-accepted` outcome. It maps both normal non-success and command
refusal to that report. The initial handoff incorrectly claimed joined
application completion: exit zero described the checker, not the application
command. No result inspection or retry followed; evidence was retained,
the VM was freshly confirmed Off with zero checkpoints and custody released.

The bounded outcome does not establish vendor dispatch, failure cause or
candidate absence. Those remain unknown, and g10 is historical after parking.
The Linux verifier regression also corrected a test-only assumption: exact
failure output includes its exception-type prefix; the earlier Windows skips
had never exercised that assertion. Full evidence and limits are in the
[M8 implementation record](plans/handoffs/M8-implementation-record.md).

---

## #186 — kept launch verification is a measured route

The private-maintenance continuation pins the actual merged controller and a
separately verified source bundle. It permits a kept launch only after fresh
provenance and an affirmative installed-tree comparison at the new commit;
a failed check stops without selecting retirement or repair. Fresh physical
checks, q10/g10 qualification and a2/m2 application state retain their separate
authority. Historical q9/g9 and the refused source remain preserved.

The new preflight composition captures both pipeline statuses before another
command and reports only closed refusal stages. A failed saver or incomplete
report cannot become a stage-completion fact. Command tests exercise its
accepting authorization path as well as privacy-preserving refusals; they do
not establish fresh host qualification or an application result.

Review caught two composition assumptions before execution. Preservation
must allow reads to change atime while still checking custody and content
metadata. And delegating P10's old g9 prerequisite with new g10 declarations
would select the wrong generation: only its command fences are reused, with
explicit current-generation checks. Frozen historical bytes remain intact.

---

## #186 — private Git preparation must not inherit ambient permissions

The installed maintenance preflight correctly refused group-writable Git
metadata created during preparation. Read-only inspection confirmed that
source-custody failure while the sealed qualification and installed artifact
facts agreed; the suspected launch-revision mismatch was not observed.
Preparation reuses N5's child-local private mask, explicit init-time shared
mode and fixed private Git configuration. The first native accepting test
refuted the incomplete mask/config-only fix before preflight ran. Existing
evidence is not chmodded, repaired or reused, and
the custody guard is unchanged.

Preflight failures publish a finite actual stage without private exception
text. Successful previews and other command refusal bytes remain unchanged.
The new accepting seam test runs real preparation through host preflight under
a permissive child umask, rather than constructing its resources separately.
This code change is not new installed qualification or a live application
result. Retained g9 evidence is historical; changed controller/application
bytes require a reviewed successor procedure and fresh qualification.

---

## #186 — completed preservation is not a fresh target

The first maintenance host session preserved its account capture and all
three D2 records, then stopped on unlisted `cp --no-clobber` warnings despite
successful byte comparisons. It was parked before installation or any vendor
request. A continuation validates the retained capture against freshly checked
historical evidence and the archive against the still-unchanged D2 files; it
does not rerun either write, delete evidence or infer success from existence.
The continuation's accepting tests assert both stdout and stderr. Earlier
copy tests established preservation behavior, not that the operator would see
only declared diagnostics. This adds no generic resume machinery and supplies
no installed qualification or live application result.

---

## #186 — host command composition is not deployment evidence

The additive maintenance procedure pins the merged entry and an immutable
source bundle, reuses the existing replacement and qualification paths, and
permits one application attempt only after positive current evidence. Shell
and substituted PowerShell tests establish command guards, not physical host
qualification or a live result. Frozen runbooks remain unchanged.

Review corrected three composition errors before host execution: maintenance
authority must stay outside the launch root's exact inventory; D2 records must
be preserved before its reused check overwrites them; and a refresh-checker
failure is not an explicit unmeasured verdict. The latter now comes from the
exact positively checked evidence digest. Failure preserves partial state and
parks the VM without selecting a cleanup, restore or retry branch.

---

## #187 — an application attempt is not qualification

The operational maintenance entry uses a separate exact-run authorization and
the existing Graph, ControlPlane, RunHost and exclusive attempt record. It
does not repurpose N5 qualification or clear the provider's unavailable
reasons. Preparation pins a reviewed source bundle; preflight proposes actual
resource pins; run reassembles and checks them before recovery; inspection
reads bounded historical evidence without starting recovery. The worker gains
no installation, push or merge capability.

Credential-free Linux tests exercise the entry with a scripted executor and
real capture, gate and journal. That is not a live provider or installed-host
proof. Changed adapter bytes require fresh installation and qualification;
historical g8 acceptance cannot supply them. No fake-provider mode was added
to the installed entry solely to repeat CI on the credential host.

Two publication assumptions were corrected: nominal identifier types did not
constrain stored identifier text, and a JSON byte bound did not include the
CLI's terminating newline. Both now have accepting and refusing boundary
tests. The installed package also has no repository tests or scripts: source
preparation checks fixed reviewed blob hashes rather than looking for those
files beside its module. Historical inspection is not an authenticity proof.

Application identity must include its authorization law, not just its API
assembly. Review reproduced stale authority surviving a change to the core
law. The explicit revision inventory now includes that contract and both
authorization readers; source-drift and omission tests pin the boundary.

A pre-existing portable test raced a real multi-phase run against a short
polling deadline and could cancel a subprocess thread without joining it.
The concrete tests now await the actual attempt result and worker completion;
the portable launcher joins its child before cancellation escapes. Process
deadlines are unchanged. The credential-free double must preserve cleanup
ownership even where it cannot reproduce Linux isolation.

---

## #185 — a finite autonomous exam has an actual accepting path

An ordinary WRITE/capture/check Graph now returns an immutable one-file
candidate and journal-bound acceptance evidence. Trusted code owns the vector
schema, reference, renderer, whole-tree scope check and eight named mutants;
candidate data supplies no expected values or executable code. The normal
repository consumer is present before any candidate attempt. No production
provider, live qualification, model attempt, installation or merge capability
is added, and the finite exam claims neither novelty nor complete coverage.

Concrete portable integration executes capture packs, the gate program and
journal minting; it does not claim physical containment. Separate native gate
cases establish acceptance, extra-file refusal and insufficient-vector refusal.
Positive case counts caught a Windows fixture reporting a trampoline's exit
instead of its child check's exit. Another accepting-path probe found that
internal ASCII escaping could enlarge a legal 13 KB wire past its 32 KB bound;
minimal canonical re-encoding preserves the allowed domain without duplicating
its validator. Both defects are pinned by permitting-path assertions.

A tree-only check did not establish data-only candidate history: a worker could
commit and remove another file before capture. Generic capture intentionally
preserves that history. Final application acceptance now additionally requires
the candidate's sole parent to be the pinned base; a passing generic tree
evaluation alone is insufficient. The JSON byte limit is not a whole-Git-store
budget, and refused released candidates retain the existing retention policy.

---

## #184 — autonomous maintenance accepts data, not self-reported tests

The merged design replaces arbitrary generated Python plus per-contribution
human coverage review with one bounded JSON input file. Trusted reference
rules, deterministic rendering and eight named mutants define the finite exam.
This establishes a design contract, not implementation, native containment or
live-task evidence. Reference authors inspected the target; no blind-oracle or
complete-coverage claim is made.

The trusted harness and ordinary repository consumer must precede the candidate
attempt. Pinning the old target source is not the same as pinning that later
candidate-tree base: proposing JSON against a tree without its consumer would
produce unused data. Historical N5 entry points and deployment authority remain
unchanged.

---

## #179 — disposal abandons accounting, not physical authority

The ADMIN command seals a bounded exact acquisition set and an ownerless
RUNNING baseline. One transaction records its lost/None transitions, public
receipt and private command relationship. Replay proves that historical receipt
before comparing current state; only positively advanced fences yield the
plan-derived supersession refusal. Schema 9 adds the relationship without
rewriting schema-8 provenance or inventing disposal for old opaque loss.

Disposal does not release a lock, invoke provider cleanup, clear RunHost
deferral or schedule a worker. Real walker tests distinguish a fresh resume,
ordinary restarted-host recovery and a stale queued intent. Portable fake
provider custody remains binding after accounting loss; that test is not a
native containment measurement. Four child-process crash seams exercise actual
restart, including comparison before terminal refusal. Public receipt and
accounting hashes contain no private reason-bearing command/plan hash.

Two absence assumptions were wrong during implementation: a missing plan was
not evidence of an unplanned command while its receipt survived, and a missing
command was not a fresh identity while either its private relationship or
public audit survived. Both point readers now consult the independent evidence.
A permitting-path failure also distinguished point world/era proof from a
complete committed event extent: terminalization temporarily reserves an event
before insertion. No validation-bypass flag was added.

---

## #179 — truthful accounting is a coherent public read

Result schema 2 adds complete capability counts and cut-pinned chunked detail;
the unversioned result decoder remains exact and does not invent zero history.
Run status and accounting share a SQLite snapshot. Old cuts survive closure,
resume and reopen, while failure previews explicitly expose their scan/item
limits. The public payload determines the accounting detail hash.

Batch prefetch reuses the canonical pair projection rather than issuing a
whole-journal identity query per pair. This removes repeated scans, not all
global cost. Existing unmarked legacy events remain opaque under the canonical
historical law; current exact-pair foreign contradictions still refuse. Real
legacy fixtures and an explicitly synthetic admitted shape distinguish those
claims. No administrative disposal, physical cleanup, provider operation or
private-host qualification follows from this read-only slice.

---

## #179 — capability accounting starts with a positive run fact

The ADR 0022 provenance slice introduces schema 8, not a disposal API. Every
run has a sealed accounting era; migration commits its exact acquisition
inventory at a validated event floor, and creation co-commits complete history
from zero. Later activity reconstructs the earlier inventory rather than
rehashing mutable current state. Historical lost transitions and initial lost
legacy acquisitions retain distinct migration-only witnesses. Worker authority
cannot create lost accounting or reactivate a historical lost acquisition.

Actual schema-7 and schema-6 writer fixtures reproduce byte-for-byte. The
eventless legacy erasure fixture is a separate, explicitly synthetic admitted
shape, not a claim about those writers. A review found ordinary active point
paths skipped era validation; the shared projection and acquisition path now
require it, with unchanged-state refusal proofs. A different suspected missing
reverse acquisition check was already present; no duplicate scan was added.

These facts establish accounting provenance only. They do not establish
physical cleanup, resource reuse, public result v2 or a disposal command. No
provider, credential, model or private-host operation is involved.

---

## #143 — simplify evidence only after proving its replacement

The further Fable review of ADR 0022 simplifies terminal rejection: it can
follow a monotone supersession comparison separately, with receipt-first
replay. Its second simplification did not survive the connector review:
sparse migration floors cannot distinguish erased eventless legacy data from
complete empty history. Keep a positively sealed era for every run and bind
the exact migration inventory; only co-committed current creation proves zero.
The owner accepted the decision and staged implementation on 2026-10-13.
This is design evidence, not implemented disposal behavior.

One tempting simplification was false: lack of internal `lost` callers does
not mean no old writer can produce lost data. Credential-free probes used the
schema-7 public transition writer and actual schema-6 initial-acquisition
writer, including reopen/migration. Both lawful shapes exist, so both historic
witness families remain. A future implementation must preserve them.

Disposal also does not clear RunHost's failure deferral. The deferring host
requires fresh explicit resume; a restarted host can recover normally. No
accounting transition proves physical cleanup or releases resource fencing.

---

## #175 — initial strict configuration is not a lifetime restriction

The CLI 2.1.296 source audit establishes ordinary tool-pool membership at
execution, but its MCP exceptions need independent closure. Strict MCP mode
excludes inherited configuration at initial loading; the later plugin-refresh
loader does not itself apply that same check. Do not infer lifetime catalog
closure from the first snapshot.

Startup also precedes its reported mode: unknown subscription state can make
remote policy eligible, and headless consent deferral still applies it for
the current run. Parent managed settings cannot override stronger policy;
safe mode retains managed hooks. A SessionStart-supplied prompt can precede
initialize. This is pinned-source evidence, not a live account observation.

Disposable configuration removes inherited settings, not newly fetched policy.
The proposed `byoc` environment preservation does not freeze policy hooks;
it was not adopted. The remote-settings-path name was another false lead:
its accessor is compiled inert in this release.

No READ driver or new physical proof follows from this audit. The conditional
state design, existing contracts and frozen decisions remain unchanged.

---

## #174 — optional inventory fields are not empty tool sets

The pinned N6c source audit supports repeated initialization as a fresh
current-session mode projection, not an expiry or refresh witness. Cache
invalidation is conditional; the model client uses the same route predicates.
The SDK's cached initial/claimed-session answer is a different operation.

At CLI 2.1.296, the native context-usage producer omits both built-in inventory
arrays that the SDK optionally declares. A permitting fake with empty arrays
would invent evidence. The audit therefore holds READ implementation until
the fixed startup predicate is established; it does not prove the client
incapable. Point-of-use mechanical restriction remains a candidate alternative.
The headless quota branch is source-excluded, not every startup helper.

The conditional state design was independently reviewed. Two corrections are
worth retaining: spend callback identity before awaiting a worker, and do not
claim separate worker launches share the native launcher's byte counter. They
share the remaining deadline, with per-call and aggregate bounds. N6b remains
an EOF-closing observation, not a persistent task conversation.

This is source/design evidence only: no new READ code, physical proof, vendor
execution, credential, model call, host change or production availability.
Follow-up ownership and acceptance belong to #175 and #40, not this document.

---

## #171 — initialization completion belongs to the owned exchange

N6b joins the existing process conversation to N6a's finite codec. A mode match
alone cannot complete it: stdin close, actual EOF and the same launch's clean
supervisor/payload result are affirmative requirements. Reentry irreversibly
poisons completion across suspended awaits. Failed launches cannot publish
their captured bytes or original exception chains.

The state review preceded implementation. Two design corrections matter:
checking single-use only at entry misses a suspended first invocation, and
`raise ... from None` inside a catch still retains the original context.
Physical tests must inspect joined handles, not infer joins from a return.

This is not Claude native qualification, startup clearance, a provider or a
model attempt. Fixed Python workers prove the process seam; they cannot prove
actual Claude EOF behavior. Codex historical acceptance separately closes
#77/#78/#41 at distinct READ g6 and WRITE g8 revisions. Live expiry and natural
refresh remain unmeasured; no common current profile or M8 completion follows.

---

## #170 — a crash scenario needs a crash witness

Qualification tests now await an event recorded after materialization, rather
than interpreting a short observer timeout as process death. A separate finite
failure watchdog bounds a stalled test but never supplies the crash fact.
Every owned observer/witness task is joined. WRITE awaits its real lifecycle
report without the redundant outer scenario timer; production budgets and
terminal custody assertions are unchanged.

The original four Windows full-run failures passed an unchanged-head focused
rerun, but the missing original detailed trace prevents an exact-cause claim.
Controlled regressions prove the timer assumptions independently. Review caught
an introduced unbounded wait; its correction makes watchdog expiration fail
without inventing a crash or starting successor recovery.

---

## #168 — Claude mode bytes are not startup authority

N6a begins with a pure initialization codec pinned to CLI 2.1.296 / SDK
0.3.296. The source artifacts were inspected without execution; fake tests
exercise the exact selected Pro/Max mode and refusing paths. The codec emits
only finite verdicts and adds no provider, process, credentials or availability.

The newer protocol's pending permission/dialog lists are load-bearing shape
facts, but empty lists do not prove no inherited prompt exists. Correlation
also does not prove arrival freshness. These limits belong to the later
conversation's explicit state law, not an inferred successful startup. Current
tool reachability and physical store/egress qualification remain independent
obligations; old Claude or Codex evidence does not qualify this pin.

---

## #78 — g8 live WRITE passed at its observed boundary

The [separately authorized g8 WRITE](https://github.com/sushiHex/constructicon/issues/78#issuecomment-6138432607)
passed at `59de73b` after fresh qualification and owner review of actual pins
and smoke. Its schema-2 report affirms a succeeded run, validated checkpoint
chain, changed candidate, candidate-bound passed check, three closed/released
obligations and unchanged target. No target installation or second turn occurred.

One admitted callback completed with an observed successful worker. Served
model, backend requests and vendor retries stay unknown; token counts prove
neither hard spending ceilings nor zero cost. Complete checks and the joined
report, not an empty fault list or mixed-head local gate, establish this result.

The transport stop required bounded owner-authorized resume, not overwrite or
refund. Prior spent state is preserved; accepted READ T5/no-T6 remains its own
pinned history, not a new READ run. This result neither publishes a provider
nor auto-enables a profile or closes N5/M8. Claude and Pi require independent
proofs; acceptance and disposition remain on the owning issues.

---

## #78 — g8 procedure preserves history and the actual-pin gate

The additive [g8 procedure](plans/handoffs/M8-N5-g8-session.md) pins controller
`59de73b` separately from its own documentation revision. It composes the
unchanged reviewed installation and session blocks, checks old-controller g7
continuity before reboot, and gives g8 qualification and the additional WRITE
fresh state and authorization names. It does not replay completed archive or
retention-resume steps, reset the spent attempt, or infer qualification from CI.

The generation check concerns both validated maintenance records' historical
floor, not a live post-activation claim. The publication helper independently
enforces the next generation. Every H7 control remains required; H8 is at most
one conditional refresh. Owner review of qualification evidence and the W4
actual-pin/smoke pause remain separate from the additional-turn budget.

A preparation correction is worth retaining: an upload example must itself
enforce the preservation rule. The new transport requires an absent per-step
package directory before upload and verifies hashes before execution; prose
forbidding overwrite is not enough. Fake-shell evidence establishes stopping
and composition only, not host installation, refresh or a live WRITE result.
Current execution evidence and custody belong on #78, not in this handoff.

---

## #78 — bounded WRITE observations, not another attempt

**Merged `59de73b` (PR #164), byte-identical to reviewed `f6972a8`.**
The owner-authorized narrow adapter exception records bounded callback
admissions, successful response writes and finite worker-result observations
in the existing attempt record. Progress is a lower bound; legacy absence
stays unknown. WRITE reports use schema 2; smoke stays at 1. The qualification
writer now refuses a captured candidate equal to the sealed base before its
checkpoint or gate acquisition. Generic Git and gate semantics are unchanged.

Exact-head Linux verification passed 4,965 tests with 409 skips, strict types
and all five import contracts. Runner qualification and all four physical
lanes passed, including the unskipped real no-change capture test. All 61
WRITE mutants were assertion-killed. Local full verification of the baseline
passed 4,621 with 750 platform skips; the later correction had focused local
proofs and exact-head Linux full verification, not a second Windows full run.

**Corrections worth retaining:** a visible final snapshot is not proof that
directory sync returned successfully. Separately, valid bounded observations
can contradict a successful attempt. The connector found that introduced P2;
both report projection and the public passing contract now share the response
completion law. The fix was reproduced, mutation-pinned and independently
reviewed; its thread was resolved before merge. Zero-callback success, legacy
unknowns and truthful incomplete failure observations remain representable.

This does not establish why the prior live turn captured no change, successful
live WRITE, or a new attempt budget. Its dispatched authorization remains
spent. No host action or model call ran. Changed adapter bytes require fresh
installation and qualification; g7 cannot qualify them. Frozen plans and
`codex_protocol.py` remain unchanged. Current decisions belong on #78.

---

## #159 — archive records by custody, not inherited umask

**Merged `aec6a85` (PR #162), byte-identical to reviewed `21211a6`.**
The additive archive successor preserves the frozen procedures and all
historical bytes/modes. It checks canonical operator-owned 0700 directories,
trusted non-writable ancestors, regular/operator-owned/single-link public
records, same-filesystem rename, and the original provenance/refusal facts.
The controller stays `f6cd85a`; this is not a production-code change.

The introduced assumption was that R11's umask carried into LR4's fresh
shell. It did not: the actual retirement record was 0664, and the old fixture
made every record 0600. The new suite executes those producer blocks in
separate shells under six umasks and asserts preservation. All 61 cases and
ten assertion-killed runbook mutations passed; Windows metadata doubles are
not physical proof. Linux CI passed 4,920 tests with 408 skips, qualification,
all four containment lanes and 170 host-artifact mutants. Local verification
passed 4,579 with 749 platform skips. Independent and connector reviews were
clean on the exact head.

This establishes the reviewed archive procedure, not its execution, g7
qualification or WRITE authority. The successor requires fresh exact-revision
authorization and retains boot/custody/drift checks, owner evidence review
and the W4 pause. Current host state and ownership remain on #78, not here.

---

## #159 — qualification authority survives launch replacement

**Merged `f6cd85a` (PR #160), byte-identical to reviewed `58db676`.**
The launch lifecycle now recognizes the exact optional root-owned
`qualification/` directory without reading its contents or adding it to
disposal. Retirement records presence or absence affirmatively, and subsequent
judges preserve the identity they promised. Only completed-install verification
permits authorized later creation after an observed absence; missing evidence
is never absence. Unknown siblings, unsafe custody, mounts and substitution
still refuse.

Exact-head CI passed 4,854 tests with 408 skips, runner qualification and all
four physical lanes. All 170 host-artifact mutants were assertion-killed,
including 14 new guards. Local verification passed 4,513 with 749 platform
skips. Independent review and the final-head connector review found no
actionable defect. Windows skips are not counted as Linux lifecycle proof.

This fixes the pre-existing composition defect exposed by #158's host session.
It does not install the fix, qualify g7, authorize a new acquisition or remove
historical authorizations. The additive resume draft deliberately shipped
unpinned; deployment must name the actual merge and retain its separate gates.

---

## #78 — g7 deployment stopped at a retained-state boundary

**Procedure merged as `6bc3d6a` (PR #158), from reviewed `39de68f`.**
Final-head CI passed 4,761 tests with 408 skips, runner qualification and all
four physical lanes; local verification passed 4,421 with 748 platform skips.
The connector review found no actionable issue. These were preparation proofs,
not a live lifecycle result.

The later authorized host session passed checked g6 continuity, clean reboot,
the exact reboot-anchor refusal, D2 verification/probe, no-drift checks and
R11 provenance. LR4 then refused before root writes: Stage 3 had legitimately
created `qualification/`, which the older replacement inventory did not name.
The store and installed launch/controller were not removed. No maintenance,
refresh or WRITE followed the refusal.

**Correction to the preparation claim:** shell-block composition alone did
not establish compatibility with state created by the preceding READ session.
Replacement acceptance needs that lifecycle fixture. A final shell exit of
zero was not success: the affirmative retirement verdict was false. Evidence
is on [#78](https://github.com/sushiHex/constructicon/issues/78#issuecomment-6114305256).

---

## #156 — bounded WRITE implementation, not live qualification

**Merged `d22bff8` (PR #157), byte-identical to checked `f3e79d5`.**
The existing qualification lifecycle now assembles one fixed WRITE graph,
contained workspace/capture and fixed gate. Bounded evidence requires matched
attempt identity, validated checkpoints, candidate-bound journal attestation,
settled obligations and unchanged target. READ wire shapes and frozen vendor
modules are unchanged. The credential-free smoke uses its own fixture.

Final-head CI passed 4,720 tests with 408 skips, strict types, all five import
contracts, runner qualification and all four physical lanes. All five new
physical WRITE cases passed; all 37 WRITE mutants were assertion-killed.
Actual smoke and logged-out WRITE runbook rehearsals passed. The local gate
on identical production passed 4,380 tests with 748 platform skips.

**Corrections worth retaining:** a child-only umask alone did not establish
private initial Git metadata in the service lane; `git init --shared=0600`
must apply before those writes, not only in the final config. The ambient
reason for the runner/service difference was not established. Acquisition
containers remain canonical service-owned metadata even though their contents
are untrusted payloads. The connector's root-runner test finding was fixed
by explicitly requiring a non-root POSIX identity, never by relaxing custody.

**Not established:** private-host installation, authenticated WRITE, a target
installation or general vendor conformance. Deployment and fresh generation
qualification remain separate from CI evidence. See
[PR #157](https://github.com/sushiHex/constructicon/pull/157).

---

## #142 — declared controls name destination denial

**Merged `100fb75` (PR #145), from reviewed `9de7012`.** A declared control
requires a positive destination-denial count. Other denial kinds independently
produce an unexpected-denial fault; an EOF-only control therefore carries both
the missing-control and unexpected-denial faults. Clean startup still rejects
every denial kind. No frozen runbook or binary behavior was changed.

The owner released the Stage 3 hold before merge. Exact-head verify, runner
qualification and all four physical lanes passed; the connector completed its
review with no findings. Portable accepting/refusing matrices and assertion
mutants retain both halves of the rule. The local Python 3.12 gate passed
4,202 tests with 740 skips on byte-identical implementation code; final-head
documentation checks passed separately. See
[PR #145](https://github.com/sushiHex/constructicon/pull/145).

**Not established:** a new private-host installation or requalification. The
READ session used its previously reviewed controller, not this later change.

---

## #132 — settlement before a terminal run

**Merged `88fc71d` (PR #147), byte-identical to reviewed `449296e`.**
Terminal transitions now refuse active acquisition obligations under the
journal fence. Cleanup attempts remaining siblings, relinquishes failed local
custody and preserves ownership-loss precedence. An unresolved close may leave
an unowned RUNNING run for recovery; a run status alone is not settlement proof.
Historical terminal/active rows are not repaired by this change.

The owner released the Stage 3 hold after the affirmative READ verdict and
explicit no-T6 disposition on [#78](https://github.com/sushiHex/constructicon/issues/78#issuecomment-6101919423).
The exact-head local Python 3.12 gate passed 4,199 tests with 740 platform
skips. CI passed 4,538 with 401 skips, all four physical lanes, and 75 M8 plus
29 native-recovery assertion-killed mutants. The final connector review
completed without new findings. Windows skips are not physical evidence.

**Not established:** a WRITE attempt, qualified WRITE composition, a private
host installation, or automatic repair of retained historical damage. See
[PR #147](https://github.com/sushiHex/constructicon/pull/147).

---

## #78 — g6 procedure and the completed READ

**Procedure merged as `b38c8ae` (PR #155).** The additive g6 runbook names
installed controller `585df33` separately from the reviewed procedure revision
`ce12de3`. It preserves checked account continuity, composes the established
fresh-boot installation route, and requires all active controls even when
natural refresh is measured. Its shell tests establish command composition,
not host qualification.

The later owner-attended session established g6 and measured explicit H8
refresh. Stage 3's one READ completed and passed T5; the owner declared it
finished with no T6. The shared N5 retry remains unused. Vendor retry defaults
are retained within the fixed deadline; occurrence is unknown. Evidence and
the distinct owner disposition are on
[#78](https://github.com/sushiHex/constructicon/issues/78#issuecomment-6101909329).
No answer text, account identity or private seal is part of that public record.

**Not established:** WRITE completion or general vendor conformance. The old
READ authorization is spent and is not a reusable launch recipe. Frozen plans
retain their original pre-decision wording; current disposition lives on #78.

---

## #78 — explicit active-startup refresh

**Merged `585df33` (PR #154) from reviewed `69a8932`.** The merged tree is
byte-identical to that head. The operator can request managed refresh through
the existing active-startup conversation; ordinary startup and task requests
still select false. No token client, credential reader or new protocol loop
was added. Explicit evidence is schema 5; default evidence keeps schema 4.
Requested refresh is not measured refresh: the existing connection, credential
mtime and clean-startup proof still decides the result.

**Measured.** Local verification passed 4,103 tests with 740 platform skips.
All four Linux proof lanes passed. Downloaded foundation artifacts affirm
that all four pinned-client fake-endpoint cases ran and passed: default stayed
unmeasured, explicit success measured, and issuer refusal and failed readback
stayed unmeasured. All 25 changed/new mutants were assertion-killed. The final
connector review completed without findings. Qualification's first CI attempt
timed out downloading Ubuntu package indexes before the probe; the unchanged
head passed on the second attempt.

**Correction worth carrying.** A declared-denial control can accept a relay
denial, so combining it with explicit refresh could falsely report a clean
measurement. The combination now refuses before side effects at both public
boundaries, with assertion-failing pre-fix reproductions. A successful vendor
account response can also follow a reload or failed refresh; it is not enough.

**Not established:** live-account refresh, private-host qualification, READ
or WRITE completion. Source-derived revisions changed, so a separately
authorized controller deployment and new generation are required before use.
The T3 pin review, T5/no-T6 hold and post-READ WRITE decisions remain intact.
See [PR #154](https://github.com/sushiHex/constructicon/pull/154) and the
[additive procedure](plans/handoffs/M8-N5-explicit-refresh.md).

---

## #151 — structural channel fixtures across Python versions

**Merged `33f5671` (PR #152) on 2026-10-10 UTC from reviewed `df8ca98`.**
The merged tree is byte-identical to that reviewed head. The fixtures now
expose every `Channel` member explicitly, without inheriting the concrete
transport or either protocol. Their journal-backed subclass adds only the
exact-journal proof; production code and identity enforcement are unchanged.

**Correction worth carrying.** Python 3.12's static runtime-protocol lookup
cannot see dynamic `__getattr__` forwarding. The old accepting proxy therefore
failed before the intended journal guard. The regression now positively proves
that local, foreign and unproven doubles all satisfy `Channel`, then verifies
local acceptance and exact-journal refusals, including a foreign journal that
compares equal. A missing-proof refusal cannot pass by failing the wrong guard.

**Measured.** All 14 introspection tests passed locally on Python 3.11.15 and
3.12.13. The full local 3.12 gate passed 4,059 tests with 736 platform skips;
CI's full 3.11 gate passed 4,398 with 397 skips. A new narrow CI step explicitly
ran the 14 tests on 3.12.3 in its own environment. Qualification, all four Linux
proof lanes, and the exact-head connector review passed without findings.

**Not established:** compatibility with every later Python release, host or
controller changes, measured refresh, or Stage 3 qualification. See the
[implementation record](plans/handoffs/M8-implementation-record.md) and
[PR #152](https://github.com/sushiHex/constructicon/pull/152).

---

## #149 — affirmative wrong-plan evidence through refusal cleanup

[PR #150](https://github.com/sushiHex/constructicon/pull/150) preserves the
schema-4 evidence shape while distinguishing an exact approved wrong-plan
`account/updated` from a generic notice refusal. A successfully sent request
can remain outstanding after a notice stops the session. Cleanup audits its
reply under the same structural/account checks without resuming the session
or sending another request; pre-send and duplicate protections still apply.

The operator checker requires the account reading's exact plan refusal and
sealed identity, with at most one matching exact-notice fault. Generic,
missing, contradictory and extra evidence does not qualify. All 183 N2
mutants in the first inventory were assertion-killed, but a connector review
still found a contradictory-notice gap when a reading already carried another
fault. Its correction uses one private coherence latch for both reading and
notice orderings; no existing refusal suppresses that check. Follow-up
mutation, focused and independent-review results live
in the [implementation record](plans/handoffs/M8-implementation-record.md).

**Correction worth carrying.** Earlier successful startup notices cannot
prove the notice shape in a different failed run. The fake reproduction
establishes a sufficient interleaving, not the unavailable raw host payload.
The failed H7 result stays failed. The new
[requalification instructions](plans/handoffs/M8-N5-requalification.md)
preserve its directory and carry the checked account seal into fresh g5
qualification at the new merged commit.

**Not established here:** host requalification, measured refresh, Stage 3
READ, or any vendor/model result. The separate Stage 3 authorization and pin
review still apply. Python 3.12's unchanged structural-proxy test failure is
recorded in #151; a Python 3.11 gate is not evidence for 3.12 compatibility.

## #143 — proposed operator disposal of abandoned capability accounting

**Merged `4f0178d1` (PR #146) on 2026-10-09 UTC from final head `a037cbc`.**
The docs-only change adds [Proposed ADR 0022](adr/0022-operator-disposal-records-abandoned-capabilities.md)
and records its evidence. It merged as Proposed, not accepted: only the owner
may accept it, and implementation requires a separate issue
after acceptance and #132's merge.

**What the proposal says.** An ADMIN-only, idempotent command could abandon
accounting for a bounded batch of exact active `(lease_id, acquisition_epoch)`
rows on a RUNNING run with NULL journal ownership. A co-located transaction
would recheck the run/row fence, move only the named rows to `lost` with no
disposition, and record the canonical transitions and a positively sealed
receipt. Existing `runs_resume` supplies the retry path; disposal would not
cancel, resume, or terminalize the run. Receipt-backed `lost` means only that
the cleanup obligation was administratively abandoned. It does not prove
process death, physical cleanup, lock release, candidate disposal, or store
reuse. Historical opaque `lost` facts retain unknown cause.
The proposal also requires a storage migration (7→8 if no intervening change
advances it) and a `result_schema_version=2` result shape. Acceptance would
therefore carry migration and client-compatibility obligations, not just a
new administrative command.

**Corrections worth carrying.**
- The draft's public request/plan hashes created a reason-guessing privacy
  oracle. The connector finding was reproduced with a credential-free
  synthetic candidate check. The final proposal keeps reason-bearing bindings
  private; run-readable audit, accounting, result, and receipt-reference bytes
  (including reference hashes) would derive only from public data. Private replay
  binding remains. This is hash-oracle evidence, not an implemented command or
  an executed public-surface privacy proof.
- `runs_resume` already supports RUNNING with no live owner; a new retry command
  is not proposed. The obstruction described by #132 is stale-lease
  reconciliation before the walker's first control check, not lack of a resume
  route.

**What this slice does NOT establish.**
- Owner acceptance, implementation, or any changed runtime behavior.
- The proposed crash/race, SQLite, migration, result-surface or accepting-path
  privacy proofs; those remain future obligations.
- Physical quiescence, successful cleanup, or permission for host/vendor work.

See the [M8 implementation record](plans/handoffs/M8-implementation-record.md),
under "#143 — proposed operator disposal of unreconcilable capability accounting".

---

## N5 Stage 4 — WRITE qualification planning draft

**Merged `13921e25` (PR #144) on 2026-10-09 UTC from head `7f30d77`.** The
docs-only change adds the [Stage 4 WRITE planning draft](plans/handoffs/M8-N5-stage4-write.md)
and updates the plan index and implementation record. The document remains a
review draft: all seven S4 decisions were open at merge, and the plan authorizes
nothing. Its proposed implementation, proofs, smoke, host session and model
request are future work. CI's docs-only path skipped native proof lanes; that
is not native execution evidence.
At merge, the owner had confirmed Stage 2 and Stage 3 were unrun. The plan
gates implementation on owner-declared Stage 3 completion, the S4 decisions,
and #132's merged cleanup outcome; planning is not permission to bypass them.

**Corrections worth carrying.**
- The initial g4-reuse route was not compatible with the ordered controller
  procedure: LR9 starts with LR1's fresh boot. S4-4 now recommends the existing
  next-generation route. Conditional g4 reuse still requires a separately
  reviewed, owner-approved no-reboot controller/quiescence procedure and
  sealed-fact equality and compatibility proof; the draft supplies none.
- The independent cross-review also found missing WRITE root-grant,
  observation-bound and checkpoint-recovery treatment. Those are now explicit
  proposals, not accepted decisions or implemented behavior.

**What this slice does NOT establish.**
- Approval of any S4 decision or an approved implementation design.
- Any Stage 2 or 3 host execution, WRITE implementation,
  CI/native/host proof, qualification, production availability, or permission
  for host action or a model request.

See the [M8 implementation record](plans/handoffs/M8-implementation-record.md),
under "Issue #141: Stage 4 WRITE planning draft".

---

## M8 plan manifest — guarded staged refresh

**Merged `d3554169` (PR #140) on 2026-10-09 UTC from final head `88f83b4`.**
`scripts/regen_plan_manifest.py` refreshes named staged plan documents from
staged blobs while anchoring unnamed documents to the committed manifest and
checking the complete staged Markdown inventory. It refuses missing or
drifted entries, unnamed additions, deletions, conflict markers and unresolved
manifest index stages before writing; callers must explicitly resolve a
conflict. Real-Git fixtures cover refusal without changing the manifest,
named updates, no-op refresh, and explicit resolution. Five manifest-guard
mutants were added to the existing M8 inventory; the final PR record reports
all 38 M8 mutants assertion-killed on the final head, with the manifest guards
included. The final CI/review evidence and limits are recorded on [PR #140](https://github.com/sushiHex/constructicon/pull/140).

**Corrections worth carrying.**
- The first implementation trusted the working manifest and enumerated only
  its entries, allowing an unnamed staged plan edit with a matching manual digest
  and an unnamed new document to pass. The committed baseline and complete
  staged inventory close those omissions.
- Text conflict markers alone missed a marker-free modify/delete conflict
  whose index remained unmerged. The final guard checks unmerged manifest index
  stages before reading the baseline. Automatic manifest conflict aggregation
  was removed; explicit resolution is required.

**What this slice does NOT establish.**
- Runtime manifest enforcement or a change to Constructicon runtime behavior.
- Permission to edit frozen plans: naming a document for refresh is not approval
  to change it. Deletion/renaming is also outside the helper's supported flow.
- Linux containment or host/vendor proof from the manifest tests or a green
  general gate.

See the [M8 implementation record](plans/handoffs/M8-implementation-record.md),
under "PR #140: committed plan-manifest baselines and complete staged inventory".

---

## #110 — the CI timing flakes, each now an event

**Merged `d6a7576` (#122) on 2026-10-06 and `8a0d87d` (#139) on 2026-10-09 UTC. #110 is closed.** #118 (`624cc37`) fixed the first three flakes. Neither PR changed production code or raised a bound.
- **Stream timeout (#122).** The portable test releases its injected `ETIMEDOUT` only after it has observed the established reply, the peer hello and the upstream read. The accepted/reset counts and the deadline are unchanged.
- **Driver death (#139).** The harness's native runs under `setpriv --pdeathsig KILL`, so the kernel ends it when its driver exits. The 5 s wait is now only a hang guard. This is harness hygiene, not production evidence.
- **WRITE worker entry (#139).** The test races the worker's entry against the end of `execute`, with no margin.
- **Bridge mutant 4 (#139).** The reset waits for the dial to return, so only the wake can end the forwarder.

**Corrections worth carrying.**
- **The five startup `denied:eof` connections came from the plugins-on control, not the clean run.** Job 112020223955 fails at the control's assertion, after the clean run's zero-denial assertions had passed. #122 attributed the five to the clean run, and its exact-pin search for a clean-run caller rested on that misreading. Its bounded phase and read-length diagnostics remain. #124's awaited analytics exporter replaced the racing control, and the control now requires destination denials only.
- **#118 overstated its driver-death fix.** Its 5 s wait was a margin over the vendor's own EOF drain, which only the vendor's 45 s watchdog bounds at `rust-v0.160.1`.
- **#139's own CI found two more timing dependencies.**
  - The active stage's heartbeat check relied on that same drain (run 37863215371). It now waits for every child of the owner, including the worker's subreaping supervisor.
  - N3b mutant 15 read NOT PROVEN once (run 37865423977) because the peer's accept list can lag the dial. Its test now counts the relay's own upstream sockets.
  - On the final head `7120b7e`, every check passed except `docs`, which was skipped.

**What these slices do NOT establish.**
- Vendor conformance at either pin.
- Any narrowing of the control verdict in `codex_lane.run_startup` to destination denials. That is a controller change, and it lands after N5 Stage 3 (job_5067d4ce7dad).
- A green Python 3.13 run for #122. That run hit a Channel proxy test failure that predates the PR.

The details are in the [M8 implementation record](plans/handoffs/M8-implementation-record.md), under "#110, the remaining flakes".

---

## N5 Stage 3 — the READ session rehearsed on the foundation lane

**Merged `1251f81` (PR #138) on 2026-10-09 UTC from head `30308f4`. Every check passed except `docs`, which was skipped.** `tests/test_m8_n5_read_rehearsal.py` runs T2 to T6 of the read-session runbook exactly as written, on CI's provisioned foundation lane. It uses HS's common file with one CI override, which sets OC's `PY` and the fixture's store key. Its step, "Rehearse the Stage 3 READ session without a login", succeeded on the final head. No earlier CI step had launched the real vendor binary on the base runtime.

The inputs are the N3a fixture store under a synthetic g4, whose revisions are a passing S6a record's digest `Q`, and a logged-out `{}` credential. The credential is restored byte for byte afterwards. The test checks every link of the refusal, not just the final "not dispatched":
- the refusal is exactly `account/read`'s error;
- the relay counted zero connections;
- the vendor exited cleanly;
- nothing after the gate was observed.

A second run, with or without its journal, leaves the record byte-identical. T6 runs under new names.

**Corrections worth carrying.**
- **The store never reads `Q`, by design.** This was Fable's design review (job_08bb94033cdd). The descriptor proves which slot was bound, not that authentication succeeded (ADR 0021:160-163). `Q` is bound through the capability revision instead: the authorization pins that revision, and the provider refuses a mismatch. That is why a synthetic g4 can stand in for the host's real one. Recording `Q` in the descriptor would be new durable authority, so it is not part of N5.

**What this slice does NOT establish.**
- Nothing after `account/read` was rehearsed. The spend readback, `thread/start`, the intent, `turn/start` and a real answer run first on the host.
- T0 and T1 are host-only and were not rehearsed.

See [M8-N5-stage3-read.md](plans/handoffs/M8-N5-stage3-read.md) and the [M8 implementation record](plans/handoffs/M8-implementation-record.md).

---

## M8 CI — every mutation inventory runs in CI and names live code

**Merged `f68019c` (PR #137) on 2026-10-09 UTC from head `24af153`. Every check passed except `docs`, which was skipped.**
A mutation inventory only counts as evidence if it runs, and a mutant only counts if its target still exists. Until this PR, both problems showed up at run time or not at all.
- `tests/test_mutation_inventories.py` runs under `uv run verify` and checks three things without running anything. Each `scripts/check_*_mutations.py` must run in exactly one place in CI. Each mutant's target text must occur exactly once, found the way the harness finds it (`_mutations.mutated`). Each killing test must still collect.
- A new `mutations` matrix job in `verify.yml` runs the six inventories that ran nowhere: `check_m8_mutations.py`, `check_m71_mutations.py`, `check_m8_native_operator_mutations.py`, `check_m8_qualification_mutations.py`, `check_fault_coordinate_mutations.py` and `check_registry_store_mutations.py`. That is 115 mutants. All six legs passed on the final head.

**Corrections worth carrying.**
- **Six of the 27 inventories ran nowhere.** Refactors had also left mutants aimed at code that no longer existed: the N4 bridge mutants, the Stage 1 dispatch mutant, and "cleanup retains every enrolled sibling", which #130 orphaned. That last one now targets #130's loop line, and it is killed.
- **The first of two new mutants on the `rest = acquired[index + 1:]` slice survived.** Its test now also checks that the closed acquisition is not relinquished a second time.
- **A comment or a disabled step is not a run.** Only a running command counts. A step switched off with a literal `false` is refused. A matrix entry counts only where a step runs the matrix value.

**What this slice does NOT establish.**
- Three provenance scripts stay out of CI on purpose, because each one proves something against a fixed base commit: `check_m71_fixture_provenance.py`, `check_m8_compatibility.py` and `check_m8_native_operator_compatibility.py`.
- The implementation record has no entry for this slice.

---

## N5 Stage 3 part B — the read stage, its attempt record and its session

**Merged `caa3eda` (PR #136) on 2026-10-08 UTC. Every check passed except `docs`, which was skipped.** Part A (#135) was already merged. This part adds:
- a `qualification-read` authorization that pins the READ grants, an absolute
  attempt-record path and exactly one epoch;
- `attempt_record.py`, which keeps one record per authorization (decision S3-1).
  The record is reserved exclusively at `acquire`, so no later acquisition can
  dispatch, even after a journal reset. Its intent is written before
  `turn/start`, with expiry checked on both sides of that write. Its outcome is
  `not dispatched` only if the write of `turn/start` never began;
- a fixed read graph whose task literal sits inside the node, so the node's
  source digest pins it (S3-3);
- the session runbook `M8-N5-read-session.md`, steps T0 to T6. T5 passes only
  a run that succeeded with a completed record.

**`codex.py` and `codex_protocol.py` are frozen from this merge (decision
S3-4).** Stage 2's evidence records the adapter and protocol revisions, which
are digests of all of each module, so any later edit invalidates g4. The
freeze has no end date: a change waits for an owner decision on #78.

The turn is not journaled as an effect. The record explicitly sets aside ADR
0018:331-332's rejection of "a durable executor ledger", because one record per
authorization is not a ledger.

**Corrections worth carrying.**
- **A clean result salvaged from a failed exchange used to be published as an
  answer, for every handle.** This gap existed before the slice. It is now
  refused.
- **T6 may spend N5's one more attempt, READ and WRITE together.** Using it for
  a Stage 3 retry leaves none for Stage 4.

**What this slice does NOT establish.**
- The tests are portable. They cover the scripted native client, the entry end
  to end and the runbook's own programs. The twenty-four mutants run in the
  lifecycle lane. Nothing ran on the host.
- Evidence is in the
  [M8 implementation record](plans/handoffs/M8-implementation-record.md) and
  [M8-N5-stage3-read.md](plans/handoffs/M8-N5-stage3-read.md).

---

## N5 Stage 2 runbook and Stage 3 part A — the host-session script and the production host assembly

**Merged on 2026-10-08 UTC. On each final head every check passed except `docs`, which was skipped:**
- `8083a70` (#134): the Stage 2 host-session runbook, [`M8-N5-host-session.md`](plans/handoffs/M8-N5-host-session.md).
- `8c3fea4` (#135): `codex_host.py` and the `mint` and `run` host commands, with the owner's decisions S3-1 to S3-4 in [`M8-N5-stage3-read.md`](plans/handoffs/M8-N5-stage3-read.md).

The runbook references OC and LR instead of copying them. It sets up a fresh session directory next to N4's, which it only reads. It publishes and activates g4 and requires g3 to refuse against it. It then runs numbered refresh attempts with no elapsed-time criterion. LR gains LR9, which replaces the controller after login, and an Order section that runs the probe only once the controller is current.

The host assembly builds the operator provider only from installed facts. `sealed_account` is the code twin of the runbook's `check_evidence`. The three conformance revisions are the sealed qualification digest `Q`. Under S3-2, `Q` is a reference, not a claim of conformance. This closes Stage 1's "no production assembly" boundary. Twenty-one mutants each target one check, and the foundation lane proves the assembly as `m8-service`. The details are in the [M8 implementation record](plans/handoffs/M8-implementation-record.md).

**Corrections worth carrying.**
- **Stage 2 had no runnable script.** The audit at `b0d9556` found the #126 to #129 changes already in the runbook. The session structure was what had gone stale. OC's S1 still named the model by the old `gpt-5.5` literal.
- **Fable's review of #134 found gaps in the first draft.** Among them, H3 expected S1 to print nothing, so a good directory would have been abandoned. LR9 began as a custom install with no failure table.
- **Astra (job_95d1f6760f0b) and the connector review found real defects in #135.** They included a subset check where an exact check was needed, a `__main__` entry that registered a different graph, an unbounded read, open nested shapes, permissive booleans and a linked `closure.git`. All are fixed.

**What this does NOT establish.**
- Neither PR ran anything on the host. Stage 2 had not run when they merged.
- The runbook's five default decisions are for the owner to confirm in the authorization.
- The provider stays unavailable. `Q` claims no conformance, and the evidence records `vendor_conformance_qualified: false`.
- Part B, the read stage, is not in these merges.
- The new modules are not in `PROOF_MODULES`. R19's import check covers them as part of the controller tree.

---

## N5 Stage 1 — the qualification acquisition and its two prerequisites

**Merged on 2026-10-08 UTC. On each final head every check passed except `docs`, which was skipped:**
- `cf40859` (#130): a live loser releases its custody.
- `6fd3ce1` (#131): a lost answer after the lease commit closes the recorded row.
- `b0d9556` (#133): the qualification acquisition, credential-free.

One owner-placed authorization lets exactly one fixed run drive the real acquire, record, materialize, close and reconcile of the codex operator provider. The provider stays unavailable and never dispatches. The authorization is a root-owned `0640` file with `max_epoch` 1, and the root-file reader is its only source. Its budget is the fenced epoch, per journal incarnation. This was proved portably and by the Linux twin on the foundation lane, including real process death, with 16 portable and 8 Linux mutants killed. The design, the owner decisions and the crash table are in [M8-N5-stage1-qualification.md](plans/handoffs/M8-N5-stage1-qualification.md).

**Corrections worth carrying.**
- **Closing nothing on ownership loss did not hand over custody.** A loser that stayed alive kept the codex guard and store lock, so its successor's reconciliation waited until the loser's process exited. When RunHost re-claimed the run in the same process, it waited forever. The walker now relinquishes local custody on loss and writes nothing durable ([design](plans/handoffs/M8-N5-live-loser-custody.md)).
- **A recording exception does not mean "not recorded".** A lost answer after the commit left the row `active` on a FAILED run, and startup recovery never revisits a FAILED run. The walker now settles the outcome against the journal.
- **A run id names only an actor and a key.** The dedicated journal was assumed, not enforced. The entry now refuses a journal that holds any other run, or the authorized run id with a different stored graph.

**What this slice does NOT establish.**
- Stage 1 had no production assembly, so the Linux twin was the only composition. #135 added the assembly later.
- A timeout counts as a death, so no relinquishment fires. Expiry and leases read two different clocks. The root grants are unpinned, and the first stage that dispatches must pin them.
- Single consumption across a journal reset is left to the first stage that dispatches.
- A FAILED run whose own cleanup fails can still keep active leases. This was already true before these PRs and is tracked in [#132](https://github.com/sushiHex/constructicon/issues/132).

---

## N5 — `account/read` recovery, the sealed account identity and S6b at rust-v0.160.1

**Merged on 2026-10-07 UTC. On each final head every check passed except `docs`, which was skipped:**
- `347ffee` (#127): `account/read` recovers from a 401 on the real binary, without a real credential. No production code changed.
- `72d2021` (#128): the sealed account identity.
- `5620223` (#129): S6b's shape at rust-v0.160.1, measured on the real binary.

The production startup lane drives the pinned binary with production's configuration, command, URLs and eight-connection bound. The only fakes are the destinations: one HTTPS server at `127.0.0.1:443` serves `chatgpt.com` and `auth.openai.com` by SNI, and the store holds a fixture credential. Each of #127's cases opens with the pin's recovery: two old-bearer 401s, then one refresh. A clean recovery reaches all four methods with `refresh: measured`. A refused refresh leaves `auth.json` byte-identical. An account change is refused before any new-bearer check, and an unsealed backend is refused by `routing_faults`. The account-recovery lane now runs every case sealed. Its `stranger` case, sealed for another login, is refused by the identity fault. Mutants N5-A1 to A9 (A5 dropped) and N5-L4 are killed ([design](plans/handoffs/M8-N5-account-read-recovery.md), [identity](plans/handoffs/M8-N5-account-identity.md), [record](plans/handoffs/M8-implementation-record.md)).

**Corrections worth carrying.**
- **`ExpectedAccount` bound the plan, not the account.** A switch completed before the adapter's reading would have shown another `pro` login as a clean reading. The seal is now `<plan>/<identity>`, where the identity is a digest of `account.email` and `workspaceRouting.chatgptAccountId`. Neither value is kept. `LANE_SCHEMA` is 4.
- **S6b expected `account/read` to pass without `chatgpt.com`.** At rust-v0.160.1, `account/read` checks the workspace there itself. The reading is denied at the relay and the run stops at the third method. Left as it was, the Stage 2 host session would have failed at S6b. A new `unrouted` case measures this on the real binary, and `check_evidence`'s `denial` mode now requires this shape.
- **The still-unauthorized case did not reliably reach the eight-connection bound.** #127's body says it does, but three vendor discovery callers race. A sixth case, `bounded`, proves the refusal deterministically under a three-connection bound.

**What this does NOT establish.**
- Every reading and refresh here went to the fakes. None reached the vendor.
- The production binding. Stage 3's assembly must take the seal from the generation's qualification evidence and check it against its sealed digest.
- A switch that only the vendor's hidden user id would show, or a switch made and undone between the two readings of a run.

---

## N5 Stage 0b — the rules at the pin and the native tool inventory

**Merged on 2026-10-07 UTC. On each final head every check passed except `docs`, which was skipped:**
- `c8769af` (#125): the remaining Stage 0b rules at `rust-v0.160.1` (`d27764b8`).
- `ddd3118` (#126): the native tool inventory, measured and closed. The design is [`M8-N5-native-tool-inventory.md`](plans/handoffs/M8-N5-native-tool-inventory.md).

**What #125 established:**
- Production seals `gpt-6.1-sol` at `model_reasoning_effort = "low"`. One rule, `codex_catalog.catalog_choice`, makes that choice. CI checks the sealed literals against the installed catalog. The provider refuses a grant whose effort differs from the sealed one or names none.
- `EgressRelay.denied` is the only place the relay's counters are read. The provider refuses the turn on any denial, so a successful answer cannot mask one.
- `check_evidence` binds lane evidence to the installed adapter and protocol revisions, the runtime digest, the vendor client and the catalog.
- Any `workspaceRouting` other than absent, or `https://chatgpt.com` with a known residency override, is refused before any turn.
- When a total has no input tokens, or a compaction ran, usage is reported as unknown, never as zero.

**What #126 established.** Under the production recipe, the real binary offered fourteen native tools (CI run 37614544749). In WRITE, `contained_python` could be reached only through `exec`. Three layers close this: a sealed catalog the launcher mounts on each launch, a sealed `environments.toml` with `include_local = false`, and `TOOL_CONTROLS`. On the real binary, sealed READ offers nothing and sealed WRITE offers exactly `contained_python`. All 18 known native names are refused. A real-zone test shows that production's launch path mounts that same seal.

**Corrections worth carrying.**
- **Removing `apply_patch_freeform` did not remove `apply_patch`.** Its handler registers whenever an execution environment exists and the model advertises the tool. Separately, the pinned catalog's tool selectors outrank the configuration.
- **`ADAPTER_REVISION` version 1 hashed only three class bodies.** It now hashes the whole module.
- **`CODEX_CA_CERTIFICATE` widens trust instead of narrowing it.** Trust roots are not a containment control. The egress relay is.
- **`request_max_retries = 0` on the built-in provider would be silently ignored.** Retries stay at the vendor defaults, by owner decision on #78.
- **N4's rule that a denial must not be fatal to the turn is reversed.**
- **`[agents] enabled = false` also blocks the collaboration tools without the catalog layer.** The design had not predicted this.
- **#126 added an evidence field without changing `schema_version`.** `LANE_SCHEMA` is now 3.

**What this does NOT establish.**
- Requests after a remote compaction are not proved, and neither are hidden tools under names not yet known.
- The voice host claim is proved from source only.
- The backend request count is unknown.

The details are in the [M8 implementation record](plans/handoffs/M8-implementation-record.md).

---

## N5 Stage 0b — the protocol at the pinned shapes, and the pin at rust-v0.160.1

**Merged on 2026-10-06 UTC. On each final head every check passed except `docs`, which was skipped:**
- `0e5058e` (#123): the protocol at the pinned shapes, landed at `rust-v0.153.4`. The shapes were read at both 0.153.4 and 0.160.0 and are identical.
- `e8b3e56` (#124): the pin moved to `rust-v0.160.1` through the upgrade routine in [`M8-N5-state-review.md`](plans/handoffs/M8-N5-state-review.md).

**What #123 established.**
- `account/updated` passes only as exactly `{"authMode": "chatgpt", "planType": <an accepted plan>}`. Every notice and the first `account/read` must name the same plan. A contradiction latches as a fault.
- The answer is the single `agentMessage` in this turn's `turn/completed` summary. A READ turn that completes without one is damage. Usage is the last `thread/tokenUsage/updated` total. The served model is the last `model/rerouted` target, and it is unknown when there is no reroute.
- Partial text is kept as an observation only. The adapter refuses a turn that never completes and publishes none of that text.
- The placement and combined lanes fold the real binary's wire through a drain to EOF. They assert the answer `"fixture complete"`, usage equal to the number of fake responses served, and no damage. Mutants N5-1 to N5-29 and the re-anchored usage bound are all killed.

**What #124 established.**
- The foundation lane checks the package's Sigstore bundle with cosign `v2.6.5`, which is pinned by sha256. The certificate's workflow SHA must equal the catalog commit `d27764b8`. The first run printed `Verified OK`.
- `goals = false` is set in every recipe that turns the other built-ins off, production included (N5-P1). All four real-binary lanes pass at the pin: foundation, lifecycle, mediation and combined.

**Corrections worth carrying.**
- **The old decoder read fields the pinned `Turn` does not have** (`turn.output`, `turn.model`, `turn.usage`). A real turn would have decoded as a success with no output.
- **At 0.160.1 the goal tools reached every request.** They became visible on ephemeral threads, and that caused all 99 mediation and combined failures. The first explanation of the cause was wrong, and cross-review corrected it.
- **The plugins-on startup control never actually ran plugin sync.** It raced unawaited requests against shutdown, and at 0.160.1 it stopped connecting. The control now uses analytics, which has an awaited flush, and it requires `CONNECT ab.chatgpt.com:443` (N5-P2, N5-P3).

**What this does NOT establish.**
- Vendor conformance at either pin. The lane turns were served by fake responses.
- That a `model/rerouted` target is the model that finally served the answer. Publishing it as the served model is a design choice.
- That `account/updated` arrives at startup. A no-login startup sent none, so this is left for the 0.160.1 audit.
- The rest of Stage 0b: `workspaceRouting` under decision 2, the sealed model and effort, relay denials in the provider outcome, the `check_evidence` identities, the `account/read` recovery tests, and the trust-root and voice-host controls. Details are in the [M8 implementation record](plans/handoffs/M8-implementation-record.md).

---

## N4 — the owner-attended session on the private host

**Merged, each with every check green on its final head:**
- `29a5fa5` (#111): `verify-launch` observes the store without listing it.
- `def8e73` (#112): the reviewed operator commands and session runbook.
- `799da8d` (#113): the lane reads the installed `runtime.json`, and `preflight` exists.
- `92b956e` (#114): the zone trusts the CA store that installation admitted.
- `1138564` (#115): the owner's `operator_authorized` overage bound.
- `88effe1` (#116): launch-set replacement that never touches the store.

**On the host** ([#77](https://github.com/sushiHex/constructicon/issues/77)):
- **S3:** the owner's device login succeeded on 2026-10-02.
- **S0 to S9:** all passed at `88effe1` on 2026-10-03, including:
  - the lock control and the denial and wrong-plan refusals;
  - a clean restart with re-anchoring;
  - g3 active.
- **S10:** ran clean on 2026-10-04, about 69 hours after login, but refresh was *unmeasured*. No connection reached `auth.openai.com` and the credential did not change.

**Corrections worth carrying.**
- **The zone had no CA store.** The pinned client's default TLS found no roots, and the device login died before a code appeared.
- **"Proved zero purchased credits" refused a free grant.** The readback cannot tell a grant from a purchase. The owner's bound now leaves spend to the account's own settings and starts no turn while its spend control is reached ([#78](https://github.com/sushiHex/constructicon/issues/78)).
- **Automatic security updates drift the runtime snapshot**, and they stay enabled. The store lived inside the directory the fixed removal deletes, so every update would have cost a login. Now only disposable artifacts are retired (`M8-N4-launch-replacement.md`).
- **Refresh is lazy.** A token valid for 69 hours triggered none, so one day after login was never going to measure it. At the pin, the client refreshes when the access token's own `exp` is within 5 minutes, or after a 401. The 8-day interval is only a fallback for a token with no `exp` ([research](../research/m8-codex-token-refresh.md)). The `exp` is unobserved, so when a run would measure refresh is unknown.
- **A lane removes its own lane directory.** A retry needs a fresh name for its evidence file only.

**What this does NOT establish.**
- Refresh is unmeasured, so `vendor_conformance_qualified` stays false.
- No model request has run. N5 needs its own authorization: model, task data, token budget, READ or WRITE.

---

## N4 — credential-free startup lane and its host prerequisites

**Merged on 2026-09-24 UTC, each with every check green on its final head:**
- `e26f438` (PR #105), the launch set installed from reviewed artifacts;
- `908b9ae` (PR #106), the narrow `CODEX_HOME` layout;
- `88c033d` (PR #107), the hash-pinned controller environment;
- `40b663e` (PR #108), the authenticated-startup lane.

Everything N4 needs before the owner is now on `main`. The lane holds custody
by the lock it inherits from root's maintenance helper. It passes only on
affirmative facts, reads spend back before any thread, and writes closed
evidence. On #108's final head, every Linux proof passed and all four proof
lanes killed 671 mutants by assertion, none NOT PROVEN.

**Corrections worth carrying.**
- **The unsolicited `CONNECT chatgpt.com:443` was plugin sync.** It is
  disabled in the sealed configuration (`[features] plugins = false`), and
  the relay still denies it.
- **A default literal is a decision made silently.** The lane's `--expected`
  defaulted to `pro`, so an account reporting the other approved plan,
  `prolite`, would have stopped qualification. Qualification now binds the
  approved pair, and active custody requires the recorded literal.
- **A verdict inferred from no faults is not a pass.** A startup whose
  launcher never conversed wrote `faults: []`. Every required fact is now
  named, and a missing one is a fault.
- **Login under active custody would have rewritten the live credential with
  no withdrawal.** Login now refuses outside maintenance.

**Token refresh** ([research](../research/m8-codex-token-refresh.md)). One
device login persists; the pinned client renews it in place when it is used,
never while idle. The server's lifetime is undocumented and stays unknown:
S10 observes whether one refresh succeeds a day after login, not how long a
binding lasts.
A vendor process killed mid-save can empty `auth.json` and cost the binding.

**What this slice does NOT establish.**
- No login, readback, refresh or model request has happened on the host.
- `vendor_conformance_qualified` stays false until the owner-attended session
  records runbook S0 to S10 on #77.
- The two credential managers inside one app-server refresh without a lock
  between them.

---

## N3c — operator-store maintenance and the rest of the N3 matrix

**Merged `a8a8f63` (PR #101) on 2026-09-24 UTC from head `3810b10`. It
completes #76.** The operator store now has these pieces:
- a withdrawn state of `active.json` that carries a generation floor;
- offline withdrawal, activation and reboot re-anchoring, all under the
  retained lock;
- publication under the lock.

An overages-forbidden profile is forced unavailable, whatever its labels say.
The crash matrix, refresh, alias, persistence and non-widening proofs all run
on Linux, with 291 mutants killed by assertion.

**Corrections worth carrying.**

- **A boot-bound anchor made every reboot a dead end.** N3a's immutable anchor
  recorded `boot_id`, so after a restart no helper could recover the binding.
  Maintenance now re-anchors under the lock, but only when the bundle's stable
  identity is unchanged: handle, device, inode, mode, uid and `nlink`, with the
  boot actually changed. The lock is checked on those same stable fields across
  boots.
- **A slice written on a review head must be re-proved on `main`.** N3c's first
  Linux failure came from the merged N3b's routable-address rule, which did not
  exist on the head N3c was written against.
- **A killing test that runs past the harness limit is not a kill.** The
  inventory reports NOT PROVEN on timeout. The fix was to make the test cheaper,
  never to raise the limit.
- **Never put a closing verb next to an issue number in a PR body.** "does not
  close #76" closed #76, twice.

**What this slice does NOT establish.**
- The qualification record's content is operator-supplied.
- Process death inside the re-anchor is unproved.
- Real vendor refresh and overage behaviour are N4 and N5 work.

---

## N4 preparation — in-zone proxy bridge

**Merged `d5c0760` (PR #103) on 2026-09-24 UTC from head `fd6bd8b`.** The pinned
Codex client can use a proxy only as `http://host:port`; no transport accepts a
Unix-socket proxy. So the launcher now prefixes the vendor with a trusted
forwarder whenever it mounts the egress leaf: `127.0.0.1:18080` → leaf → relay.

**Measured, not inferred.** The pinned `codex app-server` exported through
`HTTPS_PROXY` to a controlled peer with no login.

**Corrections worth carrying.**
- **The pinned client connects to `chatgpt.com:443` unsolicited at startup,
  before any login, and the relay denied it.** N4 must trace that code path.
- **An absent evidence fact is not a failed one.** A test first reported "ssl
  cannot import" when the client had simply never reported `ssl`.

**What this slice does NOT establish.**
- The websocket family is proved by source only.
- The host installer does not yet carry the runtime.
- Containment is the relay's claim alone, never the client's compliance with
  the proxy.

---

## N3b — acquisition-scoped vendor-session egress

**Merged `6dac9f2` (PR #97) on 2026-09-23 UTC from reviewed head `9a94959`.**
Issue #76 stays open for N3c.

**What changed.** The native zone now has a way out. Its route-less namespace
gets one read-only socket leaf, `/vendor-egress.sock`, which leads to a
host-side CONNECT relay. Worker launches cannot receive it.

The relay enforces these rules:

- it dials only sealed, pinned, globally routable addresses, and never
  resolves a name;
- the first ClientHello must carry an SNI equal to the CONNECT host, and ECH is
  refused;
- control, stop and deadline are rechecked after every resumed read, before
  anything is forwarded;
- every upstream socket gets zero linger when it is created, so nothing it
  queued survives a controller `SIGKILL`.

**Measured, not inferred.** On Linux, all 9 containment proofs passed and
60/60 mutants were killed by assertion. The evidence and its limits are in the
implementation record.

**Corrections worth carrying.**

- **Inode reuse is real.** A path's `(dev, ino)` is only an identity while
  something holds the inode. Releasing the socket path after closing the
  listener let a replacement socket reuse the number and be unlinked as the
  relay's own. Release the path first.
- **`/proc/<pid>/fd` becomes unreadable once a process's memory is freed.**
  That happens before the process is reaped. A descriptor scan therefore read
  "could not see" as "no holder". Observe a lock by trying to take it.
- **A 0444 socket leaf refuses `connect` with `EACCES`, not `ECONNREFUSED`.**
  Linux checks write permission before the socket type.
- **A pinned address is not automatically resolver-free.** An IPv6 literal with
  a zone id (`%eth0`) goes through `getaddrinfo`. Non-global addresses would
  have reached host-local services.

**What this slice does NOT establish.**

- real vendor destinations, CDN rotation, or the pinned client's
  `HTTPS_PROXY` path (all N4);
- any claim that startup and model traffic are separated;
- the store, maintenance, overage and crash matrix (N3c).

The provider remains unavailable by default.

---

## M8-D2 — reviewed-artifact installation for the private host

**Merged `8c1b14e` (PR #99) on 2026-09-23 UTC. It closes #94; #73 stays open.**

**Root on the credential host executes no repository code.** Stock git, run as
the operator, proves that commit C is on main. An unprivileged judge proves
custody and absence. Every root write comes after that proof, as a fixed
sequence of stock commands. One root command precedes the judge: a read-only
`cat` of the kernel's profile list, whose output the judge needs. The judge
proves that tool's custody only afterwards, and the design document states this
exception (runbook R2/R4). An unprivileged verifier checks the installed state
against git.

**Corrections worth carrying.**

- **`--no-replace-objects` does not disable `info/grafts`.** Also set
  `GIT_GRAFT_FILE=/nonexistent`.
- **Custody applies to the binaries root runs, not only to what is staged.**
  A hashed file that is reopened by path is a new file.
- **Root must not run repository code, including a reviewed installer.** The
  first design ran the reviewed installer as root. The owner's decision reads
  "never running repository code" at the root boundary, and the unprivileged
  judge/verify split is also smaller.

**What this slice does NOT establish.** The real install, the AppArmor load
and the probe on the host run only in a separately authorized operator session
(runbook R0-R7). The runtime and launch closure is N4's prerequisite.

---

## N4-N6 preparation — Claude Code screen and spend bounds

**Merged `5aad791` (PR #98) on 2026-09-23 UTC.** It adds two credential-free
documents: the Claude Code 2.1.267 interface screen and the subscription
spend-bound research.

**Findings that change later decisions.**

- **~~Claude is blocked on every plan by `EndConversation`.~~ Superseded by
  #102:** under the fixed headless launch, the tool's `isEnabled()` gate keeps
  it out of the active tool pool. The gate needs a vendor flag, which stays
  false while nonessential traffic is off, plus the `cli` entrypoint, and `-p`
  forces `sdk-cli`. R9 is **conditionally resolved**; N6 must prove the six
  conditions listed in the screen's "EndConversation reachability" section, not
  an ADR amendment. Deny-style mechanisms (`--disallowedTools`,
  `permissions.deny`, hooks, `canUseTool`) do not work on this tool. Only Pro
  and Max are candidates for R8. Team and Enterprise fail it because
  server-managed settings can inject hooks.
- **Codex on ChatGPT Plus or Pro cannot qualify `forbidden` overage.** No
  vendor setting forbids it; only automatic reload has a cap.
- **An observed zero balance never proves `forbidden`.** Vendor controls are
  candidates that still need N5 refusal proof.
- **The pinned Codex `Turn` has no rate-limit field.** Overage evidence must
  come from `account/rateLimits/read`.

The owner decisions were drafted on #77 and #78 and then made on 2026-09-23. N4
is authorized in advance on #77, with Codex on the owner's ChatGPT Pro 20x.
Under Pro, N5 needs `operator_authorized` overage with bounds. The owner gave
them on 2026-10-01
([#78](https://github.com/sushiHex/constructicon/issues/78#issuecomment-5945414633)):
the account's own settings bound spend, and Constructicon enforces no ceiling.
It starts no turn while the account reports its spend control reached. This
supersedes the zero-purchased-credit bound
(`M8-implementation-record.md`, "The owner's `operator_authorized` bound").

**Corrections worth carrying.** Business in-flight overshoot is unverified,
not documented. Only the Enterprise source documents it, and the absence of a
Business statement is not evidence either way.

---

## N2 WRITE — owned callbacks, capture and restart evidence

**Merged `184ff4d` (PR #95) on 2026-09-21 UTC, base `c38f53d`.** The merged
tree is byte-identical to reviewed head `7b89dcc`.

One fixed `contained_python` callback now composes the Codex task adapter with
the existing contained workspace, capture and gate components. WRITE explicitly
opts into callback registration; READ's request bytes remain unchanged. One
deadline bounds the native exchange and sequential workers. Request identities,
callback completion and binding observations are affirmative facts, not inferred
from absent errors. Workers join before their workspace guard is released.

**Measured, not inferred.** Final-head verification, qualification and all four
Linux proof lanes passed. Linux executed both capture/gate outcomes, both sides
of the candidate checkpoint, and literal controller death with a stopped worker
supervisor retaining the workspace guard. Recovery reused a checkpoint without
another native exchange, callback or capture; uncheckpointed work used a fresh
acquisition. The connector completed its exact-head review with no findings.

**Corrections worth carrying.** Awaiting a worker alone did not observe native
EOF. The corrected owned read/worker race also had to retain cleanup errors and
cancellation. A later report of lost cleanup evidence was refuted: explicit
close reports its cleanup error while active execution reports cancellation;
requiring both in the same exception group invented a contract. Red gates retain
attestations as evidence, not merge authority. Linux-only tests also exposed a
nonexistent `RunState.cancel_requested` field; the journal owns that query.

**What this slice does NOT establish.** The native peer in the WRITE lifecycle
proofs is scripted. Physical worker custody is not native-supervisor store-lock
custody, a live subscription turn, applied vendor configuration, or deployment
qualification. The provider remains unavailable by default. No credentials,
vendor calls, paid API use, frozen-plan changes or new kernel primitive were
introduced. N3b/N3c and private-host qualification are not inherited from N2.

---

## M8 CI — isolated proof lanes and explicit documentation disposition

**Merged `2677fbb` (PR #92) on 2026-09-21 UTC, base `7e5eb03`.**

The same physical proof inventory now runs across four independently
provisioned runners: foundation, lifecycle, combined and mediation. Tests and
mutants remain serial within each lane, with fresh mutation children and
assertion-only kills. Exact-base policy classifies ordinary prose changes and
aggregates the selected evidence; unknown changes require all physical lanes,
and missing Git evidence refuses. Documentation success explicitly means that
physical proof was not required, not that it ran. Manual dispatch remains full.

**Measured, not inferred.** Final head `68cf1d7` passed CI verification with
2,563 tests and 299 platform skips, qualification, and all four physical lanes.
All 341 mutants were assertion-killed. First job start to aggregate completion
was 8m52s, versus the earlier serial baseline's 24m37s. The first split run on
`c2652af` took 10m40s but summed to 27m58s of successful job durations, about
14% more than the serial baseline because provisioning is repeated. These are
observed durations, not billing estimates or a guaranteed speedup. That first
run's downloaded artifacts retained the baseline's evidence families and
multiplicities; bytes are not claimed identical across hosts. PR #92 carries
the run links and exact-head evidence.

**The correction worth carrying.** Trusting the base classifier was not enough:
the initial aggregate still executed the PR-head gate, which could accept failed
proofs. Both now execute exact-base policy. An introducing base without that
policy permits only the complete successful full-proof shape; an absent base
commit refuses before fallback. Executable workflow-shell tests put a permissive
gate at the head and prove it cannot authorize either path. Workflow definitions
themselves remain reviewed CI policy, not a defended boundary against arbitrary
workflow rewrites. The connector finding was fixed, independently checked and
resolved only after final-head CI passed; the merged tree matches that head.

**What this slice does NOT establish.** No runtime authority, credential,
provider call, deployment or vendor qualification changed. Physical evidence
still belongs to the exact head and observed host; prose-only validation cannot
qualify a native route. Deadlines, pins and proof inventory were not reduced.
Windows skips remain skips. The introducing PR ran full because its base had no
classifier, so its runs do not measure the documentation-only Actions path.

---

## N3a — native operator-store custody and binding generations

**Merged `7535903` (PR #89) on 2026-09-21 UTC, base `153ab8e`. Issue #76 remains
open: N3a is the store/lock/generation slice, not all of N3.**

The slice establishes a dedicated native-only store, a lock retained through
the materialized lifetime, affirmative initial/launch/terminal binding checks,
immutable descriptor publication, and same-path replacement refusal after a
fresh interpreter starts. Linux evidence covers native-only access, lock
handoff and supervisor custody after controller death. The merged tree is
byte-identical to the reviewed head `c12a681`.

**The correction worth carrying.** Checking a resolved acquisition path while
retaining its original alias left later guard and cleanup operations vulnerable
to alias retargeting. Retaining only the resolved path was also insufficient:
a fresh provider could resolve the alias to a second disjoint guard tree while
the old supervisor still held the first. Bound construction now refuses a path
that differs from its canonical resolution and retains that checked locator.
This is not an inode pin; canonical ancestors remain in trusted host custody.

**Measured, not inferred.** Exact-head local verification passed 2,407 tests
with 375 platform skips; Linux CI passed 2,483 with 299 skips. Qualification and
containment passed, with 47 N3a mutants assertion-killed locally and in Linux.
The N2 local inventory killed all 82 mutants. The connector found the alias
defect, then reviewed the corrected full head and reported no major issues.
The finding was resolved only after verification; the default branch now
requires resolved review conversations with no bypass actors.

**What this slice does NOT establish.** N3b acquisition-scoped egress and N3c's
complete maintenance/refresh/crash/non-widening/overage matrix remain separate.
No credential, paid call, live subscription turn or production qualification is
proved. Native store evidence uses a harmless credential-free proof client;
`vendor_conformance_qualified` remains false and default production availability
remains refused. Detailed evidence and limits live in the M8 implementation
record and PR #89, not in a claim that all of issue #76 is complete.

**A tracking assumption that was wrong.** GitHub interpreted a negated closing
phrase in the PR body as an issue-closing keyword and closed #76 on merge.
The wording was corrected and the issue reopened. Use `Refs` for partial work;
do not put a closing keyword next to the issue reference even in a negation.

---

## N2's first slice — the Codex operator adapter, READ posture

**Merged `919f9e3` (PR #85) on 2026-09-20, base `ae40ed7`. Issue #75 remains
open: its acceptance scope covers READ *and* WRITE, and this is the READ slice.**

The adapter binds ADR 0021's operator-bound route to a real contained process.
Two L1 modules: a pure protocol with no I/O and no launcher import, and a thin
adapter over `LinuxLauncher.exchange`. No credential, vendor account, model call
or network exists in the slice.

**The finding worth carrying: a negative inference is not a positive fact.**
Four review passes found 28 defects, every one reproduced by running code rather
than reading it. Almost all reduced to a single shape. An empty fault list meant
both "the subscription-mode gate cleared" and "the conversation was killed before
recording anything", so a `RecursionError` from an 8 KB nested record published a
turn as `ExecutorSuccess` with the acceptance check never run. An id match meant
both "this is the reply" and "something guessed the id", so a reply emitted
*before* its request satisfied correlation while the session honestly reported a
switch to an API key. A passing test meant both "the behaviour holds" and "the
test never ran" — nine handle tests were gated to Linux and had executed on no
platform at all, and one was silently wrong until CI caught it.

Where the slice now records the fact affirmatively — a `gate_completed` latch set
only after the comparison, ordering over framed *and* framing bytes, a
duplicate-id refusal, a substituted guard that lets a written test actually run —
the class closes. Where it still infers, the limit is written down and pinned by
an assertion.

**Two causes account for nearly all 28, and both are recorded on #76 as
constraints on N3.** Every account-leak test drove a *refusal*, and the refusal
path correctly discards the fields that leak, so the suite was structurally blind
to the accepting path where four separate leaks lived. And what state can exist
when each `await` resumes was untested — the two worst defects were both
"something buffered, latched or aborted between two steps".

**What this slice does NOT do.** It does not establish WRITE, a store, egress, or
qualified ingress; the provider publishes itself unavailable by default and
nothing at runtime can clear it. It does not prove the pinned binary can run a
turn: the native lane is credential-free, so its only positive result is that the
binary **refuses**, and no test in this repository drives a turn against the real
binary. It does not defend against a vendor that misreports its own mode — the
gate detects an honestly-reported change and cannot detect a lie, because the
vendor authors the reply's content and not merely its timing, which is why
request ids were deliberately *not* randomized. And `raw_reply` carries a
legitimate turn record's payload verbatim; filtering vendor payload would need a
schema this repository does not hold, so a test asserts the operator string **is**
present, deliberately.

**Reports that were wrong.** A review classified the launcher recipe-drift check
as unreachable dead code, on the grounds that the launcher and identity are both
frozen dataclasses; `LinuxLauncher.revision` is a *property* that re-hashes its
own sources at call time, so the check is live and the deletion would have removed
a real guard. A separate review reported the rev 3 plan header as a stale status
conflicting with ADR 0021; the wording is deliberately preserved pre-decision
text, `docs/plans/README.md:63` says so, and the edit was reverted unmerged as
PR #86. Verify a review's premise against source before acting on it.

**Measured, not inferred.** The pinned app-server emits **two notifications
before the gate refuses** — observed in the containment lane, not reasoned about.
They are instrumented but not yet identified: the native lane records withheld
method names, bounded and classified, so a later run will name them. That
observation is also what retired an assumption — the adapter had briefly refused
a `turn/completed` read before its turn was named, which bet on the server never
emitting a turn's notifications ahead of its response. A server that emits
notifications before any turn exists is not one to bet on, so the record is now
buffered and judged once the reply names the turn.

---

## The M8-D2 private Linux host

**Provisioned 2026-09-20. Issue #73 owns its status and what remains.**

`constructicon-m8` is a Hyper-V VM: Ubuntu 24.04.5, kernel 6.8.0-139, key-only
SSH, bubblewrap `0.9.0-1ubuntu0.3` held with its digest verified, AppArmor
enabled with `apparmor_restrict_unprivileged_userns=1`. Installed unattended from
a cloud-init seed, so it is reproducible from a config file rather than from
someone's memory of which installer boxes they ticked. Powered off by design —
start/stop, no daemon — and its address is DHCP, so nothing should hardcode it.

**The finding: the qualification path cannot run on a credential host.** The
containment workflow checks out `pull_request.head.sha` and executes it as root,
installing that checkout's AppArmor policy. Any PR would therefore run as root on
the machine holding the subscription credential. No authorization mechanism
repairs that, because the untrusted input *is* the code being executed. #73
carries the recommendation that followed — three roles across two hosts, with
the credential host supplied reviewed, pinned artifacts rather than a checkout —
and owns the decision on it.

**A proposal that was withdrawn.** A root-owned authorization marker was proposed
to replace the `RUNNER_ENVIRONMENT == "github-hosted"` gate, and withdrawn: a
marker outlives the property it asserts, survives a rollback or a copied disk,
and can be minted by the very root provisioning it gates. The gate is weak — the
workflow supplies the value to the root builder one line before the check reads
it — but it guards a path now decided never to reach this host, and hardening a
road you have chosen not to travel invites someone to drive down it.

**Drift is visible rather than frozen.** Security updates stay enabled, because
freezing the kernel to protect a qualification record would be image-pinning by
another name, which ADR 0019 rejected. `/usr/local/bin/m8-host-drift` records the
nine facts a qualification rests on and exits nonzero when they move. It
currently exits 2, NO BASELINE, deliberately: it refuses to record a baseline for
a host that was never qualified, because that would manufacture evidence of a
qualification that never ran.

---

## N1 — strict operator-mode contracts

**Merged `57ebcba` (PR #81), issue #74 closed.**

ADR 0021's six strict v3 records, the v1/v3 boundary decoders, one pure grant
predicate, and `SystemDescription` schema 4. Dispatch is on the raw
`schema_version` outside the v1 source-law closure: absent selects the
unversioned profile, exact 3 the native record, every other value refuses, and a
failed v3 parse never falls through to permissive parsing.

**What it does NOT do.** No native process, provider connection, credential,
deployment or live profile exists. Constructing a launch identity is not an
availability proof, and the source says so.

**Preserved deliberately:** the v1 legacy and complete profile bytes, the v1
launch-identity bytes, and `EXECUTOR_LAW_REVISION`, all reproduced from goldens
captured at `d2b8f94` in a detached worktree — because a golden captured by the
same code it validates proves nothing.

## #40 — source archives are not raw Git identity

The local operator now has an explicit raw-blob export and full-tree verification
entry, with a real-Git autocrlf regression. Use it before host preparation and
keep session evidence outside the source image. A matching archive commit label
or archive-to-archive comparison is insufficient.

The stopped C9 session passed installation and on-host qualification but failed
the local source-law comparison because its archive contained CRLF bytes.
The previous all-LF preparation claim was wrong. Exact Git blobs reproduce the
host's revision; the acceptance guard was correct. No READ or activation occurred,
and the VM was parked Off/idle. This correction changes no controller or
qualification law and grants no resumed session or live-success claim.

## Claude subscription-mode successor and consumer migration

PR #337 accepted a successor to exact tier-display identity. The pinned native
CLI can override a fixed tier spelling with a server display name; generation
12's recovered refusal was subscription-mismatch, but its exact label/initialize
ordinal was not observed. The consumer implementation uses subscription mode,
strict new evidence/operator revisions and one shared bounded judge. Commercial
tier is not inferred. Historical plan/evidence bytes remain unchanged.

Environment equality is new-profile hardening, not a correction to the old
accepted string-only predicate. Final settings do not prove whole-process env
history: relevant authority keys are independently held or excluded by the
pinned filters. The native runtime explicitly refuses alternate key/token paths.
The writable credential FD is not an immutable snapshot. Controller Unicode
tables depend on the verified host/runtime profile; unsupported characters may
refuse conservatively. No source merge alone proves live provider readiness,
installation or a successful model attempt.

## Claude WRITE qualification path

The qualification-only Claude WRITE implementation adds a closed hosted
`contained_python` catalog, shared Claude worker ownership, durable callback
progress and an ordinary capture/checker graph over existing contained
workspace/gate contracts. READ remains the default recipe; neither a READ
qualification nor generic wave approval attests a later live WRITE launch.
Codex modules remain frozen and untouched. The issue/PR carries final evidence.

A permitting API test caught the first assembly's use of callback artifact
limits for trusted Git export. Resource and callback launchers are now distinct
and independently identity-bound. Failed turns discard; successful no-op
captures refuse before checkpoint/checker. Buffered parallel callbacks refuse,
not queue. This establishes no installed WRITE profile or live model result.

## WRITE preparation keeps candidate review outside authority placement

`claude_write_qualification pins` derives current metadata without reading or
accepting an authorization. A protected root-owned valid candidate is already
runnable authority even if named 'review-only'; never create one merely to
perform independent pin inspection. Compare the raw candidate against the
independent projection first, then place authority only under its selected
owner scope. The first WRITE procedure is still an unexecuted proposal, not
a host-ready package or live qualification. SQLite connections already close
per transaction; semantic snapshots prove no run/checkpoint enrollment during
metadata preparation.

## One live Claude subscription WRITE — #77 (2026-11-03 UTC)

One selected live `claude-sonnet-4-6` low-effort WRITE succeeded under the 300-second,
eight-callback bound: one callback completed, the candidate changed, target
stayed unchanged, and the complete journal succeeded with initial and terminal
binding checks. The credential-free bootstrap smoke, exact changed-candidate
gate, fresh D2/controller/import/launch checks, installed Git policy readback,
and independent Claude packet review (MATCH, no blocker) are recorded in the
dated [M8 implementation record](plans/handoffs/M8-implementation-record.md#one-live-claude-subscription-write--77).
The installed launch was `b4967c08e33f768c18e8904f53bc2f26fcc089e3`. Fresh
startup semantic Q was `sha256:988cc9b4b736076bd4a95d1e2116fc7ce10006596072550f9cdd3acaa7618811`
(raw SHA-256 `ae47a4c4de728310f765243747286f6c7eb3c2d4c8375a0a9745c35a4bb7b849`).
Generation 15 was withdrawn explicitly; terminal source check passed. Native
commands returned zero with quiet stderr; token, served-model and backend-usage
telemetry was null/unemitted, and backend request/retry count is unknown. VM
Off/Ok idle was positively observed, and all three obligations closed/released.
The checkpoint chain validated, and release 6798 was acknowledged by independent
receipt 6799; post-release checks found no SSH, VM connection or VM worker
process. No finite dollar ceiling is claimed, and no API key, billed fallback or
login was used. The prior READ is separate; neither this
single WRITE nor its successful result completes #40/M8 or claims general
production availability. [Public closeout](https://github.com/sushiHex/constructicon/issues/77#issuecomment-6592516986).

The VM helper's fresh-only capture-directory guard refused before the first
native process because the recorder had erroneously created that directory.
After the recorder correction, a fresh scope executed the one successful WRITE.
Retention also expected a drift prefix on stdout, while the renderer emits JSON
there and writes the marker separately; exact-byte retention was corrected
after park, while emitted metadata remained unchanged. No additional
host/vendor/model call was needed. Neither issue changed product code; no local
vendor-binary test was run. Delivery #339 is complete; #40 and
M8 remain open.

### Pi v1.3.0 credential-free startup lane (Refs #42)

The Linux containment workflow now provisions a separate immutable image from
the hash-pinned Pi v1.3.0 Linux x64 release at tag commit
`71023aec1546d6d677a65669c5665c0927ce0dd0`. It stages only reviewed runtime
members and never runs Pi while provisioning. The test uses the existing
networkless launcher and an admitted read snapshot containing project bait.
A fresh home and a separate network namespace with no host-loopback reach are
checked before exec. Acceptance requires a matched idle in-memory RPC state,
stdout EOF after stdin closes, joined zero exit, and unchanged workspace bytes.
Only the Linux run can establish those physical observations. The startup
recipe uses the pinned release's offline and resource-discovery flags. It sends
no prompt and establishes neither effective tool authority nor project resource
discovery behavior, credentials, or model service.

## Pi v1.3.0 user message wire shape

The pinned producer emits the initial user message as a one-element text block
array and the RPC projection leaves that event unchanged. The decoder now
checks that exact shape and instruction; the scripted peer uses the same shape.
The manual local READ test reports bounded protocol progress and a fixed
decoder reason on failure. Run 41706702254 established clean exit and EOF
without settlement, but did not record which protocol predicate stopped it.
This correction establishes source compatibility for the user message only.

## Native executor metering observations — #376

[ADR 0024](adr/0024-retain-native-executor-metering.md) adopts the independently
reviewed metering proposal. Schema 11 positively marks prior RunIds
unmeasured, including on resume. The existing journal co-commits intent
and outcome relationships for exact Codex and Claude native acquisitions;
result version 3 returns source-scoped known subtotals and cut-pinned
attempt detail. The selector, qualification attempt files and executor
outcome format keep their existing roles. Money remains unknown.

Credential-free scripted adapter runs prove the Codex latest cumulative
11/3 counters and reroute target, Claude 17/23 main-loop counters, and
unavailable Claude observations lost after the result reached the decoder.
A native Codex dispatch in a counterfactual run contributes only to that
run; fake execution contributes no actual meter. Journal tests also
exercise framing and cumulative input bounds before intent, refusal of a
failed intent, uncertain native transport, post-commit expiry, stale
ownership, repeated outcomes, acquired epochs and loop frames, old cuts,
and removed or relocated evidence. Child processes exit on both sides of
the metering and migration commits; reopening projects only the
co-committed facts. These are scripted and local SQLite proofs. No live
adapter behavior, pricing or charge, all-request coverage, or historical
usage reconstruction is established.


## Deterministic Claude READ timing fixture — #299

The scripted READ telemetry test now gives the adapter and its timeout the same
fixed loop clock. A start of `255.99999999999997` reproduced the CI assertion
failure (`3.2500000000000284` versus `3.25`); the fixture uses a fixed starting
point and a 3.25-second interval, and keeps the exact elapsed and token
assertions across success and later refusal. Production telemetry is unchanged.

## M9 READ window coordination

The operator supervisor keeps qualification, independently authenticated
selection, one dispatch and cleanup under one owner. Its guest phase uses one
exclusive decision to fence an unstarted invocation or retain dispatch intent.
Only a protected receipt written after the fixed guest child returns supports
remote completion; loss of SSH, an empty lock, and a nonzero child result do
not. A successful CLI return may be a journal replay, so this receipt is not
model dispatch or result evidence.

The checked guest phase now places only fresh authorization bytes, reads them
back before dispatch, and removes the leaf only when this window proved it
placed it and no invocation can still start or be running. The result checker
compares the protected original output with the retained attempt, journal
checkpoint, and exactly one closed, released lease. A process join and an
accepted READ are separate facts.

The credential-free suite executes the emitted guest shell and a fresh
verifier process. It covers a lost dispatch response with a recoverable guest
receipt, delayed dispatch after fencing or admission expiry, and unresolved
execution that retains custody. The shorter owner deadline gates admission;
the existing controller still enforces its own native candidate expiry.
The operator entry connects the fresh qualification adapter to the same
supervisor. An actual-pin challenge needs an Ed25519 signature from the
independently pinned owner key; the operator account needs only the public key.
The fake-host rehearsal uses the emitted guest phase and real journal closure,
including a lost dispatch reply. It proves the wiring, not qualification of a
specific private bundle or a live subscription READ.

The owner later chose manual approval for the actual-pin challenge in place
of a separate signing key. The trusted operator records explicit approval
of the displayed challenge digest. The supervisor checks the exact digest
and expiry, rechecks live pins before dispatch, and records the decision as
manual. The one-dispatch and verified-cleanup requirements are unchanged.

## Portable CI host-artifact inventory — #307

The host-artifact mutation inventory runs in the existing Linux mutation matrix,
with the same Python version and dependency setup. Its isolated job preserves
all mutants and the aggregate requires matrix success; controller wheel
acquisition still precedes the isolated import proof in verify. The harness
activates mutants in child processes and checks source bytes at invocation
boundaries. CI is the first execution of this workflow arrangement.

The #382 verify job spent 32m46s in the full gate and a further 5m18s in
the inventory. Removing that serial step is a potential saving, not a measured
new runtime. Foundation separately took 29m47s against 30 minutes; the N4
proxy, non-sudo containment and READ rehearsal steps took 5m48s, 3m46s and
3m24s respectively. No safe change to that lane is established here.

## M9 generation 13 qualification; no model dispatch

The owner-authorized window on 2026-11-07 cleared the archive gate on the actual
host with modes preserved, then passed startup, retained-lock controls,
publication/activation and all H7 controls, including one measured conditional
H8 refresh. Installed C490 and the separately pinned local caf0dea operator kept
their distinct source identities; the helper/runtime bytes match merged 6d22c99.

The actual-pin READ approval expired without a decision. The supervisor recorded
no dispatch, clean cleanup and release eligibility; withdrawal floor 13 and a
fresh parked observation were affirmed before custody release. This established
qualification and resolved the observed archive permission blocker, not a model
choice, prompt improvement, promotion or monetary charge. A local empty-output
expectation was wrong: the pinned authorization inspector emits an affirmative
absence marker. The recorded result was checked against that producer without
repeating or changing the remote command. The living implementation record and
[issue verdict](https://github.com/sushiHex/constructicon/issues/45#issuecomment-6712963468)
retain the scope and limits.

## Controller and launch verification staging — #308

The retained October 25 recovery records and an isolated reproduction of the
two identical historical guard bodies establish the shared-cwd failure.
Controller created `$PWD/drift`; launch refused with status 1, empty stdout and
`drift-guard-refused` before a second drift call. The reproduction used a fake
drift process and temporary directories.

The current Claude READ entry already gives the verification pair distinct
exclusive staging directories. Its receipt readbacks take the namespace-specific
JSON from the independently bound controller and launch workspaces.
The composition proof covers those two phases. The preparation census retains
the limits for historical installation, OBSERVE and uncertain-withdrawal
recovery. Issue #308 remains open.

## Standalone controller installation boundary — #308

The private #489 wrapper used an exclusive local capture directory, a separate
guest script staging directory and one guest controller workspace with explicit
handoffs. The retained records establish the scoped installation and import
check. A hash-verified wrapper copy with fake transport checked the retained
LR8 comparison handoff and the service import predecessor path from an
unrelated directory.

The checked records depend on the reviewed wrapper and its window. They do
not independently establish producer invocation identity when read alone.
The census now records that boundary. This adds no public installer or
whole-installation rehearsal. Broader #308 remains open.

## Copy-ready native batch handback capture — #495

The local bridge can retain its exact stdout bytes in a new private report
and emit the raw SHA-256 and ordinary status command together. The offline
scripted native delivery exercises both the structured arguments and pasted
command from an unrelated working directory. Capture faults preserve known
reply identity for exact-key recovery. This checks local retention and readback
using the existing status verifier. It establishes no new host or model result.

## Durable local Pi peer startup receipt — #497

The third hosted durable READ ended before route readiness with wrapper
status 1 and zero worker exchanges. That legacy status collapsed spawn
failure and pre-ready server exit. The exact pinned peer reached readiness
offline with the curated runtime, private namespaces and fixed resource
limits. The WSL replay could not exercise the hosted AppArmor transition.

The routed wrapper now distinguishes launch failure, signed server exit
before readiness, and the health-readiness deadline. The manual receipt
requires agreement between the launcher status, its private payload exit
report and the final bounded marker. The receipt keeps raw stderr private.
The diagnostic instruction and exact READ acceptance criteria are unchanged.
This change establishes no cause for the hosted failure or durable vendor READ.

## Hosted loader probe for durable Pi READ — #497

The manual hosted lane now checks the pinned llama-server build under the
same server launcher and workspace posture before creating a READ fixture.
The receipt records the matching version signal and supervised exit status.
For recognized shared-library loader failures it records a fixed failure
class and an allowlisted library name. The same projection applies to the
real server's pre-readiness exit. The offline control established that an
explicit loader listing could pass without procfs while native execution
of the pinned binary failed. A version check passing leaves model readiness
and the durable READ to the ordinary proof.


## Pi RPC counters in the durable local READ receipt — #504

New diagnostic receipts keep the legacy top-level token fields null.
`pi_rpc_usage` records the decoder's input and output counters when available.
The receipt also counts assistant turns and those with an all-zero Pi RPC
total, including the cache counters in that test. A zero count on an individual
axis does not make the entire turn zero. Pi can normalize upstream omissions
to zeros, so `upstream_completeness` stays `unknown`, including when all
observed totals are positive. If RPC usage is unavailable, the counters and
turn counts are null. The offline replay exercises this distinction, including
equal aggregates with different distributions of observed RPC zeros.
The accepted #497 artifact retains its original 762 input and 48 output RPC
observation. This change leaves the ordinary run report unmeasured for Pi.

The credential-free M8 evidence-checker tests compare every successful child result with the digest of the supplied evidence and require empty stderr. A real child warning previously passed the login test. This exercises the documented checker locally.

The Claude READ operator revision now includes the raw local qualification source files and checks the origins of its measured modules before transport. The controller still checks actual qualification evidence later. Earlier operator revisions remain bound to their original tooling.

Batch submission checks Git metadata for both revisions of every selected path before reading source. An absent or oversized revision refuses the whole batch. Each affected path and revision is listed, with its byte count and limit when oversized. An existing empty file remains eligible. The operator can submit an eligible subset with the same key.

The Claude READ staging preflight test retains the status and both streams from a local child. A zero exit with an undeclared stderr warning stops before mkdir or copy. The warning is synthetic.
