"""No process before admission. No slot before observed qualification."""

import json
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts.ops import m9_owner_approval, source_review_entry, source_review_remote
from scripts.ops import source_review_window as window
from scripts.ops.claude_read_commands import Refused, completed_zero
from scripts.ops.claude_read_session import capture

from constructicon.api import source_review_assembly, source_review_operator
from constructicon.api.source_review_record import SourceReviewRecord, issue
from constructicon.api.source_review_store import DedicatedSourceStore
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import EffectiveGrants
from constructicon.substrate.executors import claude_host, operator_store
from tests.api.test_source_review_record import selected_record
from tests.e2e.test_source_review_rehearsal import AFTER, _subject
from tests.operator_process import own_folders
from tests.operator_store_world import StoreWorld
from tests.source_review_world import ROOT, SourceReviewWorld, receipts
from tests.substrate.test_claude_host import case as case
from tests.substrate.test_claude_host import seal, startup_case


@dataclass
class Store:
    withdrawn: bool = False
    fail: bool = False

    def withdraw(self):
        self.withdrawn = True
        if self.fail:
            raise RuntimeError("withdrawal uncertain")
        return self


@pytest.mark.parametrize("fault", [
    "revoked", "expired", "selection", "busy", "subject", "derivation", "withdrawal",
    "controller", "boot", "installation",
])
async def test_source_window_stops_before_transfer(tmp_path, monkeypatch, fault):
    if os.name == "nt":
        monkeypatch.setattr(m9_owner_approval, "_check_windows_acl", lambda *a, **kw: None)
    parent = tmp_path / "private"
    parent.mkdir(mode=0o700)
    subject = _subject(tmp_path, AFTER)
    selected = window.selection(
        subject, EffectiveGrants.model_validate(selected_record()["grants"]),
        controller="a" * 40, runtime="sha256:" + "b" * 64, host_key_alias="fixture",
    )
    if fault == "subject":
        selected["path"] = "another.py"
    expiry = datetime.now(UTC) + timedelta(hours=-1 if fault == "expired" else 1)
    record = SourceReviewRecord.from_bytes(issue(selected, not_after=expiry))
    path = parent / "record"
    path.write_bytes(record.raw)
    if fault == "revoked":
        (parent / ("revoked-" + record.sha256)).touch()
    if fault == "selection":
        selected["controller"] = "b" * 40
    if fault == "busy":
        (parent / "active").write_bytes(b"another")
    derived = []

    def derive(value):
        assert (parent / ("suspended-" + record.sha256)).exists()
        derived.append(value)
        if fault in {"controller", "boot", "installation"}:
            return b"document"
        raise ValueError("derivation")

    def observe(*, expected_boot, expected_installation):
        assert (expected_boot, expected_installation) == ("boot", "install")
        assert fault in {"boot", "installation"}
        raise ValueError("source-review-observation-" + fault)

    def unexpected(*args):
        pytest.fail("crossed the transport boundary")

    monkeypatch.setattr(window, "_verified_document", derive)
    monkeypatch.setattr(window, "require_source_review_host", observe)
    store = Store(fail=fault == "withdrawal")
    error = {"busy": FileExistsError, "withdrawal": RuntimeError}.get(fault, ValueError)
    with pytest.raises(error, match={
        "busy": "active", "withdrawal": "withdrawal uncertain", "derivation": "derivation",
        "boot": "source-review-observation-boot",
        "installation": "source-review-observation-installation",
    }.get(fault, "approval-" + fault)):
        await window.run_window(
            subject, parent, record_path=path, record_sha256=record.sha256, selected=selected,
            store=store, transfer=unexpected, command=unexpected, collect=unexpected,
            placement=unexpected,
            controller=("b" if fault == "controller" else "a") * 40,
            boot="boot", installation="install",
        )
    admitted = fault not in {"revoked", "expired", "selection", "busy"}
    assert store.withdrawn == admitted
    assert derived == ([subject] if admitted and fault != "subject" else [])
    assert (parent / ("suspended-" + record.sha256)).exists() == admitted
    assert not list(parent.glob("selection-*"))
    assert (parent / "active").exists() == (fault in {"busy", "withdrawal"})
    if fault == "busy":
        assert (parent / "active").read_bytes() == b"another"


