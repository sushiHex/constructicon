# Constructicon v11 · Build the graph. See the work. Prove the result.

A software factory for solo developers · Proposal · [Baseline 18dc3f7](https://github.com/sushiHex/constructicon/tree/18dc3f7) · December 2026

**Open a change. See what the crew covered, what remains unchecked and what to test next.** Have an agent build the graph. Keep the one that worked. Change one role or one connection and see if the result improves.

Start with Constructicon’s own changes. Success means the review improves a test or decision and the developer chooses it again.

## A decision in one glance

    #624   Hold · Six new files still need attention              Unrated
    Scope  10 changed Python paths · 4 selected · 6 added outside the run
    Crew   Inspect ✓ ── Advice 4/4 ✓     Tests outside run · Usage unmeasured
    Check  Test filter preserved all 15 prior selections and added 8
    Next   Check the new operator against its tests.

This private mockup shows a real batch with scripted replies and an illustrative hold. The test [launcher](https://github.com/sushiHex/constructicon/blob/18dc3f7/tests/substrate/source_review_installed.py#L76-L91) showed no public definition changes. A separate check compared test selection across the same five modules. The batch ran no tests. Submitting all ten paths together failed before a run existed.

Across 60 consecutive first-parent changes ending at [#624](https://github.com/sushiHex/constructicon/pull/624), **19 of 42 Python changes had gaps** even with opt-in patches. Of 204 Python path occurrences, 115 prepared individually as whole files, 32 as patches and 57 fell outside. All 38 additions parsed in inventory. None could receive a batch request.

## What to own

Constructicon owns the graph language, admission, execution, recovery, evidence, comparison and the views that explain them. External tools can supply inference, layout, hosting and checks. Preserve existing capabilities and entry points. Keep the local workflow useful with GitHub and Hardline disconnected.

From a short brief, an agent discovers components, composes a strict `Graph`, validates it, repairs reported faults and saves a versioned recipe. Prove reuse by running it again with a different compatible crew, leaving the recipe source unchanged. Compare the two runs’ graphs, bindings and results side by side.

| Decision | Where it belongs |
| --- | --- |
| What work, which ports, what authority is needed? | Component contracts and graph wiring |
| Which provider can fill each role? | Explicit configuration checked at admission. Supply the model where required. |
| What will actually run? | The sealed manifest, including capability revisions and effective grants. No silent substitution. |
| What happened? | Journal events and receipts. A requested model alone cannot establish the served model. |

Choose compatible providers outside the recipe. Express those choices through the existing graph and grants before admission. Changing an explicit model can change the graph hash. Keep the exact graph and manifest identities. Switching from advice to a contained executor changes the contract and requires a different graph.

Publish versioned JSON Schemas and examples at tool boundaries. Preserve hashes and replay. Require a second implementation or genuine test double before adding an abstraction. Keep one scheduler, one graph language and one authority for each effect.

## First wave · One change, one decision

The [checkout example](https://github.com/sushiHex/constructicon/blob/18dc3f7/docs/CHANGE_REVIEW.md) compares public definitions in 1–16 selected files present at both commits. It records advice, recovers and replays. The operator relays permitted evidence and answers through existing sessions such as Fable and Astra. Constructicon dispatches no model here.

**Ship 1 and 2 together.** Start 3 in parallel under one integration owner. Test 4 independently.

1. **Open two commits.** Start with the [Python inventory](https://github.com/sushiHex/constructicon/blob/18dc3f7/docs/CHANGE_REVIEW.md#inventory-changed-python-paths). Offer eligible whole files as one editable selection. Keep patches opt-in and label partial evidence. Never silently narrow a selection. Distinguish excluded, unselected and uncertain paths. Separate no Python changes from unknown scope. On [#593](https://github.com/sushiHex/constructicon/pull/593) neither new file fits the local diff. Point to the pinned files. Local inspection earns no batch credit.

   Render local HTML/SVG from the same bounded, versioned JSON agents read. Show progress from the manifest and events, gaps, last observation and one next action. Keep source, advice and private paths out of default exports. Render untrusted text inertly.

   Save the inventory privately with the checkout and full commit pair. Match batch paths exactly. Missing or inconsistent inventory means unknown scope. Still show selected progress. Refresh without Git, network or workers. Reuse batch commands and state. Resume interrupted operations with original arguments and key. Reject changed inputs under that key.
2. **Record the decision.** Prefill a private assessment for the change, even without a run. Bind it to the inventory and any run with its complete set of request IDs and reply detail digests. If evidence changes or becomes incomplete, show the prior decision only as history. Record claims, checks, results and the developer’s decision with reasons. Unchecked claims stay open. Allow ratings and reported usage. An assessment cannot alter the journal or grant approval.
3. **Give new files a review.** For ordinary added Python files within existing limits, retain explicit absence at baseline and bounded facts about the addition. Distinguish absence from an empty file. Reuse the adviser and journal. Preserve exact graph checks and replay. Limit additions to local operator review. On #624 require ten requests, including all six additions. On #593 require two. Reopen, answer and replay without duplication. Refuse unsupported inputs explicitly.
4. **Have an agent build the crew.** Ask a fresh agent for one inspection feeding two advisers on one file. Supply descriptions, schemas and capabilities. Withhold wiring. Remove one binding and test repair from validator feedback. Through the control plane, prove identical evidence on distinct request paths. Test scripted replies in both orders across process restarts and replay. Render both branches. Report agent success separately. Use a hand-built reference if needed.

   Offer the reviewed graph through the same command, outside the [exact batch reader](https://github.com/sushiHex/constructicon/blob/18dc3f7/examples/change_review_batch.py#L289-L291). Try a change and a clean control. Give Fable and Astra identical authorized evidence in fresh contexts. Keep answers private until both arrive. Bind each reply to its run and request. Reject cross-run replies. Group duplicate claims and preserve reported attribution. Uncertain isolation makes the comparison informal.

   Preserve both blind answers. In a separate experiment, let the reviewers challenge each other’s claims for one round. Record where they disagreed, what changed and which checks settled the questions. Leave unresolved claims open. Compare verified findings, false alarms, time and token use against stopping after the blind round.

**Release test for 1 and 2.** Reach a useful report in under ten minutes from a prepared checkout without model credentials. Check that JSON and screen agree and state the known uncovered work and next action for no run (#593), waiting ([#558](https://github.com/sushiHex/constructicon/pull/558)), interrupted and completed (#624) cases. Save and reopen decisions with and without a run. Flag a late or mismatched reply.

**Will the developer come back?** On unfamiliar, matched changes, alternate the report with today’s text status and inventory. Time how long the developer takes to identify uncovered work and the next action. Aim for both within 30 seconds per change. Require fewer mistakes or faster answers at equal accuracy. Otherwise simplify. Record the test or decision improved on the next real change, or no benefit.

## Show the decision first

Call a recipe a blueprint, its team a crew and one run a shift. A wave report can group shifts without creating another run. Give each file a track, each role its own original machine silhouette and each handoff a visible destination. Pair color with labels and shapes. Let the crew celebrate a verified finish. Use plain language for failure and recovery. Keep a quiet mode.

**The Foreman explains the evidence.** Give every recipe a baseline, a measure of success and an independent check. Lead each wave with the verdict and its reason. Separate refusal, execution, verification and approval. With an assessment, show confirmed, refuted and open claims beside their evidence. Show “Awaiting assessment” for an unassessed run and “No run” before submission. Distinguish an unchecked control from a clean one. A useful review can stop a merge.

Show the owner’s optional 1–10 rating and reason for each wave, or “Unrated” and why. Show trends only for comparable tasks and targets. Draft an independent rubric from ten rated reviews and test it on fresh cases. Pin it outside the recipe. Add computed scores only when supported. Ratings never waive checks.

**Account for every attempt.** Include failed work and time waiting. Label models and usage as observed, reported or unknown. Count batch usage once. Include actual executor usage even when effects are simulated. Show measured tokens per accepted result, including failed attempts in the total. If usage is incomplete or nothing was accepted, show the known totals and explain why the ratio is unavailable. Separate estimates at published API prices from actual charges. Shared balances cannot price a run. Unknown is never zero. Default to supported personal subscriptions. Another billing route or overage needs explicit authority. Refuse unenforceable hard caps.

## What earns the next investment

- **Does a second reviewer earn its cost?** The Arena compares ordinary runs. Compare sealed inputs, graphs, components and bindings. Change one variable at a time. Fix the budget and decision rule before comparing the strongest single reviewer with the pair. Use fresh hidden cases and clean controls. An independent verifier holds the answers. Count unique catches, misses, false alarms and abstentions. Replays and copies add no samples. Keep one reviewer until the pair repeatedly catches more without extra false alarms at equal measured budget. Counterfactuals simulate effects and cannot establish live performance.
- **When should Constructicon run the crew?** If attribution limits the comparison, give each adviser a separately authenticated channel. If relay is the bottleneck, prioritize native dispatch. [#589](https://github.com/sushiHex/constructicon/issues/589#issuecomment-7789613828) selected a before/after document on known changes. Live Claude source dispatch remains disabled. Finish [supervisor checks, permit readback, interruption recovery and physical cleanup](https://github.com/sushiHex/constructicon/issues/589#issuecomment-7878028840) for a separately authorized [one-file pilot](https://github.com/sushiHex/constructicon/blob/18dc3f7/docs/adr/0030-a-source-review-reads-one-derived-document.md). A single delivery cannot establish recall. Routine use needs its own owner decision.
- **Where does time go?** When developers need to intervene mid-run, let them follow the same live graph in a terminal or on the canvas. Show which role needs help and what it’s waiting for. Increase concurrency only after measuring independent work on the critical path and proving restart, cancellation, ordering and no duplicate effects.
- **Can a change land with proof?** Tie automatic Codex review and GitHub CI to the checked revision. Flag missing or stale evidence. Route failures to the responsible role. Preserve repository checks. Trace the installed revision offline to the change, sealed plan, grants and checks on the exact tree. Include the originating issue when available. Distinguish an exact installation, matching tree alone, mismatch and missing evidence. GitHub writes need their own authority.
- **Which recipe should change?** Compare cost per accepted result and later rework. A candidate cannot change its own exam. Only explicit promotion after evaluation changes defaults. Try a second job with a distinct success measure, such as a research sweep with independently checked citations, before expanding the library.

Track repeat use, decisions improved, time to a useful answer and whether it felt good to use. If the developer twice bypasses the report, fix the reason before expanding. Defer plugin discovery, a new merge queue and unattended operation.

[Invariants](https://github.com/sushiHex/constructicon/blob/18dc3f7/docs/INVARIANTS.md) and accepted decisions govern execution. [Issues](https://github.com/sushiHex/constructicon/issues) own delivery status. This proposal grants no execution, publication or spending authority.
