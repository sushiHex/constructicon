# Tracking work

GitHub Issues owns current work state. Repository plans and accepted ADRs own
design intent and decisions; PRs and living implementation records carry
completion evidence. Do not maintain the same backlog in Markdown or a chat.

Start with [open issues](https://github.com/sushiHex/constructicon/issues),
[ready work](https://github.com/sushiHex/constructicon/issues?q=is%3Aissue%20is%3Aopen%20label%3Aready),
or [milestones](https://github.com/sushiHex/constructicon/milestones).
An issue, label, assignment, or milestone never overrides
[INVARIANTS](INVARIANTS.md), [ARCHITECTURE](ARCHITECTURE.md), or an
[accepted ADR](adr/README.md). A proposal is not approved because it is tracked.

## Product direction

[Software factory v11](plans/milestones/software-factory-v11.md) starts with a
solo developer reviewing a real change. Can they see what remains unchecked,
choose the next action and explain their decision?

| Outcome | Evidence that matters |
| --- | --- |
| [M10 · See the work](https://github.com/sushiHex/constructicon/milestone/2) | Release the report and private decision together. Prove coverage, added-file review and recovery on real changes. |
| [M11 · Build the crew](https://github.com/sushiHex/constructicon/milestone/3) | Independently test agent construction, repair and reuse with another crew. Separate reference runs from agent success. |
| [M12 · Work together](https://github.com/sushiHex/constructicon/milestone/4) | Measure what one challenge round adds over blind answers and what the pair gains over one reviewer at equal budget. |
| [M13 · Run the factory](https://github.com/sushiHex/constructicon/milestone/5) | Identify the same stalled role and intervention in both live views. Prove restart without duplicate effects. |
| [M14 · Prove the value](https://github.com/sushiHex/constructicon/milestone/6) | Evaluate a recipe change against a baseline on fresh cases with independent checks, cost and rework. |
| [M15 · Close the loop](https://github.com/sushiHex/constructicon/milestone/7) | Trace review and checks to the installed revision offline. Detect stale or missing evidence. |

M11 can run alongside M10. Choose among M12–M15 by the measured obstacle
to completing real work, in any order. Verify report behavior in the existing
checks. The [M10 scope update](https://github.com/sushiHex/constructicon/issues/627#issuecomment-7886895977)
retires report trials and repeat-use tracking.
[Live source review](https://github.com/sushiHex/constructicon/issues/589)
is separate. Routine dispatch needs its own decision.

## One work item, one issue

Search open and closed issues and active PRs before creating work. Use the
[issue forms](https://github.com/sushiHex/constructicon/issues/new/choose):

- **Bug report:** expected/actual behavior, a minimal credential-free
  reproduction, and exact version/environment. Do not label an untested
  hypothesis a confirmed defect.
- **Work item:** one bounded implementation, investigation, or planning
  outcome; scope/non-goals; authority links; prerequisites; observable
  acceptance criteria. A supported negative result can complete an
  investigation without qualifying the proposed feature.
- **Design proposal / decision:** the problem, alternatives and tradeoffs,
  affected contracts/ADRs, and evidence needed for a decision. Record an
  accepted architectural change in a reviewed repository document, not only
  an issue comment.

Use issue numbers as task identities. Small steps may be checkboxes inside the
owning issue; independently assignable work becomes native sub-issues. Use a
milestone for an outcome spanning issues, not another parent checklist with
the same scope. Do not create a new issue for every review comment: keep
in-scope corrections on the PR; track accepted follow-ups separately.

Native **blocked by / blocking** relationships own unconditional issue
dependencies. Explain external prerequisites and conditional choices in the
body; they are not a second manually maintained dependency list. Dependencies
describe sequencing, not enforcement: inspect the blocking issue's actual
outcome before starting. Closed as declined or superseded does not mean a
required proof exists. A milestone is not a delivery date or design approval.

## Triage and ownership

Keep metadata small; reuse the repository's existing bug, enhancement, and
documentation labels. Additional labels have distinct jobs:

| Label | Meaning |
| --- | --- |
| `needs-triage` | Scope, evidence, or authority still needs maintainer review |
| `ready` | The stated work is scoped, accepted, unblocked, and available to pick up |
| `investigation` | The deliverable is evidence, including an honest negative result |
| `decision` | An explicit maintainer/owner choice is needed before dependent work |

New form submissions receive `needs-triage`, never `ready`. Maintainers remove
triage after disposition; work waiting on a decision or external prerequisite
stays open without `ready`. For an investigation, ready means evidence-gathering
is scoped and accepted, not that its possible implementation is approved.
Recheck dependencies and authority even when a label says ready; an agent's
actions must also stay within the active user request.

Assignees identify responsibility, not priority. Ask before claiming existing
assigned work or assigning somebody else. Contributors without assignment
permission can volunteer in a comment. At the start of agreed work, remove
`ready`, record the branch and scope, and open a linked draft PR when useful.
Agents sharing an account should name their branch/session in that comment so
parallel sessions do not duplicate work. Do not use one blanket assignee for
the whole backlog.

If work pauses, leave one concise handoff: branch/head, evidence obtained,
what remains, and the exact blocker or next action. Release/reconfirm ownership
as appropriate. Restore `ready` only if the work is actually available and
unblocked. Issue comments are handoffs and decisions, not raw session logs.

A *pause* hands over in the issue. A delivery PR includes one entry to
`docs/AGENT_HANDOFF.md` that becomes durable on merge: what the slice established,
what it deliberately did not, and any reported fact that turned out to be wrong.
Do not invent a merge SHA before merge or require a follow-up PR to insert it.
Keep the handoff focused on recent findings. Move older entries into a linked
archive with their original wording and revisions. The issue carries open work.
Incidental prose corrections do not require a new handoff entry.

## Implement, review, close

1. Read the issue, dependencies, linked plan, and accepted decisions. Inspect
   existing contracts before inventing a primitive. For a small incidental
   docs correction, the PR can be the work record; do not manufacture an issue
   merely to satisfy a template. Substantive work needs its scoped issue.
2. Link the issue from the PR. Use `Closes #<number>` only when merging into
   the default branch will satisfy the whole issue. For partial work use
   `Refs #<number>`; a plan-approval PR closes the decision, not its dependent
   implementation. Closing keywords are interpreted by
   [GitHub](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/linking-a-pull-request-to-an-issue),
   not a custom bot.
3. Before merge, apply the [delivery policy](#delivery-policy): selected CI on
   the exact head, risk-relevant proofs and sufficient independent review with
   no unresolved blockers. A second full local suite is not a universal gate.
   State checks not run and why; Windows skips are not physical proof. A green
   baseline is not new behavior proof.
4. Put exact-head evidence in the PR and durable milestone results in the
   living implementation record. Preserve approved plans; update only the
   intended archive digests. Close completed work with the merged PR/evidence.
   Close duplicate, declined, or superseded work with the reason and successor
   link, not a false completion claim. Investigations may close with a negative
   result; remaining implementation needs its own issue.
5. Re-triage newly unblocked issues. Close a milestone only after reconciling
   its intended outcome and all remaining work; a count of closed issues is
   not the acceptance proof.

PR templates and issue forms are prompts, not authorization or automatic gate
enforcement. They also do not replace maintainer review for API-created issues.

### Trace a merged change

Run [change_trace](../scripts/change_trace.py) from the repository root to see
which evidence covers a merged commit and whether the controller has its files.

```bash
git fetch origin main pull/<number>/head
uv run python -m scripts.change_trace capture --repo sushiHex/constructicon --pr <number> --out <new-file>
uv run python -m scripts.change_trace trace --record <file> --repository . --installed <commit> --basis statement
```

Only `capture` uses the network, through read-only `gh` requests. It saves no
login or message text and never overwrites a file. Required check names are kept
as configured. `trace` reads the record and local Git objects. Exit status 0
means no gap, 2 names the first gap and 1 is a refusal.

| Answer | Check | Review or approval | Controller |
| --- | --- | --- | --- |
| `exact` | Passed on the merge commit | Names the final head | Is the merge commit |
| `matching_tree` | Passed only on the head, which has the same files | Another commit with the same files | Another commit with the same installed files |
| `stale` | Passed only on a head with different files | An earlier commit of the change | Older, with different installed files |
| `mismatch` | Failed on either commit | Unrelated commit, or a reviewer still requests changes | Newer or unrelated, with different installed files |
| `missing` | No finished run, or nothing to compare | None recorded | Not supplied, or absent locally |

The newest run of a check decides, even while it is unfinished. Dismissed reviews
and the author's own replies do not count. Required checks come from the ruleset
at capture, which can differ from the one that applied at the merge.

When the Codex connector finds nothing, it leaves a comment and no review. `capture`
records that comment as `NO_FINDINGS` if it is the connector's only summary, reports
a completed review of a named commit without findings and says nothing on security.
The trace gives the number of other connector comments that gave no review. It
leaves out the connector's routine receipts when the summary could be used. An
older record still traces and says these comments were not read.
`capture` knows the connector by the account id that GitHub sets on a comment. It
cannot see whether someone with write access edited the comment afterwards.

You supply the installed commit. Use `--basis statement` when an operator named
it and `--basis measured` when a digest was checked elsewhere. The script verifies
neither. The controller holds only `src/constructicon` and locked wheels. For
other changed files, such as operator scripts, the trace gives a count and cannot
show delivery. It grants no approval.

## Fresh agent sessions

Query current GitHub state rather than reconstructing it from chat or a cached
TODO. From this repository:

```bash
gh issue list --repo sushiHex/constructicon --state open --limit 100
gh issue list --repo sushiHex/constructicon --label ready --state open --limit 100
gh issue view <number> --repo sushiHex/constructicon --comments
gh api --paginate repos/sushiHex/constructicon/issues/<number>/dependencies/blocked_by
gh pr list --repo sushiHex/constructicon --state open --limit 100
```

Issue lists are bounded; narrow the query or paginate if the backlog exceeds
the limit. If GitHub is unavailable, report that current ownership/status is
unverified. Do not create a replacement backlog or treat a cached label as
permission to start conflicting work. A review/status request alone does not
authorize posting, assignment, or other external changes.

## Delivery policy

This is the single binding delivery policy for every Codex, Claude Code,
subagent and contributor session. It replaces routine duplicated verification,
not the invariants, accepted decisions, explicit owner restrictions or required
repository checks. A stricter task-specific requirement still applies; record
why it applies rather than generalizing it into a new universal gate.

### Plan and assess each work wave

1. Choose one user-visible outcome for the milestone. Use existing runs to identify the largest gap between the operator's request and an accepted result.
2. Give one owner responsibility from request through release. Organize the four tasks around that outcome. Delegate independent work in parallel and bring in a second reviewer when their judgment could change the decision.
3. Test the uncertainty that determines the next action first. Prefer existing offline evidence, state when to stop, and revisit an intermittent failure when new evidence supports a different intervention.
4. Report diagnosis, user-facing delivery, and release health separately. Use existing records for accepted results per attempt, elapsed time, operator interventions, and usage. Mark missing measurements unknown. Rate the wave out of 10 against its outcome and baseline, with a reason, or explain why it is unrated. Include tokens per accepted result when measurable. End with the next observable milestone and one adjustment to carry forward.

### 1. Match verification to risk

Before implementation, state the observable delivery outcome, risk tier and
smallest relevant proof set in the issue or PR. Use the highest applicable tier;
small diffs can carry consequential risk. Do not create a separate plan document
for a routine change solely to state these three facts.

| Tier | Scope | Required evidence |
| --- | --- | --- |
| Prose | Non-executable documentation, status or wording only | Links, applicable archive digests, and focused factual review. No full local suite or mutation run. |
| Code | Ordinary implementation, tests, dependencies or tooling | Affected tests locally, accepting and refusing cases for changed behavior, and the full code CI gate on the final candidate. |
| Consequential | Authority, credentials, containment, custody, durable state, concurrency, evidence acceptance or merge-gate selection | Code-tier evidence plus independent review of the affected boundary and relevant physical, interleaving, compatibility or mutation proofs. |

Runnable instructions, extracted fixtures and executable configuration are not
prose merely because they are in Markdown. Run their affected tests and review
the command boundary before execution. CI path classification is an optimization,
not authority to understate the semantic tier or skip an explicitly required proof.

During iteration, run focused tests. Do not repeat the full local suite after
each edit. Exact-head full CI is the default broad code gate; a second full local
run requires a stated diagnostic or platform reason. Use targeted Windows tests
for Windows boundaries, not a blanket full Windows run alongside Linux CI.
Platform skips are not physical evidence. The trusted-base classifier gives the
docs fast path only to its explicit prose/status allowlist; runnable handoffs and
unknown paths retain full CI. Docs-only CI must positively validate links and
archive digests in the proposed merge tree rather than silently pass. Expanding
that allowlist is a consequential change, not an author's label or opt-out.

For changed safety gates, choose mutants that exercise distinct failure modes
and use inputs where bounds actually bind. Do not add redundant mutants merely
to increase a count. Run affected inventories locally when needed; existing
required CI inventories remain enforced. Missing/erroring tests are not proof.
Do not introduce a generalized test-selection framework to optimize one change.

Freeze a coherent candidate before expensive verification. A later code change
requires fresh applicable CI; a local focused rerun covers the affected behavior.
Do not rerun unchanged manual proofs for prose-only follow-ups: compare the
relevant source/test blobs and retain the original tested revision explicitly.
Required final-head CI must still pass; never relabel old results as new runs.

### 2. Review once meaningfully

One independent, risk-appropriate review is sufficient. It may be a human,
another agent, or the connector; self-review alone is not independent review.
For consequential work, the review must inspect the relevant authority,
interleaving and evidence assumptions, not just summarize the diff. Delegate
routine checks to lower-cost models and reserve high effort for these boundaries.

Reproduce findings, fix their class and review consequential fixes narrowly.
Do not automatically restart broad reviews or commission multiple reviewers
after a clean, sufficient review. Wording-only changes need factual checking,
not another adversarial implementation pass. Record the reviewed revision and
any later delta; a materially changed boundary needs a fresh focused review.

Mark PRs ready once implementation and the selected local checks are complete;
run connector review and CI in parallel. Ready for review is not ready to merge:
the selected final-head CI and sufficient review must both finish before merge.
Trigger the connector once; do not repeatedly request the same review while it
is pending. If the connector fails, reports unavailable,
or remains pending 30 minutes after its recorded trigger, it may be replaced by
an independent review covering the final head. An already completed independent
review counts when it covers that head; do not commission a duplicate. Record
the connector status/time, substitute reviewer, revision, scope and findings in
the PR. This is a review fallback, never a claim that the connector completed.

Before merge, reread discussion, reviews and inline conversations, including any
late connector response. All actionable findings must have a verified disposition
and review threads must be resolved. The fallback does not bypass required checks,
required approvals, rulesets or owner authorization. If GitHub still requires the
unavailable check, report that blocker; do not bypass it. A substantive late finding
after merge must be triaged as a regression, not discarded because the PR closed.

### 3. Batch delivery and evidence

Keep implementation, regression tests and durable evidence in the same PR where
possible. Include the handoff entry in that PR without inventing a future merge
SHA. Use the PR for final CI receipts that arrive after the commit; do not make
a second docs-only closure PR just to restate that the first merged. A separate
record is justified by genuinely new live evidence or a substantive correction.

Keep one issue as the work ledger. A PR needs a concise outcome, tier, proof set,
review disposition and remaining limits, not repeated chronological transcripts.
Do not create extra research documents, helpers or issues for every minor step.
Frozen artifacts remain unchanged; refresh only the intended living manifest
entries from staged blobs. Existing in-scope deficiencies are addressed on the
same PR; unrelated improvements stay deferred unless they block delivery or safety.

### 4. Optimize for the delivery outcome

Keep one active delivery objective, with parallel work only where it advances
that objective independently. Before adding a helper, test, review or document,
identify the concrete delivery uncertainty it resolves or the consequential
boundary it protects. If it does neither, defer it. Prefer existing components
and the smallest correct design over new general-purpose infrastructure.

Give each wave one owner and one observable finish line. Delegate bounded
pieces while keeping that owner responsible for integration. When a shared
record changes, trace it from its producer through each affected consumer,
including fixtures and the operator-visible result. Run the affected checks
together before submitting the integrated change to full CI.

Test the real boundary that failed: for example, actual subprocess argument
transport rather than only string construction. Stop repeating a nondiagnostic
live run; define a new bounded evidence question first. This does not relax live
host custody, exact installation, credential, deployment or model-call authority.

Before starting a live session, finish preparation that needs no live-produced evidence,
and confirm the selected stages' source, task, model, limits and applicable cost
decisions. Leave boot, qualification and generation facts unresolved until
measured. Resolve operation names and input contracts against the reviewed CLI
revision selected for that phase. Prefer its existing compile/check entry points over
private helper calls or redundant validation. Exercise newly composed local glue
offline through the actual entry with bounded fixtures or explicitly historical
evidence. Reuse unchanged proofs; this is not another full-suite requirement.

Ground accepting protocol fixtures in the pinned producer's source/schema or an
authorized recorded observation, rather than only the consumer's expectations.
When a guard consumes another stage's files or receipts, generate its accepting
input through that producer, including teardown, with fake external boundaries.
A hand-built tree that repeats the guard's assumptions is not composition proof.
Keep malformed-input and fault fixtures alongside that real accepting path.

State the authority or integrity invariant behind a guard. An exact published
schema or a physical ownership boundary can justify strict equality; incidental
file presence cannot substitute for either. Preserve bounded opaque state under
the existing custody checks where the operation does not interpret or execute
it. Change a guard only for a producer-grounded semantic reason, with accepting
and refusing evidence; a blocked run is not a reason to bypass it.

Select an outcome-oriented, bounded operating scope before a live window. Name
its permitted observations, reviewed cleanup, attempt/deadline/cost limits and
stop conditions, including whether a refusal permits read-only diagnosis or
another attempt. Continue work already covered by that approval without asking
again for each routine step. Expanded authority, destructive actions, account or
credential operations and model spending still need the applicable approval.
An explicit frozen stop/resume rule takes precedence; a general debugging scope
does not silently authorize a stopped procedure's replay.

Classify local preparation errors, completed application refusals, transport
failures and unknown native effects separately. Use affirmative completion and
physical cleanup evidence instead of requiring manual reconciliation solely
because an operation failed. Verified cleanup does not make the operation
successful, and a failed operation never grants a retry. Preserve uncertainty
when dispatch, withdrawal or host idleness remains unproved.

Distinguish local preparation errors, issued remote commands and observed vendor
refusals in the result. Correct an operator error at that boundary; it is not
evidence for a product patch, broader hardening or repeated design review.
Preserve uncertainty about dispatch and budget use, discharge cleanup, and obey
the selected stop/resume rules. These preparation rules grant no permission to
relax a frozen procedure or resume a stopped window.

Progress reports lead with working behavior, the remaining critical-path blocker
and the next action. Test counts, mutation counts and merged PRs are supporting
evidence, not delivery milestones. When a gate blocks, diagnose it or use the
defined review fallback; do not replace the objective with unrelated hardening.
Measure critical-path time and useful defects found before adding more process.

Report when a milestone lands, a risk changes, or an owner decision is needed.
Keep routine polling quiet. Request live authority once the exact scope is
ready, reusing existing approval wherever it applies. If a wave repeats
avoidable work, use its existing closeout to name the cause and change the
next wave's approach. Check whether that change helped at the next closeout.

## Keep the system small

No Project board is required today. Add one only when a shared prioritization
view earns its maintenance cost, using existing issues rather than parallel
draft tasks. Keep status in one place; do not mirror it with labels, board
fields, and a checked-in list. No custom synchronization service is needed.

Accepted exclusions stay in the decision/implementation records until a
concrete, newly authorized proposal needs tracking. Do not reopen rejected
connector liveness or reinterpret retained history merely to fill a backlog.

This guide describes the workflow, not which task is currently next.
