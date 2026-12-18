# 0030 — A source review reads one derived document

Decision status is recorded in the [ADR index](README.md), for
[#589](https://github.com/sushiHex/constructicon/issues/589). This document is
**accepted** as an architecture decision, with the conditions in
"Conditions of acceptance" below. The owner delegated the decision, which is
recorded in that issue. It authorizes nothing: no code, no pin change, no host update, no
approval record, no credential handling, no live window and no model call.
Source references are to main at `4e194fc` unless stated otherwise. Paths
start at the repository root.

Accepted [ADR 0009](0009-git-authority.md),
[ADR 0018](0018-live-executors-are-leased-contained-processes.md),
[ADR 0021](0021-subscription-executors-bind-operator-stores.md),
[ADR 0024](0024-retain-native-executor-metering.md),
[ADR 0025](0025-consumer-runs-earn-a-permit.md) and
[ADR 0026](0026-consumer-reads-spend-a-standing-approval.md) keep governing
except for the clauses listed under "Superseded". No invariant is meant to
change; that rests on the reading of I5 stated in section 3, which is one of
the things acceptance would decide.

## Context

The change-review advice consumer sends a model one instruction that holds a
bounded structural summary and no source
(`src/constructicon/api/change_review_advice.py:9-11`, `:276-286`). ADR 0025
left a source-reading Claude route undecided: "a Claude review sends file
content to the vendor. That is a different data decision and a larger
assembly. It is not taken here" (`docs/adr/0025-consumer-runs-earn-a-permit.md:234-238`).
ADR 0027 kept source out: "no source, diff, default expression, annotation
text, decorator expression, diagnostic excerpt, GitRef or path enters the
instruction" (`docs/adr/0027-bounded-structural-change-facts.md:72-74`).

Two things have happened since.

- **The data decision.** The owner delegated it and it is recorded on
  [#589](https://github.com/sushiHex/constructicon/issues/589#issuecomment-7786962367):
  source may leave in principle, per subject, under an expiring approval bound
  to the exact bytes; for now only for this repository and revisions that are
  intentionally published; that eligibility is a recorded approval fact and is
  never inferred by code; private source stays undecided; replies are treated
  as possibly containing source.
- **The comparison.** Eight known changes were shown to blind readers as a
  summary, a bounded patch, and the whole before and after text
  ([protocol](https://github.com/sushiHex/constructicon/issues/589#issuecomment-7789207770),
  [result](https://github.com/sushiHex/constructicon/issues/589#issuecomment-7789613828)).
  On the five behaviour changes the fully correct counts were 0, 2 and 5. The
  limits are stated there: one reader per arm per case, known changes, and
  readers that were not the Claude lane.

The byte format is built and merged without a dispatcher.
`examples/change_review_commit.py` builds a document of at most 64 KiB from
the two committed blobs (`:19-20`, `:125-131`) and computes, without Git, the
ids of a parentless commit whose tree holds that one file as `review.txt`
(`:48-68`). The commit is a pure function of the document.

## Decision

### 1. One new consumer on the Claude READ lane

A second consumer, `change-review-source`, runs one node on the Claude READ
profile. It is a separate consumer with its own guard, record schema and
selection. The advice consumer, its instruction class and its standing
approval are untouched.

### 2. The model's workspace is one document

The Claude READ profile gives the model one tool, `read_file`
(`src/constructicon/substrate/executors/claude_native.py:65-91`). The call is
spent before the read runs (`src/constructicon/substrate/executors/claude_read.py:1000-1006`,
`:1041-1044`), and the provider independently enforces a single execution and
callback (`src/constructicon/substrate/executors/claude_provider.py:614-616`,
`:722-732`). The worker reads a relative path inside its read-only snapshot
and refuses traversal, symlinks and more than 64 KiB
(`src/constructicon/substrate/executors/claude_read_worker.py:27-46`,
`:57-80`). The snapshot is an export of the authority repository's tree at
one commit, checked path by path and blob by blob
(`src/constructicon/substrate/git/contained.py:282-306`), and the provider
refuses if the resolved target is not its expected base
(`claude_provider.py:378-381`, `:638-642`).

The route sets that expected base to the review commit, in an authority
repository made for this one subject. The commit's tree holds exactly
`review.txt`, so the exported workspace holds exactly that file whatever else
the repository later contains. The provider already refuses a turn with no
completed read (`claude_provider.py:774-786`).

This is a statement about what the model can select through the mediated
read. The native process also sees its runtime files, policy, credential
store and environment; that boundary is ADR 0021's and rests on
qualification, not on this record.

### 3. The document crosses to the guest, and the commit is rebuilt there

No repository is transferred and the operator host keeps no scratch
repository. The supervisor transfers the document bytes. On the guest, in
protected custody, trusted code:

1. refuses unless the bytes' length and SHA-256 equal the approved values;
2. creates the authority repository at a path that must be absent and writes
   the three objects, which are determined by the document;
3. refuses unless all three ids Git produced equal the ids computed from the
   document without Git, and the stored commit body, tree listing and blob
   bytes read back equal to the expected ones. The merged derivation already
   checks this way (`examples/change_review_commit.py:175-182`, `:197-216`).
   A commit id alone is not enough: a commit body can name child ids whose
   objects were never stored with the expected content;
4. refuses unless the commit id equals the approved review commit, then
   creates the one target ref.

The comparison happens where the bytes are read from, so a host-side check
is not asked to vouch for guest bytes.

This transfer is operator provisioning of a guest. It happens outside graph
execution and channel transport, and the graph receives the text only through
its admitted Git-backed workspace. On that reading I5's rule that code
crosses as `GitRef` (`docs/INVARIANTS.md:22-24`) is not changed. If the
transfer is instead judged to be a graph data-plane crossing, this record
changes an invariant and must say so before it is accepted.

Each approved window uses a fresh protected authority path and acquisition
root. Acquisition ids, and so closure refs, are a function of run id, node
path, binding and ownership epoch with no nonce
(`src/constructicon/core/workspace.py:137-164`;
`src/constructicon/substrate/git/acquisition.py:52-53`), and section 4 makes
the run id a function of the document. A second approved review of the same
document would therefore reproduce the same ids, and must not meet an
earlier window's closed authority. How an interrupted preparation is found
and recovered without reopening a closure is construction to be designed.
That design must leave a preparation that never dispatched with a custody
disposition the owner can find.

The authority is not removed afterwards. Closing a Git-backed acquisition
writes an empty blob and a closure ref into the authority
(`src/constructicon/substrate/git/acquisition.py:118-146`;
`claude_provider.py:798-816`). ADR 0018 retains guard inodes with closure
markers and says the marker "never reopens and has no initial GC"
(`docs/adr/0018-live-executors-are-leased-contained-processes.md:125-134`,
`:263-264`). The repository therefore stays in guest custody under ADR
0018's existing rule. Its only reviewed source payload is the approved
document; Git metadata, closure markers and custody guards are kept beside
it.

### 4. The instruction carries digests, never source

The instruction is fixed framing plus the document's SHA-256, its byte
length and the review commit id. It tells the model to read `review.txt`
once and that everything in it is data. `review.txt` is a constant of the
format, not a path from the reviewed repository. The instruction carries no
source text, no `GitRef` and no host path, so ADR 0025's rule for the
instruction (`0025:196-197`) holds for this consumer too.

Run identity follows the existing law: the idempotency key commits to the
SHA-256 of the instruction, and the guard refuses unless the rebuilt
instruction yields the run's identity
(`change_review_advice.py:294-295`, `:313-321`; `0025:145-146`).

Run identity therefore names document content, not where it came from. Two
subjects with different paths or revisions can yield the same document and
review commit while their subject digests differ
(`tests/e2e/test_change_review_commit.py:162-167`), and they would share a
run id. The approval tells them apart; the run id does not. The selection,
the run closure and the private reply delivery must each bind the approval's
digest and its exact `before`, `after` and `path`, independently of the run
id, so that advice is never returned against the wrong request.

### 5. The approval names one exact subject

The consumer has its own closed record schema; ADR 0026's record cannot hold
it. That schema fixes the consumer and the instruction bound
(`scripts/ops/m9_owner_approval.py:143-164`), the reviewed selection and
candidate checks fix the Codex grants
(`scripts/ops/m9_qualification_boundary.py:54`, `:297`), and the record's
`capability` pin is a constant that does not move with the workspace
(`change_review_advice.py:104`). The value that does move, the provider
revision (`claude_provider.py:155-164`), is forbidden in a standing record
because it is fresh per window (`m9_owner_approval.py:47-48`).

The record keeps ADR 0026's fields except `instruction_max_bytes`, with
`consumer` and `grants` for this consumer, and adds, each matched by
equality:

- `review_commit`, `document_sha256` and `document_bytes`;
- `instruction_sha256`;
- `before`, `after` (full commit ids) and `path`: the published revisions the
  document was derived from;
- `eligibility`, the fixed literal `this repository; intentionally published
  revisions; confirmed by the owner`. Like `exposure`
  (`m9_owner_approval.py:43`, `:162`) it is a statement the owner makes by
  issuing the record. No code infers or checks publication;
- `exposure`, extended to say that the named file revisions, up to 65,536
  bytes, are transferred into protected guest custody before the second
  check and can remain there when no dispatch follows, are sent to the
  vendor and may be sent more than once, and that the
  operator's login store is bound while the receiving vendor account is not
  verified by this system (`0021:52-53`, `:73-80`;
  `src/constructicon/substrate/executors/claude_host.py:222`). ADR 0021's
  overage approval stays a prerequisite.

`max_runs` is 1. The record carries no host path: the `ReviewSubject` model
holds the source repository's absolute path
(`examples/change_review_commit.py:131-135`), so the subject and its digest
stay local derivation values.

ADR 0026's two check points apply with these comparisons:

- **(a) Before any guest or transport process.** The existing window takes
  `active` and then checks the approval without starting a process
  (`scripts/ops/m9_read_window.py:223-229`). For this consumer a second step
  follows under `active`: the supervisor recomputes the document from
  `before`, `after` and `path` and refuses unless its digest, length and
  commit id equal the record's. That derivation runs local Git processes
  (`examples/change_review_commit.py:118-126`), so it is not process-free;
  it is bounded, local and before anything touches the guest. ADR 0026's
  process-free check completes first and the window writes its suspension
  marker before the derivation starts (`0026:87-96`). A failed derivation
  or a failed preparation is therefore an end that is not accepted and
  clean: the approval stays suspended (`0026:118-123`), and no slot is
  spent that was not claimed.
- **(b) After qualification.** The supervisor holds the approved values from
  the record. The guest reports what its assembled provider actually holds:
  its expected base and revision, the document digest and length from the
  guest-side check in section 3, and the SHA-256 of the actual instruction
  bytes. It never echoes a value it was sent. The supervisor refuses unless
  the observed revision equals the candidate permit's, since a standing
  record cannot hold a revision, and every other observation equals the
  record. The provider's own base checks
  (`claude_provider.py:378-381`, `:638-642`) compare against a value given
  at assembly (`claude_host.py:255-259`), so they bind the approval only if
  that value's observation is independent in this way.

The per-run READ permit is minted as today and pins the provider revision,
which incorporates the base (`0025:107-112`). Its expiry must be no later
than the record's `not_after` minus the turn timeout. The provider rechecks
permit expiry through the turn, including before it returns the reply
(`claude_provider.py:319-332`, `:480-488`). Under consistent clocks this
reserves a margin of one turn. It does not prove when the vendor received
the bytes: there is no atomic check-and-disclose step and no bound on clock
error between machines. Today's mint takes an expiry in hours and nothing
checks such a cap (`src/constructicon/api/claude_qualification.py:214-225`).

Revocation takes effect at the two approval checks. After the second check
the window rechecks time, live pins and park requests but does not reread
the record or its revocation marker (`m9_read_window.py:310-321`,
`:362-379`), and the guest holds the permit, not the record. A revocation
made after the second check does not stop a placed permit or a turn in
progress.

Issuing the record is the owner approving one exact dispatch before the
window, without a timer. The owner approves digests of revisions named by
commit and path; the record does not show that the owner read the document.

### 6. The reply is classed as the document

The reply is opaque text, stored as the node's output and parsed by nothing
(`0025:206-208`). It may quote the document, so it is handled at the
document's class. The existing advice rule already says how: private delivery
to the requester, and public records with digests and lengths only
(`scripts/ops/change_review_reply.py:3-5`; `scripts/ops/README.md:649-650`).
The surfaces that show reply text are private ones and stay private: result
previews of short replies, the route's stdout, the reply tool's stdout and
batch status. The attempt record, the window result and the metering report
do not hold it (`claude_provider.py:594-603`;
`scripts/ops/m9_read_window.py:484-498`).

No return shape is added: the reply carries no `GitRef` and no reference
that code follows. The journal retains the reply and so can retain quoted
source, which under section 5 is text the owner declared published.

### 7. Unchanged

The permit law; metering's rule (ADR 0024); the window's `active`,
suspension and revocation markers and slot counting (ADR 0026 §3-4); the
Claude READ profile; ADR 0021's single-operator restriction
(`docs/adr/0021-subscription-executors-bind-operator-stores.md:60-71`); ADR
0018's closure marker.

## Superseded

Only for the `change-review-source` consumer:

- **ADR 0025:234-238** and **:447-449**, which leave a Claude route and a
  second consumer undecided, and **:436-443** and **:316-318**, which name
  the advice graph as the one added use of the READ permit. This record adds
  one more.
- **ADR 0025:104-106**, assembly only through the Codex operator provider,
  and **:189-195**, the summary instruction and its 8,192-byte bound.
- **ADR 0026:49**, **:160-163** and **:248-251**, one consumer,
  `change-review-advice`; **:58-62**, **:188-190** and **:223-226**, the
  instruction class and "the owner approves its class, not the text";
  **:63**, `max_runs` of at least 1, narrowed here to exactly 1;
  **:65-66**, the exact `exposure` literal, extended here.
- **ADR 0027:72-74**, "Source text and AST dumps remain local", and
  **:138-139**, "source/diffs remain excluded". One derived document leaves
  through the mediated read. Both stay true of the advice consumer and of
  every instruction.

These clauses describe the advice consumer or the Codex route and stay true
of them unchanged. They do not describe this consumer, and its own proof
obligations replace them:

- **ADR 0025:198-202**, the Codex READ profile has no tools and no workspace,
  and the injection argument built on that;
- **ADR 0025:369-371**, exactly one `turn/start`, and peer-received bytes
  that contain no path. For this consumer the instruction contains no path
  from the reviewed repository or the host, only the constant `review.txt`;
  the turn shape is Claude's;
- **ADR 0025:407-409**, the builder takes the bounded summary and nothing
  else;
- **ADR 0026:169-174**, issuance from the reviewed advice selection. The
  owner still records issuance as the record's digest in an owner issue
  comment, and the record's authority is still its reviewed digest and
  private custody.

## Conditions of acceptance

Acceptance settles the architecture and nothing else. Two items listed
under the open questions below are prerequisites to any authority to build:

- an offline evaluation showing that a model reads the selected
  serialization well. A versioned change of framing that keeps one bounded
  document, its derived commit, the exact approval and workspace delivery
  fits this decision; it rotates the document digest, the review commit and
  every approval;
- a disposition of the launch-identity question. The fixture assembly does
  place an absolute path in the provider's configuration digest, and this
  route asks for a fresh authority path per window. Acceptance does not
  permit that; allowing it would need an explicit reconciliation with ADR
  0018.

An independent review before acceptance asked for the approval check order,
the guest custody exposure and the retained issuance rule to be stated. They
are stated above.

## Guarantees at their real strength

These are the guarantees intended once the construction below is built and
proved. Today the existing READ machinery supplies the single-execution,
callback, expected-base and worker checks, and its fixture is a fixed
one-file seed. The source-specific workspace, the guest-side byte check, the
consumer's node and its reply handling do not exist.

- **What the model can read.** One file of at most 65,536 bytes through one
  mediated read. This rests on the spent-before-work call, the provider's
  single-execution check, the worker's size refusal and a one-file tree.
- **What reaches the vendor.** Not bounded to one transmission. The pinned
  client retries API calls and this system accepts those retries as private
  progress (`claude_read.py:682-715`); the transport is the vendor's
  (`0021:277-283`). The bound is on content, not on the number of sends.
- **Which bytes.** The approval names the document's SHA-256, and trusted
  guest code compares the bytes with it before building the commit. From
  there to the worker the binding is Git object ids, which are SHA-1, and a
  read-only snapshot. Nothing records the bytes the model actually received:
  a Claude READ records callback counts, not a digest or length
  (`claude_provider.py:594-603`).
- **Injection.** The document is untrusted text. It cannot obtain a second
  read, and the reply is never parsed for control. It can change the advice
  text, and it can make the turn fail, for example by provoking a second tool
  call. A dispatched turn that fails spends the record's one run and
  suspends it, as the window does for its supported consumers today
  (`m9_read_window.py:343-355`, `:467-474`); a refusal before the slot is
  claimed spends nothing.
- **Time and revocation.** The permit's capped expiry reserves one turn's
  margin under consistent clocks and proves nothing about when the vendor
  received the bytes. Revocation after the second approval check does not
  stop the turn.
- **Which account.** The operator's login store is bound. The vendor
  account that receives the document is not verified (`0021:52-53`,
  `:73-80`).
- **Publication.** That the revisions are published is the owner's statement
  in the record. No mechanism checks it.
- **After receipt.** Vendor handling of the bytes is outside this system.

## Alternatives

- **Put the document in the instruction.** Rejected: it breaks ADR 0025's
  instruction rule and bound and puts source into the idempotency key's
  preimage and every record that holds the instruction.
- **Send a bounded patch.** Rejected on the comparison recorded in the issue,
  which no independent reviewer could read: 2 of 5 against 5 of 5,
  and its header discloses the path and blob ids.
- **Use the source repository as the authority.** Rejected: the exported tree
  would be the whole repository and the model would choose the file.
- **Build the commit on the operator host and transfer a repository.**
  Rejected: it needs operator scratch custody and a repository transfer, and
  a host check cannot vouch for guest bytes. The commit is a function of the
  document, so the guest can rebuild it.
- **A standing approval over a class of documents.** Rejected for now: the
  data decision asks for per-subject approval, and a class would need a
  mechanical test of publication that does not exist.
- **Record a digest of the bytes read.** Not taken: it changes the Claude
  provider. It would turn "which bytes" from derived to observed and is the
  first thing to add if that gap is judged too wide.

## Construction this would need

This is the larger assembly ADR 0025 foresaw. All of it is credential-free:

- the consumer: guard, instruction builder, a payload and metering shape for
  a Claude reply (the advice payload requires Codex metering,
  `change_review_advice.py:254-260`, `:332-345`), and its own permit checks
  with Claude grants;
- the record schema, issuance and both check points of section 5, and a
  selection for this consumer (the qualification boundary fixes the advice
  consumer and Codex grants, `scripts/ops/m9_qualification_boundary.py:283-300`,
  `:517-528`);
- the document transfer, the guest-side rebuild with its three-object
  verification, and the per-window authority namespace of section 3;
- a source-specific workspace and provider assembly. The existing Claude
  fixture binds its own literal base, custody and workspace
  (`src/constructicon/api/_claude_read_fixture.py:27-29`, `:155-171`);
- a mint that takes the capped expiry of section 5 and a candidate check
  that verifies it;
- a Claude qualification and withdrawal boundary, a guest command
  descriptor and an installed entry for this consumer. The existing
  boundary, command inventory and probes support M9 and the advice consumer,
  both on Codex (`m9_qualification_boundary.py:54-57`, `:651-659`;
  `scripts/ops/m9_read_command.py:103-127`);
- run closure for a Claude attempt. The existing closure requires the Codex
  attempt's fact shape and exactly one capability lease
  (`scripts/ops/m9_read_closure.py:209-240`). The Claude assembly leases two
  bindings, the executor and the contained workspace
  (`src/constructicon/api/claude_qualification.py:94-97`, `:163-172`), so a
  two-lease closure is the expected shape and needs its own proof;
- private reply delivery. The Claude adapter returns a raw reply
  (`claude_read.py:1320-1322`) while the advice node and the reply tools
  expect the Codex output and the advice payload
  (`change_review_advice.py:332`; `scripts/ops/change_review_reply.py:269-278`).
  This consumer needs a bounded, nonempty raw-reply contract, a private
  collector bound to the subject as section 4 requires, and stated custody
  for every capture that holds reply text. Batch handback is either built
  for it or excluded from the route;
- moving the derivation out of `examples/` where code under `src/` must
  import it.

Proof would cover ADR 0025's applicable obligations (`0025:365-376`) and
I7's fault injection at every completion boundary
(`docs/INVARIANTS.md:28-30`), not only refusals:

- mutation-checked refusals for every comparison in sections 3 and 5,
  including a swapped object under an expected id and a swapped subject with
  an identical document;
- an accepting end-to-end run against a scripted Claude peer in which the
  bytes delivered at the read callback equal the approved document,
  including a document of exactly 65,536 bytes;
- expiry and revocation interleavings, crash recovery, the two-lease closure
  and private reply collection;
- a rehearsal on the fixture lane that counts each substitution.

## Before any dispatch

Acceptance of this record settles the architecture only. It does not by
itself authorize construction. Then separately: authority to build,
construction and its proof, a Claude READ lane qualified for this route, an
issued record for one named subject, a per-run permit, and explicit live
authority from the owner.

## Not decided, not verified

- Private source, other repositories, multi-file subjects and documents over
  64 KiB.
- Whether the existing Claude READ qualification, which requires its literal
  fixture base (`src/constructicon/api/claude_qualification.py:146-152`),
  qualifies a lane for a different base, or a route-specific qualification is
  needed.
- The transfer mechanism for the document. The guest staging pattern exists
  (`scripts/ops/claude_read_session.py:157-199`); its fit is not examined.
- Whether a Claude reader does as well on the document as the comparison's
  readers did.
- Whether a model reads the exact v1 serialization well. The document is a
  byte-count header followed by the before bytes and the after bytes with no
  delimiter between them (`examples/change_review_commit.py:125-126`). If
  the before text lacks a final newline its last line joins the first line
  of the after text, and byte counts differ from character counts for
  multibyte text. The comparison is not shown to have used this exact
  serialization. An offline evaluation on the serialized document, with
  those cases and with misleading embedded headers, is needed before the
  comparison is cited for this format.
- An inherited question about launch identity. ADR 0018 says no absolute
  host path enters the digest (`0018:147`), while the Claude provider's
  configuration digest includes the workspace authority's repository id,
  which is the repository path as given
  (`claude_provider.py:155-164`; `src/constructicon/substrate/git/authority.py:260`,
  `:281`). This predates this record and is not examined here. It needs a
  disposition before this route claims to follow ADR 0018's identity rule.
- The owner delegation, the comparison protocol and its result are recorded
  only in the linked issue comments. Neither independent review could read
  them, so neither confirms them.
- This record was reviewed twice by an independent model against source,
  at `4e194fc` and at `afb199c`. The second review found the text unfit for
  a decision; its findings were checked against source and applied here.
  One further pass over that correction found six wording and citation
  errors, which are fixed. That pass could not see the second review's
  list, so no reviewer has confirmed finding by finding that each is met.
