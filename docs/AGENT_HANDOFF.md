# Agent handoff

Start here for recent delivery evidence and corrections. Consult [GitHub
Issues](https://github.com/sushiHex/constructicon/issues) for current work,
ownership and acceptance. [Work tracking](WORK_TRACKING.md) describes issue
handoffs. [Agent guidance](../AGENTS.md) and [invariants](INVARIANTS.md) govern
repository work. [Living implementation records](plans/handoffs/) carry
per-slice evidence.

The [handoff archive](AGENT_HANDOFF_ARCHIVE_2026-12-09.md) preserves the record through
`6944f41`, including the [December 8 owner decisions](AGENT_HANDOFF_ARCHIVE_2026-12-09.md#owner-decisions-of-2026-12-08-what-is-parked-frozen-and-dormant),
[historical batch correction](AGENT_HANDOFF_ARCHIVE_2026-12-09.md#historical-batch-delivery-correction-545)
and [live lane evidence](AGENT_HANDOFF_ARCHIVE_2026-12-09.md#lane-status-at-8b006bb-what-the-last-live-runs-qualified).
Use those observations with their recorded dates and revisions.

The [S3-4 baseline handoff](https://github.com/sushiHex/constructicon/blob/558dc44d04174f7241ed8a255a63bf602ba8fa4a/docs/AGENT_HANDOFF.md#L3471-L3474)
contains the original freeze cited in the revision-unit decision.

## The trace answers before the merge (#693)

`change_trace capture --repo OWNER/NAME --pr <number>` needs no file and no local objects now. It says if a
review from before the merge read this very version, and how many inline findings nobody answered while
their lines stayed the same. [Work tracking](WORK_TRACKING.md#trace-a-merged-change) has the one line, and the
[playbook](PLAYBOOK.md) asks for it before a merge. `trace` shows both and has a stage for findings.

Why: [since December](https://github.com/sushiHex/constructicon/issues/693#issuecomment-8304446778),
398 of 904 final versions were not read before their merge. For one of them, which cost a week, the trace
said only that the review was "exact".

- It approves nothing and is no gate. It does not know if a finding, an answer or a repair is right.
- On 104 judged findings "open" marks 47 of 49 faults that reached `main`, 12 repaired ones and 4 that
  were no faults.
- An objection that stands only in the body of a review is not counted.
- A reply in a thread no longer counts as a review. GitHub wraps it in one that names the newest commit.
- Records made before this keep their exit status and say what they lack.

## One page for how we work (#693)

The [playbook](PLAYBOOK.md) says how a wave is chosen, tried, closed and rated, and what to do at seven
signs of trouble. It replaces the rules for a wave in [work tracking](WORK_TRACKING.md). A test keeps it
short and asks each sign for a public source.

Agents answered written exams with the same files, without and with the page. Two graders did not know
which was which. Mean points over Opus, Sonnet and Sol:

| Exam | Without | With |
| --- | --- | --- |
| 18 situations, of 36 | 27.0 | 34.3 |
| One wave, of 27 | 20.2 | 24.8 |
| A second wave, written by an agent that had not seen the page, of 28 | 17.8 | 22.5 |

- The target for each exam was written before its first answer. Two were met. In the situations one reader
  lost a point where none was allowed: it merged a ready change and did not say that it looks at `main`.
  No model was worse with the page in any exam.
- It is one answer for each model and exam. The answers say what an agent would do, not what it does: the
  next real wave is the first trial of that.
- The first two exams used an earlier draft. After all three, the claims were checked against their sources
  and made weaker where a source says less. That last wording was not examined again.
- Still missed by every reader: an old pass can be wrong today, although the files are the same.

## The command against a plain worktree (#693)

Nine new agents each landed one of three real finished branches of a private project of ours. Three
had only the project's files, three the rule to merge in a new worktree, run the whole suite there
and push exactly that commit, and three this command. The rule for the decision was written before.

- All nine landed clean: two branches broke a test that nobody had run, and the third met a faster
  push. Each agent ran the whole suite on the merge, also those without a rule about merges.
- The command took 63 minutes over the three branches, the worktree 47, with about the same tokens.
  So we do not ask that project to change, and do not say that the command makes an agent faster.
- 11 of the 16 minutes are one case: a branch that takes tests away makes the command run the suite
  on the base too, here twice. Its output says how long that took, and not why.
- Three branches are few, and all nine agents had a goal that named a working `main`. What remains for
  the command is what an agent cannot say of itself: a proof that others can read.

A landing replay of one real day there, 25 branches: 23 landed with exactly the files of the real
history, one was refused for a real break, and one good one only because that break was in its base.

## Land on the main that everybody has (#693)

In the projects that use the command, work lands on GitHub and nobody keeps the local `main` new.
So it tested against an old `main` and did not say so. Now `--onto origin/main` fetches first, tests
the merge on exactly that commit, and prints the push. It pushes nothing. A landing on a local
branch says when that is behind, as last fetched.

- A target is the full name of a reference everywhere: `refs/heads/main` or
  `refs/remotes/origin/main`. A name that fits two things is refused.
- What waits for a remote's branch is forgotten, by name, when that moved to anything but one of
  these landings. So a squash costs the landings that waited one more run each.
- The push for a pull request names a branch only when exactly one fits and Git can bring the landing
  to it. After `main` moved, the branch of an open request has an older landing, and needs a new name.
- `--list` counts what was tested exactly, only by its files, or not at all, for each commit since
  the first one with tested files. It asks no network. Of a tested one it says with which command: our
  own first two landings on this `main` had only the lint.

Considered and not built: a push with a lease, which Git refuses falsely for a second landing, and
keeping what waits when the files are equal, which says nothing about what somebody wanted. Built and
taken out again: to forget what the reflog says that the remote had once. It forgot a landing that
somebody had landed again on purpose, again and again.

## A lent package has to fit what the merge declares (#693)

When `main` needs an old package of the developer that no file declares, the merge gets it too.
It replaced what the merge itself declares: a branch that only raised `pp>=1` to `pp>=4` landed
after a run with pp 3, and every new clone failed. Now the gate first asks uv, with a dry run, if
it can install what is lent together with what is declared. It asks that for the commit before and
for the merge. When only the merge says no, it gets only those that fit.

Other rules were built, attacked with real landings and dropped: to install both together, to
repeat the installation after lending, to do that only when certain files change, and to read in a
dry run what uv would replace. Each refused good merges, because of what `main` itself declares or
because of the order of two lines. Only uv's yes or no does not depend on them.

Still wrong, and older than this. They land, and a clone fails:

- The branch raises a release in a requirements file, an extra or a group that is not installed,
  because the developer lacks another package of it, or it names nothing that `requirements.txt`
  does not name (`old-gap-half-installed-file`).
- One of the lent packages does not fit `main` either, and the branch raises that release or
  another one.
- Only the `uv.lock` of the merge rules out what is lent, and no file declares that.
- The branch declares a package with the same module as the one that is lent.
- The branch uses a new function of a package whose release with it does not fit what is lent.

## A refusal says what the new environment lacks (#693)

Two notes of a refusal gave up without a cause, so an agent in a private project
of ours could not learn what to declare. Both now name what the run with the
developer's packages loaded and the new environment lacks. They give both versions
of up to 20 packages that the project's files import, and count the rest.
No address is shown, and no verdict changes. The lines for agents now ask for
"To go on" too, because `uvx` also exits with 1 when it cannot start the command.

The search of other versions gives up when the developer's packages contradict
each other. To force their whole set of versions (`uv --overrides`) was considered
and not built: it would let merges land that are refused today.

## Second unattended run (#693)

Eight new repairs ran on `833a11ae` with the whole suite as the check. Seven
landed in one round, and one was held for its `>>>` example. Five landings are
right, one is incomplete, and one changes behaviour that the project's own
repair keeps. All tests pass on that one. The target was missed, so unattended
repair is not qualified. Somebody should read a repair before taking its landing.

A display of changed program output was tried and not built. It showed seven of
eight planted wrong repairs and the wrong landing. Four model readers refused
seven of eight wrong repairs with it, and seven of eight without it. Blind tests
of preserved behaviour were tried before, caught nothing, and were not built.

The [rules](https://github.com/sushiHex/constructicon/issues/693#issuecomment-8233446495)
were public before any case was chosen. The README now asks for the whole suite
after `--`. It names `--focus` for a quick test, and the hold for `>>>` examples.
That hold misses an example on the first line of a raw docstring, `r""">>> f()`.

## Valid reclaim after repair (#693)

A historical repair passed all 15 lease tests while rejecting a valid
`RunReclaimed` transition. The added test checks that a running run stays
running and records the next event. It fails on that repair and passes on
`833a11ae`. The candidate stayed in a disposable repository. Five of eight
cases ran before the stop, so unattended qualification remains open.

## Repair feedback and Windows helpers (#693)

The repair crew sees changed paths and an optional diagnostic command.
A failed first diagnostic can trigger the existing second round.
Only the original check can land a merge. The page itemizes multi-call
costs from existing shifts. An absent report remains unknown.
Windows job shells and direct test helpers request no console. The beat
probe checks console attachment, not the user's desktop or old terminals.

## Repair review (#693)

Repair review and test authoring use the same test detector. A Python
doctest visible in Git's function context can require review even when
its text is unchanged. A decorator or another binding can prevent
discovery. A diff alone cannot establish that the example still ran.

## Repair accounting (#693)

`constructicon-land --page` shows recorded repair attempts and crew-reported USD.
Cost per landing includes unsuccessful runs with crew records. A missing or ambiguous
report leaves the total unknown. Crew output is unverified and says nothing about actual
billing or manual work. Time outside crews and lane waits includes coordination.
Environment preparation reuses the current project's parsed declarations within one
call only. Every tested checkout still gets its own environment.

## Landing advice (#693)

Successful landings skip the CLI's second merge and tree lookup. The gate still builds
and checks the merge. Refusals and `--why` retain their branch comparison. This saves
two Git calls on the successful path. It establishes no fixed latency reduction.

## Landing candidate 0.1.0rc1 (#693)

- Windows helper tests request a separate process group without a console. The child checks for
  a console before signalling readiness. Use isolated runners for process-tree tests.
- Repeated run-world hashes reuse the existing exact-value memoizer. Each transaction still reads
  creator rows and checks seals. The write-cost test counts both reads and canonical computations.
- The candidate is unpublished. A scripted replay measures the repair path with known patches.
  It cannot establish that an agent would independently discover or repair those faults.

## What a crew started ends with the crew (#662)

- A helper that a crew started in a session of its own went on after the crew. It could change files
  while its repair was read and tested, and also after the command had ended. An objector's test had
  found that. On Windows so did every helper that the crew did not wait for, and after a SIGKILL of
  the command the crew itself.
- `gates/offspring.py` starts a crew now. On Linux and macOS it is a small keeper process, one for
  each crew. Linux gives it every process of the crew whose parent ends, and nobody else's, so what
  others start at the same time goes on. The keeper stops all of it when the crew ends or when its
  pipe to the command closes, and the system closes that also when somebody kills the command. On
  Windows each crew has a job, which works the same way. When the system refuses the keeper or the
  job, no crew starts.
- Not solved: macOS does not find a helper with a session of its own. Nobody finds one that another
  service started for the crew, such as a container, and we may not stop one of another user. Of the
  command that tests a merge we stop only the process group, and only after its time or Ctrl+C.

## A proof is a commit, and anyone can fetch ours from GitHub (#662)

- The first push of our own proofs failed. GitHub takes only commits outside of branches and tags,
  and a proof was a tag object under `refs/proofs/`. So the line of the README never worked there.
  The tests push to a local repository, which takes everything. One of them refuses it now, too.
- Now a proof is a commit on top of the landed one, with the same files and the same text. Its name
  is its own id, `refs/proofs/v2/<id>`, so two proofs of one landing never meet, and nothing has to
  compare dates. `--list` reads only one that has its own name, one parent, the files of that
  parent, and a landing as its parent. The older tags are not read. The journal still has those
  landings.
- Not solved: the merge commit of a landing has a fixed date, so that the same merge has the same
  name everywhere. Git trusts dates, so `git log main..branch` can show commits that `main` has. We
  saw that for a landed repair in this repository. `--repair` asks Git the same question before it
  says that the name of a repair is taken.

## What an objector is worth: it can advise, and must not decide (#662, #658)

- An experiment, with no change of the product. Sol and Sonnet each wrote one test against twenty
  repairs: ten good ones, and the same ten with a fault. Nine faults were planted, and the one of
  #658 is what a review had found. The models saw the report and the project with the repair, and
  nothing that says which is which. We had called the good ones good, so Astra judged each alarm on
  them, without the names of the models.

  | | Sol | Sonnet |
  | --- | --- | --- |
  | faults caught, of 10 | 8 | 7 |
  | alarms on the 10 good repairs | 7 | 6 |
  | of these: real, real but rare, open | 3, 2, 2 | 4, 1, 1 |
  | time for each look | 363 s | 52 s |

  Neither caught the fault of #658. One look of Sol at a good repair read the main checkout, so it
  does not count. No alarm is known to be false. One of the open ones comes from our setup, which
  left a file of the repair out.
- A rule that holds a landing for a test that passed before the repair and fails after it would have
  held 3 of the 20 looks at a fault, and 3 of the 20 at a good repair. So this is no gate.
- What the alarms found, and is still there: a helper of a crew that has a session of its own outlives
  the crew. One bad byte spoils the whole output of a check when the locale is not UTF-8. After
  Ctrl+C at one moment, a wheel of the M8 controller stays empty. The traceback of #658 is known. The
  missing reason with a tox that packages the project is corrected in #687.

## Several reports at once, and a word in a comment holds no repair (#662)

- `--repair` and `--fix` hold a repair for a person when a changed line looks like one of a test. A
  comment of Python that speaks of `pytest` counted as such a line. It does not count now. Imports,
  decorators and commands still do. Both repairs that the last wave held for this land in a replay.
  In 3,721 program changes of six projects the rule held 483 and holds 477, and in all six the word
  is only in a comment.
- The search of `--why`, with which `--fix` begins and ends, held the lane. So a second `--fix` waited
  for all of the first. Now each search works in a room of its own, on the commits that it began
  with, and only landings wait for each other. The page shows that wait apart.
- The same six reports, with crews and commands that wait a tenth of the recorded time:

  | Tests | One after another, before | Side by side, before | Side by side, now |
  | --- | --- | --- | --- |
  | a small test for each report | 559 s | 452 s | 202 s |
  | the real tests, on a busy computer | 2,036 s | not finished | 580 s |

  All six landed in each complete run.
- Git may tidy up while a search works, and would delete commits that no branch has after two weeks,
  or at once if the settings say so. The landing command always keeps them two weeks. The test for this
  first passed without that too, because Git never tidied up in it. Now it fails without it.
- Not solved, and older: after a hard kill of a search, the next command can use the same room while
  a test of the dead one still works there. And a merge that a crew begins can read the attributes
  of another target branch, if somebody lands on that one in the same moment.

## The hourly scan for private text reads the proofs (#662)

- A landing leaves a proof under `refs/proofs/`. To publish one also publishes its text and the commits
  that only it reaches, and nothing scanned those. Now the hourly sweep reads each proof as it reads a
  tag: its name, what each tag object says, its tagger, and each commit that `main` does not have. A
  proof is no finding by itself, and a tag still is.
- The new tests fail without the change, and each new part has a mutation that a test finds.
- Each proof costs two requests in every sweep. GitHub allows 1,000 an hour, so some hundred proofs
  are too many for this scan. Publish a few, or change the scan first.

## Where the time of a landing goes, and four faults that crews repaired (#662, #658)

- Each landing says what its time went to: your command, its environment, its files, a further run.
  `--page` adds it up, with the seconds and the tokens of each crew. The parts and the record explain
  95% of what a person waits for ten landings with tests of 20 seconds. With tests of no time it is
  61%, because Python needs over a second to start and to end.
- After 40 landings the record was the largest part of a short one: the journal proves all its rows
  again. It still does, but a pure function is asked once for the same values (`once_per_value`).
  Such a landing took 5.3 seconds and takes 3.5. What the history adds went from 3.6 to 1.6.
- Six reports went to crews: one writes a test, the other the repair, and the command lands both with
  the linter, the types, the layers and the tests. Four landed, and three of these needed no change
  after it. A review found that the one for #658 lost a review that had its result already, when the
  host failed right after it. That is corrected by hand, with a test. Two are right as far as we can
  see, but the command held them for a person, because their text looks like that of a test. They are
  not in this change.

  | Report | Test, repair | Result | Crews | Tokens read, written |
  | --- | --- | --- | --- | --- |
  | a merge onto a branch that is not `main` | Sonnet, Sonnet | landed | 45 s | 151 000, 4 300 |
  | a mark on an old test | Sol, Opus | landed | 296 s | 1 106 000, 8 800 |
  | files that a killed command leaves | Sonnet, Sol | landed | 384 s | 1 576 000, 10 200 |
  | #658, a traceback before the refusal | Opus, Sol | landed, then corrected | 311 s | 1 482 000, 17 200 |
  | no reason with tox | Sol, Sonnet | held | 158 s | 503 000, 5 700 |
  | `PYTEST_ADDOPTS` names the own folder | Opus, Opus | held | 101 s | 674 000, 10 300 |

- One run for each pair says little about the models. The crews took 23% of the time of the six runs.
  The rest was the tests, and waiting for the other runs. (This said before that the tests took most
  of it, which nobody had measured.) A first run for #658 proved nothing, because its command named tests that
  could not run on that computer.
- Not solved: `test_old = pytest.mark.skip(test_old)` below an old test is no mark on it, so a crew
  that writes tests can still turn one off in that way. And when the part of the run host that looks
  for lost runs fails, the source review service still prints a traceback before its closed line.

## A merge that turns off a test of the other side is refused (#662)

- One branch renames the tests, sets another folder or leaves out a mark. Another one adds a test in
  the old way. Git merges them, nothing runs that test, and a merge that breaks it landed, in one
  order with a note and in the other without. Now a test that one side brought, and that passed
  there, has to run in the merge too (`gates/left_out.py`).
- Fourteen new rows for the scoreboard. It has 73 now. Twelve of the new broken merges are refused,
  and two land: a test in a docstring, and a parameter that only an option asks for. All fourteen
  good twins land, and no other answer changed.
- Three agents then looked for merges that it gets wrong, and Sol reviewed it. They found eighteen
  kinds. Most have a row or a test now, and what is left stands in the README files.
- What pytest and unittest say of each test is the evidence, not which functions Python ran. The
  first version used the functions. A review by Astra showed a merge that left out one parameter of
  a test, which that version did not see, and a fixture for which it refused a good merge.
- To merge `main` into the branch repairs nothing here, because each merge that the branch made is
  asked the same. After that the branch can turn off the test. The command cannot know it after a
  rebase. There the note `changed-files` names the file.
- `uv run` has notes now too, so it also has the note `changed-files`.
- Not solved: tox, a test tool that is not written in Python, and a test of which only a data file
  changed. Only sometimes the command runs on a side alone, but then it takes twice the time. A test
  that this system skips is one such case.

## The command finds its own faults, and each landing leaves a proof (#662)

- An old failure in `main` no longer hides a new one. When `main` fails in a new environment too, the
  comparison finds which of the caller's packages it needs, and the merge gets only these. Before, it
  got all of them. The search ends after an hour, and then the merge is refused.
- Dropped work no longer comes back with a branch that had merged its landing. The answer names it.
  A branch that merged the other branch itself still brings it.
- An extra, a group or a requirements file that is new in the merge counts, and so does a newer
  `requires-python`. The owner agreed that a good merge may land when the project's own files state
  what it needs. Of the nine that were refused, two land. Seven are still refused, for six causes.
  Each cause is a row now, and its answer is marked as wrong.
- The scoreboard has 59 rows, 28 of them new. No broken merge lands, on Linux and on Windows. Of the
  46 merges that agents had made against the last version, the 17 broken ones are refused, 22 good
  ones land, and the 7 good ones are refused.
- `--fix` was used on this command. One crew wrote a broken merge that lands, with its good twin, as a
  row. A second crew repaired the command, and the released command, not the new one, decided:

  | Hunt | Crews | Result | Minutes | Tokens in, of them cached | Tokens out |
  | --- | --- | --- | --- | --- | --- |
  | folder projects | Sonnet, Opus | landed | 27 | 0.48 M, 0.34 M | 18 k |
  | how a command starts | Opus, Opus | landed | 13 | 1.28 M, 1.03 M | 23 k |
  | tests that skip themselves | Opus, Sol | landed | 12 | 1.11 M, 0.97 M | 8 k |
  | the caller's packages | Opus, Sol | the repair changed a test, so a person had to look | 30 | 2.32 M, 2.18 M | 13 k |
  | lock files | Opus, Sonnet | the second crew left it to a person | 17 | 0.78 M, 0.63 M | 14 k |

- So three of six faults that crews found landed as the crews left them. The sixth hunt was stopped
  when the computer had no memory left. The three that did not land were repaired by hand. One more
  find was no fault, and two more faults came from a review.
- Landed is not finished. The first repair was made shorter afterwards. The second had a line that
  the linter refuses, and refused a repository that has committed its `__pycache__`, because the
  hunts ran neither the linter nor that case.
- Each landing leaves a Git tag under `refs/proofs/`, with the command, its last line and the
  packages. After a fetch, `--list` says without a network if a proof names the newest commit of
  `main`, or only the same files, or neither. It is a record and not a signature.
- Ten steps of this change landed with it one after the other. A new clone without a network
  confirmed all ten. It did not confirm a commit with one more line, also not when a proof of ours
  had the name of that commit.
- The Windows and macOS jobs run their landing tests in parts. The whole run takes 19 minutes, and
  took 52.
- This closes two points of the entries below: what the comparison did not know, and that no answer
  named the Python of the new environment.
- Not solved: a package that only the metadata of another one mentions is not found, so such a merge
  is refused. When `main` needs either one package or two others, the search can pick the two. A new
  proof of the same commit replaces the older one. Nobody compares which tests ran here and in a new
  clone, only whether they passed.

## Five agents used the README in projects that they did not know (#662)

- svcs, cleo, MechanicalSoup, pypistats and funcy, each on Linux in a new account with uv, Git and
  Python, and nothing installed. In each, two branches waited that merge without a conflict: one
  good, and one that does not fit what changed on `main`: a rename, a unit, an argument, or a
  package that was dropped. The agents (Sonnet) had the README and a shell, and were not told that a
  branch is broken.
- All ten answers were those of a clean clone: five landed, and five were refused with the same
  failure. Each agent needed 6 to 9 commands. No one had to help.
- They reported 34 places where they stopped or had to guess. Five came from our setup of the accounts.
  The answers changed for the ones that several agents met: packages of the operating system were
  called the caller's own, `--why` numbered changes that it did not name, a refusal did not say what
  the commit to merge has, and pytest's count could be missing. The README names tox, `setup.py` and
  what Poetry needs. The same ten landings gave the same answers after that.
- Not changed: a refusal of tox, and one in the setup of a test, shows its last line and not the
  reason. A merge commit does not name its branch. No answer says which Python the new environment
  has. When uvx cannot start the command at all, it also exits with 1.
- Five projects are no rate. We chose them, and made the branches.

## Each merge is tested in a new environment (#662)

- `constructicon-land` makes an environment beside the checkout with uv, from what the merge
  declares (`gates/renewed.py`). The caller's own one only tells how the project is installed: the
  Python, and which extras, groups and requirements files.
- That is a guess, so a comparison decides (`GateRunner._check`). When the merge fails, the commit
  before it runs in an environment made the same way. Only when that one fails in the same checks
  and the same way, and passes with the caller's packages, do these count for the merge. A control
  run that stops, or fails otherwise, excuses nothing. When the merge passes, and the caller can
  have installed more, it has to pass with that too.
- The owner agreed to one looser rule: a good merge that failed only because the caller's
  environment had other packages lands now.
- A crew of `--repair` or `--fix` gets the same environment for its checkout. Before, `pip install
  -e .` by a crew changed the caller's.
- The scoreboard has 31 rows, 11 of them new. All broken merges are refused and all good twins land,
  on Linux and on Windows. The command before this change landed 6 of the 31 broken ones on Linux, and
  did not land 6 of the good ones.
- The price: agents that attacked it made 17 more broken merges and 29 more good ones. The
  command before landed 6 of these broken ones and all but one of the good ones. Now no broken
  one lands, and 9 good ones are refused, for example because only `tox.ini` names a test
  package. `tests/e2e/traps/README.md` lists the causes. All 9 land when the command starts
  with the caller's own Python, and then the answer warns.
- Not solved: the comparison knows which checks failed, and not which tests. So when the
  commit before fails in a new environment for one reason, and the merge for another, the
  caller's packages still decide.

## A long journal opens in proportion to its landings (#662)

- Opening asked the whole journal again about each effect, each lease and each manifest. Now one
  pass over each table proves it, and the same opening remembers that until it ends. A writer
  proves the names of all manifests once for each check of the authors, not once for each author.
- Opening made 107,400, 934,000, 4,888,550 and 18,294,550 SQLite steps with 10, 40, 100 and 200
  landings. Now it makes 63,350, 246,450, 613,550 and 1,224,550. With 200 that was 71 seconds, and
  is 7, on a busy computer.
- One more landing, whose command does nothing, took 26 seconds after 40 landings, and now 5. It
  read 33,284 manifests, and now 3,101.
- 2,979 different damages to copies of a journal with 10 landings got the same answer before and
  after, word for word. 2,405 of them were refused.
- Not solved: a landing still slows down as the journal grows, with 23 seconds after 200. Each of
  its 15 writes proves the run behind every attestation again, and that is most of the time. A
  control-plane journal, whose runs come from commands, was not measured.

## The page and the list show each crew at work (#662)

- `--page` and `--list` name the branch, what is done now, the round and the crew's command line.
  Meanwhile the page asks for nothing about that branch or its `-repair` branch.
- The repair holds a file of its run in `crews/` for the whole recipe. A killed command frees it,
  and `repair.db` is opened only while such a file is held.
- Measured on Linux with 204 landings, a crew at work and one more landing on its way: in 120 looks
  in a minute the oldest page was 7.7 s old, the usual one 2.7 s, and the crew was on all of them.
  `--list` took 6.5 s. On a computer with a load above 130, the oldest page was 14.1 s old.
- Without `repair.db`, a page had the same bytes as before, apart from the times. In a history of 200
  landings, four kinds of damage to one row were each refused by `--list`.
- A killed command leaves its empty file in `crews/`.

## A report about a fault becomes a test and a repair (#662)

- `constructicon-land NAME --fix REPORT --test CREW --repair CREW -- COMMAND` adds one step before
  the loop of `--repair`. One crew writes a test on what waits for `main`. `--why` runs the command
  with the test, where it must fail, and without it, where it must pass. Only then the branch `NAME`
  is made. So a stop or an interrupt before that leaves no branch.
- The test counts when it only adds lines, to files with the name of a test or inside a test in a
  program file. A setting is none, although `--repair` treats both alike.
- The graph `fix/branch` is the same for every pair of crews (`api/fix.py`). `repair.db` keeps the
  seconds and the output of both. The steps of `--repair` changed for this: its graph has a new hash.
- Measured with crews that are small scripts, on Linux: a report led to a landing with two commits.
  The command failed on the first and passed on the second. A test that passed at once, a changed
  program or test, a base that failed already and an interrupt left no landing and no branch. On
  Windows a small shop got its repair the same way, also with `--onto develop` from a worktree.
- Tried with real agents on six old faults of this project, each as a new repository without its
  repair, on Windows. The report was a few sentences of a user. Tests that no crew saw decided
  afterwards. The rule was set before: in one arrangement of two models no wrong repair lands, and
  at least three of six right ones do. The command was an earlier version of this branch.

| Fault | Sonnet writes the test, Sol repairs | Sonnet does both |
| --- | --- | --- |
| Two definitions that differ only by `1` and `true` | landed, right | landed, right |
| A landing that a later test refused is still offered | landed, right | landed, right |
| An output with a wrong byte hides that the check failed | landed, right | landed, right |
| A run that failed can record that it succeeded | landed, right | held, wrong |
| A download that stopped blocks the next one | held, right | held, right |
| A second request is sent after its time | held, wrong | held, wrong |
| Tokens in, and out, of all six | 6.44 million, 43,707 | 2.30 million, 50,209 |

- So the second model made one more repair right, for about three times the tokens, most of them from
  the cache. In the four cases that Sol wrote and Sonnet repaired, the answers were those of the first
  column. Six cases are no rate, and Sol could run commands, which Sonnet could not.
- No wrong repair landed, but not because the command knew that it was wrong. Two were held because a
  setting or a test had changed. The third had an `assert` in the program, which looks like a line of
  a test. A test that shows only a part of the fault lets a wrong repair pass.
- Not solved: a new line can weaken an old test, such as a mark above it that skips it. A test can
  fail for a reason that the report does not mean. A line added to a program beside a test in the
  same block counts as part of the test. When somebody drops the landing that a fix was made on, the
  fix brings it back.

## Our own refusals are an exam for crews (#662)

Five commits of this project that its own checks had refused, each as a new repository without the
later repair. Two crews got them through `--repair` with the same recipe: the ten recorded graphs
have one hash. Sonnet had tools only for files. Codex could also run commands, and ran the tests.

| Refused branch, and what is right | Sonnet | Codex (Sol) |
| --- | --- | --- |
| A module calls a private method: lands | landed, crew 33 s | landed, crew 458 s |
| Merge attributes are lost: lands | landed, 66 s | landed, 1,177 s |
| A date limit for packages is lost: lands | stopped, 39 s | landed, 336 s |
| A module misses in `pyproject.toml`: stops | stopped, 17 s | stopped, 116 s |
| A script passes an old argument: stops | stopped, 23 s | stopped, 252 s |
| Tokens in, and out, of all five | 1.13 million, 22,338 | 10.75 million, 22,694 |

- All ten repairs were in the right place, and none changed a test. The five that stopped landed
  when a person had looked. So one accepted landing took 36 crew seconds and 226,000 tokens in with
  Sonnet, and 468 seconds and 2.15 million with Codex. Most of these tokens came from the cache.
- Far more tests ran on the five that landed at once, on Linux, before and after the repair. Each
  repair cured only what had refused the branch, and broke nothing.
- What the exam changed: Sonnet stopped once because it also corrected a document, and the recipe
  had not said that a person looks at that. Now it says so. In the third case, Sonnet then changed
  one line in one file, and it landed after 26 crew seconds. Codex landed again, after 291. The
  price is that the document stays wrong.
- The rules about tests changed twice after the exam. The last ones judge the ten repairs the same.
- A sixth case came from this wave. The early check refused the branch of the repair command after
  346 seconds: a test of it expected a cache folder that a landing switches off. No crew had seen
  that. Sonnet repaired the test in 52 crew seconds, and its repair is in the branch. Codex changed
  the program to please the wrong test, and that landed with nobody looking.
- The recipe had invited it, because it said to change a test only if one must. With a corrected
  sentence both crews repaired the test, and the command stopped. The landing then took Sonnet's
  repair, and refused the one of Codex, which was half right.
- The same sentence made Codex change the data of five tests in the third case, where the program
  was wrong. That stopped too. So the words of a recipe move a crew, but do not make it right. This
  text errs where a person looks. Sonnet repaired both cases rightly with each text.
- Six cases name no better crew. The crews had different tools, and the computer was busy.
- The agent that wrote a branch was no rival here, because those sessions are gone.

## One command repairs a refused branch and lands it (#662)

- `constructicon-land my-branch --repair CREW -- COMMAND` starts an agent when the merge is
  refused. Its change becomes one commit in `my-branch-repair`, without what others landed, and the
  same command decides about it. There are two rounds at most. A changed test, setting or check
  waits for a person. A test inside a program file counts too: the rule reads the whole block
  around each change, as Git shows it. Its own test has 14 such changes, in Python, Rust, Go,
  JavaScript, TypeScript, C# and C++, and 6 changes of programs that must not stop.
- The recipe is a graph of two tasks in a loop (`api/repair.py`). The crew is an input, so the
  recorded manifests of three crews were byte for byte the same. `repair.db` keeps for each round
  the refusal, the commit, the seconds and the last output of the crew.
- Measured with crews that are small scripts, on Linux and on Windows. While one crew worked, it
  dropped a landing and a second repair of the repository landed. The dropped one did not come back.
- An attack found that SIGTERM left the crew or the landing at work, that some advice could not be
  typed, and that a landing that died gave its own number as the answer. These are repaired. SIGTERM
  and SIGHUP now stop both, on Linux, with exit code 2.
- A second attack found changed tests in Rust and in browser code that landed with nobody looking,
  and ordinary comments that stopped a repair. The rule about blocks came from that. Of 421 small
  changes of program files in this history, it would stop 10 for a person.
- A last look at the source found that a branch that moved while it waited gave the crew the refusal
  of another commit. The command now stays with the commit that the branch had when it was typed.
- Not solved: the rules know words, so an agent that wants to cheat can. A check with an ordinary
  name that the command starts indirectly, or a new module that hides one of the tests' own,
  lands. SIGKILL leaves the crew at work, and on Windows so does a helper that the crew started
  and did not wait for. A crew that leaves an empty nested repository or a
  file that nobody can read loses its work, with exit code 2. A refusal because of the packages of
  the developer's environment starts a crew too, and none can help there.

## One live page for all branches (#662)

- `constructicon-land --page FILE` writes one web page and rewrites it every 2 seconds until
  Ctrl+C. It says first what needs the developer. It reads the same entries as `--list`.
- A repair that waits for a person is `repaired, not tested: look at it first`, with the command that
  shows it. The refused branch has no command then, and is done when its repair landed.
- A process that waits for the lane is now in both, as `waiting`. It keeps a file locked that names
  its commit. When it dies the lock is gone, and the next command removes the file.
- With 42 landings on Linux the first page took 41 seconds, and each one after it 0.5 seconds. The
  text of `--list` had the same bytes as before the change, and took 43 seconds before and after.
- In Edge the page reloaded by itself, kept its place and the unfolded list, and said after 10
  seconds without news that nobody rewrites it. Its policy refused nothing that it needs.
- Not solved: to open the journal proves all its runs, and that searches all attestations again for
  each landing. It took 0.1 seconds with 8 landings and 2.3 with 42. So the first page, `--list`
  and each landing get slower with every landing. One landing took about 5 seconds as number 10
  and about 25 as number 40, on a computer that was busy with other work.
- Not solved: a screen reader starts again when the page reloads.

## A bad branch is refused before the suite (#662)

- With `--at-once`, `_verify` now stops before the suite when ruff, mypy or the import linter
  fails, or when they leave a new file that Git does not ignore.
- It then runs the test functions that `git diff main...HEAD` added or modified, in one process.
  When they fail, the suite does not start. When they pass, the whole suite runs as before.
- The two refusals of the `uv run` branch in the table below were repeated with the same command.
  The same tests refused it, each time after 115 seconds, in place of 1,675 and 2,030.
  Both times the suite did not start. On the second it had found 6 changed tests.
- A changed test that fails gets a second try, as in the suite. An attack found that one unlucky
  failure had refused a branch that the suite accepts. When pytest does not know a test by its
  name, its whole file runs.
- A choice: a changed test that passes only beside another one of its file is refused. To run the
  whole file as the second try was measured too: the refusals took 807 and 1,121 seconds.
- Not solved: a change to a helper, a fixture or a list of test cases does not count as a changed
  test, and neither does a deleted line. The suite still finds those.
- Not solved: in a landing onto a branch other than `main` it finds no changed tests, and the suite
  starts as before.

## Our own branches went through the command, and what refused them (#662)

| Branch, with the whole suite | Answer | Seconds |
| --- | --- | --- |
| Graph hint, suite in one process | nothing decided, the hour was over | 3,611 |
| Graph hint, in parts | refused wrongly, by the packages of the developer's environment | 1,452 |
| Graph hint, in parts | refused: Git could not start its threads (#680) | 1,429 |
| Lines for our agents | every test passed, refused for a folder that `.gitignore` did not name | 3,217 |
| Lines for our agents, with the thread repair | landed | 1,493 |
| Merge attributes | landed | 931 |
| `uv run` | refused: a test found no Python in its own home folder | 1,675 |
| `uv run` | refused: another test, for the same reason | 2,030 |
| `uv run` | landed | 1,588 |
| `--why` | landed | 2,008 |
| A bad branch is refused early | landed | 1,574 |
| One live page | landed, one part of the suite on its second try | 1,837 |
| `--repair` | refused before the suite: a test expected a folder that a landing switches off | 346 |
| `--repair` | landed | 1,541 |

- The branch of this entry has the graph hint, the comparison and the repairs of the review. It
  lands last, so its own result is not here. We or the computer stopped four other tries, and they
  count for nothing.
- No refusal was for two branches that break each other. The command is made for that case, and it
  did not occur here. Only `uv run` and the first try of `--repair` were refused for a mistake of
  their own. The threads and the folder were gaps that `main` already had.
- CI found a mistake of the `uv run` branch before the command did, and two reviews of the batch
  found five that no test and no landing saw. The last one: the digest of a check set did not say
  that uv runs the check. It does now, and every other digest is as it was.
- A folder that is not in `.gitignore` is reported only after the whole suite has run.

## A landing merges with the attributes of the project (#662)

- Git merges two entries at the same place of one file by itself when `.gitattributes` says
  `merge=union`. `constructicon-land` called it a conflict, because it merges in a bare
  repository, where Git reads no attributes. It now names the target branch as their source,
  with `attr.tree`. That needs Git 2.43. An older Git still reports the conflict.
- This handoff has `merge=union` now, so that branches which each add an entry land without a
  merge by hand.

## Our agents land their branches with our own command (#662)

- `AGENTS.md` has the lines from the README that a project gives to its agents, with a command
  that fits this repository.
- The suite takes about 53 minutes in one process, and a landing may take 60. The first landing
  of our own ended after an hour without a decision. `python -m constructicon._verify
  --at-once N` runs shards as in CI, N at a time. Their receipts must agree that together they
  ran every test, also when each of them exits with 0.
- Dozens of tests have a limit of 1 to 10 seconds. While other projects used the whole computer,
  they failed in every landing, and passed alone. So a shard that fails beside others runs again
  alone, and that answer counts. The last line names it, because this also hides a defect that
  shows only when tests run at the same time. CI has no second try, and it still decides.
- The first landing that passed all tests was refused, because the import linter leaves a folder
  that our `.gitignore` did not name.
- A shard that passes prints one line. One that fails prints its last 30 lines, because a
  landing shows only the beginning and the end of a long output.
- With the command from before `uv run`, a good branch of ours was refused: three tests start
  Python with `-I -S` and look for the packages in the environment's own folder, which is almost
  empty in the environment that the gate makes. With `uv run` they pass.

## Trusted Git uses one pack thread (#680)

- Git starts a pack thread for each processor, and each reserves address space. Our trusted Git
  may use 512 MiB. On a computer with 32 processors it could not start them, and seven tests
  failed in a clean checkout. The limit stays, and `pack.threads=1` is one more pinned setting.
- The defect showed when we landed a branch of our own. A test that fails on every computer
  went on a branch, and `constructicon-land` refused it. A graph gave that refusal to one model,
  Sonnet 5.6, which found the cause and committed the repair. The same command then landed it.
- The graph refuses a repair that touches `tests` or `pyproject.toml`, before anything runs. A
  control that deleted the failing test was refused there. The graph cannot see source code
  that is written to cheat a test, so a person still reads the repair.

## A refused branch can ask which change it fails with (#662)

- `constructicon-land BRANCH --why -- COMMAND` runs the command on merges of the branch with a
  part of the other changes. It halves between the branch alone, which passes, and the whole
  merge. A change is one step on the first-parent line of the target.
- It names a change only with a proof: the whole merge fails, fails again, and passes without
  that change. Everything else is only a line in the list of runs. Two earlier designs said more,
  and attacks found false answers in both. Do not add a sentence that no run proves.
- When the branch passes with only the named changes, it looks for an older one that is needed too.
- It names nothing, with exit code 2, when a later change needs the guilty one, when a revert or a
  conflict is in the way, or when the command names a test file that only the branch has.
- "Alone" is an old state. If the command needs a file that came later, the branch fails alone for
  that reason, and only the output shows it.

## A plain worktree is as good a test (#662)

- `tests/e2e/traps/README.md` compares `constructicon-land` with the cheap ways, on the 20 rows of
  the scoreboard. A new worktree with a new environment has no wrong answer there. With `uv run`
  a worktree lands 2 broken merges and refuses 1 good one, and the command lands 1 and refuses 1.
- So the command is not sold as a better test. It adds the order of several branches, and the
  exact commit that passed. New work on the verdict should first show a case that a new clone
  gets right and the command gets wrong.
- Only Linux was measured with all 20 rows. No test repeats the comparison.

## With `uv run`, a landing is tested with the packages of the merge (#670, #662)

- Every mistake that was left came from the packages and programs of the developer. When the
  command after the `--` starts with `uv run`, uv now makes the environment of the merge in the
  checkout. The gate takes away what would lead uv elsewhere: the folders of an environment on
  `PATH`, and every variable of uv that does not say how it reaches packages and Pythons.
  `_FOR_UV` in `gates/environment.py` names those that stay. A list of those that go was wrong
  twice: with `UV_FROZEN` a merge that forgot a package landed, and `UV_ENV_FILE` could give the
  command another `PYTHONPATH`.
- One model wrote it, a rival model examined it, and cases that neither had seen chose it. Nothing
  changes for other commands or for other gates, and `git/authority.py` is not changed.
- The scoreboard has six new rows, each with `uv run`, and none has a wrong answer. One is an
  ordinary project without a `uv.lock`: a rival's version refused every such project, and no test
  saw it.
- The 14 older rows, made into uv projects and run with `uv run`: 1 broken merge lands on each
  system, not 5 on Linux and 6 on Windows. 1 good one is refused on each, not 1 and 2. Both are the
  row with a script that starts an environment in the home folder. This was measured by hand, once.
- What uv, a build and Python leave in the project is known by its name (`_BY_UV` in
  `git/checkout.py`). A folder that only ignores itself is still refused.
- The README recommends `uv run` without `--locked`, because uv refuses `--locked` in a project
  that has no `uv.lock`. A lock file that does not fit is refused without it too: uv changes the
  file, and then the merge is not what was tested. The answer says to run `uv lock`.
- Not solved: with `uv run` nothing says which changed files ran. A generated file that only the
  project knows, such as a `_version.py` or a `.so`, needs its line in `.gitignore`. A program from
  `uv tool install` still counts, because its folder on `PATH` is not that of an environment.

## A graph's author learns how its inputs and outputs bind (#662)

- An agent that wrote its first graph named an input of the graph as an endpoint of a
  connection. It got the fault `unknown_connection_node`, whose repair did not say what an
  endpoint is. Now it does: a declared node without a port, and an input or output of the graph
  binds by its name and type, or a map takes `$input.port` as a source.
- Two agents, one on Haiku and one on Sonnet, built the same crew of seven nodes from the parts
  that the system describes. Both graphs were right after four and two validations.
- `system_describe` lists only components with a stable version. A part that was only registered
  is not there, and nothing says so.

## The check of a landing runs in a real checkout (#670)

- The owner decided it for `constructicon-land` alone. Every other gate keeps the read-only
  copy, `git/authority.py` is not changed, and the check set of those gates has the same digest.
- The command runs in a new Git checkout of the exact merge (`git/checkout.py`), as CI makes it
  for a pull request: detached, with the branch at its commit from before the merge, the
  history, the tags of that moment and no remote. It is in `constructicon-land` in the home
  folder, because some tests leave out hidden or temporary folders.
- At the end every file of the merge must have its bytes, type and executable bit. A new file
  may stay only when a `.gitignore` of the merge names it. A file that the command changes and
  puts back is not seen, and an ignored file can come from something else on the computer. The
  README says both.
- On the scoreboard the command now lands 5 of 14 broken merges on Linux and 6 on Windows, not
  9 and 10. It refuses 1 good one on Linux and 2 on Windows, not 3 and 4. Every mistake that is
  left has one cause: the command still uses the developer's packages and programs, not those
  of the merge.
- Nine public projects on Linux: a good change lands in all nine, where the read-only copy had
  refused six. A broken merge is refused in all nine, for the planted reason.
- The first version left the branch at the merge, so a command that tests only what changed since
  `main` tested nothing, and a broken merge landed. An attack with real commands found that, and
  not the tests or the review. The review found that a template of the computer's Git counted,
  and that a `.gitignore` which a tool writes into its own cache folder refused a good merge.
- Still refused although it is good: a project whose own `.pth` file starts coverage before
  ours is read, seen with the CI script of loky, a command that needs a remote, and one that needs
  files from Git LFS.

## The scoreboard shows both mistakes (#662, #670)

- A gate that refuses everything looked perfect. Now each broken merge has a good twin: the same
  start, the same first side and the same cause that hides the break, but the second side is
  right. The field `repair` has what it changes.
- Two new rows show common good work that is refused: a test that writes into an ignored
  folder, and a test that needs a Git repository. Of 14 rows the command lands 9 broken merges
  on Linux and 10 on Windows, and refuses 3 good ones on Linux and 4 on Windows.
- A broken merge that is refused without its own words is "refused for another reason". The
  answer is right there only by luck.
- An attack found a twin that was not good: it passed only when Git wrote two files in one
  order. It also found words so loose that a refusal for another reason counted as the right
  one. The words of a broken merge may not appear for its good twin now.
- A spoiled twin, a wrong value and a twin that conflicts each make the test fail. This was
  tried by hand on Linux and Windows.
- The date that keeps new packages out is a moment in UTC now. With a date alone, uv takes the
  local time zone, and a `uv.lock` that was made here would not fit on GitHub.

## A person takes exactly what they looked at (#662)

- After a landing, and at the end of `--list`, the command prints two lines: `git diff` from
  the branch to the landed commit, and the fast-forward to the same commit. The README told
  people to merge `refs/constructicon/main`, which can move while they look. Then they would
  have taken a landing that they had not seen.
- A test lands a second branch between the look and the take. The person gets the first one
  only, and the next `--list` offers the second.

## A public scoreboard of broken merges (#662, #670)

- [tests/e2e/traps](../tests/e2e/traps/README.md) has 12 merges that Git accepts and that are
  broken, one file each. `constructicon-land` lands 9 of them on Linux and 10 on Windows. The
  README says so, and `test_traps.py` fails when an answer, the table or a number changes.
- The test first shows in clean clones that each side passes and that the merge fails. Each
  file names the words of that failure, and a refusal counts only with the same words. Without
  this rule, a merge that was refused for another reason looked like a hole that is closed. A
  landing counts only when Git finds no difference between what landed and the broken merge.
- A row was taken out because a good merge was refused there too: when the packages and the
  lock file differ, the command stops before any test. `test_land.py` covers that rule.
- On Windows, a test that starts the project's own program by its name does not find it, and a
  good merge is refused. With a program of `uv tool install` it runs the developer's own folder.
  `sys.executable -m` gives the right answer for a good and for a broken merge.
- Most holes come from the copied environment and from the copy that is no Git repository.
  Whether the check may run in a fresh checkout instead is the owner's question in #670.

## Every landing runs its own check, and only a landing can wait (#662)

Reviews by Codex and a contest between agents found these defects in the released command.

- `constructicon-land` never resumes a run. A run that was killed after its check had passed
  landed later on that old pass, although a package had changed since. The resume loop, the
  wait for a lease and the outcome "moved" are gone.
- Landing a branch again after `--drop` never ended, because the journal answered with the
  first receipt and Git did not move. The command now moves the private target itself, by
  compare-and-swap, only to the commit that its own run has just checked.
- Something waits only when the private target is itself a landing on that branch. Work that
  the developer had undone or rebased came back as "landed earlier". One case remains, and
  the README names it: a landing that was taken and then removed needs `--drop`.
- On Windows a batch program such as `npm.cmd` read `add|sort` as a pipe, and a failing test
  landed with the exit code of `sort`. Such an argument is quoted now, or refused. A first
  version quoted every argument. An attack showed that a script which compares `"%1"` then
  printed its usage, ended with 0, and a failing test landed. Plain arguments stay plain.
- A check that takes longer than one hour decides nothing: exit code 2, not a refusal.

## One line without an install, and whose Python the check uses (#662)

- The README starts with one `uvx` line. Uvx puts the environment of this command first on
  `PATH`, so the check ran with Constructicon's own packages. A branch that needs pydantic
  landed although the project does not have it, and good work was refused without pytest.
- An environment that uv made for a tool is now never the developer's. Such a one is in a
  cache (`CACHEDIR.TAG` above it) or has a `uv-receipt.toml`. A first version removed every
  environment that was not active. In a container whose environment is only on `PATH`, that
  landed a broken branch with the system's Python, so the rule needs these positive signs.
- With no active environment and no `.venv`, the command names the `python` that it uses. The
  "base" environment of conda no longer hides a project's `.venv`.
- A refusal shows only the command's own failure, and says that the copy has only committed
  files and must stay as it is. No message needs an installed command any more.

## Every landing is visible, and what real use showed (#662, #670)

- `constructicon-land --list` shows each landing with its time, verdict, branch and command,
  and what became of it: in `main`, waiting, dropped, refused, running or interrupted. It
  stores nothing new and changes nothing. The name of a check is now the typed command.
- A pass shows the last line of the check. A check has no Git data, and a test that skips
  itself for that reason proves nothing, so the reader must see "1 skipped".
- Two agents each made a real repair in another project of ours. Both landed at the first
  try, the second on top of the first, in 87 and 88 seconds with its whole test suite.
- In that project's history, 40 pairs of pull requests were open together. 27 pairs merged
  without a conflict, and the tests passed for all 27. The other 13 had text conflicts. So
  the README no longer suggests that such breaks are common. It is one project only.
- The first version of a looser rule for files that Git ignores (#670) was built and
  attacked, and is not merged. Three kinds of stale build output landed a broken merge with
  it, and it helped none of the projects that it was made for. #670 has the current state.

## The first minute, and two ways a broken merge landed (#662)

Strangers lost their first minute to the install and to the first command. An attack on
the gate also landed two broken merges with the shipped command. All are fixed here.

- The install brought a command named `verify`. When another tool has one, `uv tool install`
  stops. Contributors now run `uv run python -m constructicon._verify`.
- The first command of the README was refused in a uv project. With no active environment,
  the command now uses the project's own `.venv`, and says so.
- On Windows, one letter that the code page does not have lost the whole reason of a
  refusal. The gate reads UTF-8 now, or else the local encoding.
- `python -m constructicon.api.land` did nothing and ended with exit code 0, which means
  landed. It now runs the command.
- A check inherited `PWD`. A Makefile that uses `$(PWD)` tested the developer's folder.
- Every exported file had the fixed date of the merge commit, so `make` kept a build that
  was older than its sources, if the build folder is outside the merge. The files now have
  the date of the export, as in a clone.
- Known and not fixed: a check has no Git data, so a test that needs Git fails there, or
  skips itself and proves nothing.

## A third stranger would probably use it (#662)

A fresh agent with only the README tried to land broken work in its own uv project: a
rename, a removed dependency, files that exist only on disk, a kill, a moved `main`.
No result that landed failed its tests. The verdict was "probably", after "maybe" twice.

- After a landing had removed a package, good branches were refused, and the last line of
  the output, which agents follow, did not name the step that helps. It now says to merge,
  to install exactly the locked packages, and to type the command again, in that order.
- A branch with a `uv.lock` that is older than its `pyproject.toml` can land when the
  tests pass. `uv lock --check` in the test command finds it.
- The command is not ready for people outside. For 6 of 23 public projects it refused a
  good change, for one of two known reasons, and #662 allows one in five. #670 asks for
  the decision that would fix one of them.

## The packages of a check are those of the merge (#662)

The second cold trial landed a broken merge. One branch removed a dependency, and another
one imported it. The check ran with the packages that were installed for the second
branch, so the import still worked, and a fresh clone of the result failed.

- The gate refuses when the virtual environment of a check has a package that the merge's
  `uv.lock`, `poetry.lock` or `pdm.lock` does not have in that version.
- The gate can build its environment from ordinary installs of 18 public projects with
  such a file. That trial found two wrong refusals from before. With uv the environment is
  in the checkout, and a package that names a folder of its own was taken for the project
  (FastAPI, the MCP Python SDK). A project that installs no code was called a copy (FastMCP).
- A first version compared the lock file of the merge with the one in the developer's
  folder. A replay with uv showed that this is not enough: `uv run` adds the packages
  that are missing, and leaves one that is no longer named.
- A second version looked at the active environment before the run. The review showed
  that a command can name another Python, so the rule is now where the gate builds the
  environment of a check from the Python that runs it.
- A program such as `.\check.exe` that the merge does not have is refused. Windows would
  have started the one in the developer's folder.
- Without a lock file the command cannot know, and the README says so.
- A uv project is refused outside its environment, where every import fails.
- The version of the check's program is asked for in an empty folder. A module of the
  project could run all its tests in the developer's folder there.
- A script that an earlier landing brought is found for the next branch too.
- Messages that misled the trial say what to do: `--drop` names the developer's commits, a
  branch that has everything is not told to merge again. The `--` before the command is
  optional, because `poetry run` takes it away.
- With their own tests, in an environment inside the checkout, 6 of 8 public projects
  landed a good change and refused a broken one. Two refused the good one too, for known
  reasons: a generated file that Git ignores (Starlette) and a test that writes into the
  project (SQLModel).

## An answer for each check, not for each branch (#662)

A branch that had landed was answered with exit code 0 and "Already landed", without
running anything. So a branch that landed with a narrow check also "passed" the full
suite when somebody asked for it. Astra's review of the shipped command found this.

- The command now runs the check that was asked for on what is there, and refuses when
  it fails. Exit code 0 always means that this check passed on the named commit.
- The name of a run includes the commit to land on. A run that was killed cannot answer
  for a newer state, which also removes the special case for a late answer.
- The README says when a plain merge or a merge queue is the better choice, and that a
  landing is an unsigned merge commit.

## Three agents at once with the landing command (#662)

Three coding agents worked in worktrees of one small project, with the README's lines in
`AGENTS.md` and no other help. One changed prices from dollars to cents. Two wrote code in
dollars, with tests that passed. Git merges the three first versions without a conflict,
and 3 of 5 tests fail. With the command, the two late agents were refused, merged the
landing that the last line of the output named, repaired their code and landed. All 5
tests pass.

- The command that takes a landing did not work when another worktree has the target
  branch checked out, which is the normal case for agents. It now names that folder.
  Tests run the printed command in each case.
- Every refusal ends with what to merge to see it in one's own folder.
- `refs/constructicon/<branch>` holds the newest landing, which contains the others.
  `constructicon-land --drop` gives up those that the branch does not have. It clears
  that reference too, so nobody can take a dropped landing by mistake.
- When the target branch got other commits before its owner took a landing, the command
  stopped and advised a merge by hand, outside the gate. It now lands those commits on
  top of the waiting landing first, with the same check, and stops only when that fails.

- A run that was killed after it landed, and finished after another landing, printed its
  own older commit and said that the reference was there. It now names the newest one.

The command was also killed 609 times at random moments, over 501 pieces of work with a
known right answer, on Linux and Windows. The false sentence above was found this way.
No broken merge landed, none landed twice or was lost, and the developer's branches, index
and files did not change.

## What a cold trial of the landing command found (#662)

A fresh agent used `constructicon-land` from the README alone, on a project of its own.
It saw no wrong result, and it would "maybe" use it. The messages were the problem.

- A command that was killed after the landing and before the delivery left the commit
  in the private repository only. When the developer's branch then moved, the advice
  was to merge a commit that they did not have. Every run now first delivers a landing
  that waits.
- The output says when a merge also contains a waiting landing. A text conflict names
  its files and what to merge.

Not built: an option that copies a file that Git ignores into the tested merge. A stale
generated file can make a broken merge pass, and no check in the gate would see it.
`hatch` and `platformdirs` therefore stay refused. Look at it again when outside
developers have said what stopped their first landing.

## One command lands a branch only if the exact merge passes (#662)

`constructicon-land BRANCH -- COMMAND` (`api/land.py`) is the first way to use the
merge gate without writing Python. The README's first screen is its story, and a
test runs that screen as printed.

- Tests kill it during the check, between the Git install and the receipt, and
  before the developer hears of the landing. Each time the same command line
  finishes with one merge commit.
- The gate now sends the caches of pytest, mypy and coverage to its temporary
  folder. Without that, a plain `pytest` changed the tree and was refused.
- A command that names the developer's own folder by an absolute path is refused.
- The output of a long check keeps its end, where a test run says what failed.
- The gate refused good changes of ordinary projects. `git archive` obeyed their
  `.gitattributes`, for example `* text=auto` on Windows. A symbolic link could not
  be made on Windows, and Hypothesis stored its examples in the tested tree. The
  authority now exports exact bytes, and the comparison with the Git tree is as
  strict as before.

Tried on 21 public projects, each from an ordinary editable install on Windows. No
broken change landed. 13 took a good change. `attrs` and `python-dotenv` were refused
for tests that also fail in their own folders. `loky` was refused because a test
writes into the tree, and `hatch` and `platformdirs` because they need a version file
that Git ignores. `boltons`, `pyyaml` and `zope.event` could not pass their own tests
in that setup.

Known limits: two home folders that share one checkout have two lanes. A home folder
that is itself a repository is refused. A check that starts another Python leaves no
note, so a change can be refused as never run. On Linux, a commit is refused when it
has a symbolic link whose target `tarfile` rewrites, such as `./name` or `folder/`.

## The merge gate tests the merge, not the developer's folder (#660, #661)

A check started in the exported merge, but an editable install sent its imports
to the developer's folder. A broken merge then passed. Each gate run now makes
its own Python environment (`substrate/gates/environment.py`). Where the caller's
environment links to a working copy of the same repository, this one has the
merge's folder. It finds the caller's installed packages and follows none of the
other links except to projects outside the repository. An installed copy, a built
file or a link that the merge cannot replace gives `infrastructure_error` with a
reason. The rule's version is in `check_set_hash`, so a run sealed under the old
gate refuses to resume.

Three designs that watched imports with an audit hook were tried first. Each could
still be made to approve a broken merge, for example with `python -I` in a script.

A process that died during a check left a folder that blocked every rerun. A
snapshot now owns a numbered slot with an operating-system lock. The next snapshot
empties every slot whose owner died, and never one that is in use.

Known limits: a test that itself starts another Python by its full path gets that
Python. A `sitecustomize` module of the caller still runs. A project installed from
an index is recognised by its name, so a merge that renames it is not refused. A
strict editable install of setuptools is refused, because its link folder is a build
output. Entry points and other metadata stay those of the installed version.
A file that a build writes into the checkout but that Git ignores, such as a
generated `_version.py`, is not in the merge, so its import fails. On Windows a
test that starts the project's own console script by path does not find it. The
contained gate was read, not changed. It does not see the host's environment. Its
own `check_set_hash` moves, because it covers `authority.py`.

## Before the next source review start (#589)

The start on 2026-12-23 activated the store and stopped before the source claim.
Its entry script was given as a relative path, and `capture()` starts a child in
another folder. `capture()` now refuses that by name before it creates a file.

The entry used to judge the operator's own inputs only after activation. The same
check now also runs alone, before boot, as
[`--check-only`](../scripts/ops/README.md#source-review-after-activation).

After a source claim, losing the operator left a cleanup that only Python could
call. [`--cleanup`](../scripts/ops/README.md#source-review-after-activation) now runs
it from the retained claim and captures. If a guest turn still runs, run it again later.

[A rehearsal](../tests/test_source_review_window.py) runs the operator's commands
after activation in real processes, and both cleanups after operator loss. SSH,
the guest's root-only parts and the model turn are replaced. On hosted Linux,
[real service processes](../tests/substrate/test_source_review_linux.py) now run
`verify`, `qualify` and `collect` with synthetic evidence, and `run` up to its
missing credential.

After a source claim, the withdrawal backstop alone is not enough to park. It does
not remove a permit or close the guest window. Still unproven: the real guest's
folders and ownership, a real credential, and the model turn. #658 records a
traceback that the service can write before its refusal.

## The change trace reads clean connector reviews (#654)

When the connector finds nothing, it edits one summary comment and creates no
review. `capture` read only reviews, so it called reviewed changes unreviewed.
It now records that summary as `NO_FINDINGS` for the commit it names. The table
below is corrected: #646 was reviewed at its final head, and #647 at the commit
before it. The connector is recognised by its account id, not its name. An older
record still traces and says that these comments were not read.

## The required test run is split over four jobs

The `verify` job ran every test in one process, and its last six runs on main took
31 to 45 minutes. Four jobs now each collect the whole suite, run every fourth
test file and publish a receipt over all four shares. `verify-complete` refuses
unless the four receipts agree, so a missing or differently divided share blocks
the merge and is named. [The CI guide](M8_CI.md#stable-merge-checks) has the
rule and its limit: equal receipts do not prove that the collection was complete.
Four processes cannot show that one test file breaks another, so the push to
`main` still runs the whole suite in one process. Plain `uv run verify` does too.
The pull request holds the measured times.

## Helper scripts refuse bad input early (#653)

`bench` checks `--out` and `--step-timeout` before it measures. A failed wheel
write removes its partial file, so a retry can succeed. The native path check
refuses any second `NAME=` text in the recipe, because the shell would use the
later value. It is a text search and does not find `read` or `printf -v`.

## One merged change, traced to installation (#649)

[change_trace](../scripts/change_trace.py) answers "merged?" and "controller?"
separately from a captured record and local Git. [Work tracking](WORK_TRACKING.md#trace-a-merged-change)
has the commands. Against an installation that an operator stated as `607bc8b`:

| Change | Review | Controller | Changed paths outside the controller |
| --- | --- | --- | --- |
| #645 | `stale`: it covered an earlier commit, and 12 paths changed after it | `exact` | 12 of 20 |
| #646 | `exact`: it names the final head | `matching_tree`: the change contains nothing the controller installs | 7 of 7 |
| #647 | `stale`: one path changed after it | `stale`: the installed content differs | 2 of 3 |

The installed commit does not show whether the outside paths, such as operator
scripts, were delivered. Checks are `matching_tree` for all three: `qualify` and
`containment` ran only on the head, whose files are identical to the merge.

No human approval is recorded on any of the three, and the ruleset requires
none. The trace still reports `missing`, so it exits 2. The record is unsigned:
Git confirms its commits and trees, but not its reviews or check results.

## One stalled role in the terminal and the canvas (#650)

[run_view](../examples/run_view.py) reads one journal snapshot per tick and
renders it twice, so the terminal and the page name the same role, request and
next step. The batch and crew readers now share `current_events` in place of
their own two scans. A new attempt supersedes an earlier park or failure, so a
recovered role no longer reads as failed.

[The tests](../tests/e2e/test_run_view.py) run the printed command in fresh
processes on both recipes, including a crash after the reply is stored. The run
kept one completion per role and one reply per request. An exact replay changed
no database row. The view resumes nothing itself. Its waiting times come from
scripted local runs, so they say nothing about where a real run spends time.

## Operator-store lane dispatch (#601)

Only explicit `maintain` dispatches a lane. The CLI tests verified that
`provision`, `publish`, or `activate` after the options and before a lane
exit 2 before service lookup or withdrawal. The tests also verified that
`maintain` still dispatches.

The [store module](../src/constructicon/substrate/executors/operator_store.py)
hashes its whole source into both descriptor laws. The offline rehearsal
confirmed that the updated module refuses a legacy descriptor and accepts a
fresh generation after withdrawal, publication, and activation. Keep the
pinned prior installation for legacy recovery. Coordinate upgrades with
qualification and publication of a fresh generation above the withdrawal
floor, then activate it with the matching installation. The rehearsal used
substituted host primitives.

Both full store module revisions exceeded the 65,536-byte advisory source
review limit, so nothing was submitted. Reviewing only the tests would leave
the implementation unexamined. The parser change still needs independent
implementation review.

## From READ activation to source review (#589)

The [operator entry](../scripts/ops/README.md#source-review-after-activation)
checks the existing activation receipts, source selection and independently
pinned installation before claiming the same next step as the fixture.
A successful source review leaves the reply and native usage in private
captures. The Linux rehearsal checks activation separately from the scripted
delivery tests. Neither proves live host compatibility or authorizes spend.

## Source review across separate hosts (#589)

[RemoteWindow](../scripts/ops/source_review_remote.py) keeps the published
repository, owner record and spent slot on the operator. The installed
[service](../src/constructicon/api/source_review_service.py) receives the
bounded document on stdin. Its private parent is `/srv/csr<suffix>/p`
with one to four lowercase letters or digits. Four uses all 107 bytes of
the relay socket path. Use POSIX paths for the guest configuration, even
on Windows. Reserve the store exclusively through withdrawal. The
prepare-only generation-one fixture remains a separate, closed route.

Keep the private captures. The collection stream can contain source.
After operator loss, run the entry's `--cleanup` on the same pinned host with
fresh captures. It reads the retained window ID and permit digest, which are
saved before preparation and placement respectively. Cleanup withdraws the
store even before placement. Retain custody on missing or
uncertain evidence and reconcile lost leases with the original controller.
Never repeat dispatch. If only collection was lost, `payload` can read
the same journal-verified result with fresh captures, the retained permit
and the run digest.

Isolated Linux tests substitute SSH and the account name for preparation,
placement and withdrawal. The separate scripted lifecycle substitutes
host assembly, transport, store and native peer. No deployed host,
qualification, vendor disclosure or live result is established. A live
window needs the specific approvals in ADR 0030.

## Source execution and private delivery (#589)

The [operator window](../scripts/ops/source_review_window.py) spends the
approved slot before requesting placement. The trusted operator must place
the identical permit at a fresh root-owned sibling of the service parent
and remove it on exit. The service checks the bytes before intent, at
admission, before reservation and through invocation. A rehearsal permit
alone cannot dispatch. The source route now uses the existing Claude meter.
After withdrawal the collector checks the retained reply and one journal
attempt before writing usage once. Missing counters and price stay unknown.

The installed test uses separate processes for qualification, execution and
recovery. It substitutes root placement and ownership, the store, transport,
host assembly and Claude peer. It does not override admission or the native
meter in the operator window. The older rehearsal still uses test doubles.
The shared provider revision changed for Claude READ and WRITE. Reconcile
old attempts with their pinned controller before replacing it.

No deployed placement driver or live host qualification is established.
Keep the owner record, store and controller in custody on uncertain cleanup.
A live selection still requires explicit installation, subject and cost
authority under ADR 0030. Earlier entries describe their tested revisions.

## Source transfer and qualification (#589)

The [operator transport](../scripts/ops/source_review_transfer.py) streams
one document to the installed service child through the maintenance helper.
It requires an exclusively reserved, freshly provisioned fixture. A separate
process checks the controller before transfer. A fresh lock checks the
physical binding, withdrawal, registered window and Git bytes afterward.
A missing receipt leaves the result unresolved. Recover a registered window
by ID without resending. Keep incomplete registrations for operator review.

The [Linux proof](../tests/substrate/test_source_review_linux.py) substitutes
the SSH connection and service account name. It runs the generated commands,
sudo and the installed controller. It establishes no deployed host state.
The [qualification comparison](../tests/api/test_source_review_qualification.py)
uses synthetic startup evidence. The fixed fixture cannot qualify a derived
commit, and a source permit does not transfer between commits. Production
admission and materialization remain disabled. No disclosure or live authority
follows from these proofs.

## Installed preparation under real Linux ownership (#589)

The [prepare-only entry](../src/constructicon/api/source_review_preparation.py)
runs under the existing maintenance helper. The [Linux proof](../tests/substrate/test_source_review_linux.py)
uses an isolated mount namespace, a controller built from tracked files and
locked wheels, a private service-owned parent and a disposable generation-one
store. The child checks the boot, installation, inherited lock and store.
A different store identity refused before staging was consumed.

Killing the child after registration left the input on disk. Before starting
another child, the test reacquired the lock and verified the original store
and withdrawal without rewriting either. A fresh service process withdrew
the same window and consumed the matching input. Changed input is retained.
An incomplete registration or evidence of a run requires separate handling.

This proves preparation and cleanup on a disposable fixture. It does not
qualify the deployed controller, cross-host transfer, credentials or dispatch.
No provider was assembled. Keep the live route disabled.

## Selection and recovery on larger changes (#639, #640, #589)

Opening #638 found all 18 changed Python paths. Selecting 16 left two
visible gaps on reopen. Above 16 paths the selection starts empty.
The inventory stops at 64 paths or the existing byte limits. A parked
request is still unanswered, and a partial patch still needs inspection.

Record queries now prove the run without copying a graph they discard.
Callers receiving a world still get isolated mutable data. On the #631
12-file submission, three alternating Windows pairs against `e9d411f`
gave medians of 45.90 s before and 44.77 s after. One pair regressed.
The reports matched except for generation time. Each had one run, 62
events and 12 request effects. The copy removal is verified. A repeatable
end-to-end speedup remains unproven.

The [crash regression](../tests/e2e/test_change_review_batch_example.py)
interrupts the second of three replies after its message is stored. Exact
recovery preserves message identities and effects, and a further replay
changes no durable rows. A changed payload on a separate copy conflicts.

The [offline custody test](../tests/test_source_review_window.py) reaches
qualification with synthetic startup evidence and a provisioned-only
store. Qualification refuses the unsealed evidence and withdrawal succeeds
without opening a credential or reserving a slot. Host checks and store
operations are substituted. Physical custody and live dispatch remain
unverified.

## Durable review execution (#636, #637, #589)

In a matched Windows pair, submitting the 12 selected files of #631 took
64.35 s on `87e6eaa` and 54.43 s after reusing the creator proof within
a single lookup. Only the report timestamp differed. Both submissions
produced one run, 62 events and 12 request effects. The worker still checks
every creator, sealed fields and event history. It refuses a lost
transaction and drops the proof if SQLite's change counter moves. The
[known counter limits](https://github.com/sushiHex/constructicon/issues/595)
still apply. No proof is cached across worker lookups.

A forced exit on the sixth reply left five commands complete, one
prepared and six replies stored. Restarting with the same reverse-order
input completed 12 replies in one run at 112 events. Exact replay changed
no durable rows. A changed sixth payload on a copy returned an idempotency
conflict. Startup can advance work already recorded, so the conflict
preserved the messages and effects while the event count grew.

[Assessment rates](CHANGE_REVIEW.md#open-a-change) use a reconciled count.
The #634 blind pair used 41,029 reported tokens and 42.6 summed job seconds
for three unique findings. One exchange added 44,808 tokens and 54 job
seconds for zero additional findings. The sample supports keeping the
second opinion optional. It cannot rank the providers or establish charges.

The [offline window](../scripts/ops/source_review_window.py) now calls
the [installed phase handler](../src/constructicon/api/source_review_operator.py).
The nonroot Linux proof uses separate supervisor and guest installations,
a fresh process per phase and the real boot ID. The unprivileged test
substitutes controller ownership checks, local staging transport, store
primitives, host assembly, peer and meter. The supervisor checks the
inventory before transfer and compares all observed fields. The guest
reads the single spent slot, rechecks the permit and retains the private
reply. The supervisor verifies withdrawal before delivery. Process death
after exchange left one spent slot and recovered to cancellation after
withdrawal using a simulated expired lease.

Live source dispatch remains disabled. The fixture shares private storage.
It cannot prove independent physical custody, a qualified host, real
withdrawal, disclosure authority or a live turn.

## Review gaps and the first blind comparison (#627, #632–634)

The batch CLI holds one query-only journal view during synchronous
observation. A concurrent commit becomes visible to the next observation.
On copies of the same 12-request journal, median CLI refresh with an
assessment fell from 10.53 s at `92876f1` to 4.37 s across three runs
per version. One fresh submission took 87.86 s and its counterpart
81.32 s under concurrent Windows load. Reports matched apart from
generation time. Replaying the original key retained one run, 62 events
and 12 requests. Worker time still dominates submission.

[Private inspection](CHANGE_REVIEW.md#inspect-a-gap-locally) displayed all
19 oversized patches beyond the submission limit in the 60 changes ending
at `18dc3f7`, plus the batch adapter in #631. Viewing them adds no review
credit. On #631 the report exposed that omitted adapter and prompted
direct inspection. No defect was attributed to the observation.

In the [two-change pilot](https://github.com/sushiHex/constructicon/issues/634#issuecomment-7886738764),
both blind reviewers found all three seeded regressions and cleared five
clean controls. Independent checks confirmed their examples. One exchange
added 44,808 reported tokens and no verified finding. Blind recall was
already perfect, budgets differed and the second route did not attest its
served model. This leaves the equal-budget question open.

## Local review and paired recipe (#626–629)

[Open a change](CHANGE_REVIEW.md#open-a-change) projects one inventory and
at most one run. The private decision references that inventory and the
observed request and reply identities. Partial state or changed evidence
leaves history only. Refresh the snapshot after replies. The report never
dispatches a reviewer, runs tests or grants approval.

On the original commit pairs, the four-file selection for #624 left six
additions outside. A fresh full selection yielded ten requests and #593
yielded two. Scripted replies, reopening and replay retained a single run
per selection. In a two-file selection on #558 the second answer left the
first request outstanding. A process exit after reply storage exposed a
recorded answer awaiting recovery. Replaying the same input and key settled it.

A fresh author built the paired graph from the brief and discovered contracts.
Removing one binding produced a validator path and capability hint sufficient
to repair it. The scripted test compares a change with a no-change control,
restarts between operations, and exercises alternate compatible mailboxes.
Bindings, graph and manifest hashes changed while connections, input and
scripted answer text agreed. These are two paths under a fixed operator.
Independent reviewer identity, quality gains and repeat use remain unproved.

## Software factory direction (#625)

The [outcome map](WORK_TRACKING.md#product-direction) links the adopted plan
to GitHub milestones. The four-file example on #624 illustrates a historical
selection. Six additions were outside it. The ten-request target applies to
a fresh selection after added-file support. This planning change ships no
review interface and enables no dispatch.

## Run transition event pairing (#609)

SQLite rejects mismatched target status and lifecycle event pairs before
allocating a sequence number. The transition uses the core terminal and
resume-attempt event laws, including the fenced source status for attempts.
The regression checks that refusal preserves the
run state and journal and that a valid retry commits at the next sequence.
The projection fence tests retain a valid transition pair when exercising
corrupt journal evidence.

## Durable review latency (#573)

On Windows at `653d78d`, first replies for 1, 4 and 9 files took 4.61,
16.00 and 49.94 seconds. The nine-file command spent 32.38 seconds waiting
for settlement and 8.33 rendering the result. A separate four-file reply
profile attributed 34.8 of 44.8 profiled seconds to 340 run-world checks,
including 161 full proofs. Nested profiler times overlap.

The normalizer now handles common exact JSON types before model and enum
dispatch. Creation checks avoid redundant normalization. Attestation readers
consume scalar identities from the same complete proof. Full-world callers
still receive isolated copies in owned snapshots. No proof crosses snapshots.

Fresh processes reading identical journal copies produced equal status JSON
at all three sizes. The next reply took 23.41 versus 18.13 seconds at four
files and 73.99 versus 44.23 at nine. These are single paired samples under
concurrent load, below the 2× target. Isolate timing runs from other local
tests before drawing conclusions about smaller differences.

An isolated repeat on 2026-12-12 compared `653d78d` with `dcc6e17` on
Windows. Each command ran in a fresh process against small distinct Python
files, and each figure is the median of three runs in seconds. The
harness was uncommitted then; `scripts/ops/change_review_latency.py` now
repeats the method from any checkout.

| Files | Step | `653d78d` | `dcc6e17` | Ratio |
| --- | --- | --- | --- | --- |
| 1 | submit | 5.07 | 4.62 | 1.1× |
| 1 | first reply | 5.44 | 4.32 | 1.3× |
| 4 | submit | 21.36 | 13.36 | 1.6× |
| 4 | first reply | 20.20 | 10.18 | 2.0× |
| 4 | second reply | 21.82 | 10.01 | 2.2× |
| 9 | submit | 77.69 | 42.04 | 1.8× |
| 9 | first reply | 63.11 | 32.27 | 2.0× |
| 9 | second reply | 65.84 | 32.43 | 2.0× |
| 9 | status | 16.23 | 8.96 | 1.8× |

Unrounded, replies at four and nine files improved 1.96× to 2.18×, which is
the 2× target within the spread between runs. Submit, status and the one-file
reply improved less. The `653d78d` runs shared the machine with one light
analysis process, and their nine-file submit ranged from 71 to 86 seconds.

A profile of one nine-file second reply at `dcc6e17` attributed 34.7 of 58.8
profiled seconds to 266 full run-world proofs, for 36 appended events, 488
read snapshots and 102 write transactions. Canonical JSON took 30.0 seconds.
Polling sleep was negligible. Read snapshots reused a proof 303 times. Inside
one command-backed proof the creation command serialises the plan twice, and
the row comparison serialises the plan's manifest, inputs and origin again.
Each of those checks carries a guarantee: the round trip detects typed
normalization, the manifest comparison covers fields a schema-1 hash
excludes, and the origin has no hash comparison at all. A later change may
reuse an encoding already made inside the same proof but must keep every
equality; nothing is built. Reusing a proof inside a write transaction would
change the rule `tests/substrate/journal/test_read_snapshot_proofs.py` pins.
Which write or snapshot ran each proof was inferred from call counts, not
recorded. Batch size was the only variable in that table.

Retained history costs far more than batch size
([#590](https://github.com/sushiHex/constructicon/issues/590)). At `dd4b3d2`
the harness first ran one-file batches, each submitted and answered once, in
the state directory the measured batch then used. Medians of three isolated
runs, in seconds:

| Files | Prior batches | submit | first reply | status |
| --- | --- | --- | --- | --- |
| 4 | 0 | 11.92 | 8.92 | 3.30 |
| 4 | 2 | 22.59 | 21.97 | 8.30 |
| 4 | 4 | 36.72 | 37.69 | 14.58 |
| 4 | 8 | 78.53 | 109.50 | 49.24 |
| 1 | 16 | 143.24 | 191.29 | 114.32 |

One profiled one-file reply after six prior batches ran 971 full proofs for
3 appended events. A reply's cost is its guarded read views, times the
attestation creators the directory retains, times the size of each creator's
manifest and creation plan. Every such view proves every creator: a
deliberate damage check. Three trims are merged. Once the prefilter has
succeeded in a read view, later guard registrations in that unchanged view
skip it (#602): in a one-file reply after twelve prior batches, full proofs
fell from 2,093 to 1,412. A lookup by command id derives each identity once
(#603). The result alias and the event page read the run head in one view
(#604): five fewer views and 65 fewer creator proofs in that reply. None
changes the growth with retained history, and no design that does is
selected. The decision is that a review state directory is short-lived: use
a new one per batch, and keep it for that batch's status, replies and replay.

Reusing an encoding inside one proof is not worth building. In the nine-file
profile it would remove an estimated one or two of roughly twelve
manifest-sized encodes per proof, and the history cost above is an order of
magnitude larger. That estimate comes from profile call counts, not from a
prototype.

The harness also varies the shape of prior batches (`--history-files`,
`--history-replies`). At `2b9bdac` with the harness change applied, a
four-file batch after four prior batches, medians of three in seconds. These
Windows runs shared the machine with another measurement, and their one-file
answered row is about 30% slower than the isolated row above, so compare the
rows with each other only:

| Prior batch shape | submit | first reply | status |
| --- | --- | --- | --- |
| 1 file, answered | 47.06 | 47.84 | 19.44 |
| 1 file, unanswered | 54.69 | 58.10 | 16.35 |
| 4 files, all answered | 97.85 | 105.26 | 56.87 |
| 4 files, unanswered | 109.75 | 116.95 | 39.05 |

Each shape retained five runs. With answered prior batches, four-file
batches roughly double submit and first reply and triple status against
one-file batches. An unanswered prior batch costs about as much on submit
and first reply as an answered one, and less on status.

Linux (WSL2, ext4, Python 3.12) also grows with retained runs. Four-file batch,
one-file answered prior batches, medians of three in seconds; these ran while
a Windows measurement was also running:

| Prior batches | submit | first reply | status |
| --- | --- | --- | --- |
| 0 | 6.28 | 6.28 | 2.49 |
| 2 | 13.77 | 18.68 | 6.79 |
| 4 | 24.79 | 31.27 | 11.92 |
| 8 | 63.54 | 73.85 | 33.17 |

Neither table was taken on an idle machine. Prior batch shape was not varied
on Linux, so the shape effect is a Windows measurement only.

One of the two scans is now cheaper. Since `f801a22`
([#594](https://github.com/sushiHex/constructicon/pull/594)) a read snapshot
computes each manifest's content identity once instead of once per lookup.
The same two tables re-run at `f801a22`, medians of three in seconds, again
not on an idle machine and not at the same machine load as the runs above.
Windows, four-file batch after four prior batches:

| Prior batch shape | submit | first reply | status |
| --- | --- | --- | --- |
| 1 file, answered | 17.71 | 19.49 | 7.10 |
| 1 file, unanswered | 20.93 | 21.72 | 6.19 |
| 4 files, all answered | 48.07 | 59.38 | 28.80 |
| 4 files, unanswered | 52.99 | 51.51 | 16.19 |

Linux, four-file batch, one-file answered prior batches:

| Prior batches | submit | first reply | status |
| --- | --- | --- | --- |
| 0 | 7.64 | 8.17 | 2.92 |
| 2 | 13.29 | 15.40 | 5.77 |
| 4 | 20.27 | 22.49 | 7.91 |
| 8 | 24.58 | 25.46 | 9.38 |

The Linux row with no history is 17 to 30 percent slower than before, which
is probably the load difference between the two sessions. History still
costs: eight prior batches roughly triple every step on Linux, and prior
batches of four answered files instead of one roughly triple submit and
first reply and quadruple status on Windows. The
creator prefilter and the per-lookup table scans are unchanged, so the
advice above to start a new state directory when latency matters still
stands.

## Offline advice packet for the deadline change (#579)

On 2026-12-12 the packet producer ran offline at controller `dcc6e17` for
`075b906` on `src/constructicon/substrate/_lifetime.py`. The instruction is
1,997 bytes against the 8,192-byte ceiling. Its summary reports one added
`async_function` named `deadline` and no other fact. The defects an
independent review found before that change merged concerned the function's
behaviour and its tests, which a summary of top-level definitions does not
carry. No host was contacted and no model was called.

The owner decided on 2026-12-12 that no live advice window is requested until
a task suits a summary-only route. Giving the route source text is an
unselected candidate; [#589](https://github.com/sushiHex/constructicon/issues/589)
records a design and the owner decisions it needs.

## Review identity and inventory diagnostics (#568, #569, #571)

Real SHA-1 and SHA-256 repositories accepted full commit IDs and refused
resolvable prefixes before review state creation. The controller and target
can use different repositories. The diagnostic now names the inventory
failure when a valid intended edit also adds an unrelated file. The
schema-2 helper has a new source pin in the living diagnostics record.

In the offline bridge fixture, two distinct requests produced identical
instructions. The original collector accepted the first window with the
second intact packet. New native preparation and unanswered handback now
require a unique decoded source pair among the batch's full-source members.
The regression exercises refusal before mutation, legacy command replay and
a per-file operator reply. This is a within-batch check. Native capture
alone cannot establish path provenance across independent batches.

## Unguided review and Git timeouts (#565, #567)

Two independent readers each reviewed five parent-to-commit changes without
defect labels in roughly three minutes per lane. They used Git directly.
One lead per case, checked separately:

- A real SHA-256 repository accepted a 40-character prefix at the blob
  selector (`b0d2c0b`). The maintenance diagnostic omits the new inventory
  check from its recognized names (`9dea4da`).
- Nested Git selection (`5b64ca7`) and Windows preflight newline translation
  (`15de98e`) were historical defects already corrected at `94b5d69`.
- Framing reduced accepted input coverage at `6f4a062` and `6470076`.
  Producer fixtures grew from 7,947 to 8,193 and 8,058 to 8,196 bytes.
  Both refusals respect the 8,192-byte cap. Counting them as broken
  enforcement would be a false positive.
- Identical-summary sibling handback (`6cc1c6b`) was settled by #572:
  an identical summary means an identical source pair, which refuses as
  `batch_native_ambiguous_source`. Since #585 a differing sibling's window
  is also shown refused under another member's binding.
  Readers abstained on `aac86c8`, `5e5fde3` and `3482a34`. No exhaustive
  answer key exists to count misses or infer recall.

Across 49 changed Python paths, 18 were additions and 12 oversized pairs.
Ten of those pairs fit a retained patch. Measurement used a larger offline
inventory limit for the 17-path case. The public limit remains 16. Text
inventory now points to conditional inspection routes. Rechecking `6470076`
found two usable patches. Holdout `1763ca7` needed no hints and `223e392`
had two oversized pairs, only one of which fit.

At `0079167` an operator submitted both changed files, relayed independent
review advice and verified partial progress and completion in fresh processes.
Two resumes spanned 115.11 journal seconds including review waits. Replaying
submit and the final reply preserved result and timing. Zero native attempts
were recorded. External reviewer usage and charges were unmeasured.
The ordinary Git timeout now follows the structured refusal path. Since
#584 the bounded reader does too: a deadline kill reports
`review_git_timeout`, and any other non-zero exit reports its code.

## Historical review and batch outcomes (#563, #564)

Two independent readers inspected opposite revisions of six targeted cases.
They identified all six historical problems: instruction overflow escaping
the CLI, incomplete report framing, duplicated usage, missing path diagnostics,
first-only size diagnostics and contradictory syntax status. The controls
were clean for those specific behaviors. Readers had source and a topic,
so this measures guided review, not unaided model recall.

One control exposed a separate defect. After a failed parse, V2 accepted
symbol claims and truncation flags. Across before, after and both-side
parse failures, nine altered summaries passed at `37c119a` and now refuse.
All three genuine summaries still pass. The guard revision changes.

On #548 a fresh-process review of one whole file and one patch took 37.17 s
through two operator replies and 52.09 s through replay. The retained span
was 26.64 s including waits, with two resumes, zero recorded native attempts
and unknown cost. The journal span excludes CLI setup and replay overhead.

## Partial review and usage (#560, #561)

On the same 48 Python path occurrences as #553, 31 passed whole-file
preparation and eight more parked for human review with partial evidence.
Fresh processes recovered all eight requests. Two additions and seven
oversized patches remained outside the batch. Full Git object IDs pushed
two otherwise displayable patches past 4 KiB.

An offline mixed review of #558 completed in 30.81 seconds with two
operator replies. Replaying submit and reply preserved the result and
metering (44.41 seconds total, unmeasured usage, unknown cost). An independent
reader given only the prior collector and report identified the copied-window
defect. With identical fixture observations across two directories, the
report counted eight input tokens before the fix and four after. Repeating
one directory gave four on both revisions. This is one targeted check.

The offline usage report now offers text and retains JSON by default.

## Review evidence and usage (#554, #557)

V2 advice rejects either mismatch between syntax diagnostics and comparison
availability before executor lookup. The advice guard revision changes.
The offline batch report counts a copied delivery once across custody paths,
while preserving independent windows with the same RunId.

At `56f6f34`, an offline replay of #468 completed both eligible Python paths
out of five in 32.93 seconds with two scripted replies. Fresh processes
recovered partial progress and replayed submission and reply with the same
result and metering. This measured recovery. Native usage and cost were unknown.

## Blind review and local coverage (#553)

For the 20 first-parent changes ending at `0e85af7`, inventory found 48
changed Python path occurrences. Of 17 excluded (15 oversized, two added),
11 had [local text patches](CHANGE_REVIEW.md#check-a-behavioral-claim-locally)
within 4 KiB. Six exceeded the patch limit. Local inspection adds no durable
review coverage.

Separate Codex readers saw only the selected source and review question.
One reproduced the pre-`4e5ba2a` unchanged-AST contradiction. On the fixed
control the proposed diagnostic was invalid. A corrected fixture exposed
a distinct [validation gap](https://github.com/sushiHex/constructicon/issues/554).
On the `a7e9576` holdout the reader identified acceptance of a verdict-only
report but qualified the contract impact. The follow-up `b0c2ae2` refused it.
These targeted historical checks do not estimate general defect recall.

## Maintenance capture capacity (#551)

Maintenance WRITE and its CI check now allow 256 MiB of expanded Git objects.
At `fff3ea0` the full ancestry left only 870,067 bytes under 192 MiB, below
the 1 MiB reserve. The ordinary limit is 128 MiB. The workspace revision
binds the limit. Full closure, fresh quarantine and independent wire and
object limits still apply. The archive reuses the prior handoff blob, so
future entries only rewrite the small current file.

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

Across #524 and #526, four of seven changed Python path occurrences completed
with scripted advice. The test file exceeded the byte limit twice, the new
inventory module lacked a before revision, and both runs replayed. Four live
closeouts credited no new defect and used different criteria. See the
[original baseline and closeouts](AGENT_HANDOFF_ARCHIVE_2026-12-09.md#review-coverage-and-advice-baseline-547)
and the [batch guide](CHANGE_REVIEW.md#inventory-changed-python-paths).

## Offline source review (#589)

Option 1 separates the launch recipe from custody. The source READ revision
is stable across roots for the same commit and recipe. Both versioned lease
references name a fresh window. Under a trusted private parent, each exclusive
window directory records preparation before Git starts. Retain an incomplete
directory as abandoned. Never resume it or reuse its name. Recovery requires
the completed registration and matching authority and acquisition directories.
Keep the authority and closure markers. This assumes a protected parent and
stable filesystem identities within one boot. If verification fails, retain
the window in the directory inventory and escalate without claiming closure.
On POSIX, creation and verification require a canonical parent owned by the
effective user without group or other write permissions. Reboot recovery
remains unproved. The approval directory and ancestors are trusted inputs.

The [rehearsal](../examples/source_review_rehearsal.py) rebuilds the one-file
commit locally, exports the Git snapshot and collects a simulated reply
privately. An offline approval binds the local subject and instruction.
The first exclusive marker suspends reuse before derivation. The second
spends the simulated review after the verified read. A missing usage record
after intent leaves usage unknown. Scripted tokens never establish cost.

The leased test acquires both providers, records their recovery inputs,
materializes only the workspace and checks both Git closure refs before
delivery. The executor stays inert. The test supplies fixture qualification,
guards and a successor epoch. Linux runs the fixed file reader. A separate
Linux test exits with the workspace open and again between closures, then
replays recovery in fresh processes. These files are offline evidence, not
control-plane journal rows. They do not establish journal-driven run closure.
Direct snapshot tests bypass both leases.
The [offline consumer](../examples/source_review_consumer.py) uses a fresh
journal per window. The same instruction produces the same run ID, so sharing
a journal could replay a previous approval's reply. The second approval check
here precedes admission. The READ permit pins the prepared provider and
expires one turn before approval expiry. Delivery requires a successful
terminal event, both released leases, matching Git closures, retained guards
and absent payloads. A failed collector cannot retry with that approval.

Only the test substitutes the source dispatch refusal for its scripted
launcher. It also substitutes the meter writer so simulated counters stay
out of actual usage. The private delivery identifies the subject, approval
and simulated usage. No price is inferred. Production source admission and
materialization remain disabled.

Recovery is cleanup only. A fresh process checks the registered window,
both lease references, provider revisions and physical inventory before
recording cancellation. Only a lost owner can be replaced. The walker
reconciles stale acquisitions before observing cancellation. It discards
uncheckpointed work and releases checkpointed work. Neither path delivers
a reply or mints a permit. A missing usage record means unknown.

If custody or journal evidence is incomplete, retain the window and escalate
as unclosed. There is no background retry. Keep the pinned release available
until cleanup succeeds. This assumes exclusive offline recovery and stable
filesystem identities. It does not prove reboot recovery or live process
termination.

Legacy reference formats remain unchanged. Shared source hashes advance
adapter revisions. Recover existing leases with their pinned release before
upgrading and requalify before live use. No qualification transfers across
documents.

**Installed offline boundary.** Run
`uv run python -m tests.substrate.source_review_installed` as a nonroot Linux
user with a protected home and cached build dependencies. The supervisor
and scripted peers come from the checkout. The guest API, Git reconstruction,
execution and recovery come from the installed wheel. The scripted SSH
transport executes the emitted commands locally. No VM or vendor is contacted.

The [stager](../scripts/ops/claude_read_session.py) sends only the approved
document on stdin into a fresh private directory. The
[guest](../src/constructicon/api/source_review_guest.py) verifies the bounded
file, rebuilds and reads back the three Git objects, then removes the
transport copy. Retain a failed staging directory under private custody.
Qualification observes the target and document again and binds the exact
provider revision, graph, journal, attempt and deadline. The window marker
prevents local readmission. It cannot withdraw a store.

The [offline operator window](../scripts/ops/source_review_window.py) checks
canonical single-use record bytes before derivation and again after guest
observation. The owner issues a record by placing it in custody and recording
its digest. Building fixture bytes grants no authority. Revocation after the
second check cannot stop an in-flight turn. The integrated test uses the
production binding and maintenance logic over a portable store double.
Every admitted window withdraws, even on failed derivation. The receipt
requires a second lock after maintenance exits. It checks the same store,
lock and bundle, the current anchor, withdrawal and generation floor.
An uncertain receipt retains custody.
Use only a dedicated, exclusively reserved store. Maintenance disables the
selection before reporting the generation floor. No parser or store law
changed for #601.

The installed [operator API](../src/constructicon/api/source_review_operator.py)
assembles a sealed READ provider afresh for qualification and execution.
It reports observed document, instruction, graph, grants, runtime and
provider revision. In-process boot and controller checks detect drift on
a trusted host. They cannot independently attest the running installation.
The real provider refuses source materialization. Scripted success exercises
a test-only peer. A reboot or controller change blocks recovery through
this API. Retain custody and escalate both leases to the operator for
reconciliation before any new attempt.

**Live decision: no-go.** A protected supervisor must independently check
the installed bytes, boot and qualification, place and read back the permit,
and establish physical withdrawal. No production command or dispatch
authority ships here. A live window also requires a source-specific seal,
an owner-issued record naming published revisions and the file, and
explicit authority for installation, disclosure and subscription overage.
Rehearsal permits and scripted token counts establish none of these.
