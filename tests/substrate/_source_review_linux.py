"""Disposable physical custody for the offline Linux source-review proof."""

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from constructicon.core.native_operator import NativeOperatorStoreIdentityV1
from constructicon.substrate.executors import operator_store


@dataclass(frozen=True)
class SourceReviewLinuxFixture:
    root: Path
    store: Path
    service: tuple[int, int]
    key: str
    sealed: NativeOperatorStoreIdentityV1
    stage: Path
    parent: Path


@contextmanager
def linux_fixture() -> Iterator[SourceReviewLinuxFixture]:
    """Provision a fresh generation without activation or credential access."""
    if sys.platform != "linux" or os.geteuid() != 0:
        raise RuntimeError("physical source review fixture requires Linux root")

    service = operator_store._service("nobody")
    ancestor = Path("/var/lib")
    os.close(operator_store._open_trusted_directory(ancestor))
    key = "source-review-fixture"
    with TemporaryDirectory(prefix="constructicon-source-review-", dir=ancestor) as directory:
        root = Path(directory)
        os.chown(root, 0, service[1])
        root.chmod(0o750)

        store = root / "stores"
        store.mkdir(mode=0o750)
        os.chown(store, 0, service[1])
        store.chmod(0o750)
        sealed = operator_store.provision_offline(store, key, service=service)

        stage = root / "stage"
        parent = root / "private"
        for private in (stage, parent):
            private.mkdir(mode=0o700)
            os.chown(private, *service)
            private.chmod(0o700)

        yield SourceReviewLinuxFixture(root, store, service, key, sealed, stage, parent)