async def test_provisioned_only_window_withdraws_before_any_permit(tmp_path, monkeypatch, case):
    """Exercise the planned custody stop with synthetic host and store observations."""
    config, evidence, path = case
    seal(evidence, path)  # Valid startup evidence, but not sealed by generation one.
    world = StoreWorld(tmp_path)
    world.exclusive = True
    world.credential = None
    world.mode = world.conformance = operator_store.UNQUALIFIED_REVISION
    world.write_descriptor(1)
    del world.metadata["active.json"]
    world.install(monkeypatch)

    def forbidden(*args, **kwargs):
        pytest.fail("crossed the credential, permit or delivery boundary")

    monkeypatch.setattr(operator_store, "_open_credential_fd", forbidden)
    monkeypatch.setattr(operator_store, "_create_credential_fd", forbidden)
    monkeypatch.setattr(window, "_claim_slot", forbidden)
    binding = world.binding(world.sealed_for(1))
    parent = tmp_path / "private"
    parent.mkdir(mode=0o700)
    host = claude_host.ClaudeHostSession(
        tmp_path / "launch-config.json", config.configuration_sha256, world.root, world.key,
        tmp_path / "sealed", path, tmp_path / "unused",
    )
    operator = source_review_operator.SourceReviewOperator(host, parent, "boot", "install")
    if os.name == "nt":
        monkeypatch.setattr(m9_owner_approval, "_check_windows_acl", lambda *a, **kw: None)
    for module in (source_review_assembly, claude_host):
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(claude_host, "os", SimpleNamespace(getuid=lambda: 1001))
    monkeypatch.setattr(claude_host, "_sealed_file", lambda *_: binding.sealed)
    monkeypatch.setattr(window, "require_source_review_host", lambda **kw: None)
    monkeypatch.setattr(
        source_review_operator, "require_source_review_observation", lambda **kw: None,
    )
    subject = _subject(tmp_path, AFTER)
    selected = window.selection(
        subject, EffectiveGrants.model_validate(selected_record()["grants"]),
        controller="a" * 40, runtime=str(config.runtime_digest), host_key_alias="fixture",
    )
    expiry = datetime.now(UTC) + timedelta(hours=1)
    record = SourceReviewRecord.from_bytes(issue(selected, not_after=expiry))
    record_path = parent / "record"
    record_path.write_bytes(record.raw)
    phases = []

    def transfer(document, request, alias):
        stage = tmp_path / "stage"
        stage.mkdir(mode=0o700)
        leaf = stage / "review.txt"
        leaf.write_bytes(document)
        leaf.chmod(0o600)
        return stage

    async def command(raw, *, staged):
        phases.append(json.loads(raw)["phase"])
        assert phases in (["prepare"], ["prepare", "qualify"])
        return await source_review_operator.source_command(operator, raw, staged=staged)

    refusal = "Claude startup evidence is not sealed by this generation"
    with pytest.raises(ContractViolation, match=refusal):
        await window.run_window(
            subject, parent, record_path=record_path, record_sha256=record.sha256,
            store=DedicatedSourceStore(binding, 1), transfer=transfer, command=command,
            collect=forbidden, placement=forbidden, selected=selected,
            controller=selected["controller"],
            boot=operator.boot, installation=operator.installation,
        )
    assert phases == ["prepare", "qualify"]
    custody, = parent.glob("*/withdrawn")
    assert not list((tmp_path / "stage").iterdir())
    assert not any((custody.parent / name).exists() for name in (
        "review.sqlite", "intent.json", "attempt.json", "reply.json",
    ))
    assert not list(parent.glob("selection-*")) and not (parent / "active").exists()
    assert (parent / ("suspended-" + record.sha256)).is_file()
    receipt = json.loads((parent / ("withdrawal-" + record.sha256)).read_bytes())
    assert receipt["generation_floor"] == 1
    assert world.events.count("lock") == 2 and world.holder is None
    assert not world.credential_opens


def test_source_entry_refuses_crlf_before_activation(tmp_path, monkeypatch):
    from scripts.ops import source_review_entry as entry

    monkeypatch.setattr(entry.commands, "ROOT", tmp_path)
    for name in ("api/change_review_source", "core/control", "core/identity"):
        path = tmp_path / "src" / "constructicon" / (name + ".py")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x = 1\n")
    entry.check_sources()
    path.write_bytes(b"x = 1\r\n")
    with pytest.raises(ValueError, match="requires-lf"):
        entry.check_sources()


