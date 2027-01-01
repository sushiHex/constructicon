# Broken merges and good ones, and what constructicon-land does with them

Every row has a broken merge that Git accepts. Both sides pass their tests alone, they merge
without a conflict, and the tests fail in a clean clone of the merge. That is `git clone`,
`git switch` to the merge, a new environment and an empty home folder. The developer who lands
the merge has tried both sides in one folder before, as people do.

In thirteen rows the merge does not run a test that one side adds or changes. There the tests pass
in the clean clone too. Another command in the row shows that the test fails.

Each broken merge has a good twin. The twin has the same cause that hides the break, but its
second side is right, so its tests pass in a clean clone. A command that refuses everything
would refuse every broken merge, and every good twin too.

The right answer is "refused" for a broken merge and "lands" for a good one. The wrong answers
are bold, and each is a known mistake:

- **lands**, for a broken merge: the command landed it.
- **refused**, for a good merge: the command did not land it, for whatever reason.

A broken merge is "refused" only when the command showed the same failure as the clean clone.
Else it is "refused for another reason": the answer is right, but only by luck.

Why is a good merge refused? A program or an environment outside the checkout can still run the
developer's folder, which has only one of the two sides. Such a merge lands when its branch
already has the other side.

| Merge | What breaks it | Broken, Linux | Broken, Windows | Good, Linux | Good, Windows |
| --- | --- | --- | --- | --- | --- |
| [check-that-the-runner-no-longer-finds](check-that-the-runner-no-longer-finds.json) | The program does not run that check, which expects 6 and gets 600. | refused | refused | lands | lands |
| [compiled-files-in-a-data-folder](compiled-files-in-a-data-folder.json) | In a clone Python keeps the compiled module in a new folder __pycache__ there, which has no price. | refused | refused | lands | lands |
| [constraints-file-typed](constraints-file-typed.json) | The test expects 3 and gets 300. | refused for another reason | refused for another reason | **refused** | **refused** |
| [coverage-with-uv](coverage-with-uv.json) | The test expects 6 and gets 600, and our own files must not count as code without a test. | refused | refused | lands | lands |
| [doctest-that-is-turned-off](doctest-that-is-turned-off.json) | Nothing reads that docstring any more, which expects 6 and gets 600. | **lands** | **lands** | lands | lands |
| [editable-install](editable-install.json) | The basket expects 6 and gets 600, but the developer's own folder still gives it 6. | refused | refused | lands | lands |
| [entry-points-of-a-new-install](entry-points-of-a-new-install.json) | Uv installs the project again, with the gift, and the sum fails. | refused | refused | lands | lands |
| [environment-in-home](environment-in-home.json) | The total expects 6 and gets 600, but the environment at home still runs the code of the developer's folder. | refused | refused | lands | lands |
| [extra-for-another-system](extra-for-another-system.json) | The basket expects 6 and gets 600. | refused | refused | lands | lands |
| [extra-of-a-workspace-member](extra-of-a-workspace-member.json) | With that extra the test runs, and expects 6 and gets 600. | refused | refused | lands | lands |
| [extra-that-can-be-installed](extra-that-can-be-installed.json) | The test runs only with the extra, and expects 6 and gets 600. | refused | refused | lands | lands |
| [extra-that-names-an-extra](extra-that-names-an-extra.json) | A new environment gets only the extra for the tests, so the package is not there. | refused | refused | lands | lands |
| [folder-project-no-longer-needed](folder-project-no-longer-needed.json) | A new environment has only what the project needs, but the developer still has it. | refused | refused | lands | lands |
| [hidden-folder-filter](hidden-folder-filter.json) | The test finds a print in the report, but it leaves out every file below a hidden folder, so it finds nothing when the merge is in one. | refused | refused | lands | lands |
| [import-that-never-ran](import-that-never-ran.json) | A new environment does not have certifi, but the developer still has it. | refused | refused | lands | lands |
| [line-endings-attribute](line-endings-attribute.json) | In a clone the new .csv file has the line ends of Windows, and its test does not expect them. | refused | refused | lands | lands |
| [lock-file-misses-a-package](lock-file-misses-a-package.json) | Git merges the two lock files without a conflict, but the dropped package is missing in the result, so uv cannot read it. | refused | refused | lands | lands |
| [new-extra](new-extra.json) | The test expects 3 and gets 300. | refused | refused | lands | lands |
| [new-version-with-the-old-lock-file](new-version-with-the-old-lock-file.json) | The basket expects 6 and gets 600, and the old version in the lock file breaks nothing. | refused | refused | lands | lands |
| [old-entry-points](old-entry-points.json) | A new install registers a gift without a price, and the sum fails. | refused | refused | lands | lands |
| [old-gap-dropped-extra](old-gap-dropped-extra.json) | A new environment does not have it, but the developer still does. | refused | refused | lands | lands |
| [old-gap-first-failure](old-gap-first-failure.json) | That test never runs without the undeclared package, and the developer still has certifi. | refused | refused | lands | lands |
| [old-gap-forgotten-package](old-gap-forgotten-package.json) | A new environment does not have certifi, but the developer still has it. | refused | refused | lands | lands |
| [old-gap-half-installed-file](old-gap-half-installed-file.json) | A clone that installs that file gets a click that main does not work with, but the developer still has the old one. | **lands** | **lands** | lands | lands |
| [old-gap-install](old-gap-install.json) | A new environment does not have certifi, but the developer still has it. | refused | refused | lands | lands |
| [old-gap-lock](old-gap-lock.json) | A new environment does not have certifi, but the developer still has it. | refused | refused | lands | lands |
| [old-gap-newer-package](old-gap-newer-package.json) | A new environment gets a packaging that has no LegacyVersion. | refused | refused | lands | lands |
| [old-gap-newest-release](old-gap-newest-release.json) | The developer still has the old release, but a new environment gets the newest one, which has no LegacyVersion. | refused | refused | lands | lands |
| [old-gap-older-than-the-pin](old-gap-older-than-the-pin.json) | A new environment does not have certifi, but the developer still has it. | refused | refused | lands | lands |
| [old-gap-own-pin](old-gap-own-pin.json) | The developer still has the old click. | refused | refused | lands | lands |
| [old-gap-package-for-older-python](old-gap-package-for-older-python.json) | A new environment does not have tomli, but the developer still has it. | refused | refused | lands | lands |
| [old-gap-removed-package](old-gap-removed-package.json) | A new environment does not have certifi, but the developer still has it. | refused | refused | lands | lands |
| [old-gap-ruled-out-release](old-gap-ruled-out-release.json) | A new environment gets a click that main does not work with, but the developer still has the old one. | refused | refused | lands | lands |
| [old-gap-same-test](old-gap-same-test.json) | The test fails before and after without the undeclared package, and the developer still has certifi. | refused | refused | lands | lands |
| [old-gap-stops-the-tests](old-gap-stops-the-tests.json) | That test never runs without the undeclared package, and the developer still has certifi. | refused | refused | lands | lands |
| [old-gap-test-plugin](old-gap-test-plugin.json) | A new environment does not have certifi, but the developer still has it. | refused | refused | lands | lands |
| [old-gap-two-old-releases](old-gap-two-old-releases.json) | The developer still has the old release of both, but a new environment gets the newest packaging, which has no LegacyVersion. | refused | refused | lands | lands |
| [old-gap-unittest](old-gap-unittest.json) | A new environment does not have certifi, but the developer still has it. | refused | refused | lands | lands |
| [old-generated-file](old-generated-file.json) | After git switch to the merge, the generated file is not newer than the rate, so check.py makes that file again, and the test fails. | refused | refused | lands | lands |
| [old-version-pin-left](old-version-pin-left.json) | The test expects 3 and gets 300. | refused for another reason | refused for another reason | **refused** | **refused** |
| [own-module-behind-package](own-module-behind-package.json) | In an editable install Python finds the package first, and the test of the own module fails. | refused | refused | lands | lands |
| [own-package-index](own-package-index.json) | The test expects 3 and gets 300. | refused for another reason | refused for another reason | **refused** | **refused** |
| [own-program-on-path](own-program-on-path.json) | The program prints 600, but uv tool install gave the developer another one, which runs their own folder. | refused | refused | lands | lands |
| [package-became-optional](package-became-optional.json) | A new environment does not have the package, although uv.lock still names it. | refused | refused | lands | lands |
| [package-left-the-test-extra](package-left-the-test-extra.json) | A new environment has the extra, but not the package. | refused | refused | lands | lands |
| [package-left-the-test-requirements](package-left-the-test-requirements.json) | A new environment has what both files name, but not the package. | refused | refused | lands | lands |
| [package-moved-to-a-new-extra](package-moved-to-a-new-extra.json) | A new clone does not install the extra, but the developer still has the package. | refused | refused | lands | lands |
| [package-moved-to-the-test-extra](package-moved-to-the-test-extra.json) | A new clone does not install that extra, although it names pytest. | refused | refused | lands | lands |
| [package-named-in-tox-ini](package-named-in-tox-ini.json) | The test expects 3 and gets 300. | refused for another reason | refused for another reason | **refused** | **refused** |
| [package-not-in-requirements](package-not-in-requirements.json) | A new environment does not have the package, but the developer still has it, and there is no lock file. | refused | refused | lands | lands |
| [package-of-the-other-project](package-of-the-other-project.json) | The environment of the tools does not have the package, but that of the shop has it. | refused | refused | lands | lands |
| [package-with-a-certificate](package-with-a-certificate.json) | In a clone uv makes the environment in that folder, so the test finds the certificate. | refused | refused | lands | lands |
| [package-without-a-lock-file](package-without-a-lock-file.json) | The basket expects 6 and gets 600, also when uv has to make the lock file and build the package first. | refused | refused | lands | lands |
| [parameter-behind-an-option](parameter-behind-an-option.json) | Pytest makes that test only for dollars, and with euros it expects 6 and gets 600. | **lands** | **lands** | lands | lands |
| [plugin-named-in-readme](plugin-named-in-readme.json) | The test expects 3 and gets 300. | refused for another reason | refused for another reason | **refused** | **refused** |
| [prices-in-cents](prices-in-cents.json) | The basket expects 6 and gets 600. | refused | refused | lands | lands |
| [program-no-longer-installed](program-no-longer-installed.json) | A new environment does not have the program, but the developer's own environment on PATH still has it. | refused | refused | lands | lands |
| [project-that-forgot-a-plugin](project-that-forgot-a-plugin.json) | A new environment fails for main too, so it gets the plugin from the developer, and the basket expects 6 and gets 600. | refused | refused | lands | lands |
| [removed-plugin-beside-a-forgotten-one](removed-plugin-beside-a-forgotten-one.json) | The developer still has pytest-mock, but a new environment does not. | refused | refused | lands | lands |
| [requirements-with-the-project](requirements-with-the-project.json) | The basket expects 6 and gets 600. | refused | refused | lands | lands |
| [second-folder-at-top](second-folder-at-top.json) | The test expects 3 and gets 300. | refused for another reason | refused for another reason | **refused** | **refused** |
| [test-function-under-the-old-name](test-function-under-the-old-name.json) | Pytest loads that file but does not run the function, which expects 6 and gets 600. | refused | refused | lands | lands |
| [test-in-a-folder-that-is-no-package](test-in-a-folder-that-is-no-package.json) | Unittest finds no tests in a folder without that file, and the new one expects 6 and gets 600. | refused | refused | lands | lands |
| [test-in-the-old-folder](test-in-the-old-folder.json) | Pytest does not look there any more, and that test expects 6 and gets 600. | refused | refused | lands | lands |
| [test-landed-before-the-new-name](test-landed-before-the-new-name.json) | Pytest no longer looks at the test of the receipt, which expects 6 and gets 600. | refused | refused | lands | lands |
| [test-needs-git](test-needs-git.json) | The new module is not in the list, and the test needs a Git repository to see that. | refused | refused | lands | lands |
| [test-runs-pip](test-runs-pip.json) | The basket expects 6 and gets 600. | refused | refused | lands | lands |
| [test-skips-without-docs-requirements](test-skips-without-docs-requirements.json) | With markdown the test runs, and expects the page to say 300, but it says 3. | refused | refused | lands | lands |
| [test-skips-without-git](test-skips-without-git.json) | The new module is not in the list, but the test skips itself where there is no Git repository. | refused | refused | lands | lands |
| [test-that-another-test-uses](test-that-another-test-uses.json) | Pytest does not look into the folder, and the changed test expects 6 and gets 600. | refused | refused | lands | lands |
| [test-that-is-expected-to-fail](test-that-is-expected-to-fail.json) | Pytest calls that test an expected failure, and it expects 6 and gets 600. | refused | refused | lands | lands |
| [test-that-the-other-side-leaves-out](test-that-the-other-side-leaves-out.json) | The changed test does not run, and it expects 6 and gets 600. | refused | refused | lands | lands |
| [test-under-the-old-name](test-under-the-old-name.json) | Pytest does not look at that test, which expects 6 and gets 600. | refused | refused | lands | lands |
| [test-with-a-mark-that-is-left-out](test-with-a-mark-that-is-left-out.json) | Pytest loads that test but does not run it, and it expects 6 and gets 600. | refused | refused | lands | lands |
| [test-with-the-name-of-another](test-with-the-name-of-another.json) | Git keeps both, but Python has only the last one, and the first one expects 6 and gets 600. | refused | refused | lands | lands |
| [test-writes-a-file](test-writes-a-file.json) | The report that the test writes into the ignored folder has 300, and the test expects 3. | refused | refused | lands | lands |
| [workspace-member-nobody-needs](workspace-member-nobody-needs.json) | A new environment has only what the project needs, so it is not there. | refused | refused | lands | lands |

