"""Run the credential-free source review lifecycle from a locally built wheel.

From a synced Linux checkout: uv run python -m tests.substrate.source_review_installed
"""

from __future__ import annotations

import os
import subprocess
import sys
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]


def wheel_command(
    install: Path, dependencies: Path, pytest_args: list[str], *, crash_subject: Path | None = None,
) -> list[str]:
    return [
        sys.executable, "-I", "-S", "-B", __file__, str(install), str(dependencies),
        str(crash_subject) if crash_subject is not None else "", *pytest_args,
    ]


def assert_wheel_imports(install: Path) -> None:
    assert ROOT / "src" not in {Path(path).resolve() for path in sys.path}
    for name, module in sys.modules.copy().items():
        if name == "constructicon" or name.startswith("constructicon."):
            assert Path(module.__file__).resolve().is_relative_to(install), (name, module.__file__)


def _run_installed(install: Path, dependencies: Path, crash_subject: str, args: list[str]) -> int:
    # Explicit paths reuse already-synced dependencies without processing their .pth files.
    # The checkout root provides test doubles and operator inputs, never constructicon itself.
    sys.path[:0] = [str(install), str(dependencies), str(ROOT)]
    import pytest

    from constructicon.api import source_review_guest

    assert Path(source_review_guest.__file__).resolve() == (
        install / "constructicon/api/source_review_guest.py"
    )
    assert_wheel_imports(install)

    class WheelOptions:
        def pytest_configure(self, config):
            config.option.source_review_wheel = (install, dependencies)
            config.option.source_review_crash_subject = (
                Path(crash_subject) if crash_subject else None
            )

    # The repository-root conftest protects the editable checkout test lane.
    result = pytest.main(["--confcutdir", str(ROOT / "tests"), *args], plugins=[WheelOptions()])
    assert_wheel_imports(install)
    return result


def _build_and_run() -> int:
    if sys.platform != "linux" or os.getuid() == 0:
        raise SystemExit("The installed lifecycle requires a nonroot Linux account.")
    with TemporaryDirectory(prefix="source-review-wheel-") as directory:
        root = Path(directory).resolve()
        dist = root / "dist"
        subprocess.run(
            ["uv", "build", "--offline", "--wheel", "--out-dir", str(dist)], cwd=ROOT, check=True,
        )
        wheel, = dist.glob("constructicon-*.whl")
        install = root / "site"
        subprocess.run(
            ["uv", "pip", "install", "--offline", "--no-deps", "--target", str(install),
             str(wheel)],
            cwd=root, check=True,
        )
        tests = (
            "source_review_consumer or source_review_recovers_after_process_death "
            "or source_review_guest_pins_and_withdrawal or test_source_review_operator "
            "or test_source_review_assembly or test_source_review_observation"
        )
        return subprocess.run(
            wheel_command(install, Path(sysconfig.get_path("purelib")), [
                "-q", "-ra", "--basetemp", str(root / "pytest"), "-k", tests,
                str(ROOT / "tests/substrate/test_claude_provider.py"),
                *(str(ROOT / f"tests/api/test_source_review_{name}.py")
                  for name in ("guest", "operator", "assembly", "observation")),
            ]),
            cwd=root, env=os.environ | {"PYTEST_ADDOPTS": ""}, check=False,
        ).returncode


if __name__ == "__main__":
    if sys.flags.isolated and sys.flags.no_site:
        _, install_arg, deps_arg, crash_arg, *pytest_args = sys.argv
        raise SystemExit(_run_installed(Path(install_arg), Path(deps_arg), crash_arg, pytest_args))
    raise SystemExit(_build_and_run())
