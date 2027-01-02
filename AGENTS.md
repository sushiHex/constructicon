# Constructicon contributor guide

## Start here

1. Read the [invariants](docs/INVARIANTS.md) first. Use the
   [architecture](docs/ARCHITECTURE.md) for current behavior and the
   [decision index](docs/adr/README.md) for accepted constraints.
2. Follow the [playbook](docs/PLAYBOOK.md): its steps for a work wave, its second half for
   any task. Match work to the [product direction](docs/WORK_TRACKING.md#product-direction).
   Check the [issue](https://github.com/sushiHex/constructicon/issues) and
   [linked PRs](https://github.com/sushiHex/constructicon/pulls) for scope,
   ownership and dependencies. When joining midstream, read the
   [handoff](docs/AGENT_HANDOFF.md) for evidence and limits. Keep the backlog
   in GitHub Issues. Leave the branch and exact revision when pausing.
3. State the observable outcome, risk tier and smallest relevant proof set
   in the issue or PR. Use the [extension guides](docs/CONTRIBUTING.md) and
   [layer map](README.md#architecture) to locate the change.

## Delivery

The [delivery policy](docs/WORK_TRACKING.md#delivery-policy) governs all sessions,
including delegates. Follow it for verification tiers, batching, review and
fallback. Use focused local checks while iterating. Delegate independent work
with clear boundaries and review consequential changes at the affected boundary.

An issue, assignment or ready label grants no authority. A status or review
request alone permits no external mutation. Respect owner restrictions and
required checks. Report the outcome, evidence, remaining uncertainty and blockers.

Keep the user's desktop uninterrupted. Use background-only tools. Run tests that
can open consoles or spawn process trees on isolated runners, including delegates.

### Several branches at once

Agents that work side by side in worktrees of one clone land their branches with this
project's own command. One pull request then brings all of them to GitHub. Whoever opens it
prepares the computer once, so that the command comes from GitHub and not from a branch that it
checks:

```bash
uv tool install --force git+https://github.com/sushiHex/constructicon
```

Each agent gets these lines:

```text
When your branch is committed and ready, run:
  constructicon-land <your branch> --onto origin/main -- uv run --locked python -m constructicon._verify --at-once 8
Exit code 0: it landed, and you are done. Do not merge into main or move it.
Exit code 1, and the last line starts with "To go on": it did not land. Do what that line says.
Any other end says nothing about your branch. If your command was right, stop and report the output.
```

One check may take an hour. In one process the suite needs almost that long, so
`--at-once 8` runs it in eight. Many tests have a limit of a few seconds, which they miss on a
busy computer. So what fails beside others runs again alone, and that answer counts. It refuses a
bad branch before the suite. The newest landing then becomes the branch of the pull request:

```bash
git push origin refs/constructicon/origin/main:refs/heads/<name>
```

Take a new name each time: Git refuses one that has an older landing. Merge it with a merge
commit, so that `main` gets exactly the commits that were tested. The
required checks still decide. When something else reaches `main` on GitHub first, the next
landing starts from that, and names the branches that have to land again.

## Engineering rules

- **Inspect before inventing.** Use `system.describe()` for stable components,
  schemas, capabilities, root grants, and authoring vocabulary before creating
  a primitive. Use `describe_component()` and `rdeps()` for detail and impact.
  Compose existing contracts first. Justify any new primitive.
- **One Graph language.** SDK combinators and raw JSON must produce the same
  strict `Graph` and pass the same validator. No SDK AST, hidden default,
  automatic repair, or alternate workflow representation.
- **Keep policy out of the walker.** If your change makes the walker resolve,
  search, inherit, choose, or judge safety at runtime, it belongs in admission
  or an effect adapter instead.
- **Keep MCP thin.** Durable authority lives in `ControlPlane`, `ControlStore`,
  the journal, registry, and effect adapters. An MCP handler derives its actor,
  delegates once, and returns the typed result. It never opens SQLite, computes a
  `RunId`, interprets a cursor, or reconciles a command.
- **One durable command law.** Every mutation takes a caller idempotency key and
  follows `authorize → claim → plan → apply once → record → replay`. Add fault
  tests after plan commit, after domain mutation, and after command completion.
- **One RunId, one scheduler.** `RunHost` owns process-local worker coroutines and
  restart recovery. The walker alone schedules graph units. Server shutdown
  abandons work without inventing user cancellation.
- **Counterfactual means simulated.** It pins the source world except exact,
  contract-compatible overrides. Effect adapters use a separate simulated
  identity and `simulate()`, never `execute()` or `reconcile()`. Mutable
  capabilities close with `discard`.
- **Actors come from transports.** Stdio receives a trusted fixed actor. HTTP
  receives a verified OAuth actor. Never add `actor_id`, `user`, or similar
  caller-controlled identity fields to tools.
- **Registration moves no pointer.** Promotion requires a journal-minted
  attestation whose baseline still matches stable. Rollback also moves the
  pointer. In-flight runs keep their [pinned versions](docs/ARCHITECTURE.md#registry-and-release).
- **Name the refusal.** Preserve a closed code, stage or field in operator
  evidence. For vendor or peer values, cite the producer in code or a design
  record (`file:line` or pinned binary offset). Check the producer before
  changing a guard. Never relax a guard, manipulate vendor state or retry
  variants just to clear a refusal. See [refusal tests](tests/test_refusal_names.py).
- **Report observations accurately.** Use `None` for unknowns. Retain partial
  usage, preserve opaque legacy data, label simulations and downgrade success
  when evidence is incomplete.
- **No credentials in tests.** Use fakes for the full lifecycle and recorded
  transcripts for driver tests. MCP tests use the official in-memory client and a
  fake token verifier where HTTP identity matters.
- **Preserve accepted decisions.** Follow the never list and accepted ADRs.
  Keep accepted plans byte-for-byte intact. Record progress in the
  [plan index](docs/plans/README.md) or the living implementation record.

## Verification

`uv run python -m constructicon._verify` runs
[Ruff, mypy, import-linter and pytest](src/constructicon/_verify.py).
On Windows set `PYTHONIOENCODING=utf-8` to avoid import-linter encoding errors.
CI runs mutation checks and [Linux containment proofs](docs/M8_CI.md) separately.
Only a CI run exercises a changed GitHub workflow.

- **Formatting.** Never run `ruff format` on pre-existing files anywhere in
  the repository. Keep edits local to the change.
- **Scripts.** The standard Ruff check covers `src` and `tests`. Mypy covers
  `src/constructicon`. Check changed scripts directly and find the tests that
  exercise them.
- **Mutation inventories.** [Inventory tests](tests/test_mutation_inventories.py)
  check that each inventory runs once in CI, each target matches once and each
  killing test collects. To prove a kill, run the mutation and require an
  assertion failure. An error proves nothing. The [harness](scripts/_mutations.py)
  dedents targets, so use four spaces for multiline replacements.
- **Plan manifest.** For new or changed living documents under `docs/plans/`,
  use LF and resolve conflicts first. Stage the documents, run
  `python scripts/regen_plan_manifest.py <paths-relative-to-docs/plans>`,
  then stage `docs/plans/MANIFEST.sha256` in the same commit. Name every
  changed document. The helper does not support deletion or renaming.
  [CI checks the working tree](tests/test_m8_ci_scope.py).

## Evidence

- Prove success explicitly. An empty fault list can also mean the check never
  finished. Record missing evidence as unknown and unexecuted tests as unverified.
- Exercise acceptance and refusal from the first change. For platform-specific
  tests, substitute only the platform primitive where possible.
- Test limits with inputs that reach and exceed them. Check every public field
  against its bound so a new field cannot silently escape coverage.
- Before implementing async code, identify what can change across each
  `await`. Exercise those interleavings and the gaps between durable writes.

## Public text

Treat commits, files, issues, PRs, comments and reviews as public. Editing a
comment can leave earlier revisions visible.

- Summarize verified facts in your own words. Never publish session quotes,
  account or user names, local paths, addresses, host keys, credentials, raw
  logs, listings or transcripts. Keep private transport details on Hardline.
- Avoid printing credentials during diagnostics. Query only the specific
  non-sensitive facts needed, never the full environment.
- The `Public text` workflow scans current text after posting. It cannot
  retract a disclosure or scan edit history. Workflows posting or editing
  with `GITHUB_TOKEN` must run [the scanner](scripts/ci/check_public_text.py)
  on their text before posting because those writes do not trigger the scan.

## Review

1. Reproduce each finding against source and check for other instances.
   Classify confirmed defects as introduced or pre-existing. Both block
   merge until resolved. Design preferences alone do not block merge.
   Record the evidence for fixes and for findings you reject. Review the
   changed boundary again after a consequential fix.
2. Read discussion, reviews and inline comments before marking ready and again
   before merge. Once implementation and selected local checks pass, mark the
   PR ready to trigger `chatgpt-codex-connector` review alongside CI. Use the
   [review fallback](docs/WORK_TRACKING.md#2-review-once-meaningfully) if needed.
3. Reply with the verified fix or disposition before resolving each thread.
   Address ordinary comments too. Merge only with authorization, sufficient
   review, resolved conversations and required checks on the final revision.