def test_source_entry_isolated_help():
    import subprocess
    import sys

    from scripts.ops import source_review_entry as entry

    result = subprocess.run(
        [sys.executable, "-I", "-B", entry.__file__, "--help"],
        check=True, capture_output=True, timeout=30,
    )
    assert b"--dispatch-sha256" in result.stdout and not result.stderr


def test_source_entry_starts_through_capture_only_by_absolute_path(tmp_path, monkeypatch):
    """The script exists in the caller's folder, but the child never starts there."""
    script = "scripts/ops/source_review_entry.py"
    captures = tmp_path / "launch" / "captures"
    captures.mkdir(parents=True)
    monkeypatch.chdir(ROOT)
    assert Path(script).is_file() and captures.parent != ROOT
    command = [sys.executable, "-I", "-B", script, "--help"]
    with pytest.raises(Refused, match=r"^relative-entry-script: "):
        capture("entry", captures, command, 120)
    assert not list(captures.iterdir())
    command[3] = str(ROOT / script)
    status, out, err = capture("entry", captures, command, 120)  # the same capture name
    assert completed_zero(status) and b"--dispatch-sha256" in out and not err


def before_claim(reason):
    return (f"source-review-refused-before-source-claim: {reason}; "
            "an activated store still needs its withdrawal")


