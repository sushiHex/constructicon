# Historical planning archive

This directory preserves the planning record that shaped Constructicon. It is a
history of intent, review, and implementation sequencing. It is **not** a second
source of architectural truth.

For current work, use [GitHub Issues](https://github.com/sushiHex/constructicon/issues)
and the [tracking guide](../WORK_TRACKING.md). This archive retains the plans
and proof records issues reference; it does not maintain a second task list.

## Authority order

When records disagree, use this order:

1. **`docs/INVARIANTS.md`** — the laws a change must preserve.
2. **`docs/ARCHITECTURE.md`** — current system truth.
3. **accepted ADRs in `docs/adr/`** — durable decisions and rationale.
4. **code and tests** — executable behavior and failure proofs.
5. **this archive** — historical intent, superseded options, and implementation
   handoffs.

Plans are immutable records. Do not edit an old plan to make it agree with a
later decision. Add a successor document, ADR, or explicit implementation record.

Review drafts and approved plans are committed before implementation so a fresh
session can recover the exact intent. Their status is written in the document and
index; a draft is not approved merely because it is present here. After approval,
preserve the plan as written and add a successor or implementation record when
the eventual code differs.

## Product direction

[Software factory v11](milestones/software-factory-v11.md) was adopted as
product direction on 2026-12-20 under [#625](https://github.com/sushiHex/constructicon/issues/625).
The original proposal wording is preserved. See the [outcome map](../WORK_TRACKING.md#product-direction)
for release boundaries. Adoption grants no operational authority.

## Decision proposals

| Record | Status |
| --- | --- |
| [Six unifications: fold the live path back into the kernel](handoffs/architecture-unifications-proposal.md) | Review draft, 2026-11-12, against `main` at `c9f0c84` ([#407](https://github.com/sushiHex/constructicon/issues/407)). A proposed architecture direction with its evidence and open questions. Not approved; it authorizes no implementation, installation, host operation or model attempt |
| [Executor metering observations](handoffs/executor-metering-observations-proposal.md) | Accepted by the owner on 2026-11-05 for [#376](https://github.com/sushiHex/constructicon/issues/376); [ADR 0024](../adr/0024-retain-native-executor-metering.md) records adoption. Original proposal bytes are preserved; runtime evidence is separate |
| [Run-scoped ordinary attestation identity](handoffs/run-scoped-attestation-identity-proposal.md) | Accepted by the owner on 2026-11-05; [ADR 0023](../adr/0023-ordinary-attestations-bind-their-minting-run.md) records adoption and implementation authority. Original proposal bytes are preserved; runtime evidence is separate |

## System-design lineage

| Record | Provenance | Status |
| --- | --- | --- |
| [System Design v6](system-design/system-design-v6.md) | Exact recovered document | Historical; superseded by v12 |
| [System Design v12](system-design/system-design-v12-frozen/) | Exact recovered document, split only at original section boundaries | Frozen planning baseline; M0 resolved here |

## Milestone plans

| Milestone | Record | Provenance | Status |
| --- | --- | --- | --- |
| M1 | [Vertical slice](milestones/M1-vertical-slice-recovered-record.md) | Recovered from the frozen milestone line and merged PR #1 | Historical implementation record; original standalone plan not recovered |
| M2 | [Crash and resume hardening (pre-review draft)](milestones/M2-crash-resume-hardening.md) | Exact conversation plan | Superseded by rev 2 after the APPROVE WITH REDLINES review (seven redlines) |
| M2 | [Crash and resume hardening rev 2](milestones/M2-crash-resume-hardening-rev2.md) | Exact conversation plan (approved), contributed verbatim by the implementing session | Implementation baseline for PR #2 |
| M3 | [Git authority rev 1](milestones/M3-git-authority-rev1.md) | Exact recovered document | Superseded by rev 2 (blocking redlines: staging-repository boundary; complete MergeSubject) |
| M3 | [Git authority rev 2](milestones/M3-git-authority-rev2.md) | Exact conversation plan (approved), contributed verbatim by the implementing session | Implementation baseline for PR #3 |
| M4 | [Generic bounded loops rev 2](milestones/M4-generic-bounded-loops-rev2.md) | Exact recovered document | Historical implementation plan |
| M5 | [Recovered authoring and introspection rev 2](milestones/M5-agent-first-authoring-introspection-recovered-rev2.md) | High-confidence reconstruction, explicitly labeled in the document | Latest recovered full plan; exact lost prose was not recoverable |
| M5 | [Rev 3 implementation record](milestones/M5-rev3-implementation-record.md) | Merged PR #5 scope and acceptance record | Complements the recovered plan; not a reconstruction of missing prose |
| M6 | [Durable control plane rev 1](milestones/M6-durable-control-plane-rev1.md) | Exact recovered document | Superseded by rev 2 |
| M6 | [Durable control plane rev 2](milestones/M6-durable-control-plane-rev2-polished.md) | Exact polished document | Implementation baseline for M6 |
| M6.1 | [Control-plane hardening and compression](milestones/M6.1-control-plane-hardening-and-compression.md) | Exact recovered document | Corrective plan; includes PR A hardening and PR B compression |
| M6.2 | [Internal compression scope](milestones/M6.2-internal-compression-extracted-scope.md) | Exact extraction from the M6.1 parent plan | Discoverability copy; parent plan remains authoritative for this historical scope |
| M6.2 | [Durable control-plane closeout and internal compression rev 2](milestones/M6.2-internal-compression-rev2.md) | Current successor reconciled against `main` at `7f33724` after PRs #9–#11 | Approved implementation baseline; result recorded below |
| M7 | [Channels and panel rev 1](milestones/M7-channels-and-panel-rev1.md) | First full successor plan derived from current authority and the frozen M7 milestone line | Superseded by rev 2 (seven contracts it named could not be built as written) |
| M7 | [Channels and panel rev 2](milestones/M7-channels-and-panel-rev2.md) | Absorbs the rev 1 defects, records the authority slices A and B established, and plans C and D | Approved implementation baseline; A, B, C, and D merged |
| M7.1 | [Connector liveness rev 1](milestones/M7.1-connector-liveness-rev1.md) | Written against `main` at `83ee65d`; refutes both candidate liveness laws by shadow measurement and cross-review | Superseded by rev 2. Its refutations stand; its conclusion that no law can close the defect does not |
| M7.1 | [Connector liveness rev 2](milestones/M7.1-connector-liveness-rev2.md) | Successor after measuring where gathered sources actually come from; proposed scoping a `many` port to its connections | Superseded by rev 3. Its measurement stands; its exactness claim failed a cross-port counterexample and its scoping broke composite boundaries |
| M7.1 | [Connector liveness rev 3](milestones/M7.1-connector-liveness-rev3.md) | Successor that leaves the pool alone: several connections may map one `many` port, and `panel()` states its membership through them, re-proved by the existing contract-mismatch fault | Superseded by rev 4. Its core survived; its destination-totality, cardinality, counterfactual, and schema claims did not |
| M7.1 | [Panel membership rev 4](milestones/M7.1-panel-membership-rev4.md) | Successor that narrows the scope to authored panel membership, makes mapped fan-in an ordered union of scalar selectors, validates every map, and decides the Graph/description version boundary | Complete: PR A #23 and PR B #24 merged; ADR 0017 accepted. Preserved draft wording records the decision requested, not its current status |
| M8 | [Live executors rev 1](milestones/M8-live-executors-rev1.md) | Reconciled against M7.1 closure at `71c4fe3`; technical proposal confirmed at `8f0c2e5` with source-grounded review corrections | Approved: ADR 0018 accepted; PR A authorized. Plan bytes are frozen; preserved pre-decision wording is historical, not its current approval status. Linux target and gateway remain separate operator prerequisites |
| M8 | [Native harnesses, contained tools rev 2](milestones/M8-live-executors-rev2.md) | Proposed successor after credential-free startup #62 and native recovery #64, against `3718a86` | Review draft; ADR 0020 remains proposed, neither accepted nor rejected, after ADR 0021 was accepted as the narrower alternative on 2026-09-13. No implementation or account access is authorized by its presence |
| M8 | [Operator-bound subscription executors rev 3](milestones/M8-live-executors-rev3.md) | Owner-authorized alternative proposal against `d2b8f94`; vendor identity remains explicitly unverified | Approved: ADR 0021 accepted on 2026-09-13 at reviewed head `e228ef8`; N1 authorized as credential-free construction. Plan bytes are frozen; preserved pre-decision wording is historical, not its current approval status. N4/N5 authorizations and the private Linux deployment (#73, M8-D2) remain separate operator prerequisites |
| M9 | [Prompt/context pilot](milestones/M9-prompt-context.md) | Bounded live selector, scripted evaluation, owner-approved issuance, promotion/replay and rollback/replay complete; actual final baseline restored | [Fixture and successor evidence](https://github.com/sushiHex/constructicon/issues/45); [live lifecycle evidence](handoffs/M9-live-selector-record.md); [scripted runbook](handoffs/M9-operator-trial.md); [installed selector guide](handoffs/M9-model-selector-guide.md) |

## Handoffs

| Record | Purpose |
| --- | --- |
| [Stored-reply operator package](handoffs/maintenance-channel-reply-session.md) | Source-bound closed-step template and producer-to-consumer offline composition; unresolved declarations refuse a normal build, original installers retain their shell settings, and no host operation or model attempt is authorized |
| [Maintenance instruction binding](handoffs/maintenance-instruction-binding.md) | Delivery record for pinning the maintenance instruction by digest in the approved request (#407, owner decision 2026-11-12): the new `writer-instruction` diagnostic cause, the superseded fixed-constant statements, the installed diagnostic's pinned bytes for that era and what a later package must show; no package, window or live attempt is authorized |
| [Maintenance attempt content digests](handoffs/maintenance-attempt-content-digests.md) | Delivery record for the attempt's `content_digests` block (#407): digests and lengths of callback programs, outputs and the reply, never text, and the installed diagnostic's pinned bytes for that era; no package, window or live attempt is authorized |
| [Second fixed maintenance task delivery](handoffs/maintenance-channel-reply-delivery.md) | Credential-free implementation of the closed `channel-stored-reply` task: stdlib whole-module exam, unchanged plan-manifest wire (golden), task-crossing, revision and redispatch boundaries, differential calibration; the target stays unrefactored, and no installation or live run is authorized |
| [Maintenance rehearsal launcher and packet](handoffs/maintenance-launcher-record.md) | Test-side credential-free maintenance rehearsal outside pytest (synthetic base, fake peer/store, portable launcher) and a shipped bounded read-only result packet; current journal schema only, no live attempt |
| [Second fixed maintenance task decision](handoffs/maintenance-channel-reply-task.md) | Proposed closed `channel-stored-reply` task beside the unchanged plan-manifest task: stdlib whole-module exact-extraction exam, identity/installation consequences and exception boundaries; no implementation, installation or live run authorized |
| [Review workflow and preparation evidence](handoffs/productization-workflow-record.md) | Credential-free durable change-review example, existing metering integration, supported preparation census and fixed real-answer comparison preparation; no new live execution |
| [Operator helper/caller source contracts](handoffs/operator-helper-contract-record.md) | Bounded #308 source-binding check in the existing packager and M9 selection, with explicit legacy/source-only coverage and credential-free caller/helper composition proof; broader preparation consumers remain separate |
| [Pi workspace READ design](handoffs/M8-Pi-READ-design.md) | Accepted in #258; direct credential-free conversation merged in #260, fixture lease/recovery successor tracked by #263. Actual workspace, existing executor/lease/process contracts, no live authentication route selected. Frozen proposal wording is historical; Claude-first qualification order remains unchanged |
| [M6.1 / M6.2 implementation handoff](handoffs/M6.1-M6.2-implementation-handoff.md) | Preserves an earlier artifact-based implementation handoff and its exact base/checksum assumptions; historical only |
| [M6.2 implementation record](handoffs/M6.2-implementation-record.md) | Records the completed rev-2 scope, compatibility boundary, strengthened failure proof, and integrated-session sequencing |
| [M7 implementation record](handoffs/M7-implementation-record.md) | Living record for PRs A–D: deviations, authority decisions, review corrections, integrity closure, and the panel pattern |
| [M7.1 implementation record](handoffs/M7.1-implementation-record.md) | Completed authored membership and endpoint slices, exact-head approvals and merges, proof inventory, compatibility boundaries, and post-merge documentation closure |
| [M8 planning evidence](handoffs/M8-planning-evidence.md) | Repository and CLI-interface observations, primary source pins, proposed deployment boundaries, and an explicit inventory of proofs not yet executed |
| [M8 maintenance workflow review](handoffs/M8-maintenance-workflow-state-review.md) | Owner-selected autonomous data-only vector contract through existing WRITE, capture and gates; closed JSON, reviewed reference, trusted unittest rendering and finite mutation acceptance. Credential-free implementation and evidence are separate from deployment or a live task |
| [M8 private-maintenance continuation](handoffs/M8-maintenance-private-continuation.md) | Prepared additive procedure at merged controller `e7d40b1` after the positively diagnosed P8 custody refusal: kept-launch verification, fresh q10/g10 and a2/m2, bounded preflight-stage reporting and a verified immutable source bundle. No resumed host or application execution is established |
| [M8 maintenance lane output contract](handoffs/M8-maintenance-lane-output.md) | Additive #210 correction after the g11 stop at S4: replaces the blanket empty-stderr rule at the five lane boundaries with an exact summary/exit/fault contract bound to checked evidence, with separate command, capture and transport records. Credential-free joined CLI tests; no host execution or continuation authority |
| [M8 post-q12 review](handoffs/M8-post-q12-review.md) | The owner's timebox review after q12 stopped at C1. It records the one application attempt (g10) and three output-contract mismatches, each with a different test gap. It proposes a budget of one session and one attempt with no automatic relaxation of checks, source-only q13 preparation, a drift expectation the owner approves by digest, and the public-text order. A proposal only, and no execution authority |
| [M8 post-q12 preparation decision](handoffs/M8-post-q12-preparation-decision.md) | Records the owner's offline-wave decision: autonomous operation as the goal, bounded preparation, and a separate exact-procedure execution gate. Audits the existing composition-proof gaps without claiming a new rehearsal, historical diagnosis or host result |
| [M8 private host output guard](handoffs/M8-private-output-guard.md) | Source-only #226/#189 boundary: bounded private expectation, installed-tool digest input, exact in-step stdout/stderr/status checks, and successor call coverage. Portable synthetic evidence only; no measured host bytes, tool digest, qualification or live execution authority |
| [M8 retained drift baseline investigation](handoffs/M8-host-baseline-contract.md) | Source-only #238 structural reproductions and executable complete-inventory proposal; no retained source publication, collector, baseline migration, installation or host qualification |
| [M8 VM custody and usage preflight](handoffs/M8-vm-custody.md) | Additive (#209): a read-only `scripts/m8_vm_usage.py` observation (`idle-observed`, `in-use` or `unknown`) and the hardline start/release custody notices. Keeps observation, cooperative custody and owner authorization distinct; no stale-claim stealing; starts, stops and connects to nothing |
| [M8 N6 first admitted READ session](handoffs/M8-N6-first-read-session.md) | The current documented live READ succeeded under controller `196d220` (generation 13 was withdrawn; the VM was parked); see [#77 closeout](https://github.com/sushiHex/constructicon/issues/77#issuecomment-6542183807). This is revision- and run-specific evidence; fresh boots and broader qualification remain separate. Procedure/proposal bytes are unchanged; live outcome is recorded separately |
| [M8 N6 first WRITE session](handoffs/M8-N6-first-write-session.md) | The controlled live WRITE is established by completed delivery #339 and the [#77 closeout](https://github.com/sushiHex/constructicon/issues/77#issuecomment-6592516986). This is one revision- and run-specific result; another boot/run and broader #40/M8 qualification remain separate. Procedure/proposal bytes are unchanged; live outcome is recorded separately |
| [M8 N6 WRITE state review](handoffs/M8-N6-WRITE-state-review.md) | Living design for the qualification-only contained Claude WRITE path; reuses the existing capture/gate law, keeps READ and WRITE recipes distinct, and grants no live or production authority |
| [M8 N6c READ source/state review](handoffs/M8-N6c-READ-state-review.md) | Pinned Claude mode and startup audit, confirmed omitted catalog fields, and independently reviewed conditional one-READ lifecycle; no READ implementation or native qualification |
| [M8 N6 startup restrictions](handoffs/M8-N6-startup-restrictions.md) | Source-proved ordinary tool membership restriction, initial versus refreshed MCP distinction, and the managed-policy-before-mode obstacle; no permitting READ implementation |
| [M8 N6 fixed startup contract](handoffs/M8-N6-fixed-startup-contract.md) | Independently reviewed finite source recipe for credential-free READ implementation; distinguishes initial hook snapshots from published-policy synchronization. Physical composition, authentication and production qualification remain separate gates |
| [M8 N6 native composition state review](handoffs/M8-N6-native-composition-state-review.md) | Proposed finite native recipe, final-exec transition, proxy and opaque credential persistence candidates; defines affirmative lifecycle proofs before implementation. No native qualification or live procedure |
| [M8 N6 native startup observation](handoffs/M8-N6-native-startup-observation.md) | Credential-free pinned-CLI diagnostic design: exact unauthenticated control response, no upstream route or user message, bounded EOF and joined teardown; not subscription qualification |
| [M8 implementation record](handoffs/M8-implementation-record.md) | Merged PR A contracts, PR B Linux containment, PR C safe capture, and PR D contained gates; compatibility and cleanup evidence, the ADR 0021 acceptance, and the remaining N1–N7 sequence; not a live-executor completion claim |
| [M8 native authentication feasibility](handoffs/M8-native-auth-feasibility.md) | Native CLI interfaces, pinned Hardline comparison, and the missing complete-mediation proof; credential-free investigation, not a successor ADR or working subscription executor |
| [M8 native mediation probe](handoffs/M8-native-mediation-probe.md) | Credential-free pinned Linux experiment; private driver, contained worker and native evidence kept distinct; no new authentication authority |
| [M8 native qualification plan](handoffs/M8-native-qualification-plan.md) | Bounded startup investigation and prospective journal-driven native lifecycle gates; its transport prerequisite is now merged in #52/#53, but startup and provider-arrangement qualification remain prerequisites |
| [M8 bounded duplex contract](handoffs/M8-bounded-duplex-contract.md) | Accepted provider-neutral byte conversation, merged through #52/#53; historical proposed wording preserved, acceptance in the living implementation record; not native authentication or lifecycle qualification |
| [M8 controlled startup evidence](handoffs/M8-controlled-startup-evidence.md) | Startup-origin inventory and scoped native observations through the merged duplex launcher; explicit unqualified surfaces and provider-connectivity prerequisite |
| [M8 provider fixture proposal](handoffs/M8-provider-fixture-proposal.md) | Accepted by the owner at reviewed `35946af`, merged in #55; frozen proposed wording is historical. Test-only Unix endpoint mount and contained byte bridge, not a production route or authentication decision |
| [M8 provider placement evidence](handoffs/M8-provider-placement-evidence.md) | Living acceptance and implementation evidence for the placement-only slice; no combined mediation, recovery, or authentication qualification |
| [M8 combined startup evidence](handoffs/M8-combined-startup-evidence.md) | Bounded combined startup/mediation acceptance and observations; distinguishes controlled turns from native context; not authentication or recovery qualification |
| [M8 hook execution evidence](handoffs/M8-hook-execution-evidence.md) | Narrow packaged-shell hook-control acceptance and evidence; preserves missing-shell history and keeps authentication/recovery gated |
| [M8 native recovery evidence](handoffs/M8-native-recovery-evidence.md) | Credential-free journal/RunHost lifecycle acceptance after the scoped startup gate; not a native authentication or production profile claim |
| [M8 native account interface preflight](handoffs/M8-native-account-interface-preflight.md) | Pinned-source and retained binary-schema evidence: Codex 0.153.4 lacks the supported complete identity interface required before N1; proposed authority stays unaccepted |
| [M8 subscription-mode interface screen](handoffs/M8-subscription-mode-interface-screen.md) | Pinned-source and documentation screen of ADR 0021's mode-observation gate. The supported operation collapses four ChatGPT-account credential variants, which the corrected result finds immaterial to a requirement about billing route; no amendment needed, N2 proceeds, with fixtures owed by N3 and the account/workspace residue already disclosed. Preserves the original verdict and the reasoning error behind it |
| [M8 N2 WRITE state review](handoffs/M8-N2-WRITE-state-review.md) | Pre-code callback, contained-worker and async-resume design for the remaining N2 slice; evidence gates, not implementation or vendor qualification |
| [M8 N3a state review](handoffs/M8-N3a-state-review.md) | Preserved pre-code lifecycle review and later correction ledger; final N3a results live in the [M8 implementation record](handoffs/M8-implementation-record.md#n3a-native-store-custody-merged); no vendor qualification |
| [M8 N3b state review](handoffs/M8-N3b-state-review.md) | Pre-code async-resume review and egress design for the acquisition-scoped `native_vendor_session_only` relay, independently reviewed and amended before implementation; the implementation, its review and its limits are in the [M8 implementation record](handoffs/M8-implementation-record.md#n3b--acquisition-scoped-egress-76); no vendor traffic or qualification |
| [M8-D2 host installation](handoffs/M8-D2-host-installation.md) | Design and bounded operator runbook for installing the reviewed qualification artifacts on the private host from git-proved merged source (#94); authorizes no host change, and #73 stays open until its evidence is recorded |
| [M8 N3c state review](handoffs/M8-N3c-state-review.md) | Pre-code inventory and async-resume review for the rest of issue #76: what N3a, N2 and N3b already prove, and the small remainder (offline withdrawal and activation, the crash matrix, refresh replacement, mount aliases, store persistence and the forced overages-forbidden reason); independently reviewed once and amended; its six owner questions were decided before implementation (recorded in the document), and the implementation, its evidence and its limits are in the [M8 implementation record](handoffs/M8-implementation-record.md#n3c--maintenance-activation-and-the-remaining-matrix-76); no vendor behaviour, credential or qualification |
| [M8 N5 state review](handoffs/M8-N5-state-review.md) | Design for the first subscription turns (#78), decided by the owner on 2026-10-05, including a fixed attempt budget. It covers: the seamless vendor-upgrade routine and Codex `rust-v0.160.0`; the exact `account/updated` rule and the decoder; a catalog-derived model (newest `sol`, `low`); a qualification acquisition over the real leases; a store-keeping host session that measures refresh; then one READ turn and one WRITE turn. No model call is authorized |
| [M8 N5 requalification](handoffs/M8-N5-requalification.md) | Successor instructions for the owner-authorized H7 evidence correction (#149): preserve the checked prior account seal, replace at the merged commit, and qualify fresh g5 evidence. The failed g4 attempt is retained, not reinterpreted; Stage 3 keeps its separate prerequisites |
| [M8 N5 Stage 4 WRITE](handoffs/M8-N5-stage4-write.md) | Preserved design bytes. The owner accepted S4-1 through S4-5 and S4-7 with [clarifications on #78](https://github.com/sushiHex/constructicon/issues/78#issuecomment-6094163551); the [post-READ disposition](https://github.com/sushiHex/constructicon/issues/78#issuecomment-6101919423) retains vendor defaults with retry occurrence unknown. Implementation merged in PR #157; the later [bounded g8 live WRITE passed](handoffs/M8-implementation-record.md#n5-g8-the-bounded-live-write-passed), with profile-specific limits in the [historical closeout](handoffs/M8-implementation-record.md#codex-historical-closeout-owner-acceptance-2026-10-13). |
| [M8 N5 WRITE implementation review](handoffs/M8-N5-write-implementation-review.md) | Pre-code state and evidence review for PR #157. Executed proof and corrections live in the implementation record; design text alone is not runtime evidence. |
| [M8 N5 WRITE observations review](handoffs/M8-N5-write-observations-review.md) | Additive capture-refusal and bounded callback-observation design. Owner authorized a narrow adapter freeze exception, with fresh installation/qualification and no new model attempt. Legacy missing observations remain unknown. |
| [M8 N5 g8 session](handoffs/M8-N5-g8-session.md) | Additive deployment and qualification procedure at merged controller `59de73b`, preserving g7 and the spent WRITE. Fresh generation and state, all controls, separate exact-procedure authorization and owner actual-pin pause; not live execution evidence. |
| [M8 N5 WRITE session](handoffs/M8-N5-write-session.md) | Implemented W0-W6 procedure: fresh fixtures, credential-free smoke, exact pins, root authorization and one WRITE attempt. Physical and logged-out CI rehearsals passed; authenticated host execution remains separate. |
| [M8 N5 explicit refresh](handoffs/M8-N5-explicit-refresh.md) | Implemented in PR #154 (`585df33`): request managed refresh without inferring success; ordinary requests and the measured-refresh proof stay unchanged. Native fake-endpoint evidence passed; separately authorized deployment into a new generation remains required before live use. |
| [M8 N5 g6 session](handoffs/M8-N5-g6-session.md) | Exact-commit deployment and requalification successor for the merged explicit-refresh implementation. Preserves checked g5 account continuity, uses fresh g6 evidence, and retains the separate host and READ authorization gates. No host execution is established by the document. |
| [M8 N5 g7 session](handoffs/M8-N5-g7-session.md) | Preserved deployment procedure at `d22bff8`. The later host session stopped before LR4 root writes because the legacy replacement inventory omitted the READ authorization directory; see #159 and the additive resume draft. |
| [M8 N5 g7 retention resume](handoffs/M8-N5-g7-retention-resume.md) | Preserved procedure pinned to merged repair `f6cd85a`. Its later archive attempt stopped before moving because the guard assumed an inherited record mode; the archive-custody successor replaces only that step. |
| [M8 N5 g7 archive custody](handoffs/M8-N5-g7-archive-custody.md) | Additive archive correction: effective private-directory custody and exact provenance, without rewriting historical record modes. Keeps controller `f6cd85a`, installation/g7 gates and owner WRITE review; separate reviewed-procedure authorization is required. |
| [M8 N4 launch replacement](handoffs/M8-N4-launch-replacement.md) | Reviewed runbook (#77) for replacing the launch set after the first vendor login. Only the disposable artifacts and the launch profile are retired and reinstalled; the store is never removed. It is the successor to the host-runtime design's pre-login-only fixed removal, whose bytes are kept |
| [M8 N4 proxy bridge](handoffs/M8-N4-proxy-bridge.md) | N4 preparation (#77): pinned-source census of how Codex 0.153.4 reaches a proxy and every app-server network path, and the design of the in-zone loopback forwarder to the N3b leaf, reviewed once and amended; a client-compatibility shim, not a boundary. The implementation and its limits are in the [M8 implementation record](handoffs/M8-implementation-record.md#n4-preparation-proxy-bridge); no vendor traffic or qualification |

## Completeness and recovery notes

- **M0** is not a separate file because System Design v12 explicitly resolves the
  semantic milestone.
- **M1** has no recovered standalone plan. The archive says so rather than
  inventing one.
- **M2 and M3** each had a pre-review draft and an approved rev 2: the drafts
  archived above predate the external reviews (M2's seven redlines; M3's two
  blocking redlines) that reshaped both milestones. The approved rev 2 texts
  were not recoverable at archival time and were later contributed verbatim
  by the session that authored and implemented them (PR #2, PR #3).
- **M5 rev 3** disappeared from the visible conversation before archival. The
  recovered rev 2 document and merged PR #5 implementation record preserve the
  recoverable substance without pretending the lost wording is exact.
- **M6.2** was planned as PR B inside M6.1, not as an independent milestone
  document. The extracted scope exists only to make that historical plan easy to
  find. The rev 2 successor records current code truth and does not turn the old
  implementation handoff into evidence.
- PR descriptions remain useful implementation summaries, but the documents here
  preserve the deeper planning record beside the code they governed.

## Integrity

[`MANIFEST.sha256`](MANIFEST.sha256) records the SHA-256 digest of every planning
Markdown document, including current review drafts and every System Design v12
source part. An approved or historical plan should change only through an
explicit correction that also updates the manifest and explains why preservation
required it.

Verify the committed archive from this directory:

```bash
sha256sum --check MANIFEST.sha256
```
