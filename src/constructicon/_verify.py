"""One verification command (I7): ``uv run python -m constructicon._verify``.

Runs lint, types, the layer contract, and the full credential-free test
suite, so a contributor (agent first) self-certifies locally what CI will
check. CI also runs the mutation inventories and the provisioned Linux
lanes; the suite holds every inventory to CI and to live code.

``--at-once N`` runs the suite as shards, N at a time. One that fails beside others runs
again alone, and that answer counts. A bad branch is refused before the suite.
"""

from __future__ import annotations

import ast
import contextlib
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

STEPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ruff", ("ruff", "check", "src", "tests")),
    ("mypy", ("mypy",)),
    ("import-linter", ("lint-imports",)),
    ("pytest", ("pytest", "-q", "--durations=15", "--durations-min=1.0")),
)


def _side_by_side(command: tuple[str, ...], at_once: int, alone: list[str]) -> int:
    """Run the suite as shards. As in CI, their receipts must agree that they ran all of it."""
    total = 4 * at_once  # Small ones, because some run twice.

    def run(number: int) -> tuple[int, str | None, list[str]]:
        done = subprocess.run((*command, "--shard", f"{number}/{total}"), check=False,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        said = done.stdout.decode("utf-8", "replace")
        receipt = re.search(rf"^shard {number}/{total} receipt: (.+)$", said, re.M)
        return done.returncode, receipt and receipt[1], said.rstrip().splitlines()

    with ThreadPoolExecutor(at_once) as pool:
        shards = list(pool.map(run, range(1, total + 1)))
    status, receipts = 0, set()
    for number, (code, receipt, said) in enumerate(shards, 1):
        first: list[str] = []
        if code or not receipt:  # Beside others a test can miss its time limit. Alone it counts.
            first = ["it failed beside others, then ran again alone:", *(
                line for line in said if line.startswith(("FAILED ", "ERROR ")))][:9]
            code, receipt, said = run(number)
            alone.append(f"{number}/{total}")
        status = status or code
        receipts.add(receipt)
        end = said[-1 if code == 0 and receipt else -30:]  # A reader of a landing sees no more.
        print(f"-- shard {number}/{total}: returncode={code}", *first, *end, sep="\n", flush=True)
    if status == 0 and (len(receipts) != 1 or None in receipts):
        print("The shards do not prove that they ran the whole suite.", flush=True)
        return 1
    return status


def _git(*arguments: str) -> str | None:
    """What Git says, without the developer's own ignore file. None when it cannot say."""
    done = subprocess.run(("git", "-c", "core.excludesFile=", "-c", "core.quotePath=false",
                           *arguments), check=False, capture_output=True)
    return None if done.returncode else done.stdout.decode("utf-8", "replace")


def _untracked() -> set[str] | None:
    said = _git("status", "--porcelain", "--untracked-files=all", "-z")
    return None if said is None else {it[3:] for it in said.split("\0") if it.startswith("?? ")}


def _changed_tests(diff: str) -> list[str]:
    """Node ids of the tests that have an added or modified line in the diff."""
    tests: list[str] = []
    for part in re.split(r"(?m)^diff --git ", diff)[1:]:
        named = re.search(r"(?m)^\+\+\+ b/([^\t\r\n]+)", part)
        if not named or not Path(named[1]).match("test_*.py") or not Path(named[1]).is_file():
            continue
        changed = {line for start, count in re.findall(r"(?m)^@@ -\S+ \+(\d+),?(\d*)", part)
                   for line in range(int(start), int(start) + int(count or 1))}
        scopes: list[tuple[str, ast.Module | ast.ClassDef]] = []
        with contextlib.suppress(SyntaxError):  # It can be a sample. The suite knows.
            scopes.append((named[1], ast.parse(Path(named[1]).read_bytes())))
        for scope, holder in scopes:  # It grows while we read it: test classes are added.
            for node in holder.body:
                if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                    scopes.append((f"{scope}::{node.name}", node))
                elif (isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                      and node.name.startswith("test")):
                    first = min(it.lineno for it in (node, *node.decorator_list))
                    if changed.intersection(range(first, (node.end_lineno or first) + 1)):
                        tests.append(f"{scope}::{node.name}")
    return tests


def _refuse_early(pytest: tuple[str, ...], failures: list[str], before: set[str] | None) -> None:
    """Stop before the suite, which is long, when the answer is already no."""
    said = ", ".join(failures)
    new = [] if before is None else sorted((_untracked() or set()) - before)
    if new:
        names = ", ".join(new[:5] + ["..."] * (len(new) > 5))
        said += f"{'; ' if said else ''}new files, name them in .gitignore: {names}"
    if not said:
        # A merge is checked against its first parent: the target, whatever its name is.
        base = "main" if _git("rev-parse", "--verify", "--quiet", "HEAD^2") is None else "HEAD^1"
        tests = _changed_tests(_git("diff", "-U0", "--relative", "--no-color", "--no-ext-diff",
                                    "--src-prefix=a/", "--dst-prefix=b/", f"{base}...HEAD",
                                    "--", "tests") or "")
        if not tests:
            return
        by_name = (*pytest, *tests)
        by_file = (*pytest, *dict.fromkeys(test.split("::")[0] for test in tests))
        # Windows takes about 32,000 characters.
        command = by_name if len(subprocess.list2cmdline(by_name)) < 30_000 else by_file
        for _ in range(2):  # The suite gives everything a second try too.
            print(f"== changed tests: {' '.join(command)}", flush=True)
            code = subprocess.run(command, check=False).returncode
            if code in (0, 5):  # 5: the project's settings left none of them to run.
                return
            if code == 4:  # Pytest finds no test by one of these names.
                command = by_file
        said = f"changed tests (returncode={code})"
    print(f"verify FAILED: {said}. The suite did not start.")
    sys.exit(1)


def main() -> None:
    shard = sys.argv[1:]
    at_once = int(shard[1]) if re.fullmatch(r"--at-once [1-9]\d?", " ".join(shard)) else 0
    if at_once:
        shard = []
    if shard and (len(shard) != 2 or shard[0] != "--shard"):
        sys.exit(f"verify refuses {' '.join(shard)}: it takes only --shard K/N or --at-once N")
    failures: list[str] = []
    alone: list[str] = []
    before = _untracked() if at_once else None
    for name, command in STEPS:
        if name == "pytest" and at_once:
            _refuse_early(command, failures, before)
        if name == "pytest":
            command = (*command, *shard)
        print(f"== {name}: {' '.join(command)}", flush=True)
        code = _side_by_side(command, at_once, alone) if name == "pytest" and at_once else (
            subprocess.run(command, check=False).returncode)
        if code != 0:
            failures.append(f"{name} (returncode={code})")
    if failures:
        print(f"verify FAILED: {', '.join(failures)}")
        sys.exit(1)
    # A landing that passes shows only the beginning of this line.
    but = f", but shard {', '.join(alone)} only alone" if alone else ""
    print(f"verify OK{but}: lint, types, layer contract, tests", *shard)


if __name__ == "__main__":
    main()