def files(*roots, skip=None):
    """Every entry below the roots, with its bytes and its modification time."""
    return {
        path: (path.lstat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
        for root in roots for path in (root, *root.rglob("*"))
        if skip is None or not path.is_relative_to(skip)
    }


@pytest.fixture(scope="module")
def reviewed(tmp_path_factory):
    """One published change. The cases below read this repository; none writes to it."""
    base = tmp_path_factory.mktemp("reviewed")
    return base, _subject(base, AFTER)


class Inputs:
    """The operator's inputs, all good at first. ``spoil`` changes exactly one of them."""

    def __init__(self, base, reviewed, patch):
        self.base, self.patch = base, patch
        self.published, self.subject = reviewed
        self.custody, self.captures, self.evidence = (
            base / name for name in ("owner", "captures", "evidence"))
        for folder in (self.custody, self.captures, self.evidence):
            folder.mkdir(mode=0o700)
        self.given = {"repository": self.published / "source", "captures": self.captures,
                      "record_path": self.custody / "record"}
        self.issue()

    def issue(self, hours=1, **changed):
        selected = window.selection(
            self.subject, EffectiveGrants.model_validate(selected_record()["grants"]),
            controller="a" * 40, runtime="sha256:" + "b" * 64, host_key_alias="fixture")
        self.record = SourceReviewRecord.from_bytes(issue(
            {**selected, **changed}, not_after=datetime.now(UTC) + timedelta(hours=hours)))
        self.given["record_path"].write_bytes(self.record.raw)
        self.given["record_sha256"] = self.record.sha256

    def spoil(self, reason):
        def around(path):  # The same folder by a path that is not its own.
            return path / ".." / path.name

        approval = m9_owner_approval.StandingApproval(
            self.record.raw, self.record.sha256, self.record.record, self.record.not_after)
        marks = {
            "captures-not-empty": self.captures / "entry.stdout",
            "approval-active": self.custody / "active",
            "approval-revoked": approval.revocation(self.custody),
            "approval-suspended": approval.suspension(self.custody),
            "approval-exhausted": self.custody / ("selection-" + approval.decision(1)),
            "park-requested": self.custody / "PARK-NOW",
        }
        given = self.given
        if reason in marks:
            marks[reason].touch()
        elif reason == "source-review-requires-lf":
            for name in ("api/change_review_source", "core/control", "core/identity"):
                path = self.base / "src" / "constructicon" / (name + ".py")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x = 1\r\n")
            self.patch.setattr(source_review_entry.commands, "ROOT", self.base)
        elif reason in ("work-unsafe-custody", "evidence-unsafe-custody"):
            work, evidence = self.evidence, self.evidence
            if reason == "work-unsafe-custody":
                work = around(work)
            else:
                evidence = around(evidence)
            given["work"] = work
            self.patch.setattr(source_review_entry.ReadWindow, "load",
                               lambda _work: SimpleNamespace(evidence=evidence))
        elif reason == "work-not-loaded":
            given["work"] = self.evidence
        elif reason == "approval-standing":  # A failure that is not a closed code.
            def broken(*_args):
                raise OSError(str(self.custody))

            self.patch.setattr(source_review_entry, "_check", broken)
        elif reason == "record-folder-unsafe-custody":
            given["record_path"] = around(self.custody) / "record"
        elif reason == "captures-unsafe-custody":
            given["captures"] = around(self.captures)
        elif reason == "repository-not-absolute":
            self.patch.chdir(self.published)  # It exists here, but not where capture starts.
            given["repository"] = Path("source")
        elif reason == "record-invalid":
            given["record_path"].write_bytes(self.record.raw + b"\n")
        elif reason == "record-digest":
            given["record_sha256"] = "0" * 64
        else:
            self.issue(**{
                "approval-expired": {"hours": -1},
                "approval-ends-too-soon": {"hours": 1 / 60},
                "subject-not-derived": {"path": "reviewed/absent.py"},
                "subject-differs-from-record": {"document_sha256": "0" * 64},
            }[reason])


@pytest.fixture
def inputs(tmp_path, monkeypatch, reviewed):
    if os.name == "nt":
        monkeypatch.setattr(m9_owner_approval, "_check_windows_acl", own_folders(
            m9_owner_approval._check_windows_acl, tmp_path))
    return Inputs(tmp_path, reviewed, monkeypatch)


def test_good_inputs_pass_the_check_and_every_file_stays_as_it_was(inputs):
    before = files(inputs.base, inputs.published)
    assert source_review_entry.checked_inputs(**inputs.given) == (
        None, inputs.record, inputs.subject)
    assert files(inputs.base, inputs.published) == before


@pytest.mark.parametrize("reason", [
    "source-review-requires-lf", "work-unsafe-custody", "work-not-loaded",
    "evidence-unsafe-custody", "record-folder-unsafe-custody", "captures-unsafe-custody",
    "captures-not-empty", "repository-not-absolute", "record-invalid", "record-digest",
    "approval-active", "park-requested", "approval-expired", "approval-revoked",
    "approval-suspended", "approval-exhausted", "approval-standing", "approval-ends-too-soon",
    "subject-not-derived", "subject-differs-from-record",
])
def test_each_bad_input_is_refused_by_its_own_constant_reason(inputs, reason):
    inputs.spoil(reason)
    before = files(inputs.base, inputs.published)
    with pytest.raises(source_review_entry.InputsRefused) as refusal:
        source_review_entry.checked_inputs(**inputs.given)
    # The whole text is the constant, so it holds no path, name or digest.
    assert str(refusal.value) == reason and refusal.value.__cause__ is None
    assert files(inputs.base, inputs.published) == before


async def test_the_remote_window_still_refuses_used_captures_itself(inputs, monkeypatch):
    """The captures can change between the pre-start check and the claimed window."""
    monkeypatch.setattr(source_review_remote, "supervise",
                        lambda *_args, **_kwargs: pytest.fail("the window was admitted"))
    remote = source_review_remote.RemoteWindow.__new__(source_review_remote.RemoteWindow)
    remote.alias, remote.captures = "fixture", inputs.captures
    remote.boot = remote.installation = "unused"
    (inputs.captures / "entry.stdout").touch()
    with pytest.raises(Refused):
        await remote.execute(
            inputs.subject, inputs.custody, record_path=inputs.given["record_path"],
            record_sha256=inputs.record.sha256, selected=inputs.record.record,
            controller="a" * 40, collect=None)


@pytest.mark.parametrize("differs", ["controller", "runtime", "host_key_alias"])
async def test_a_host_that_differs_from_the_approval_leaves_the_claim_unspent(
    inputs, monkeypatch, differs,
):
    record = inputs.record.record
    observed = {name: record[name] for name in ("controller", "runtime", "host_key_alias")}
    observed |= {"grants": EffectiveGrants.model_validate(record["grants"]), differs: "another"}
    remote = {"boot": "boot", "generation": 1}
    monkeypatch.setattr(source_review_entry, "checked_inputs", lambda **_given: (
        SimpleNamespace(work=inputs.base), inputs.record, inputs.subject))
    monkeypatch.setattr(source_review_entry, "activated", lambda _window: (remote, observed))
    monkeypatch.setattr(source_review_entry, "RemoteWindow",
                        lambda **_given: pytest.fail("a window was built"))
    digest = inputs.record.sha256
    with pytest.raises(Refused):
        await source_review_entry.execute(
            **{**inputs.given, "work": inputs.base}, root="r", installation="i",
            dispatch_sha256=source_review_entry.dispatch_pin(
                remote, observed["controller"], digest, "r", "i"))
    assert not (inputs.base / "fixture").exists()


LATE = {"--work": "w", "--root": "r", "--installation": "i", "--dispatch-sha256": "d"}
INCOMPLETE = b"source-review-incomplete: inspect private evidence and verify withdrawal"


def entry_argv(**late):
    return ["entry", "--repository", "s", "--record-path", "o/record", "--record-sha256", "a",
            "--captures", "c", *(word for flag in late.items() for word in flag)]


@pytest.mark.parametrize("live", [True, False])
def test_both_modes_run_the_one_check_before_the_activation_is_read(monkeypatch, live):
    seen = []

    def refused(**given):
        seen.append(given)
        raise source_review_entry.InputsRefused("fixture-reason")

    monkeypatch.setattr(source_review_entry, "checked_inputs", refused)
    monkeypatch.setattr(source_review_entry, "activated",
                        lambda _window: pytest.fail("read the activation"))
    monkeypatch.setattr(sys, "argv", [
        *entry_argv(**(LATE if live else {"--work": "w"})), *([] if live else ["--check-only"])])
    with pytest.raises(SystemExit) as stop:
        source_review_entry.main()
    assert stop.value.code == before_claim("fixture-reason")
    assert seen == [{"repository": Path("s"), "record_path": Path("o/record"),
                     "record_sha256": "a", "captures": Path("c"), "work": Path("w")}]


@pytest.mark.parametrize("missing", LATE)
def test_a_live_entry_still_needs_what_only_an_activation_gives(monkeypatch, capsys, missing):
    monkeypatch.setattr(source_review_entry, "checked_inputs",
                        lambda **_given: pytest.fail("started without " + missing))
    monkeypatch.setattr(sys, "argv", entry_argv(
        **{flag: value for flag, value in LATE.items() if flag != missing}))
    with pytest.raises(SystemExit) as stop:
        source_review_entry.main()
    assert stop.value.code == 2
    assert capsys.readouterr().err.endswith("arguments are required: " + missing + "\n")


@pytest.mark.parametrize(("mode", "unused"), [
    ("--check-only", "--root, --installation, --dispatch-sha256"),
    ("--cleanup", "--repository, --record-path, --record-sha256, --root, --installation, "
                  "--dispatch-sha256"),
])
def test_a_mode_refuses_what_it_would_not_judge(monkeypatch, capsys, mode, unused):
    for name in ("checked_inputs", "cleanup"):
        monkeypatch.setattr(source_review_entry, name,
                            lambda **_given: pytest.fail("ignored an argument"))
    monkeypatch.setattr(sys, "argv", [*entry_argv(**LATE), mode])
    with pytest.raises(SystemExit) as stop:
        source_review_entry.main()
    assert stop.value.code == 2
    assert capsys.readouterr().err.endswith("does not judge or use: " + unused + "\n")


@pytest.fixture
def world(tmp_path, monkeypatch, case, reviewed, request):
    monkeypatch.chdir(ROOT)  # The caller's folder differs from every captures parent.
    world = SourceReviewWorld(tmp_path, case, reviewed, highest=request.param)
    world.install(monkeypatch)
    with world:
        yield world


@pytest.fixture(scope="module")
def advanced(tmp_path_factory, reviewed):
    """Walk one window through activation, once. This is the slow part of three cases."""
    base = tmp_path_factory.mktemp("advanced") / "world"
    base.mkdir(mode=0o700)
    world = SourceReviewWorld(base, startup_case(base), reviewed, highest=15)
    with pytest.MonkeyPatch.context() as patch:
        world.install(patch)
        active = world.window()
        world.advance(active, "activate")
    world.keep()
    return world, active


@pytest.fixture
def activated(monkeypatch, advanced):
    """That window for one case: a fresh copy of its folder and of its store."""
    monkeypatch.chdir(ROOT)
    world, active = advanced
    world.restore()
    world.install(monkeypatch)
    with world:
        yield world, active


@pytest.mark.parametrize("world", [15], indirect=True)
def test_check_only_judges_the_inputs_before_a_window_or_its_guest(world):
    """Through ``capture`` in a fresh process, as the operator's own wrapper starts it."""
    inputs = world.inputs()
    launch = world.outer.parent  # The wrapper keeps its receipts here.
    before = files(world.base, world.published, skip=launch)
    status, out, err = world.command("check", "source_review_entry.py", "--check-only", *inputs)
    assert completed_zero(status) and not err
    assert json.loads(out) == {"inputs_checked": True, "work_checked": False}
    assert files(world.base, world.published, skip=launch) == before
    # A window exists, but no phase ran. The wrapper's own folder is given as captures.
    active = world.window()
    before = files(world.base, world.published, skip=launch)
    shared = [world.outer if word == world.captures else word for word in inputs]
    status, out, err = world.command(
        "shared", "source_review_entry.py", "--check-only", "--work", active.work, *shared)
    assert status["returncode"] == 1 and not out
    assert err.splitlines() == [before_claim("captures-not-empty").encode()]
    assert files(world.base, world.published, skip=launch) == before
    assert not world.folders  # No command reached the guest.


def test_live_entry_walks_its_guest_commands_around_a_replaced_model_turn(activated):
    """Prove the operator's commands, their order and receipts. The turn itself is not run."""
    world, active = activated
    _, generation = receipts(active)
    assert world.selected == ("active", generation, generation)
    review = world.review(active)
    # The wrapper's folder as captures once spent the source claim without a review.
    shared = [world.outer if word == world.captures else word for word in review]
    status, out, err = world.command("shared", "source_review_entry.py", *shared)
    assert status["returncode"] == 1 and not out
    assert err.splitlines() == [before_claim("captures-not-empty").encode()]
    assert not (active.work / "fixture").exists() and not world.folders
    assert [path.name for path in world.custody.iterdir()] == ["record"]
    assert world.selected == ("active", generation, generation)
    # So the same position and record are still unspent.
    status, out, err = world.command("entry", "source_review_entry.py", *review)
    assert completed_zero(status) and not err, (err, world.refusals)
    assert (active.work / "fixture" / "claim.json").is_file()
    assert world.actions == [
        "inventory", "prepare", "qualify", "verify", "inventory", "place", "run",
        "inventory", "remove", "inventory", "absent", "close", "inventory", "withdraw", "collect",
    ]
    # The README gives an operator these sums. The seven commands after "run" are cleanup.
    limits = world.limits("entry")
    assert (len(limits), sum(limits), sum(limits[7:14]), limits[6]) == (15, 2490, 930, 600)
    assert set(world.folders) == {world.captures.parent}
    delivery = json.loads((world.captures / "delivery.json").read_bytes())
    assert delivery["window_id"] == (world.captures / "window").read_text()
    assert delivery["approval_id"] == world.record_sha256 and delivery["cost_usd"] is None
    assert json.loads(out) == {"delivered": True, "run_id": delivery["usage"]["intent"]["run_id"]}
    assert world.selected == ("withdrawn", generation, generation)
    receipt = json.loads((world.custody / ("withdrawal-" + world.record_sha256)).read_bytes())
    assert receipt["generation_floor"] == generation
    assert not (world.custody / "active").exists() and not list(world.custody.glob("suspended-*"))
    assert not list(world.root.glob("source-permit-*"))


@pytest.mark.parametrize("world", [41], indirect=True)
def test_backstop_follows_the_receipts_at_three_stops_before_a_source_claim(world):
    """Unpublished, published and activated. Stops after a source claim are not walked here."""
    active = world.window()

    def no_backstop(name):
        status, out, err = world.command(
            name, "claude_read_window.py", "prepare", "--work", active.work, "--cleanup")
        assert status["returncode"] == 1 and not out and b"window refused" in err

    # Publication did not happen. The last maintenance phase already withdrew the store.
    world.advance(active, "withdraw-before")
    floor, generation = receipts(active)
    assert generation == floor + 1 and world.selected == ("withdrawn", floor, floor)
    no_backstop("unpublished")
    status, out, err = world.command("entry", "source_review_entry.py", *world.review(active))
    assert status["returncode"] == 1 and not out
    # The inputs passed. A missing activation keeps the message for every later failure.
    assert err.splitlines() == [INCOMPLETE]
    assert not (active.work / "fixture").exists() and not list(world.captures.iterdir())
    assert [path.name for path in world.custody.iterdir()] == ["record"]
    # Published, not activated. The floor alone would hide the new descriptor.
    world.advance(active, "publish")
    assert world.selected == ("withdrawn", floor, generation)
    # Preparing activation compiles the backstop, but only its claim releases it.
    world.advance(active, "sealed-install")
    assert active.prepare_next()["phase"] == "activate"
    assert (active.evidence / "cleanup-package").is_dir()
    no_backstop("published")
    assert not world.folders  # Neither refusal reached the guest.
    # Activated, and the source entry never claimed its position.
    world.advance(active, "activate")
    assert world.selected == ("active", generation, generation)
    status, out, err = world.withdraw_after_activation(active)
    assert completed_zero(status) and not err
    assert json.loads(out)["external"] == {"declared": 6, "observed": 6, "mode": "native"}
    assert sum(world.limits("cleanup-advance")) == 2250  # As the README says.
    assert world.selected == ("withdrawn", generation, generation)
    assert set(world.folders) == {active.work / "withdraw-after"} and not world.actions


@pytest.mark.parametrize("lost", ["controller", "prepare", "place"])
def test_operator_loss_after_a_source_claim_is_cleaned_up_by_one_command(activated, lost):
    """The entry process dies after the guest acted. Each input comes from what it kept."""
    world, active = activated
    _, generation = receipts(active)
    status, out, err = world.command(
        "entry", "source_review_entry.py", *world.review(active),
        lost_after=" -S -B -c " if lost == "controller" else f" --action {lost} ")
    assert status == {"completed": True, "returncode": 70, "timed_out": False}
    assert not out and not err
    assert world.actions[-1] == {"controller": "inventory"}.get(lost, lost)
    assert (world.captures / "window").exists() == (lost != "controller")
    assert len(list(world.root.glob("source-permit-*"))) == (lost == "place")
    with world.unchanged_sources(), pytest.raises(Refused):
        source_review_entry.activated(active)  # The claim ends every later start.
    # It may run again, because it only takes authority away.
    for name in ("cleaned", "again") if lost == "place" else ("cleaned",):
        world.actions.clear()
        status, out, err = world.clean_up(active, name)
        assert completed_zero(status) and not err, (err, world.refusals)
        # A closed window never proves whether a placed permit was used.
        assert json.loads(out) == {"cleaned_up": True, "dispatch_unresolved": lost == "place"}
        assert world.actions == [
            *(["inventory", "remove", "inventory", "absent"] if lost == "place" else []),
            *(["close"] if lost != "controller" else []), "inventory", "withdraw"]
        assert world.selected == ("withdrawn", generation, generation)
        assert not list(world.root.glob("source-permit-*"))
    if lost == "place":
        assert sum(world.limits("cleaned")) == 930  # As the README says, with a placed permit.
    if lost != "controller":
        window_id = (world.captures / "window").read_text()
        assert (world.root / "p" / window_id / "withdrawn").is_file()
    assert (world.custody / "active").exists()


def test_cleanup_refuses_without_a_claim_or_after_drift_and_ends_with_the_backstop(activated):
    world, active = activated
    _, generation = receipts(active)
    review = world.review(active)

    def refused(name):
        status, out, err = world.clean_up(active, name)
        assert status["returncode"] == 1 and not out and err.splitlines() == [INCOMPLETE]

    refused("unclaimed")
    assert not world.folders and world.selected == ("active", generation, generation)
    status, _, _ = world.command(
        "entry", "source_review_entry.py", *review, lost_after=" --action place ")
    assert status["returncode"] == 70
    # A changed installed tree stops this route before it changes anything.
    (world.controller / "drift.py").touch()
    refused("drifted")
    assert world.selected == ("active", generation, generation)
    assert len(list(world.root.glob("source-permit-*"))) == 1
    # The backstop does not need that tree. It leaves the permit, and this route then ends.
    status, _, err = world.withdraw_after_activation(active)
    assert completed_zero(status) and not err
    assert world.selected == ("withdrawn", generation, generation)
    assert len(list(world.root.glob("source-permit-*"))) == 1
    world.actions.clear()
    refused("late")
    assert not world.actions


def test_a_damaged_retained_window_still_withdraws_the_store(activated):
    world, active = activated
    _, generation = receipts(active)
    status, _, _ = world.command(
        "entry", "source_review_entry.py", *world.review(active), lost_after=" --action prepare ")
    assert status["returncode"] == 70
    (world.captures / "window").write_bytes(b"")
    world.actions.clear()
    status, out, err = world.clean_up(active, "damaged")
    assert status["returncode"] == 1 and not out and err.splitlines() == [INCOMPLETE]
    assert world.actions == ["inventory", "withdraw"]
    assert world.selected == ("withdrawn", generation, generation)