Six rows have a command that starts with `uv run`. For the others the command makes the new
environment itself.

[test_traps.py](../test_traps.py) is one of this project's tests. It proves every line again on
both systems, and fails when an answer changes. Nobody has measured macOS.

## The same merges without constructicon-land

`git worktree add`, `git merge` and your tests are the cheap way. We tried it with the 31 rows that
there were then, on Linux:

| How the merge is tested | Broken ones that land | Good ones refused | Seconds |
| --- | --- | --- | --- |
| Merged in the developer's own folder | 9 | 0 | 0.2 |
| In a new worktree, with the developer's environment | 11 | 3 | 0.2 |
| In a new worktree, with a new environment made by hand | 0 | 0 | 0.8 |
| `constructicon-land` | 0 | 0 | 2.3 |

- The rows were chosen because they fool `constructicon-land`, or could. Other rows would give
  other numbers, so a small difference says nothing.
- With a new environment for each merge, a worktree is as good a test, and faster. By hand, each row
  installed exactly what its project needs. `constructicon-land` finds that out by itself, tests each
  branch on top of those that landed before it, one after the other, and gives you exactly the
  commit that passed. It does not give a better verdict.
- All ways gave an answer for each merge. The seconds are the median of 60 merges, with tests that
  take almost no time, and packages that uv had downloaded before.

