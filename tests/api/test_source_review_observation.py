"""Fake host controls exercise the guest's installed-byte and boot checks."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from constructicon.api import source_review_observation as observation
from constructicon.core.identity import digest
from constructicon.substrate.executors.linux import runtime_digest

_BOOT = "01234567-0123-4567-89ab-0123456789ab"


def test_observation_checks_boot_and_installed_inventory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    boot = tmp_path / "boot"
    boot.write_bytes((_BOOT + "\n").encode())
    controller = tmp_path / "controller"
    module = controller / "constructicon/api/source_review_observation.py"
    module.parent.mkdir(parents=True)
    module.write_bytes(b"reviewed bytes")
    wheel = controller / "dependency.py"
    wheel.write_bytes(b"reviewed dependency")
    monkeypatch.setattr(observation, "_BOOT_ID", boot)
    monkeypatch.setattr(observation, "_CONTROLLER", controller)
    monkeypatch.setattr(observation, "__file__", str(module))
    monkeypatch.setattr(observation, "_open_trusted_directory", lambda _: 73)
    monkeypatch.setattr(observation, "os", SimpleNamespace(close=lambda fd: None))
    # Real inventory and digest, bypassing its Linux owner/mode check on the fake host.
    monkeypatch.setattr(
        observation, "runtime_digest", lambda path: runtime_digest(path, require_immutable=False),
    )

    expected = str(digest("linux-runtime-root", 1, [
        (path.relative_to(controller).as_posix(), path.stat().st_mode & 0o7777, content)
        for path, content in (
            (controller, "directory"),
            (controller / "constructicon", "directory"),
            (module.parent, "directory"),
            (module, "sha256:" + hashlib.sha256(b"reviewed bytes").hexdigest()),
            (wheel, "sha256:" + hashlib.sha256(b"reviewed dependency").hexdigest()),
        )
    ]))

    def check() -> None:
        observation.require_source_review_observation(
            expected_boot=_BOOT, expected_installation=expected,
        )

    check()
    with pytest.raises(ValueError, match="observation-origin"):
        observation.require_source_review_host(
            expected_boot=_BOOT, expected_installation=expected,
        )
    with monkeypatch.context() as external:
        external.setattr(observation, "__file__", str(tmp_path / "supervisor.py"))
        observation.require_source_review_host(
            expected_boot=_BOOT, expected_installation=expected,
        )
        with pytest.raises(ValueError, match="observation-controller"):
            check()
    wheel.write_bytes(b"different dependency")
    with pytest.raises(ValueError, match=r"^source-review-observation-controller$"):
        check()
    wheel.write_bytes(b"reviewed dependency")
    boot.write_bytes(b"01234567-0123-4567-89ab-0123456789ac\n")
    with pytest.raises(ValueError, match=r"^source-review-observation-boot$"):
        check()
