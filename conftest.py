"""Refuse foreign development sources before importing the test fixtures.

``--shard K/N`` is for CI: collect the whole suite, run one share of its files,
and publish a receipt only when exactly that share ran.
"""

import hashlib
import json
import os
import re
from importlib.util import find_spec
from pathlib import Path

import pytest

_expected = Path(__file__).resolve().parent / "src" / "constructicon" / "__init__.py"
_spec = find_spec("constructicon")
_actual = Path(_spec.origin).resolve() if _spec is not None and _spec.origin else None
if _actual != _expected.resolve():
    raise pytest.UsageError(
        "constructicon source mismatch: "
        f"expected {_expected}; resolved {_actual if _actual is not None else 'missing'}. "
        "From this checkout, use its own environment: "
        "uv run --no-active python -m constructicon._verify. "
        "Remove a foreign UV_PROJECT_ENVIRONMENT or PYTHONPATH override first."
    )


def pytest_addoption(parser):
    parser.addoption("--shard", metavar="K/N", help="run the Kth of N shares of the test files")


def pytest_configure(config):
    if (shard := config.getoption("--shard", None)) is not None:
        config.pluginmanager.register(_Shard(shard))


def _digest(tests):
    return hashlib.sha256(json.dumps(tests).encode()).hexdigest()


class _Shard:
    """Run one share of the collected files and prove that exactly it ran.

    Every shard derives all N shares from its own full collection, so equal
    receipts mean the shards divided the same tests in the same way.
    """

    def __init__(self, name):
        if os.environ.get("PYTEST_ADDOPTS"):
            raise pytest.UsageError(
                f"--shard {name}: refused while PYTEST_ADDOPTS is set, because it can narrow "
                "every shard alike or make plain verify run one shard; unset it")
        spec = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", name)
        if spec is None or int(spec[1]) > int(spec[2]):
            raise pytest.UsageError(f"--shard {name}: expected K/N with 1 <= K <= N")
        self.number, self.total = int(spec[1]), int(spec[2])
        self.shares, self.ran = {}, []
        # Hidden from the tests and their children, so that only this class writes there.
        self.output = os.environ.pop("GITHUB_OUTPUT", os.devnull)

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, items):
        files = [item.nodeid.split("::")[0] for item in items]
        share = {name: n % self.total + 1 for n, name in enumerate(sorted(set(files)))}
        self.shares = {k: sorted(item.nodeid for item, name in zip(items, files, strict=True)
                                 if share[name] == k) for k in range(1, self.total + 1)}
        items[:] = [item for item, name in zip(items, files, strict=True)
                    if share[name] == self.number]

    def pytest_runtest_logfinish(self, nodeid):
        self.ran.append(nodeid)

    def pytest_sessionfinish(self, session, exitstatus):
        name, share = f"\nshard {self.number}/{self.total}", self.shares.get(self.number)
        if exitstatus != 0:
            print(f"{name} publishes no receipt: pytest exit status {int(exitstatus)}")
            return
        if sorted(self.ran) != share:
            print(f"{name} refused, no receipt: the {len(self.ran)} tests that ran are not "
                  f"the {len(share or ())} of its share")
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
            return
        receipt = (f"{sum(map(len, self.shares.values()))} tests in {self.total} shares, "
                   f"{_digest(self.shares)}")
        print(f"{name} receipt: {receipt}")
        for number, tests in self.shares.items():
            print(f"  share {number}: {len(tests)} tests, {_digest(tests)}")
        with open(self.output, "a", encoding="utf-8") as output:
            print(f"shard-{self.number}={receipt}", file=output)