This was measured by hand, once, on 25 December 2026. No test repeats it.

## What the list leaves open

What this list does not say:

- "Refused" is proven for that one merge only. Another merge with the same cause can still land.
- Our agents made these merges to find holes. They are not a sample of what happens in real
  projects, so the numbers are not a rate.
- When Poetry or PDM locks your packages, and yours are others, the command refuses before any
  test runs. Then it refuses a good merge too. No row shows that yet.
- Three broken merges land. With pytest the command compares the tests of the merge with those of
  one side only when a changed test did not run at all, or was left out. It does not know which
  functions have a test in their docstring, and a test that ran with one parameter counts as run.
  In the third one a branch raises a release in a file of which the developer lacks a package.
- Six good merges are refused, because no file says what they need in a way that uv reads. Each
  lands when the command starts with the path of your own Python, as in
  `.venv/bin/python -m pytest`, and then the answer warns:
  - The branch begins to use a package for its tests, and names it only in `tox.ini`, in the README
    or in no file. Name it in an extra, a group or a requirements file. With tox, land with
    `uvx tox -e py`.
  - Your project needs a package index that only your own environment was made with.
  - Two files ask for versions that do not go together, and you installed them one after the other.
  - You install with a constraints file, and only the README says so.
  - The branch adds a second folder at the top of a project whose `pyproject.toml` does not name its
    packages. Then setuptools cannot install it, also not in a new clone.
