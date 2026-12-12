# Operator preparation coverage (Refs #308)

This is a census of the current repository-owned preparation entries, not an
execution procedure or a grant. Source provenance, an independently selected
procedure and explicit owner authorization remain prerequisites. Host absence,
custody and current boot are host observations, not facts established offline.
See [operator instructions](../scripts/ops/README.md) for the complete contracts.

Keep this file descriptive: no runnable procedure, extracted fixture or executable
configuration belongs here. Before adding an executable consumer of its contents,
remove its exact path from `DOCS_PROSE` in `scripts/ci/m8_ci_scope.py` so changes
require full CI. The linked procedures and their own checks retain their contracts.

| Consumer | Entry and locations | Coverage and limit |
| --- | --- | --- |
| Claude READ, including controller and launch verification and prepared withdrawal | `python -I -B scripts/ops/claude_read_session.py describe` exposes preparation fields, phase checks and readback names, with selected evidence slots. `claude_read_window.py describe` lists the fixed sequence. `prepare-bindings` derives role-named paths from installation facts and a fresh namespace; the window keeps `work/<phase>/package`, checked receipts and next bindings, except precompiled withdrawal at `evidence/cleanup-package`. Each transport claims a remote directory named from namespace, phase and package manifest; `readback_spec` maps each output to its declared source and local evidence slot. | The generated READ Linux rehearsal exercises the sequence, actual shell, readbacks and receipt gates with fake external boundaries. Controller verification is a READ phase, not a general controller installer/preparer. An uncertain withdrawal still requires the separately reviewed recovery disposition. |
| Codex M9 READ qualification | `scripts/ops/m9_native_read.py` takes a reviewed selection and digest; `QualificationBoundary` stages cleanup first and then its fixed qualification phases. Local packages live under `work/<phase>`; each remote directory is named from that phase's manifest. D2 verification reads the record from the same staged directory. | The fake transport exercises the whole qualification sequence, live checks, withdrawal and park. The output-ownership assertions cover distinct claimed staging directories, matching execution and D2 readback, plus refusal before copy/execution when a later path is occupied. Only the selected fixture helper runs as a shell: the remaining fake phase responses are not proof of arbitrary shell semantics. Schema 1 selections remain explicitly legacy-unverified; schema 2 literal contracts are source-only. |
| Successor advice input, offline | The same `m9_native_read.py` entry has a `prepare-input` action. Independently selected template and prior-selection digests bind its inputs; the prior accepted window and canonical qualification captures supply four predecessor fields. One exclusive canonical LF file is written and read back. The existing compiler and read-only preflight remain separate steps. | A real packet producer and complete fake-platform native window supply predecessor evidence through teardown. A fixture composition using the real packager and D2 producer consumes the writer's exact bytes, then reaches the actual constructor and repeatable preflight. This does not port or execute the private qualification compiler, establish current host facts/custody, cover OBSERVE/recovery/installation, or complete the remaining consumers in #308. |
| Standing-record consumer READ windows (#448) | The `scripts/ops/m9_native_read.py` supervisor at operator `0e68b6a`, given the issued standing record. `scripts/ops/change_review_input.py` produces each request's input from exact before and after commits into a fresh directory. The private, offline-compiled reference package for each remaining generation is the preparer, 13 phase scripts and 2 summary-masked consumer scripts, all pinned by digest. Pre-start fit uses the read-only `StandingApproval.admit`. | The selected scope lives in private custody, not here. A window may differ from its generation's reference only in its input-directory literal and embedded summary. The record's slots, suspension and revocation bound the windows, and no other counter exists. A refusal before admission spends and suspends nothing. Once admitted, a window that is not accepted clean leaves the record suspended. |
| READ metadata observation | `read_metadata_session.py describe`, `compile`, `transport` and `check` provide a separate single-package read-only inspection; `readback` retrieves a refused collection's retained drift capture. It uses a fresh namespace and the shared exclusive staging transport; package, captures and historical inputs are explicit. | This observes retained metadata; it is not the broader OBSERVE preparation sequence or proof of a READ, and does not authorize retry. |
| Historical Claude staging | [Host-session Composition](plans/handoffs/M8-N6-host-session.md#composition) selects S0 drift guards and S1 fetching/staging. Its [transport](plans/handoffs/M8-N6-host-session.md#fixed-private-input-and-package-transport) supplies its own fixed remote directories. | This is a staging composition, not an OBSERVE or recovery sequence. Generic packaging preserves its selected source; it does not establish phase-owned execution/readback for a successor composition. |
| Historical OBSERVE acquisition | [One command per acquisition](plans/handoffs/M8-N6-maintenance-operator-procedure.md#one-command-per-acquisition) gives login/observe/reload command shapes; [Observation and reload](plans/handoffs/M8-N6-maintenance-operator-procedure.md#observation-and-reload) specifies separate acquisitions and stop rules. | The document explicitly calls these command shapes, not copy-and-paste host commands. There is no OBSERVE preparation entry in the supported executable consumers above. Metadata observation and READ qualification do not establish that coverage. |
| Uncertain-withdrawal recovery | [Evidence and stop rules](plans/handoffs/M8-N6-maintenance-operator-procedure.md#evidence-and-stop-rules) and [the READ withdrawal prerequisite](plans/handoffs/M8-N6-first-read-session.md#affirm-withdrawal-publish-and-activate-one-generation) require a separately reviewed recovery check/inventory when remote process or lock ownership is uncertain. | These references do not supply a canonical public recovery package to the preparation entries above. Precompiled READ withdrawal covers its declared cleanup path; it does not prove an uncertain remote process has terminated or authorize another acquisition. |
| Standalone controller preparation and installation | [Controller runbook](plans/handoffs/M8-N4-host-runtime.md#r15--separate-authorization-required), R17-R19 (source lines 1174, 1208 and 1225), specifies provenance/wheels, stage/judge/install/verify and the service import check. | The historical shell owns its workspace and records and requires its separate installation authorization. READ controller verification does not compose or prove this installation sequence. |
| Historical controller verification and replacement | [LR8. Controller](plans/handoffs/M8-N4-launch-replacement.md#lr8-controller) and [LR9. Controller replacement after login](plans/handoffs/M8-N4-launch-replacement.md#lr9-controller-replacement-after-login) (source lines 261 and 299) distinguish verification from separately authorized replacement using R17-R19. | These are historical producer fences with their own workspace handling. A passing verification, source-contract check or READ rehearsal does not prove replacement output isolation or grant replacement authority. |
| Controller and launch verification pair from the recovery incident | The current Claude READ preparation entry compiles `controller-verify` and `launch-verify` with the same private drift guard. The existing transport claims one stage per phase, and each generated script captures drift under its own `$PWD/drift`. Readback takes the namespace-tagged JSON records from the separately bound controller and launch workspaces. | The credential-free composition regression exercises the actual transport from an unrelated caller directory, matches both receipt readbacks, and repeats offline receipt validation. An occupied launch drift directory reproduces the refusal from the [shared-cwd stop](https://github.com/sushiHex/constructicon/issues/77#issuecomment-6402262562) before the launch helper runs. The historical installer and the recovery sequence after preflight are outside this proof. |

The distinct remote staging roots do not imply every output lives there: READ
also writes named artifacts under independently bound workspace, run and service
roots. `readback_spec` and the producer's declared output table are the source
of those locations. The session `check` validates an already captured phase receipt;
`readback` is a separate transport operation and retains exclusive captures.

Three ownership properties now hold for every accepted Claude READ binding
rather than by test convention. Binding validation refuses with
`phase-output-overlap` unless every declared output bound to a fixed guest root
has its own path, none nested in another, and every declared output has its own
local evidence slot. An output declared in the phase directory is outside that
check: its location is known only to staging, whose exclusive claim and the
producers' own occupied-destination guards keep it apart. Controller and launch
verification write exactly the namespace-tagged name their readback requests,
for every accepted namespace. An output declared in the phase directory (the D2
record) is read below the directory staging itself claimed, in both the Claude
and the M9 qualification routes; no reader reconstructs a home directory.

Binding validation also refuses with `installed-path-inside-fresh-root` when the
controller workspace, launch workspace, D2 workspace or checker path is equal to
or below the READ, run, authorization or acquisition root. Those four roots must
be absent until the parent phase creates them, while the installed paths must
already exist, so such a binding could never run. The refusal is directional: an
installed path may be an ancestor of a root, and installed paths may share.

The declared table is deliberately not a census of every guest write, and it
will not become one. A second per-phase table of tool file names was considered
and not built: it would copy each tool's naming and would not catch the binding
error above. Later phases also write inside the fixture tree an earlier phase
created, so those writes are shared rather than owned by one phase. Writes that
stay undeclared, by where they land:

- Phase directory, exclusive by staging: drift captures, the D2 preservation
  archive, and the D2 drift captures beside the declared D2 record.
- Run root: the reload and qualification lane directories, a randomly named
  pending file beside each evidence file while it is written, the fixture tree,
  the READ journal with its SQLite sidecars, and the attempt record with its
  replacement sibling.
- Authorization root: the sealed descriptor and the authorization.
- Acquisition root: a payload directory and a guard file per acquisition.
- Launch workspace: the profile listing beside the launch record.
- D2 workspace: three files that D2 verification refreshes without an
  occupied-destination guard.
- The fixed store root, shared by design: inventory runs maintenance, which
  replaces the active selection with a withdrawal; publish creates the next
  generation's descriptor; activate replaces the active selection.
- Whatever a privately selected M9 phase script writes.

None of the writes listed under the four fresh roots is an ancestor of a
declared output. The overlap refusal compares fixed guest paths and local
evidence slots, so those readbacks cannot collide. The installed-path refusal
proves that no installed path sits at or below a fresh root. Neither proves what
a private script writes.

For these historical sources, `scripts/m8_procedure_package.py check` / `build`
assemble pinned fences into exclusive local package files; `check-contract`
checks selected literal caller/helper bindings. These are source/package checks,
not whole-composition execution proofs. They establish neither disjoint mutable
outputs nor that repeated checking cannot acquire. Selected fence bytes and
Bash options remain unchanged; historical transports are not silently replaced.

The next executable consumer must first identify one independently reviewed
caller and its actual producer fences, supported phase sequence, mutating outputs
and readback locations. The command-shape OBSERVE draft and recovery references
alone do not supply that contract. Extend an existing preparation/transport entry
only where that concrete caller and producer establish compatible ownership;
exercise the complete sequence with a closed fake platform, including permitting
paths, occupied-output refusal, changed-cwd execution/readback agreement and
repeatable read-only checks that perform no acquisition. This census adds no
executor, adapter or approval. #308 delivered ownership for the Claude READ
route; the outcome for these remaining consumers stays open in #582.

## Standalone replacement used in #489

The [selected #489 window](https://github.com/sushiHex/constructicon/issues/489)
used a private, single-window wrapper around the historical installer steps.
The public preparation entries above have no standalone installation command.
The wrapper reused the repository's bounded transport capture helper and handed
off to the existing M9 supervisor after installation.

| Private wrapper step | Producer and readback ownership |
| --- | --- |
| Local check, claim and boot discovery | The initial check requires the wrapper directory to contain only its reviewed files and manifest. The one-start claim ties the wrapper to the selected window. Bootstrap records the current boot, and the qualification compile records the selected package before installation starts. |
| Stage and LR8 | The wrapper claims one guest directory for the pinned install scripts and verifies the copied bytes. LR8 preserves the prior controller workspace, prepares the candidate workspace, and emits the comparison result. The wrapper captures each operation under its own name in an exclusive local capture directory. |
| Conditional LR9 and R17 | The wrapper checks the retained LR8 comparison before allowing removal. LR9 preserves the comparison workspace. R17 recreates the controller workspace and reports provenance and wheel digests. The wrapper records separate checked results. |
| R18 and R19 | Staging, judgment and installed-tree verification use the R17 workspace. The service import check also writes its result there. The wrapper reads back each operation through its own captured stdout and retains separate checked results for the qualification handoff. |

The retained #489 records report all eight transports completed, a positive LR8
mismatch, a verified installed tree with zero differences, and a passing service
import check. The guest workspace carries explicit handoffs across phases, and
each operation has its own local capture.

In offline checks of a hash-verified wrapper copy, the removal step reproduced
the checked comparison from retained LR8 evidence. Missing comparison stdout
stopped it before phase admission or transport. The service import step
refused before transport when its predecessor record was missing or present
only in the caller's current directory. From an unrelated current directory it
consumed the record at the wrapper-owned location and retained the result there
using a fake transport. These checks cover two local predecessor handoffs.

The checked records rely on the wrapper's current-window custody and exclusive
captures. Taken alone, a predecessor record does not independently establish
which installation invocation produced it. No historical misexecution was
observed. Before qualifying a reusable standalone installer, bind each checked
record to its producer invocation, selected source and boot, and verify that
binding before the consuming step runs. Exercise the complete chain through a
closed fake platform, including occupied outputs, interrupted phases and
repeatable checks that cannot acquire.
