"""Verify the placement reader contract and disposal of an ambiguous window."""

import hashlib
import os
import secrets
import shutil
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from constructicon.api import change_review_source as source
from constructicon.api import source_review_placement as placement
from constructicon.api.source_review_guest import permit_for_observation
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import EffectiveGrants, ModelSelection, Posture
from constructicon.core.identity import Digest
from constructicon.substrate.executors import qualification
from constructicon.substrate.git.review_custody import SourceReviewCustody

_WINDOW = "a" * 32


def _authorization(root):
    parent = root / "p"
    parent.mkdir(mode=0o700)
    return permit_for_observation(
        SourceReviewCustody(parent, _WINDOW),
        source.SourceReviewInput(
            review_commit="a" * 40, document_sha256="b" * 64, document_bytes=100,
        ),
        "fixture", datetime.now(UTC) + timedelta(minutes=10),
        grants=EffectiveGrants(
            posture=Posture.READ, model_selection=ModelSelection(kind="explicit", model="fixture"),
            effort=None, allowed_tools=("Read",), env_allowlist=(), network="allow", timeout_s=30,
        ),
        revision="fixture", binding=Digest("sha256:" + "c" * 64),
    )


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def test_placement_only_accepts_exact_producer_bytes_for_one_window(tmp_path):
    permit = _authorization(tmp_path)
    window = tmp_path / "p" / _WINDOW
    raw = permit.model_dump_json().encode()
    placement._permit(raw, window, _sha(raw))
    with pytest.raises(ContractViolation, match="digest"):
        placement._permit(raw, window, "0" * 64)
    with pytest.raises(ContractViolation, match="permit"):
        placement._permit(raw, window.with_name("b" * 32), _sha(raw))
    for wrong in (
        raw + b"\n",
        permit.model_copy(update={"journal": str(window / "other.sqlite")})
        .model_dump_json().encode(),
        permit.model_copy(update={"attempt_record": str(window / "elsewhere")})
        .model_dump_json().encode(),
    ):
        with pytest.raises(ContractViolation, match="permit"):
            placement._permit(wrong, window, _sha(wrong))
    too_big = raw.ljust(qualification.MAX_AUTHORIZATION_BYTES + 1, b" ")
    with pytest.raises(ContractViolation, match="digest"):
        placement._permit(too_big, window, _sha(too_big))


@pytest.mark.skipif(
    sys.platform != "linux" or os.geteuid() != 0, reason="requires real Linux root custody",
)
def test_root_placement_and_ambiguous_withdrawal(capsysbinary, monkeypatch):
    root = Path("/srv") / ("csr" + secrets.token_hex(2))
    root.mkdir(mode=0o750)
    try:
        os.chown(root, 0, 65534)
        root.chmod(0o750)
        permit = _authorization(root)
        raw = permit.model_dump_json().encode()
        path = root / ("source-permit-" + _WINDOW)
        tombstone = root / ("source-withdrawn-" + _WINDOW)
        monkeypatch.setattr(placement, "_service_group", lambda: 65534)

        def call(action, *, digest=None, window=_WINDOW, succeeds, size=None):
            argv = [
                "--root", str(root), "--window", window, "--sha256", digest or _sha(raw),
                "--service", "m8-service", "--action", action,
            ]
            if size is not None:
                argv += ["--size", str(size)]
            with TemporaryDirectory(dir=root) as staging:
                data = Path(staging) / "stdin"
                data.write_bytes(raw)
                with data.open() as stream, monkeypatch.context() as patch:
                    patch.setattr(sys, "stdin", stream)
                    assert placement.main(argv) == (0 if succeeds else 1)
            capture = capsysbinary.readouterr()
            assert capture.out == (b"ok\n" if succeeds else b"")
            assert bool(capture.err) is not succeeds

        call("absent", succeeds=False)
        call("place", succeeds=False, size=len(raw) - 1)
        call("place", succeeds=True, size=len(raw))
        assert qualification._read_authorization_bytes(path) == raw
        info = path.stat()
        assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, 65534, 0o640)
        service_read = subprocess.run(
            ["/usr/bin/cat", str(path)], user=65534, group=65534, extra_groups=[],
            capture_output=True, check=True,
        )
        assert service_read.stdout == raw
        call("place", succeeds=False, size=len(raw))
        call("absent", succeeds=False)
        call("remove", succeeds=False, digest="0" * 64)
        assert path.read_bytes() == raw and not tombstone.exists()
        call("remove", succeeds=True)
        call("absent", succeeds=True)
        call("absent", succeeds=False, digest="0" * 64)
        assert not path.exists() and tombstone.read_bytes() == _sha(raw).encode()
        call("place", succeeds=False, size=len(raw))
        call("remove", succeeds=True)

        # Removal may win before a timed-out placement reaches the root helper.
        # A later placing caller cannot resurrect the window.
        window = "b" * 32
        late_permit = permit.model_copy(update={
            "journal": str(root / "p" / window / "review.sqlite"),
            "attempt_record": str(root / "p" / window / "attempt.json"),
        })
        raw = late_permit.model_dump_json().encode()
        call("remove", succeeds=True, window=window, digest=_sha(raw))
        call("absent", succeeds=True, window=window, digest=_sha(raw))
        call("place", succeeds=False, size=len(raw), window=window, digest=_sha(raw))
        assert not (root / ("source-permit-" + window)).exists()

    finally:
        shutil.rmtree(root)