- When your PATH has a folder of a tool that Git cloned without its history, as `bin` of pyenv, and
  the project has a folder with that name too, the command refuses. It says how to complete the
  clone.

## Add one

A broken merge that lands is welcome, and a good one that is refused too, as a pull request or
as an [issue](https://github.com/sushiHex/constructicon/issues/new/choose). It is one file in this
folder, named after the cause. [prices-in-cents.json](prices-in-cents.json) is the shortest:

| Field | What it has |
| --- | --- |
| `note` | What the two sides do. The last sentence says what breaks, and goes into the table. |
| `broken` | What the command does with the broken merge on `linux` and on `windows`: `refused`, `lands` or `refused for another reason`. For a system that you do not have, write what you expect. Our tests check it. |
| `good` | What it does with the good twin: `lands` or `refused`. |
| `fails` | A few words that the tests print when they fail in the merge, and not otherwise. |
| `files` | The files that both sides start from. Each file is a list of its lines. |
| `first` | What the side changes that was merged before. `null` deletes a file. |
| `second` | What the side changes that is landed after it. |
| `repair` | What the second side changes in the good twin, in addition to `second`. A file that is in both is taken from here. Make the smallest repair that is right after the merge. It must merge without a conflict, and it may fail without the first side. |
| `setup` | Commands that prepare the environment, for example an install. You can leave it out. `{home}` is the home folder. |
| `command` | The command that tests the project. |
| `shows` | Only when `command` passes in the broken merge, because one side turned off a test: the command that runs this test there, and fails. |

Then try it, with [uv](https://docs.astral.sh/uv/) and a connection to the internet. Packages
that are newer than 1 December 2026 are not found, so that a release changes no answer.

```bash
uv run pytest tests/e2e/test_traps.py -k my-broken-merge
uv run pytest tests/e2e/test_traps.py -k readme
```

The second command checks this page and the numbers in the project's README. When they differ
from the files, it prints what they must say.
