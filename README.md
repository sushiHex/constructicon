# Constructicon

[![verify](https://github.com/sushiHex/constructicon/actions/workflows/verify.yml/badge.svg)](https://github.com/sushiHex/constructicon/actions/workflows/verify.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**Several agents finish at the same time, and none of them tested its work together with
the others'.** `constructicon-land` lands a branch only if the exact merge passes your tests.

```bash
cd your-project
uvx --from git+https://github.com/sushiHex/constructicon constructicon-land my-branch -- python -m pytest
```

It makes the merge in a private repository, runs your command in a new checkout of exactly
that merge, with the packages that the merge itself declares, and prints the fast-forward to the
tested commit. The tool itself never moves
your branches or edits your files. Branches that you land one after another are tested on
top of each other, even before you take the first one.

You need [uv](https://docs.astral.sh/uv/), Python 3.11 or newer, and Git 2.38 or newer.
There is no account, no API key, no service, and nothing to install first, not even your project,
unless Poetry or PDM manages it.
Your command runs as you, with no sandbox.
To pin a version, add `@` and a commit to the address. If you use it often,
`uv tool install git+https://github.com/sushiHex/constructicon` makes `constructicon-land`
enough, which is how the rest of this page writes it.

## See it refuse a merge that Git accepts

`main` has prices in dollars. One branch changes them to cents. Another adds a
basket that counts in dollars. Both pass their own tests. On Windows, use Git Bash.

```bash
git init -q -b main shop
cd shop
echo "def price(): return 3" > price.py
echo "import price; assert price.price() == 3" > check_price.py
echo "import glob, runpy; [runpy.run_path(f) for f in glob.glob('check_*.py')]" > checks.py
git add .
git commit -qm "Prices in dollars"

git switch -qc cents
echo "def price(): return 300" > price.py
echo "import price; assert price.price() == 300" > check_price.py
git commit -qam "Prices in cents"

git switch -qc basket main
echo "import price; assert 2 * price.price() == 6, 'two should cost 6 dollars'" > check_basket.py
git add .
git commit -qm "Baskets"
git switch -q main

uvx --from git+https://github.com/sushiHex/constructicon constructicon-land cents -- python checks.py
uvx --from git+https://github.com/sushiHex/constructicon constructicon-land basket -- python checks.py
```

The first branch lands. You get the tested merge, and the command to take it:

```text
python checks.py: passed

Landed on refs/constructicon/main: 5f0c…
main has not moved. Its owner looks at what is new, and takes exactly that tested commit:

    git diff main..5f0c…
    git merge --ff-only 5f0c…
```

The second does not land, although `git merge` would take it:

```text
python checks.py: failed
...
AssertionError: two should cost 6 dollars

Not landed. This command changed none of your branches or files.
```

Such a break is rare. In the history of one of our projects, 27 pairs of branches that were
open together merged without a conflict, and the tests passed for all 27.

## Why not just merge and run the tests?

For one branch, do that. This command helps when several branches are ready at once.

- When the tests fail, your `main` and your folder are as before. There is nothing to undo.
- Two agents that each rebase on the same `main` and pass have not tested each other's work.
  Here the second one waits, and is tested on top of the first.
- The tests run in a new checkout of the merge, also when your project is installed in
  editable mode. In your own folder, a file that you never committed can make them pass.
- The tests get a new environment, so a package that only you have does not hide a mistake. The
  verdict itself is no better than that of the same tests in a new Git worktree with a new
  environment. [We compared them](tests/e2e/traps/README.md#the-same-merges-without-constructicon-land).
- A merge queue on your Git host does this for pull requests. For a team on several
  computers it is the better choice. This command needs no pull request and no server.

## Use it in your project

| Your project | Command |
| --- | --- |
| Python, with uv, `pyproject.toml`, `setup.py` or requirements files | `constructicon-land my-branch -- pytest` |
| Python, managed by Poetry, after `poetry install` | `poetry run -- constructicon-land my-branch -- pytest` |
| Python, tested with tox | `constructicon-land my-branch -- uvx tox -e py` |
| Lands on another branch than `main` | `constructicon-land my-branch --onto develop -- pytest` |
| Lands on GitHub, by a push or a pull request | `constructicon-land my-branch --onto origin/main -- pytest` |

Each merge is tested in a new environment. uv makes it beside the checkout, from the merge's own
`uv.lock`, `requirements.txt` or `pyproject.toml`, as in a new clone. The packages and programs of
your own environment do not count, so a merge that forgot a package is refused. So is one whose
`uv.lock` names other packages than its `pyproject.toml`: run `uv lock` in the branch and commit
the file. You need not install anything first.

Your own environment only tells how you install the project: with which Python, and with which
extras, groups and requirements files. One of these counts when you have all of its packages, and
not each of them for another reason. When that is not clear, the answer says so. Your own
environment is the active one, or else the `.venv` in your project's folder. If you have none of
these extras, groups and files, the command takes one that has the program that you typed, or
pytest if you have that. In a clone where nothing is installed yet, it takes those that are named
after tests. An answer that a new environment gave says how that was made, and which packages only
your own has.

When a merge fails there, the same command runs on the commit before it, in an environment that
is made in the same way. If that passes, the merge is at fault. So a branch has to declare each
package that it begins to use, also one for the tests: in an extra, a group or a requirements file.
When you do not want that, start the command with the path of your own Python, as in
`.venv/bin/python -m pytest`. Then your packages count, and the answer warns you.

If that commit fails too, and passes with your own packages, your project can need something that
its files do not declare. Then the command runs on it a few more times, for up to an hour, to find
which of your packages it needs. The merge gets these, with what they need themselves, and no
others. One that fits what that commit declares, but not what the merge declares, is left out. The
answer names them. When the merge still fails, it is refused. Declare them, and a new clone has them
too.

A test can skip itself where a package is not there. So when a merge passes, but you can have
installed an extra, a group or a requirements file that the new environment does not have, the
command runs once more with that too.

In these cases too the tests run with your own packages, and the answer says so:

- your command starts with the path of a program, such as `.venv/bin/python`;
- Poetry or PDM locks your packages, and there is no `uv.lock`;
- your Python comes from conda;
- the project has none of the files `pyproject.toml`, `setup.py` and `requirements.txt`.

Then only your own project's files come from the merge. When a package is installed that the lock
file of the merge does not have in the same version, the command refuses, because the tests could
pass only on your computer. Without a lock file it cannot know.

A command that starts with `uv run` works too. Then uv makes the environment in the checkout. Of
your variables for uv, only those count that say how it finds packages and Pythons, such as an
index or a cache. Its own configuration file counts too. When one of them makes uv change
`uv.lock`, as another index does, a good merge is refused.

Some things on your computer count in every case, because a new environment does not replace them:
your variables, files in your home folder such as `.gitconfig`, and programs in the other folders of
your `PATH`, such as one from `uv tool install`. A test that needs one of those passes only for you.

## Let your agents use it

Put this in your `AGENTS.md` or `CLAUDE.md`, with the command from the table that fits your
project:

```text
When your branch is committed and ready, run: constructicon-land <your branch> -- pytest
Exit code 0: it landed, and you are done. Do not merge into main or move it.
Exit code 1, and the last line starts with "To go on": it did not land. Do what that line says.
Any other end says nothing about your branch. If your command was right, stop and report the output.
```

Several agents can run it at the same time, each in its own worktree. They wait for
each other, and each branch is tested on top of the ones that landed before it. When
you want them, `constructicon-land --list` shows every landing of this repository, the newest
last, and what its check said. After the two branches of the shop above, it says:

```text
23 Dec 21:48  landed, waits for main  d4efe3f6b314 (cents) Prices in cents
              python checks.py: passed
23 Dec 21:48  refused                 2299d8d93ba2 (basket) Baskets
              python checks.py: failed: AssertionError: two should cost 6 dollars

main has not moved. Its owner looks at what is new, and takes exactly that tested commit:

    git diff main..15b40b1ad2a7cde32023250a11f67f006a83a07e
    git merge --ff-only 15b40b1ad2a7cde32023250a11f67f006a83a07e
```

The two commands take all of them at once. They name the commit, so what lands while you look
stays out, and is in the next list.

To keep an eye on all branches, type `constructicon-land --page ~/landings.html` and open that
file in a browser. It says first what needs you, such as a repair or a doubted landing, then what
waits, what is tested now and for how long, what was refused and why, what landed, and which
command to type next. While a crew of `--repair` works, the page and the list name its branch,
what it does now, the round and its command line, and the page asks you to do nothing with that
branch. It also says what the time of each landing went to, such as your command, its environment
or the record, and how long each crew worked. Of Claude Code and Codex it can say the tokens too,
when the crew's command prints their JSON. The command rewrites the file every 2 seconds until you
press Ctrl+C. It changes nothing in your repository. There is no server, and the page loads nothing
from the network. When nobody rewrites it any more, it says so.

When a branch is refused, `constructicon-land my-branch --why -- pytest` looks for the change
that it fails with. It tests the branch with some of the others at a time. It names a change only
when the whole merge fails twice, and passes without that change. It lands nothing. It runs your
command at most 30 times, fewer for few changes, and other landings need not wait for it. The exit
code is 1 when it names a change or the branch fails alone, 0 when the whole merge passes now,
and 2 when nothing is proven. The answer is right only if your command always gives the same
result.

To let an agent repair a refused branch, name its command line, the crew:
`constructicon-land my-branch --repair "claude -p --permission-mode acceptEdits" -- pytest`.
Put your whole suite after `--`, because a repair can break what no test there covers, and land.
When it is slow, do not name fewer tests there. `--focus "pytest -q tests/test_prices.py"` before
`--` can save one run of it. The first repair runs that diagnostic in a separate checkout. A
failure goes straight to the second crew. Otherwise the full check runs. The last attempt always
needs the full check to land.
Use shell-style quoting inside the option on all platforms. No shell expands the arguments.
The page lists crew-reported costs for each call in a multi-call
repair. Missing amounts stay unknown even when another call reported a price.

The crew gets the refusal and a list of up to twelve changed paths on its standard input.
It works in a checkout of the merge, with an environment of its own, for at most 30 minutes. Its change becomes one commit in the new branch `my-branch-repair`,
and lands when your command passes on it. If that is refused, a second crew tries, and no third.
Your branches, folder and environment stay as they are. Only an old `my-branch-repair` goes away,
if your branch, `main` or a landing has all of it. A conflict starts no crew. When the crew
changed a test, a setting or another file that is not program code, or a test inside a program
file, nothing lands until a person has looked at it. A change in a function or class with a `>>>`
example usually counts as one of a test. These rules know tests by common names and
words. They catch mistakes, and not an agent that wants to cheat. `main` does not move until its
owner takes the landing. A pass does not prove that the repair is in the right place: look at it
before you take it. The crew runs as you, **with no sandbox**. What it started stops when it ends,
and all of it stops with the command, also when the command is killed. Two kinds of helpers go on:
on macOS one with a session of its own, and one of another user, such as `sudo` starts.

To get a tested repair from a report about a fault, name a new branch, the text file and two crews:
`constructicon-land fix-tea --fix report.txt --test CREW --repair CREW -- pytest`. The first crew
writes a test, on top of what has landed. It may only add lines, only to tests, and not to a
setting such as `conftest.py`, which can switch other tests off. Then your command must fail with
this test and pass without it. If not, nothing lands and no branch is made.
The second crew repairs the program as above, and `fix-tea-repair` lands. It has one commit for the
test, which is also in `fix-tea`, and one for each round of the repair. If this crew changes the
test, a person looks first. All this proves that your command failed with the test and passes now,
not that the test shows the fault you meant: read it before you take it. Both crews do what the
report says, so read one from a stranger first.
For several reports, start one such command for each at the same time. The crews and the runs that
prove a test work side by side, and only the landings wait for each other.

To test all of them together once more, perhaps with more tests than the agents ran, land any
of them again with that command. To leave one out, give them all up with
`constructicon-land --drop`, and land the others again. A branch that has merged that landing does
not land then, also not a repair that a crew made on top of it. The answer names the work that
would come back. A branch that has merged the other branch itself does bring it. Use `--drop` also after you removed work from `main`. A landing that has this work, or is
itself what you removed, counts as one that you have not taken yet, and brings it back.

We tried this with three agents at once on a small shop. One changed prices from
dollars to cents. The others added a discount and a receipt, in dollars, with tests that
passed. Git merges the three without a conflict, and then 3 of the 5 tests fail. With the
lines above, the two late agents were refused, repaired their own branches and landed
them, and all 5 tests pass.

An agent in another project of ours followed this README for
[two repairs of its own](https://github.com/sushiHex/hardline-mcp/pull/152). Both landed,
each tested with the whole suite of about 1,500 tests, the second on top of the first.

The agents of this repository land their branches with it too, each with the whole suite of about
14,000 tests. No two of these branches broke each other. The command refused one for a mistake of
its own, a test that needed the Python of one computer, and others for gaps that `main` already had.

## Show in every clone what was tested

Each landing leaves a proof in your repository: a commit under `refs/proofs/` on top of the landed
one, with the same files. It has your command, the last line that it printed, and how its environment
was made, with the packages. Folders of your computer are left out, but one with a space in its name
can keep a part of that. The command and that line can have anything else in them too, so look at
the proofs before you push them the first time. The push also publishes the landed commits
themselves, even those that wait or were dropped:

```bash
git for-each-ref --format="%(parent) %(contents)" refs/proofs/v2
git push origin 'refs/proofs/v2/*:refs/proofs/v2/*'
```

This gets them in another clone:

```bash
git fetch --no-prune origin 'refs/proofs/v2/*:refs/proofs/v2/*'
```

Then `constructicon-land --list` works there without a network. It shows the landings, and then what
each branch that a proof names really has, such as `main`, or `origin/main` as you last fetched it.
One line counts the commits since the first one with tested files: how many were tested
exactly, how many have only the files of a tested one, as after a squash, and how many have no proof.
Below it are the newest 20. A merge counts as one commit. "Tested" means by the command that the
proof names, which can be less than your whole suite. No proof does not mean that a commit is bad:
nothing here shows that it was tested. A proof is a record and not a signature. Everybody who can
push to your repository can write one.

## What it does and does not do

- The exit code is 0 when it landed, 1 when the merge was refused, and 2 when
  nothing could be decided. The output says why. 0 always means that this command passed
  on the commit that is named, also when the branch had landed before.
- If it is killed, type the same command again. It runs your command again, because a
  package may have changed since, and it lands once.
- A command that takes longer than one hour is stopped, and nothing is decided. Then use one
  that takes less time, for example with fewer tests.
- If `main` gets other commits before you take a landing, the next run first tests the two
  together. Only when they break does it stop and ask the owner of `main`, who can also
  give up the landings with `constructicon-land --drop`.
- It lands on your own `main` as it is, and only says when that is behind its remote, as you last
  fetched it. With `--onto origin/main` it fetches first and lands on exactly what the remote has
  then. When it cannot fetch, it decides nothing. It pushes nothing, and prints the push to type, and
  one for a pull request. What waits for `origin/main` waits only until somebody else moves that, also
  by a squash. Then the next run names what has to land again. Git refuses the push when the remote
  got something else since the test. But if somebody takes a landing out there again, by setting the
  branch back, it waits again, and the next push brings it back. `git diff` shows it.
- Your command runs as you, **with no sandbox**. Do not use it on code you do not trust.
- It names the new or changed Python files that it did not see running. A file that ran is
  not proof that its new behaviour is tested. With tox it cannot see which files ran.
- One branch can add a test while another one changes which tests run: a pattern, a folder, a mark.
  Git merges them, and nothing runs that test any more. So a test that one side added or changed,
  and that passed there, has to run in the merge too, or the merge is refused. Merge the other side
  and make your command run it, or turn it off there on purpose. Each branch can still turn off a
  test that the other one did not touch. This works for each test of pytest and unittest, and for
  the whole file with another tool that is written in Python. It cannot see it with tox, for a test
  in a docstring, or when only a data file of a test changed. To find out, your command sometimes
  runs on one side alone too, which takes its time once more.
- It tests committed files only. A file that Git ignores, such as `.env` or a
  generated `_version.py`, is not in the merge. Your environment variables are there,
  so a test can get its settings, or the path of its data, from one.
- The checkout is as CI makes it for a pull request: the merge is checked out detached, and
  `main` is at its commit from before the merge. So `git diff main...HEAD` shows the change. With
  `--onto origin/main` only `origin/main` is there, and not `main`.
  A command can use it to run the changed tests first, so that a bad branch is refused early.
  The history and your tags of now are there, and no remote. What your command does with Git
  there changes nothing in your repository.
- Your command may leave a new file in the project's folder, such as a `test.db`, only when a
  committed `.gitignore` names it. Any other new file is refused, and so is a changed or
  deleted file of the merge. The command looks at the end, so it does not see a file that was
  changed and put back. `__pycache__` never counts. With `uv run` or in a new environment, these
  need no line in `.gitignore`: `.venv`, a missing `uv.lock`, and the folders `.egg-info`,
  `.pdm-build`, `build/lib` and `build/temp` of a build. Its other files do, such as a `.so`.
  When a build changes a committed file, such as a `_version.py`, the merge is refused.
- An ignored file that your command makes can come from outside the merge, such as from a
  cache on your computer. Then the tests can pass here and fail elsewhere.
- Your command may test another folder than the checkout, such as one that a container has
  mounted. This tool cannot know. It only says when it saw none of the changed Python files run.
- A test that skips itself proves nothing. A landing shows the last line of your command,
  where pytest and unittest say how many tests they skipped.
- On Windows, uv cannot install into a path of more than 260 characters. The path of the checkout
  is longer than that of most projects, so uv can fail there and a good branch is refused.
- A landing is a merge commit without a signature. If your project wants a linear
  history or signed commits, this is not for you yet.
- The worktrees of one repository share the order of landings. Separate clones do not.
- It has made mistakes, and [our scoreboard](tests/e2e/traps/README.md) has a row for each that we
  know: it lands 3 of 77 broken merges on Linux and 3 of 77 on Windows, and refuses 6 of the 77
  good ones on Linux and 6 on Windows. A test keeps these numbers true. Other causes can still
  fool it. If you find one, please tell us.
- Submodules and shallow clones are not supported. Git LFS files stay pointers.
- It keeps its state in `.constructicon/land` in your home folder, with your commands and
  their output, and the landed commits under `refs/constructicon/` and `refs/proofs/` in your
  repository. The checkout is in the folder `constructicon-land` in your home folder while your
  command runs.

This is a developer preview. If it refuses a good branch, please
[open an issue](https://github.com/sushiHex/constructicon/issues/new/choose).

## What it is built on

Constructicon runs software engineering workflows that combine agents, human
decisions, and Git changes. It validates the plan before execution and records
what ran, who approved it, and what changed. A paused workflow can resume from
its journal after a restart.

**Developer preview** · [Python engine](#use-the-engine-from-python) · [How it works](#how-it-works) · [Implementation status](#what-is-implemented) · [Documentation](#documentation) · [Contributing](#contributing)

| I want to… | Start here |
| --- | --- |
| Run my first workflow | [Run and replay the two-file example](#run-a-small-workflow). |
| Review a Python change without credentials | [See coverage and record a decision](docs/CHANGE_REVIEW.md#open-a-change). |
| Connect an agent | [Use the MCP control plane](#agent-control-through-mcp) to inspect and operate runs. |
| Build a component or workflow | [Explore the authoring guide](docs/CONTRIBUTING.md#authoring-components-and-graphs-l3l4) and [examples](examples/). |
| See where the product is going | [Product direction and milestone outcomes](docs/WORK_TRACKING.md#product-direction) |
| Pick up project work | Check [open issues](https://github.com/sushiHex/constructicon/issues), [milestones](https://github.com/sushiHex/constructicon/milestones), and [active PRs](https://github.com/sushiHex/constructicon/pulls). |

## Why Constructicon exists

An agent's proposal, a successful check, a human approval, and an installed
change are different facts. Constructicon keeps the relationships between
them explicit and recoverable:

**What exact plan ran, against which component world, what evidence passed, what
changed, and can the answer survive a crash or retry?**

The model may change. The execution, recovery, and authority laws do not move
into the model or its provider.

### The central promise

**Within Constructicon's Git authority, proposed code reaches a protected ref
through one exact, attested, idempotent Git transaction.**

Gates run against the prepared merge commit into the current base.
`merge_verified` installs that exact commit. A moved base, missing evidence,
forged result, mismatched subject, or failed check moves nothing.

## How it works

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/assets/how-it-works-narrow-dark.svg">
  <source media="(max-width: 600px)" srcset="docs/assets/how-it-works-narrow-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/how-it-works-dark.svg">
  <img alt="How Constructicon works in four stages: admit, run and recover, prove, apply once. The flowchart below carries the same content as text." src="docs/assets/how-it-works-light.svg" width="100%">
</picture>

<details>
<summary>The same flow as a text diagram</summary>

```mermaid
flowchart TD
    A["Agent, MCP client or Python SDK"] -->|proposes| P["Strict Ref · Graph · Loop"]

    subgraph admit["Admission: deterministic code"]
        P --> C{"Resolve references, bindings,<br/>versions, loops and grants"}
        C -->|invalid| R["Typed rejection<br/>nothing runs"]
        C -->|valid| M["Sealed ExecutionManifest<br/>one pinned world_hash"]
    end

    subgraph run["Execution: journaled"]
        M --> W["Walker runs only the manifest<br/>through capability-scoped executors"]
        W <-->|"park · durable reply"| H["Humans advise and approve<br/>through typed mailboxes"]
        W -.->|"after a crash: resume from checkpoints,<br/>reconcile unknown effects first"| W
    end

    subgraph prove["Proof: minted by the journal, not the agent"]
        W --> K["CheckResult<br/>gates run on the prepared merge commit"]
        K --> T["Attestation<br/>for this exact subject"]
    end

    T --> G["merge_verified<br/>one exact, idempotent Git transaction"]
    G --> E["EffectReceipt<br/>what actually happened"]
    K -.->|"failed check"| X["Nothing moves"]
    G -.->|"base moved or<br/>evidence missing"| X
```

</details>

Agents may author the work and its structure. They do not get to decide that
their own work is safe, mint their own proof, or grant themselves more
authority.

### Core guarantees

- **Intent compiles. Execution is sealed.** Admission resolves references,
  bindings, versions, loops, and grants into one immutable manifest. The walker
  executes only that manifest.
- **Authority is physical.** LLMs propose. Deterministic code validates,
  executes, reconciles, and disposes.
- **Effects carry proof.** Irreversible actions require a journal-minted
  attestation for the exact subject and sealed world.
- **Crashes are normal.** Completed invocations resume from checkpoints.
  Unknown external outcomes are reconciled before anything is repeated.
- **Versions do not drift.** Definitions are immutable, runs pin one
  `world_hash`, and new versions affect future runs only through promotion.
- **Learning produces candidates, never mutations.** A component cannot rewrite
  itself, promote itself, or define its own exam.

### Humans are participants, not side channels

Journal-backed mailboxes carry typed requests, replies, and acknowledgements.
A run can park while waiting for advice or approval, release its invocation
resources, and wake from the durable reply after a process restart. Advice and
approval have separate authority; a human decision does not replace evidence
from deterministic checks.

`panel()` composes ordinary graph nodes with explicit membership and mapped
fan-in. The standard quorum aggregator evaluates typed member results under
an explicit policy. Human members use the same channel contracts; there is no
panel-specific scheduler. See [channels and panels](docs/ARCHITECTURE.md#channels).

### One executor seam, multiple kinds of backend

Claude Code, Codex, and Pi are the initial integration targets, not a closed
provider list. Future cloud APIs and local models can enter through compatible
task harnesses implementing the existing `Executor` / `ExecutorProvider`
contracts. Provider configuration, authentication, and native stream decoding
belong in the adapter; the graph language and walker do not grow provider
switches. An adapter is interchangeable only where it can enforce the admitted
capabilities.

Subscription reuse has bounded, revision-specific historical evidence for Codex
and Claude Code, **not general production availability**. Pi's evidence is a
pinned local model on a disposable hosted Linux runner, not a vendor account.
Accepted [ADR 0021](docs/adr/0021-subscription-executors-bind-operator-stores.md)
selects an operator-bound subscription route for the explicit v3 profile;
gateway v1 under ADR 0018 is unchanged and unselected. The
[authentication record](docs/designs/EXECUTOR_AUTHENTICATION.md) holds the
evidence; nothing authorizes copying desktop credentials or silently
substituting API billing.
See [adding an executor](docs/CONTRIBUTING.md#adding-an-executor-l1).

## Use the engine from Python

```bash
git clone https://github.com/sushiHex/constructicon.git
cd constructicon
uv sync --dev --python 3.11
```

To follow a proposed change through capture, trusted checks and recorded
acceptance or refusal, run the existing
[credential-free maintenance rehearsal](docs/CONTRIBUTING.md#rehearse-a-maintenance-contribution).
It uses scripted native input and disposable Git state, not a model login or
your working repository as a merge target.

For a runnable workflow that compares committed Python changes, parks for
operator advice and completes after a process restart, follow the
[durable change-review example](docs/CHANGE_REVIEW.md). It needs no model
login and reports the existing metering fields without inventing usage or cost.
The same guide includes a [bounded multi-file workflow](docs/CHANGE_REVIEW.md#review-a-bounded-file-batch)
with one durable batch run, per-file replies and read-only status across restarts.
[Open two commits](docs/CHANGE_REVIEW.md#open-a-change) to see up to 64 changed
Python paths within the byte limits. Select up to 16 new or modified files for review. A local
HTML snapshot and versioned JSON show outstanding requests, uncovered paths
and the next action. Record a private decision even without a run.

Run results retain observed usage by source. A known token subtotal can coexist
with unknown charges or incomplete usage. See the
[metering contract](docs/adr/0024-retain-native-executor-metering.md).

### Run a small workflow

This example executes a deterministic Python task. It needs no model login,
executor service, or protected Git repository.

Definitions must be importable after restart. Create `demo_component.py` in the
repository root:

```python
from typing import Annotated

from pydantic import BaseModel

from constructicon.sdk import port_type, task


class Issue(BaseModel):
    title: str


class Brief(BaseModel):
    title: str


@task("demo/triage", output="brief")
async def triage(
    issue: Annotated[Issue, port_type("demo/Issue")],
) -> Annotated[Brief, port_type("demo/Brief")]:
    return Brief(title=issue.title)
```

Then create `demo.py`:

```python
import asyncio
from pathlib import Path

from constructicon.api.control import ControlPlane
from constructicon.api.system import Constructicon
from constructicon.core.control import (
    ADMIN_SCOPE,
    OPERATE_SCOPE,
    READ_SCOPE,
    AuthenticatedActor,
    PromotionCommandResult,
    RegistrationCommandResult,
    RunResultPreviewV3,
    RunSubmission,
)
from constructicon.core.run import RunStatus
from constructicon.sdk import flow
from constructicon.substrate.journal.sqlite import SqliteJournal
from demo_component import triage


async def main() -> None:
    state_dir = Path(".constructicon")
    state_dir.mkdir(exist_ok=True)

    journal = SqliteJournal(state_dir / "demo.db")
    system = Constructicon(journal=journal)
    control = ControlPlane(system=system, store=journal)
    launcher = AuthenticatedActor(
        actor_id="static:demo-launcher",
        auth_method="static",
        scopes=frozenset({READ_SCOPE, OPERATE_SCOPE, ADMIN_SCOPE}),
    )
    await control.startup()
    try:
        registered = await control.registry_register(
            launcher,
            definition=triage,
            idempotency_key="demo-register-triage-v1",
        )
        assert isinstance(registered, RegistrationCommandResult)
        promoted = await control.registry_promote_initial(
            launcher,
            component=registered.component,
            version=registered.version,
            idempotency_key="demo-promote-triage-v1",
        )
        assert isinstance(promoted, PromotionCommandResult)

        workflow = flow("demo/issue-to-brief", triage)
        submitted = await control.runs_start(
            launcher,
            proposal=workflow.definition.body,
            inputs={"issue": {"title": "Fix the flaky retry"}},
            idempotency_key="demo-run-1",
        )
        assert isinstance(submitted, RunSubmission)
        async with asyncio.timeout(30):
            while True:
                result = control.runs_result(launcher, submitted.run_id)
                assert isinstance(result, RunResultPreviewV3)
                if result.status not in (RunStatus.PENDING, RunStatus.RUNNING):
                    break
                await asyncio.sleep(0.05)
        assert result.status is RunStatus.SUCCEEDED, result.model_dump_json()
        print(result.status.value, result.outputs)
    finally:
        await control.shutdown()


asyncio.run(main())
```

Run it:

```bash
uv run python demo.py
```

Expected output:

```text
succeeded {'brief': {'title': 'Fix the flaky retry'}}
```

Run the unchanged example again to replay the same command keys and read the
same completed run. If you change a command's arguments, give that operation
a new idempotency key; reusing a key with a different request is a refusal.

`@task`, `flow`, `component`, `harness`, `loop`, and `panel` are authoring sugar only.
They immediately lower to the same canonical `Ref | Graph | Loop` contracts
used by strict agent-authored JSON. There is no privileged SDK workflow model
and no trusted bypass around admission.

## Agent control through MCP

Install the optional MCP adapter and start a local stdio control plane:

```bash
uv sync --extra mcp --dev --python 3.11
uv run --extra mcp constructicon-mcp --database .constructicon/constructicon.db
```

The MCP adapter is a thin transport over the same typed `ControlPlane`.
Mutating operations require caller idempotency keys, bounded responses use
revision-pinned pagination, and full immutable records remain available by
reference. Local registration and initial promotion are intentionally Python
launcher operations, not MCP tools.

The CLI does not provision executor or channel capabilities. Assemble those in
a Python launcher; persisted definitions do not substitute for live capability
bindings. The same MCP surface exposes human inboxes, replies, acknowledgements,
and request-bound approvals under the actor's scopes.

For HTTP, Constructicon is authenticated or unavailable. Actor identity comes
from a verified OAuth bearer token, never from a caller-controlled tool
argument.

## Rehearse the M9 comparison offline

Run the fixed synthetic comparison and reconstruct its paired verdict from a
separate process using the [offline operator commands](docs/m9-offline-comparison.md).

## What is implemented

Constructicon `0.1.0` is a developer preview, not a hosted coding-agent service.
The execution and authority laws are governed by the
[invariants](docs/INVARIANTS.md) and accepted [ADRs](docs/adr/README.md).
Milestones M1 through M7.1 are complete, and M8 and M9 each closed a bounded
scope:

| Milestone | Capability |
| --- | --- |
| M1 | Sealed manifests, checkpoint resume, and idempotent effects |
| M2 | Persistent registry, crash hardening, cancellation, liveness, and projections |
| M3 | Protected Git authority, real gates, attestations, and exact verified merge |
| M4 | Generic bounded repair loops without a second scheduler |
| M5 | Agent-first JSON authoring, SDK sugar, introspection, and repairable admission |
| M6 | Durable authenticated command law, race-safe hosting, revision-pinned reads, MCP v2 adapter, and counterfactual replay |
| M7 | Durable channels, human advice and approval, restart-safe waiting, and deterministic panels |
| M7.1 | Explicit panel membership, ordered mapped fan-in, exact endpoint diagnostics, and strengthened counterfactual admission |
| M8 (bounded closure) | Executor policy and launch identity, networkless Linux containment, contained WRITE capture and gates, Codex, Claude Code and Pi adapters with bounded evidence, one accepted live maintenance edit, and a hosted durable Pi READ |
| M9 (bounded first phase) | A fixed self-improvement trial, run live once: catalog selection, scripted exam, owner approval, journal proof, promotion and rollback. A later four-pair live comparison measured answer quality |

### M8: live executors

M8 closed under the bounded acceptance recorded in
[#42](https://github.com/sushiHex/constructicon/issues/42); its last open issue,
[#407](https://github.com/sushiHex/constructicon/issues/407), closed on
2026-11-14 with the milestone. It includes complete
executor grant policy, content-bound launch identity, record-before-materialization leases, a
networkless Linux launcher, owned READ/WRITE workspaces, and process cleanup
that survives controller death. Failure of the trusted reaper itself is outside
that recovery guarantee. The physical boundary is tested on GitHub Actions with
hostile fixtures, not live model calls. Async WRITE capture runs staging Git
inside that boundary, verifies an immutable pack, and atomically fences its
exact candidate against acquisition closure.

Contained async gates use the same boundary to check the exact prepared merge
snapshot. Runtime identification happens without a candidate mount; cancellation
and descendant cleanup complete before authority is minted.

The Codex subscription adapter follows [ADR 0021](docs/adr/0021-subscription-executors-bind-operator-stores.md).
Its implementation includes:

- a strict READ and WRITE operator adapter for the pinned client;
- operator-store custody with offline maintenance and activation;
- vendor egress through a host relay limited to the sealed vendor
  destinations, for one acquisition at a time;
- installation on a private Linux host from reviewed artifacts only;
- an authenticated-startup lane under the owner's `operator_authorized`
  overage bound: the account's own settings bound spend, and Constructicon
  enforces no ceiling. It starts no turn while the account reports its spend
  control reached, and publishes the readback facts.

Credential-free CI exercises hostile fixtures. Separately authorized historical
host sessions established bounded Codex READ and WRITE at distinct revisions
and measured explicit refresh. Natural expiry-triggered refresh and actual live
expired-login behavior remain unmeasured. See the
[accepted historical closeout](docs/plans/handoffs/M8-implementation-record.md#codex-historical-closeout-owner-acceptance-2026-10-13).

The later q13 maintenance application was accepted, and its data-only parser
vectors were recovered into an ordinary contribution in [PR #250](https://github.com/sushiHex/constructicon/pull/250).
The [recovery record](docs/plans/handoffs/M8-implementation-record.md#q13-contribution-recovered-and-published-for-review-refs-245-186)
separates the historical exam from current-source regression evidence.

A second fixed maintenance task, the stored-reply extraction, took two
authorized live windows of one attempt each. In generation 18
([#397](https://github.com/sushiHex/constructicon/issues/397)) the model
made one callback, the target stayed at its base, and the writer was refused
as `capture-unchanged`
([outcome record](https://github.com/sushiHex/constructicon/issues/77#issuecomment-6785983613)).
The follow-up, [#407](https://github.com/sushiHex/constructicon/issues/407),
changed what the model is told and what an attempt retains, not the effort
or sandbox settings:

- the instruction names the one write tool, where it runs and what is
  captured ([#408](https://github.com/sushiHex/constructicon/pull/408)),
  states the guards that end an attempt
  ([#411](https://github.com/sushiHex/constructicon/pull/411)), and is pinned
  by digest as the target is
  ([#420](https://github.com/sushiHex/constructicon/pull/420));
- the model-visible first request was captured offline on the pinned client
  ([#409](https://github.com/sushiHex/constructicon/pull/409));
- an attempt records digests and lengths of its callback programs, their
  output and the reply
  ([#410](https://github.com/sushiHex/constructicon/pull/410)), and keeps the
  turn itself only on the private host
  ([#419](https://github.com/sushiHex/constructicon/pull/419));
- model-shaped replies are pinned to their refusals
  ([#412](https://github.com/sushiHex/constructicon/pull/412)), and the
  application's writer, capture, checker and gate guards record a typed
  refusal code in their journal events
  ([#428](https://github.com/sushiHex/constructicon/pull/428)).

In generation 19 the model made two callbacks, and the application was
**accepted**. The window then withdrew
its generation, parked the host and released custody
([outcome record](https://github.com/sushiHex/constructicon/issues/77#issuecomment-6872120435)).
That closed #407 and the M8 milestone. It is one accepted attempt on one fixed
task at one recorded revision: evidence that the bounded path carries a real
model edit to acceptance, not a measured success rate
([record](docs/plans/handoffs/M8-implementation-record.md#stored-reply-write-accepted--generation-19-407)).

Claude Code is the independent second subscription adapter
([#40](https://github.com/sushiHex/constructicon/issues/40)). Its fixed
pre-dispatch startup predicate, admitted READ composition and contained WRITE
callback, capture and gate path were qualified, followed by one authorized live
subscription READ and one live WRITE at recorded revisions.

Pi completed a durable READ with a pinned local model on a disposable hosted
Linux runner. The run reached `RunSucceeded`. One correlated read returned
the fixture contents, the answer and checkpoint matched, and cleanup released
both leases with the workspace unchanged. This establishes one run under the
selected profile. [Hosted run](https://github.com/sushiHex/constructicon/actions/runs/47307176019)
and [acceptance record](https://github.com/sushiHex/constructicon/issues/497).

The same workspace component runs through ControlPlane and RunHost under
scripted Claude Code and Pi bindings. Codex's no-workspace
profile is refused before dispatch. The composed contained WRITE proof installs
the attested merge commit, reconciles an interrupted install without a second
write, and keeps malformed READ output from checkpointing. See the
[bounded integration acceptance](docs/plans/handoffs/M8-implementation-record.md#n7--bounded-integration-acceptance).

These results do not auto-enable a provider, supply general vendor conformance,
or qualify another boot: fresh continuity and qualification remain required.
The gateway route ([#39](https://github.com/sushiHex/constructicon/issues/39))
and OpenRouter ([#47](https://github.com/sushiHex/constructicon/issues/47))
remain unselected, and both are tracked outside the M8 milestone. See the [implementation record](docs/plans/handoffs/M8-implementation-record.md)
for current evidence and the [authentication assessment](docs/designs/EXECUTOR_AUTHENTICATION.md)
for the route decision and its historical investigation.

### M9: self-improvement (bounded first phase)

M9 learns through evaluated immutable candidates and explicit promotion,
without letting the learner define its own exam
([design](docs/designs/SELF_IMPROVEMENT.md),
[plan](docs/plans/milestones/M9-prompt-context.md),
[#45](https://github.com/sushiHex/constructicon/issues/45)).

The first phase is deliberately narrow. The installed
[fixed selector trial](docs/plans/handoffs/M9-model-selector-guide.md)
(`python -m constructicon.api.m9_trial`) asks a Codex READ to choose one entry
from a finite reviewed instruction catalog. A fixed scripted diagnostic exam
then evaluates the choice, the owner approves or rejects the exact candidate
edge through the durable approval channel, and the issuer mints journal proof
before any promotion. Promotion, its replay and rollback act only on that
exact edge. The trial survives operator process restarts, and a credential-free
rehearsal runs it with the shipped fake executor.

The bounded live trial completed end to end, closing #45: an owner-approved
Codex READ selected `cite-evidence`, the owner approved the exact candidate,
proof was issued, and promotion and rollback each ran with a replay before an
independent read confirmed the stable pointer back at the baseline
([live record](docs/plans/handoffs/M9-live-selector-record.md)).
The scripted exam established that the candidate could move through the
lifecycle. A subsequent supervised comparison measured model answers across
four paired cases. Eight completed READ turns produced four passes in each
arm, with zero gains or regressions on those cases. Reported usage was 93,940
input tokens and 222 output tokens. Backend request count and monetary cost
were unknown. Free-form prompt changes remain deferred.
[Live comparison results](https://github.com/sushiHex/constructicon/issues/515)

## When Constructicon fits

Constructicon is aimed at solo developers, teams, and researchers building
agent-driven workflows over real repositories.

It is a good fit when you need:

- restart-safe, long-running software workflows
- exact provenance for code, checks, versions, and external effects
- an authority boundary independent of the model or agent provider
- reproducible and counterfactual runs against a recorded component world
- machine-shaped APIs with typed, repairable rejection
- durable human advice, approvals, and explicitly composed panels
- protected Git changes that are exact, attested, and idempotent

It is not a hosted coding-agent product, a prompt framework, or a general model
router.

## The conceptual kernel

Almost every execution concept reduces to four nouns:

| Noun | Meaning |
| --- | --- |
| **Definition** | What may be reused |
| **Manifest** | What this run will execute |
| **Invocation** | Where one execution occurred |
| **Receipt** | What changed outside the run |

Everything else is a policy that transforms or admits these, a transport that
carries them, a projection that renders them, or a capability leased to execute
them.

## Architecture

| Layer | Source | Responsibility |
| --- | --- | --- |
| L4 | [API](src/constructicon/api/) | System assembly, run hosting, [durable commands](docs/ARCHITECTURE.md#durable-control-plane), and MCP |
| L3 | [SDK](src/constructicon/sdk/) | Tasks, components, flows, harnesses, loops, and panels |
| L2 | [Runtime](src/constructicon/runtime/) | Registry, admission, manifest, [execution](docs/ARCHITECTURE.md#live-execution), and resume |
| L1 | [Substrate](src/constructicon/substrate/) | [Journal](docs/ARCHITECTURE.md#journal), Git, workspaces, gates, executors, effects, and channels |
| L0 | [Core](src/constructicon/core/) | Shared contracts, including the [graph representation](docs/ARCHITECTURE.md#the-graph-ir) |

Dependencies point toward contracts. The runtime never imports concrete
substrate implementations, and the kernel is limited to the standard library
plus Pydantic. CI enforces both rules.

## Documentation

### Understand the design

- Start with the [four core concepts](#the-conceptual-kernel) and [glossary](docs/ARCHITECTURE.md#glossary).
  The [architecture](docs/ARCHITECTURE.md) describes the current system. The
  [invariants](docs/INVARIANTS.md) define what every change must preserve.
- Check the [architecture decision index](docs/adr/README.md) for the status
  and rationale of each decision. Explore [executor authentication](docs/designs/EXECUTOR_AUTHENTICATION.md),
  [run permits](docs/designs/RUN_PERMIT.md), [self-improvement](docs/designs/SELF_IMPROVEMENT.md),
  and [revision units](docs/designs/REVISION_UNITS.md) in the design notes.

### Check evidence and operating limits

| Topic | Guides and evidence |
| --- | --- |
| Testing a change | [Delivery policy](docs/WORK_TRACKING.md#delivery-policy) · [Required failure cases](docs/ARCHITECTURE.md#non-negotiable-failure-tests) · [Test suites](tests/) |
| M8 live executors | [Implementation record](docs/plans/handoffs/M8-implementation-record.md) · [Linux CI qualification](docs/M8_CI.md) |
| Operator preparation | [Procedures](scripts/ops/README.md) · [Coverage](docs/operator-preparation.md) · [Codex evidence checker](docs/codex-operator-checker.md) |
| M9 model selection | [Offline comparison](docs/m9-offline-comparison.md) · [Installed trial guide](docs/plans/handoffs/M9-model-selector-guide.md) |
| Source review | [Offline evidence](docs/AGENT_HANDOFF.md#offline-source-review-589) · [Document framing](docs/SOURCE_REVIEW_FRAMING.md) · [Launch identity](docs/CLAUDE_SOURCE_REVIEW_LAUNCH_IDENTITY.md) · [Live readiness](https://github.com/sushiHex/constructicon/issues/589) |

The [local change review](docs/CHANGE_REVIEW.md) compares Python definitions
and records scripted advice. The separate source-review rehearsal exercises
a one-file handoff with a simulated model. Live source review remains disabled.

### Resume project work

Read the [contributor instructions](AGENTS.md) and [session checklist](docs/WORK_TRACKING.md#fresh-agent-sessions)
before picking up an issue. Use the [latest handoff](docs/AGENT_HANDOFF.md) for
recent results and known limits. The [planning archive](docs/plans/README.md)
and [earlier handoff](docs/AGENT_HANDOFF_ARCHIVE_2026-12-09.md) preserve historical context.

## Contributing

Contributions are welcome, especially around real executor integrations,
failure probes, channel transports, and examples.

Find [ready work](https://github.com/sushiHex/constructicon/issues?q=is%3Aissue%20is%3Aopen%20label%3Aready)
or [propose an issue](https://github.com/sushiHex/constructicon/issues/new/choose).
Read [how we track work](docs/WORK_TRACKING.md) before starting a substantive
change so contributors and agent sessions share one queue.

Before adding a new concept, read [the invariants](docs/INVARIANTS.md), inspect
`system.describe()`, and look for an existing contract to compose. Choose
local checks using the [delivery policy](docs/WORK_TRACKING.md#delivery-policy).
See [the code gate](docs/CONTRIBUTING.md#contributing) for the verification command and its scope.

When a change spans two durable writes, test a crash between them.

## License

MIT. See [LICENSE](LICENSE).
