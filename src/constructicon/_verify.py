"""One verification command (I7): ``uv run python -m constructicon._verify``.

Runs lint, types, the layer contract, and the full credential-free test
suite, so a contributor (agent first) self-certifies locally what CI will
check. CI also runs the mutation inventories and the provisioned Linux
lanes; the suite holds every inventory to CI and to live code.

``--at-once N`` runs the suite as shards, N at a time. One that fails beside others runs
again alone, and that answer counts.
"""

from __future__ import annotations

import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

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


def main() -> None:
    shard = sys.argv[1:]
    at_once = int(shard[1]) if re.fullmatch(r"--at-once [1-9]\d?", " ".join(shard)) else 0
    if at_once:
        shard = []
    if shard and (len(shard) != 2 or shard[0] != "--shard"):
        sys.exit(f"verify refuses {' '.join(shard)}: it takes only --shard K/N or --at-once N")
    failures: list[str] = []
    alone: list[str] = []
    for name, command in STEPS:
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
