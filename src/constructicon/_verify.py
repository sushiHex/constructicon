"""One verification command (I7): ``uv run python -m constructicon._verify``.

Runs lint, types, the layer contract, and the full credential-free test
suite, so a contributor (agent first) self-certifies locally what CI will
check. CI also runs the mutation inventories and the provisioned Linux
lanes; the suite holds every inventory to CI and to live code.
"""

from __future__ import annotations

import subprocess
import sys

STEPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ruff", ("ruff", "check", "src", "tests")),
    ("mypy", ("mypy",)),
    ("import-linter", ("lint-imports",)),
    ("pytest", ("pytest", "-q", "--durations=15", "--durations-min=1.0")),
)


def main() -> None:
    shard = sys.argv[1:]
    if shard and (len(shard) != 2 or shard[0] != "--shard"):
        sys.exit(f"verify refuses {' '.join(shard)}: it takes only --shard K/N")
    failures: list[str] = []
    for name, command in STEPS:
        if name == "pytest":
            command = (*command, *shard)
        print(f"== {name}: {' '.join(command)}", flush=True)
        result = subprocess.run(command, check=False)
        if result.returncode != 0:
            failures.append(f"{name} (returncode={result.returncode})")
    if failures:
        print(f"verify FAILED: {', '.join(failures)}")
        sys.exit(1)
    print("verify OK: lint, types, layer contract, tests", *shard)


if __name__ == "__main__":
    main()
