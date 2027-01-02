# Playbook

How a **wave**, a round of four tasks, ends in something the owner can use. If you were asked for one thing,
do just that, and use only the [second half](#when-you-notice-this).

[AGENTS.md](../AGENTS.md), the [invariants](INVARIANTS.md) and the
[delivery policy](WORK_TRACKING.md#delivery-policy) hold the rules. They win over this page, and it gives no
permission.

## The idea

`constructicon-land` does not believe a green branch. It believes the exact merge, tested in a fresh copy.
Our own work gets the same treatment:

> **Nothing is proven until someone who did not build it has tried it on the real thing.**

Green tests and a clean review are where the proof starts. How far it has to go, the
[risk of the change](WORK_TRACKING.md#1-match-verification-to-risk) decides. A typo only needs its facts checked.

## A wave

When the owner writes "do 1–4 by the playbook", the tasks are chosen: look at `main`, and go on with step 3.

1. **Look back.** Read the last closing note. Is `main` green? Who has used the last result, and where did
   they stop? Does its rating still hold? Repair that first.
2. **Choose.** Recommend exactly four tasks for one outcome that a user will notice, in line with the
   [product direction](WORK_TRACKING.md#product-direction). Getting the last result used beats adding to it.
   Each task answers something that happened: a merge that broke, a good branch that was refused, a user who
   gave up. Say what done means and when to stop. The first task can start without any answer.
3. **Ask.** Bring all that only the owner can decide in one message, before the work that needs it. Let a
   second model attack your question first. Then give the gain, the cost and your advice, and ask for yes
   or no. Silence is not a yes. Go on with the rest.
4. **Work.** Begin with the doubt that decides what comes next, and with evidence that already exists. Tell a
   helper which exact check will judge its work, how many calls and minutes it has, and to hand back what is
   unfinished. Land branches that are ready side by side with
   [our own command](../AGENTS.md#several-branches-at-once), and write down what it refuses.
5. **Try it on the real thing,** before the merge.
   - It changes what may land: attack it, as [below](#when-you-notice-this).
   - It changes what a user types or reads: give a fresh agent the README and an ordinary project, and let it
     land good and broken work. Install the new version for it; the README's line installs the one on `main`.
     Such agents
     [named 34 places](https://github.com/sushiHex/constructicon/issues/662#issuecomment-8083353832) where they
     stopped or had to guess.
   - It talks to another program or service: type the documented line there once. If you may not, ask in
     step 3. Our stand-in accepted every proof of a landing, and
     [GitHub refused each one](https://github.com/sushiHex/constructicon/pull/690).
6. **Close.** Wait for the full run on `main`. In CI, only
   [that run](../.github/workflows/verify.yml) has all tests in one process. Until then write "merged, `main`
   still running". If it turns red, repair it now. Rate last. Post this note on the wave's issue:

```text
Delivered:  what a user can do now, with the proof; or missed, and why
Tried by:   who tried it, on what, and where they stopped
Used:       real uses since the last note, or unknown
Main:       link to the full run
Learned:    what went wrong and why, and which test, tool or instruction holds it from today
Cost:       attempts, hours, questions to the owner and tokens for each accepted result; or unknown
Not solved: what is still wrong, or not shown
Rating:     1 to 10 against the promise and the last wave, and what kept it from being higher
Next:       one outcome and four tasks
```

## When you notice this

**The gate changed, and every test is green.** The gate is every rule that decides what may land. Before the
merge, the reviewer or another agent tries to land broken work through the new version, with real commands in
real repositories. A refusal counts only when it shows the fault that was planted. Repair what the change broke.
Each find becomes a test. A broken merge that landed becomes a row of the
[scoreboard](../tests/e2e/traps/README.md), with its good twin: the same change done right, which has to land.
*Attacks landed broken work in [#674](https://github.com/sushiHex/constructicon/pull/674),
[#675](https://github.com/sushiHex/constructicon/pull/675),
[#679](https://github.com/sushiHex/constructicon/pull/679) and
[#704](https://github.com/sushiHex/constructicon/pull/704).*

**The gate stops good work, and you want it looser.** It is looser when something can land that was refused, or
held for a person, before. Plant the broken merges that this could let in, and run them. Count the broken ones
that land and the good ones that are saved. Then ask the owner for a yes to exactly this. "Merge when ready" is
not that yes. *One looser rule
[landed broken merges](https://github.com/sushiHex/constructicon/issues/670#issuecomment-8026346454) and was not
merged. The next was measured first and
[got its yes](https://github.com/sushiHex/constructicon/issues/670#issuecomment-8041208789). Another was
[merged](https://github.com/sushiHex/constructicon/pull/697) and
[taken back](https://github.com/sushiHex/constructicon/pull/700) seven hours later.*

**A problem "is common", or our way "is better".** Look for the real merge where it happened. If there is none,
write it down as a known limit and build nothing. If there is one, first do it the plain way, in a new worktree
with the full tests, and say how much better ours has to be. *In one project
[all 27 pairs](https://github.com/sushiHex/constructicon/issues/662#issuecomment-8026347482) that merged without
a conflict passed. In
[a contest](https://github.com/sushiHex/constructicon/issues/693#issuecomment-8292030345) the plain worktree was
as clean as our command, and faster.*

**The same kind of mistake again.** Stop adding cases. Remove what they share, forbid the whole thing, or ask the
tool that knows. Then try the cases beside your fix. *Tests ran with something that the merge does not have in
[#660](https://github.com/sushiHex/constructicon/issues/660),
[#669](https://github.com/sushiHex/constructicon/pull/669),
[#672](https://github.com/sushiHex/constructicon/pull/672) and
[#674](https://github.com/sushiHex/constructicon/pull/674). Then each merge got
[a new environment](https://github.com/sushiHex/constructicon/pull/683).*

**An agent's repair passed.** It is tested, not right. The whole check has to run on it, linter included. Then
someone who did not write it reads it. What changed that nobody asked for? Does it repair more than the example?
*[5 of 8](https://github.com/sushiHex/constructicon/issues/693#issuecomment-8238527776) unattended repairs landed
and were right. One crew [changed the program](https://github.com/sushiHex/constructicon/pull/682) to please a
wrong test.*

**An experiment will decide something.** Before the first run, post the target, the scoring and what follows from
each result. Check that the old way can fail at all. Then run everything once with a known right answer, a known
wrong one and the real time limit. Afterwards obey the result. *These
[rules](https://github.com/sushiHex/constructicon/issues/693#issuecomment-8233446495) were posted first, and the
[missed target](https://github.com/sushiHex/constructicon/issues/693#issuecomment-8238527776) settled the
question. In another trial both sides
[ran out of time](https://github.com/sushiHex/constructicon/issues/693#issuecomment-8278284275).*

**A test failed once, then passed.** The second run explains nothing. Read the first log, and let the test wait
for the event and not for the clock. *[#110](https://github.com/sushiHex/constructicon/issues/110) collected one
such test after another, until each waited for an event.*

## Keep this page short

It holds only what no test or tool holds yet. A test remembers better than we do: one caught
[the same slip](https://github.com/sushiHex/constructicon/pull/642#issuecomment-7925846336)
[twice in a day](https://github.com/sushiHex/constructicon/pull/645#issuecomment-7938699927).

- **Turn a line into a check.** When something goes wrong a second time, build the test, the tool's default or
  the required check that will hold it. Do a small one at once. Then the line goes.
- **Change the page when a wave closes,** with a public link to what happened. A new line takes the place of the
  weakest one. Only the owner changes the idea and the six steps.
- **Leave out** status, deadlines and what another rule file says. [A test](../tests/test_playbook.py) keeps the
  page within 1,250 words.
