# Broken merges, and what constructicon-land does with them

Git accepts every merge in this list, and every one is broken. Both sides pass their tests
alone, they merge without a conflict, and the tests fail in a clean clone of the merge. That
is `git clone`, `git switch` to the merge, a new environment and an empty home folder. The
developer who lands the merge has tried both sides in one folder before, as people do.

- **refused**: the command did not land it, and showed the same failure as the clean clone.
- **lands**: a known hole. The command landed the broken merge.

| Broken merge | What breaks it | Linux | Windows |
| --- | --- | --- | --- |
| [editable-install](editable-install.json) | The basket expects 6 and gets 600, but the developer's own folder still gives it 6. | refused | refused |
| [environment-in-home](environment-in-home.json) | The total expects 6 and gets 600, but the environment at home still runs the code of the developer's folder. | **lands** | **lands** |
| [hidden-folder-filter](hidden-folder-filter.json) | The test finds a print in the report, but it leaves out every file below a hidden folder, and the copy of the command is in ~/.constructicon. | **lands** | **lands** |
| [line-endings-attribute](line-endings-attribute.json) | In a clone the new .csv file has the line ends of Windows, and its test does not expect them. | **lands** | **lands** |
| [old-entry-points](old-entry-points.json) | A new install registers a gift without a price, and the sum fails. | **lands** | **lands** |
| [old-generated-file](old-generated-file.json) | After git switch to the merge, the rate is newer than the generated file, so the command makes that file again, and the test fails. | **lands** | **lands** |
| [own-module-behind-package](own-module-behind-package.json) | In an editable install Python finds the package first, and the test of the own module fails. | **lands** | **lands** |
| [own-program-on-path](own-program-on-path.json) | The program prints 600, but uv tool install gave the developer another one, which runs their own folder. | refused | **lands** |
| [package-became-optional](package-became-optional.json) | A new environment does not have the package, although uv.lock still names it. | **lands** | **lands** |
| [package-not-in-requirements](package-not-in-requirements.json) | A new environment does not have the package, but the developer still has it, and there is no lock file. | **lands** | **lands** |
| [prices-in-cents](prices-in-cents.json) | The basket expects 6 and gets 600. | refused | refused |
| [test-skips-without-git](test-skips-without-git.json) | The new module is not in the list, but the test skips itself where there is no Git repository. | **lands** | **lands** |

[test_traps.py](../test_traps.py) is one of this project's tests. It proves every line again on
both systems, and fails when an answer changes. Nobody has measured macOS.

What this list does not say:

- "Refused" is proven for that one merge only. Another merge with the same cause can still land.
- Our agents made these merges to find holes. They are not a sample of what happens in real
  projects, so the numbers are not a rate.
- When your packages and the lock file of the merge differ, the command refuses before any test
  runs. It then refuses a good merge too, so that is not in this list.

## Add one

A broken merge that lands is welcome, as a pull request or as an
[issue](https://github.com/sushiHex/constructicon/issues/new/choose). It is one file in this
folder, named after the cause. [prices-in-cents.json](prices-in-cents.json) is the shortest:

| Field | What it has |
| --- | --- |
| `note` | What the two sides do. The last sentence says what breaks, and goes into the table. |
| `says` | What the command does on `linux` and on `windows`: `refused` or `lands`. For a system that you do not have, write what you expect. Our tests check it. |
| `fails` | A few words that the tests print when they fail in the merge, and not otherwise. |
| `files` | The files that both sides start from. Each file is a list of its lines. |
| `first` | What the side changes that is on `main` already. `null` deletes a file. |
| `second` | What the side changes that is landed after it. |
| `setup` | Commands that prepare the environment, for example an install. You can leave it out. `{home}` is the home folder. |
| `command` | The command that tests the project. |

Then try it, with [uv](https://docs.astral.sh/uv/) and a connection to the internet. Packages
that are newer than 1 December 2026 are not found, so that a release changes no answer.

```bash
uv run pytest tests/e2e/test_traps.py -k my-broken-merge
uv run pytest tests/e2e/test_traps.py -k readme
```

The second command checks this page and the numbers in the project's README. When they differ
from the files, it prints what they must say.
