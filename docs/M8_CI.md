# M8 hosted-runner qualification

This is a prerequisite investigation, not the PR B containment gate and not a
live execution service. See [accepted ADR 0019](adr/0019-hosted-linux-runners-are-requalified-not-image-pinned.md).

The owner chose GitHub Actions instead of installing virtualization on the
Windows development PC. `M8 runner qualification` uses a fresh standard
`ubuntu-24.04` VM, read-only repository permission, SHA-pinned actions, no
persisted checkout credential, and no model/provider secrets. The checkout
and evidence name the exact PR head, not an implicitly generated merge tree.

Provisioning is a visible workflow step, explicitly authorized by the owner:
install Ubuntu's fixed `bubblewrap=0.9.0-1ubuntu0.3` package using authenticated
APT metadata, create `m8-probe` without sudo authority, and load the reviewed
[qualification profile](../scripts/ci/constructicon-m8-bwrap.apparmor). A hosted
runner guard precedes provisioning. No sysctl or existing profile is changed.
The test and a private copy of bubblewrap live in a root-owned directory; the
test executes with a fresh environment as the service account. The runtime
imports no CI code, and no Windows security setting is modified.

The profile attaches only to `/opt/constructicon-m8-qualification/bwrap`, not
the system executable. The launcher may establish its namespaces; at payload
exec, an additional profile denies capabilities and further user namespaces.
Stacking retains the original confinement under no-new-privileges. A mandatory
named transition has no executable-profile search, fallback, or local policy
override. The launch profile permits namespace setup; the fixed bubblewrap
recipe, not these broad file rules, supplies filesystem/network isolation. Loading
uses `apparmor_parser --add --skip-cache`: an existing name is an error, not
permission to replace a profile. The probe verifies reviewed executable and
policy hashes and records the distribution-supplied AppArmor ABI digest.

The probe requires Ubuntu 24.04, enabled AppArmor, the global user-namespace
restriction still set to 1, non-set-ID bubblewrap, and effective policy
attachment. It attempts a benign launch with separate user/mount/PID/IPC/UTS/
network namespaces, no-new-privileges, dropped capabilities, and a read-only
sentinel. It checks namespace identities, UID/GID, private loopback, absent
host home/sysfs, denied writes, and denied nested bubblewrap. The kernel must
report the exact two-profile stack in enforce mode. A byte-identical
copy outside the policy's attachment path must fail with a permission refusal.
That negative probe never removes the system's policy.

UID/GID map columns are namespace-relative. The pinned bubblewrap's `--dev`
setup maps the service identity through zero in an intermediate namespace;
zero there is not host root. Nested bubblewrap must fail specifically at
namespace creation. The unprofiled copy may instead be stopped by capability
restrictions at loopback setup; its exact refusal stage is recorded. Only the
named operation's permission error counts, not an arbitrary failed command.

Only fixed benign diagnostics run here. Bounded subprocess timeouts and a
ten-minute job deadline are not a proof of the future hostile-output pump or
process-tree teardown. This diagnostic root mounts installed `/usr` read-only;
PR B still needs its small, immutable, content-pinned runtime root. The payload
is this PR's fixed diagnostic code, not a workload repository or model output.

The job uploads only `m8-qualification.json`, retained for seven days. It
contains selected public host facts and bounded diagnostics, not an environment
dump or a reusable credential. Unsupported or incomplete probes exit nonzero;
`qualified: false` is evidence of refusal, never a passing skip. Missing evidence
also fails artifact publication. Job and commit links belong in the PR report.

Local unit checks exercise refusal logic on Windows; they cannot supply Linux
evidence. After merge, `workflow_dispatch` allows requalification without a
code change. A green result qualifies only the observed prerequisites on that
job's host. It does not replace any accepted M8 physical test or provide an
always-on host for parked runs. No gateway has been provisioned.

Implementation references: [bubblewrap 0.9.0](https://github.com/containers/bubblewrap/blob/v0.9.0/bubblewrap.c)
for its device-setup mappings; [Linux UID maps](https://man7.org/linux/man-pages/man7/user_namespaces.7.html)
for reader-relative columns; [AppArmor exec transitions](https://github.com/torvalds/linux/blob/v6.17/security/apparmor/domain.c)
for named-stack selection versus a leading-`&` executable attachment search.

## Offline controller import proof

Every shard of the required `verify` job prepares the exact lock-selected
CPython 3.12 wheels in a separate acquisition step. It reuses the controller's
existing closure, wheel selector and SHA-256 validator. A network failure fails
that step with a safe package label and failure class; it is never a skipped
controller proof. The request timeout remains 120 seconds, with no automatic retry.

The following isolated-import step reads `M8_CONTROLLER_WHEELS` and validates
every file's actual bytes again, including cache hits. Missing or wrong-digest
files fail without network fallback. Wheel extraction, complete controller
assembly, the real `/usr/bin/python3.12 -I -S -B` imports and the outside-module
and unwritten-tree assertions remain required. Local byte tests do not replace
that Linux execution. No private-host procedure or dependency pin is changed.

## Verified release archive reuse

The required workflows cache only the pinned actionlint, Pi and Codex raw
archives and the pinned cosign binary, under exact version, Linux/x64 and
SHA-256 keys. The foundation lane checks cosign against its pin after
acquisition and again immediately before `verify-blob`. The Codex package's
`.sigstore` bundle is not cached and is still fetched from GitHub Releases. Cache restore/save
failures are best effort; acquisition, checksum checks and use remain required.
Every restored archive passes its checksum before extraction, and corrupt bytes
fail without extraction or cache publication. Saves follow successful acquisition
steps rather than waiting for the full job; existing download attempt budgets
and the Codex signature check remain in place. Cold or evicted entries still
need the official download route. Pull-request caches do not warm the default
branch, which must populate its own entries. These workflow and host-artifact
script changes alter retained launch artifact identity: future host use needs the
reviewed installation and qualification procedure; no existing host
qualification transfers to new bytes.

## Bounded APT provisioning

The containment, runner qualification and Pi local-read workflows run
`apt-get -q update --error-on=any` and the pinned bubblewrap install through
`scripts/ci/bounded_apt.sh`. Each command has a 120-second wall-clock bound,
with TERM to the command's process group at the bound and KILL to apt-get 10
seconds later. coreutils' KILL reaches only apt-get, so after a bound or kill
the wrapper kills the whole group. A download method that ignored TERM cannot
hold the step open. A refusal names the command and one of three reasons:
an expired bound (exit 124), a kill whose cause is not established (exit 137),
or apt's own exit status. It exits before runtime creation. A bound must be
written without leading zeros, because `timeout 0` means no bound. Without
`--error-on=any`, a transient fetch failure, such as a refused connection, is
only a warning. The flag also tightens admission: an unavailable unrelated
index, such as packages.microsoft.com, now fails provisioning.

The bound is a margin over 72 successful hosted jobs, not a proven minimum.
`apt-get update` took at most 26 seconds (median 5) and the install at most 5.6
seconds. In the #291 failure, apt stalled silently after a mirror fallback
until the 30-minute job budget expired. One stalled command now ends by 130
seconds, and a slow update followed by a stalled install by about 260. The
wrapper adds no retries; apt's own configured acquisition retries still apply.
Job and physical-invocation budgets and the package pin are unchanged.

`tests/test_bounded_apt.py` admits apt only as the bounded pinned pair in the
three provisioning workflows, and no `apt`, `apt-get` or `aptitude` use
elsewhere. Against a fake apt it checks:
- the refusals and kept statuses;
- a kill before the bound, never reported as a timeout;
- the process-group stop.

On hosted Linux, real apt with the workflow's update arguments is required. It
runs with host configuration and proxies isolated, against three local
fixtures:
- a valid local index, which must succeed;
- an index that accepts the connection and never answers, which must reach it
  and refuse at its own bound;
- a refused port, which must be named in the refusal.

These run in `verify` on `ubuntu-24.04`, the image the provisioning lanes use
for their own real apt. A descendant that leaves the process group
is outside the bound. The bound cannot make an unavailable mirror succeed.

## Pinned uv bootstrap

Every `setup-uv` step uses the commit-pinned v10.3.3 action with uv `0.13.7`
and that release's platform SHA-256. The archive is fetched from the Astral
mirror, with GitHub Releases as the fallback. The action refuses bytes that do
not match the provided checksum. `tests/test_uv_bootstrap.py` holds each step to
the pinned action, version and runner checksum. Bumping uv means changing the
version, both checksums and that test together. Before either archive route,
the action fetches the versions manifest. It tries the mirror, then
raw.githubusercontent.com, and a failure on both stops the step. The mirror is
a Cloudflare cache in front of GitHub Releases. For an uncached object it
therefore depends on GitHub too. There is no cross-run uv binary cache, so
every job still downloads uv.

## PR B: the separate containment gate

`M8 Linux containment` provisions its own scoped policy and immutable closure
under `/var/lib/constructicon-m8-launch`. It does not borrow the qualification
root or its result. The `m8-service` account has no sudo and runs the native
launcher, workspace, closure and recorded-executor suites. Missing prerequisites
are failures when `M8_CONTAINMENT_REQUIRED=1`; ordinary unsupported-host skips
never satisfy this job. The assertion-only mutation inventory runs separately.

Each physical lane has a thirty-minute ceiling: the earlier serial run
[34659442292](https://github.com/sushiHex/constructicon/actions/runs/34659442292)
took 19m39s against its former twenty-minute limit. This gives provisioning,
the accumulated suites, and evidence upload headroom; it does not renew any
invocation deadline or change fixture byte/connection limits. It is not a
target duration or permission to retry a failing test until it passes.

### Selection, isolation and timing

The stable `containment` check aggregates four independent hosted-runner lanes:

| Lane | Proofs |
| --- | --- |
| `foundation` | N3a store custody; N3b egress; N3c persistence, refresh and non-widening over that shared store; the N4-preparation proxy bridge, including the pinned binary's telemetry flush to a controlled peer; the zone's sealed catalog and environment file on production's own launch path; non-sudo launcher, workspace, acquisition, capture/recovery and duplex checks |
| `lifecycle` | N3c protected-root maintenance and packaged qualification; native startup, test-only provider placement and journal recovery; their mutation inventories |
| `combined` | Combined startup/mediation and Codex adapter; combined and N2 mutation inventories |
| `mediation` | Credential-free native mediation probes and their mutation inventory; common-runtime capture/gate lifecycles; native containment/capture/gate/duplex regression inventories; the generated credential-free Claude READ rehearsal |

Every lane provisions its own host, immutable runtime, service user and evidence
directory. Tests and mutants remain serial inside a lane; each mutant still
gets a fresh process. No deadline, test file or mutation inventory is removed.
The workflow inventory test pins that routing. Each pytest invocation reports
its ten slowest phases, and each mutant reports elapsed time, including failure
and timeout outcomes. Only assertion failures count as killed mutants.

The generated Claude READ rehearsal runs after mediation's other consumers. It
provisions and cleans up its own D2, controller, Claude, store, checker and drift
fixtures; it requires the common hosted-runner setup rather than foundation's
store or N4 fixtures. Moving this existing step off foundation redistributes the
same proof inventory within the unchanged four lanes and thirty-minute ceiling.

The protected-root N3c suite creates and removes per-test store roots; synthetic
launch sets belong to those same roots.
It reuses only that runner's immutable runtime and profiled bubblewrap, so its
genuine qualification holds can overlap foundation work on a separate host.
The N3c persistence suite still follows N3a/N3b on foundation; its shared-store
dependency and the N3c mutation inventory stay there. Evidence follows the lane
that produced it under the same upload patterns and retention.

For pull requests, the classifier from the exact base commit inspects a complete
committed merge-base-to-head diff; PR code cannot grant itself the prose-only
exemption. A missing base classifier selects the full set, including the PR
that introduces this optimization. A verified diff may select the
documentation path instead: only ordinary non-executable Markdown under `docs/`,
the explicit root prose files and the plan manifest qualify. Unknown paths,
type/mode changes and empty diffs select the full proof set; unavailable Git
evidence fails classification. Manual dispatch always runs all physical lanes.
Documentation selection checks archive completeness/digests and relative file
links; it does not claim to validate every Markdown anchor or external URL.
Its aggregate result explicitly says physical proof was not required, never
that physical containment passed. A failed or cancelled prerequisite cannot
become a successful aggregate. Aggregation also runs the exact base's policy,
not the PR's gate implementation. During introduction, when that base policy
does not yet exist, the bootstrap accepts only the successful full-proof shape;
it cannot grant a docs-only exemption. This does not make a modified workflow
definition trustworthy: workflow changes still require review as CI policy.
The ordinary repository `verify` workflow still runs on every PR.

### Stable merge checks

The main merge ruleset's required contexts are `verify-complete`, `qualify`
and `containment`. These are job check names, not workflow titles or individual
matrix entries:

| Check | Required successful evidence |
| --- | --- |
| `verify-complete` | every `windows-discovery` and `macos` job, all four `verify` shards with receipts that agree (one unsplit shard after a merge), and every entry of the portable `mutations` matrix (including the host-artifact inventory) |
| `qualify` | The unconditional hosted-runner qualification job, including evidence publication |
| `containment` | Successful exact-base classification and either successful docs validation with physical lanes skipped, or all four successful physical lanes with docs validation skipped |

The portable aggregate runs with `always()` and accepts only explicit success
from every dependency. Failed, cancelled, skipped, missing or unknown portable
results refuse; every matrix keeps `fail-fast: false`. Qualification runs on
every PR, including prose-only changes. The containment exemption remains the
exact-base policy described above. None of the workflows has a PR path filter,
so these stable contexts are emitted for both code and documentation changes.

Every `verify` shard collects the whole suite and all four must agree. Each one
divides the collected test files into the same four shares and runs its own with
`uv run python -m constructicon._verify --shard K/4`. It publishes a receipt only
if pytest passed and exactly that share ran. The receipt holds the number of tests, the number of
shares and a digest of the sorted test names in all four shares.
`verify-complete` refuses a missing or different receipt and names the shard.
Equal receipts mean that the shards divided the same tests in the same way. They
do not show that the collection was complete, because a cause common to all
shards would narrow each one alike. A shard therefore refuses to run unless
`PYTEST_ADDOPTS` is unset or empty. A shard without a receipt fails its own job,
even if pytest exited with code 0. Each shard log lists the count and digest of
every share, so different receipts can be traced to a share.

Four processes cannot show that one test file needs or breaks another. A pull
request can therefore pass although the suite fails in one process. After the
merge, the push to `main` runs the whole suite as `--shard 1/1`, in one process
and in the usual order, and reports such a failure there.

Required-check configuration is a separate repository setting, not established
by these workflow bytes. [PR #202](https://github.com/sushiHex/constructicon/pull/202)
merged the portable aggregate on 2026-10-15 as `ad6d52d`; its final reviewed
head `e634699` supplied the code-change proof with all three stable checks and
all four physical lanes successful. Docs validation was correctly skipped in
that run. At that merge, main's ruleset required resolved review conversations
but contained no required status checks; #202 changed no repository settings.
[Issue #201](https://github.com/sushiHex/constructicon/issues/201) owns the
current rollout evidence and acceptance state.

The separate docs-only [PR #207](https://github.com/sushiHex/constructicon/pull/207)
at `af58a8a380d2acfa3908cf8f619c90d5f8d72fc1` supplied the pre-enable docs
proof. [Containment run 38719708232](https://github.com/sushiHex/constructicon/actions/runs/38719708232)
recorded `SCOPE=docs`, `CLASSIFICATION=success`, `DOCS=success` and
`PROOFS=skipped`, then passed `containment` with the explicit summary
"physical proofs not required: verified prose-only changes".
[Qualification](https://github.com/sushiHex/constructicon/actions/runs/38719708110)
and [verification attempt 2](https://github.com/sushiHex/constructicon/actions/runs/38719708184/attempts/2)
also passed, including `verify-complete` and every portable mutation job.
Attempt 1 failed correctly because a fixture's local Git clone exited 128,
making a mutation result NOT PROVEN. The cause remains unknown and missing
diagnostics are tracked in [#208](https://github.com/sushiHex/constructicon/issues/208);
attempt 2 does not explain the earlier failure. This docs proof demonstrates
the exemption, not new physical containment evidence.

The [settings readback](https://github.com/sushiHex/constructicon/issues/201#issuecomment-6190367884)
at 2026-10-15 10:52:58 UTC confirmed active ruleset `23742805` requires these
exact three contexts, each bound to GitHub Actions (App ID `15368`).
`strict_required_status_checks_policy=true` requires testing against the latest
base. Both the ruleset and effective main-branch APIs matched the reviewed
configuration. The complete existing pull-request rule, including mandatory
resolved review conversations, was preserved. The bypass list remains empty
and the API reported `current_user_can_bypass: never`.

Configuration readback does not by itself prove GitHub blocks an otherwise-ready
PR while an applicable check is pending or failed, or permits its merge after
positive completion. Those behavioral observations and the final merged docs
record remain separate acceptance evidence in #201. Passing workflow-policy
unit tests proves aggregate logic, not GitHub enforcement. A green aggregate
does not grant merge authority or replace independent review. Workflow
definitions remain reviewed CI policy, not a security boundary against
arbitrary PR-head rewrites.

This avoids rebuilding a physical lab for prose-only changes. Runner isolation
reduces the serial critical path for code changes, at the cost of repeated host
provisioning. The pre-split baselines are runs
[35548285699](https://github.com/sushiHex/constructicon/actions/runs/35548285699)
and [35544549472](https://github.com/sushiHex/constructicon/actions/runs/35544549472),
both about 24.5 minutes. New-head timings and total runner cost belong in the
optimization PR's evidence, not an assumed speedup.

The closure contains curated Python/Git and their runtime libraries, plus the
standalone reaper. Content, topology and permissions contribute to its digest;
the service cannot rewrite it. Root-owned installation and every ancestor are
checked. Provisioning stays an explicit disposable-host operation, not code
an unavailable adapter runs to repair its environment.

Each seven-day `m8-containment-<run>-<attempt>-<lane>` artifact includes
`m8-runtime.json` (the same
inventory hashed by the launcher, executable/policy/ABI digests), `m8-host.txt`
(commit, lane, observed image/kernel/service/profile facts), and the evidence
produced by that lane. The foundation lane supplies `boundary.json`
(selected child namespace, mount, descriptor, ID-map, device and limit facts).
It never captures the host environment or credentials. Read these alongside
all four lanes' exact test and mutation results: files alone are not a passing gate,
and an earlier job does not qualify a later rolling image.

PR B's portion demonstrates the networkless boundary, not an always-on execution
host, provider gateway, live subscription login, candidate import, or gate
implementation. The additional slice proofs below are separately required.

## PR C: capture on the same native boundary

PR C extends this job with real Git pack verification, hostile staging
metadata, READ export, public capture/counterfactual lifecycles, repeated
cancellation, and literal controller-death seams. The paused publisher probe
lets recovery finish before the old process attempts its Git transaction.
A stopped trusted importer proves its inherited guard outlives Python owner
death; the successor cannot remove the quarantine until that child quiesces.
The separate `check_m8_capture_mutations.py` inventory changes code objects in
isolated test processes. Assertion failures count; skips, timeouts, or broken
mutation instruments do not. Both PR B and PR C inventories must pass.

Contained Git and its system-Python bootstrap use the launcher's existing
fixed-artifact rule too: executables and ancestors must be root-owned and
not service-writable. The application venv is not selected for bootstrap. A
service-owned executable is unavailable, even with its write bits cleared.
Operators replace tools between deployed worlds, not during a running one;
new installed content requires a new admitted revision. These are the same
trusted-runtime assumptions as the launcher, not protection from a privileged
operator modifying a live installation.

These additions do not offer a live model route or execute candidate gates
on the host. The original PR B evidence proves its boundary only; capture
claims require the new exact-head tests and their mutation results.

## PR D: checks on the same native boundary

PR D adds mount-free runtime identification, exact prepared-snapshot checks,
hostile repository code, stdout/stderr bounds, repeated cancellation and real
owner-death recovery. The public lifecycle proves heartbeat advancement while
checks run, then no successful checkpoint or attestation after cancellation or
ownership loss. Recovery before first verification needs no candidate or base.
It refuses a changed storage locator before cleanup. A positive public-control
lane also installs the gate's exact subject through the same-world merge effect.
Private launcher exit evidence distinguishes setup failure from legitimate
check exits 125--127 without trusting repository output.

`check_m8_gate_mutations.py` independently challenges phase separation, runtime
drift, physical READ mounts, output truthfulness, exact exported bytes, control
observation, cleanup/closure and assembly. The B, C and D inventories all remain
mandatory; a skip or broken instrument never counts as a killed mutation.
These are credential-free gate proofs, not provider-route or live-adapter proof.

## Bounded duplex transport

The same containment job exercises `test_linux_duplex.py` and the portable
`test_process_io.py` laws. The real peer generates a fresh challenge, waits for
a computed response, and confirms it; the same conversation runs against a
scripted double. EOF, cumulative limits, stalled peers, cancellation, callback
and cleanup failures exercise the existing launch owner. The real controller-
death fixture also runs in duplex mode and observes descendant reaping and
guard retention, not merely a stopped heartbeat.

`check_m8_duplex_mutations.py` adds assertion-only checks without replacing any
existing inventory. The artifact includes `duplex-progress-*.json`: actual
launch revision, captured byte evidence, exit observations and termination
flags. Read it with `m8-host.txt` and the exact job results. These are byte-
transport proofs, not evidence of a native CLI's startup control, journal
recovery, network reachability or subscription authentication.
