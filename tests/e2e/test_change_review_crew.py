"""One inspection, two independently addressed scripted advice requests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from examples import change_review_batch as batch
from examples import change_review_crew as crew
from examples.change_review import CHANGE, CHANNEL_ID, OPERATOR, assemble, checked, register

from constructicon.api import Constructicon
from constructicon.api.control import ControlPlane
from constructicon.core.address import RunId, ScopePath
from constructicon.core.admission import AdmissionCode, AdmissionRejected
from constructicon.core.channel import ChannelEndpoint, ChannelMessage
from constructicon.core.identity import Digest, canonical_json, digest
from constructicon.core.ports import NodePortAddress
from constructicon.runtime.registry import CapabilityDescriptor
from constructicon.sdk.std import ADVISOR_COMPONENT
from constructicon.substrate.channels.mailbox import MailboxChannel
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.e2e.test_change_review_batch_example import ROOT, source_commits

FILE = "calc.py"
BEFORE = b"def count(values):\n    return len(values)\n"
AFTER = b"def count(values):\n    return len(values) + 1\n"
ANSWERS = {"first": "Scripted answer A.", "second": "Scripted answer B."}


def _messages(control: ControlPlane, response: dict) -> list[ChannelMessage]:
    messages = []
    for branch in response["branches"]:
        summary = checked(
            control.channels_message(OPERATOR, Digest(branch["request"]["message_id"]))
        )
        message = ChannelMessage.model_validate(batch.read_detail(control, summary.detail))
        assert message.envelope.path.render() == branch["execution_path"]
        assert message.envelope.run_id == response["run_id"]
        messages.append(message)
    assert len(messages) == 2
    assert messages[0].message_id != messages[1].message_id
    assert messages[0].envelope.path != messages[1].envelope.path
    assert canonical_json(messages[0].envelope.payload) == canonical_json(
        messages[1].envelope.payload
    )
    return messages


async def test_author_repairs_only_the_validator_addressed_binding(tmp_path: Path) -> None:
    repository, before, after = source_commits(tmp_path, {FILE: BEFORE}, {FILE: AFTER})
    change = crew.prepare_crew(repository, before, after, FILE)
    inputs = {"change": change.model_dump(mode="json")}
    system, control = assemble(tmp_path / "review.db")
    try:
        versions = await register(control)
        vocabulary = system.describe()
        inspector = system.describe_component(crew.INSPECTOR, version=versions[crew.INSPECTOR])
        advisor = system.describe_component(ADVISOR_COMPONENT, version=versions[ADVISOR_COMPONENT])
        named_schemas = {item.schema_hash: item.schema_ for item in vocabulary.schemas}
        assert [port.name for port in inspector.inputs] == ["change"]
        assert inspector.inputs[0].schema_hash == str(digest("json-schema", 1, CHANGE.json_schema))
        assert {port.name: port.schema_hash for port in inspector.outputs} == {
            "analysis": inspector.inputs[0].schema_hash,
            "request": advisor.inputs[0].schema_hash,
        }
        assert named_schemas[advisor.inputs[0].schema_hash]["title"] == "AdviceRequestPayload"
        assert named_schemas[advisor.outputs[0].schema_hash]["title"] == "AdviceReplyPayload"
        assert vocabulary.graph_schema.schema_["title"] == "Graph"
        assert inspector.capability_requirements == ()
        available = {
            item.capability_id
            for item in vocabulary.capabilities
            if item.available and item.kind == advisor.capability_requirements[0].kind
        }
        assert available == {CHANNEL_ID}

        intended = crew.crew_graph(versions)
        proposal = intended.model_dump(mode="json")
        del proposal["nodes"][2]["body"]["nodes"][0]["body"]["bind"]["advisor"]
        rejected = await control.runs_start(
            OPERATOR,
            proposal=proposal,
            inputs=inputs,
            idempotency_key="missing-binding",
        )
        assert isinstance(rejected, AdmissionRejected)
        assert checked(control.runs_list(OPERATOR)).page.count == 0
        (fault,) = rejected.faults
        assert fault.code is AdmissionCode.GRAPH_CAPABILITY_MISSING_BINDING
        assert fault.scope == ScopePath(segments=(crew.ROOT_NAME, "second", "review"))
        assert fault.repair
        (offered,) = set(fault.details["available_capability_ids"]) & available
        repair_target = proposal
        for segment in fault.path[:-1]:
            repair_target = repair_target[segment]
        repair_target[fault.path[-1]] = offered
        assert canonical_json(proposal) == canonical_json(intended)
        submitted = checked(
            await control.runs_start(
                OPERATOR,
                proposal=proposal,
                inputs=inputs,
                idempotency_key="repaired-binding",
            )
        )
        parked = await crew._settle(system, control, submitted.run_id)
        assert parked["result"]["status"] == "parked"
        assert checked(control.runs_list(OPERATOR)).page.count == 1
        messages = _messages(control, parked)
        assert messages[0].envelope.payload["analysis"] == inputs["change"]
        manifest = system.manifest_for_run(submitted.run_id)
        requests = [
            edge
            for edge in manifest.resolved_connections
            if isinstance(edge.destination, NodePortAddress) and edge.destination.port == "request"
        ]
        assert [edge.destination.scope.segments for edge in requests] == [
            (crew.ROOT_NAME, "first"),
            (crew.ROOT_NAME, "second"),
        ]
        assert all(
            edge.sources
            == (
                NodePortAddress(
                    scope=ScopePath(segments=(crew.ROOT_NAME,)),
                    node="inspect",
                    port="request",
                ),
            )
            for edge in requests
        )
    finally:
        await control.shutdown()


async def _worker(db: Path, operation: str, arguments: list[str]) -> dict:
    system, control = assemble(db)
    try:
        if operation == "submit":
            repository, before, after = arguments
            change = crew.prepare_crew(Path(repository), before, after, FILE)
            response = await crew.submit(system, control, change, key="same-submit-key")
            _messages(control, response)
            return response
        run_id, *replies = arguments
        observations = []
        for role, identity in zip(replies[::2], replies[1::2], strict=True):
            observations.append(
                await crew.reply(
                    system,
                    control,
                    RunId(run_id),
                    request_id=Digest(identity),
                    advice=ANSWERS[role],
                    key=f"answer-{role}",
                )
            )
        events, _, partial = batch.events_for(control, RunId(run_id))
        assert not partial
        return {
            "observations": observations,
            "events": [{"kind": event.kind, "path": event.path} for event in events],
        }
    finally:
        await control.shutdown()


def _process(db: Path, operation: str, *arguments: str) -> dict:
    code = (
        "import asyncio,json,sys; from pathlib import Path; "
        "from tests.e2e.test_change_review_crew import _worker; "
        "print(json.dumps(asyncio.run(_worker(Path(sys.argv[1]),sys.argv[2],sys.argv[3:]))))"
    )
    process = subprocess.run(
        [sys.executable, "-c", code, str(db), operation, *arguments],
        cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
        check=False,
    )
    assert process.returncode == 0, (process.stdout, process.stderr)
    return json.loads(process.stdout)


@pytest.mark.parametrize("first_role", ["first", "second"])
def test_both_reply_orders_survive_fresh_processes_and_replay(
    tmp_path: Path,
    first_role: str,
) -> None:
    repository, before, after = source_commits(tmp_path, {FILE: BEFORE}, {FILE: AFTER})
    clean = first_role == "second"
    selected = before if clean else after
    db = tmp_path / "review.db"
    parked = _process(db, "submit", str(repository), before, selected)
    assert parked["result"]["status"] == "parked"
    assert parked["files"][0]["analysis"]["counts"] == {
        "added": 0,
        "changed": int(not clean),
        "removed": 0,
    }
    assert parked["files"][0]["analysis"]["tests_executed"] is False
    run_id = parked["run_id"]
    by_role = {branch["role"]: branch for branch in parked["branches"]}
    first_request = by_role[first_role]["request"]["message_id"]
    (other_role,) = set(crew.ROLES) - {first_role}
    other_request = by_role[other_role]["request"]["message_id"]

    answered = _process(db, "reply", run_id, first_role, first_request)["observations"][0]
    assert answered["result"]["status"] == "parked"
    assert answered["result"]["outputs"] == {}
    assert answered["reply"]["request_id"] == first_request
    assert not answered["reply"]["command"]["replayed"]
    assert [row["role"] for row in answered["branches"] if row["reply_recorded"]] == [first_role]
    assert all(row["advice"] is None and row["reply"] is None for row in answered["branches"])
    from examples.change_review_report import project

    report, _ = project(None, "missing", answered, None)
    assert report.selected == 1 and len(report.tracks) == 1
    assert sum(a.answered for a in report.tracks[0].advisers) == 1
    assert report.next_action == "answer_request"
    assert [bool(row["reply_digest"]) for row in answered["branches"]] == [
        row["role"] == first_role for row in answered["branches"]
    ]
    assert ANSWERS[first_role] not in json.dumps(answered)

    continued = _process(db, "reply", run_id, first_role, first_request, other_role, other_request)
    replay, complete = continued["observations"]
    assert replay["reply"]["command"]["replayed"] is True
    assert replay["reply"]["message_id"] == answered["reply"]["message_id"]
    assert complete["reply"]["request_id"] == other_request
    assert not complete["reply"]["command"]["replayed"]
    assert complete["result"]["status"] == "succeeded"
    assert {
        branch["role"]: branch["advice"]["advice"] for branch in complete["branches"]
    } == ANSWERS
    for branch in complete["branches"]:
        assert branch["status"] == "succeeded"
        assert branch["advice"]["actor_id"] == OPERATOR.actor_id
        assert branch["advice"]["message_id"] == branch["reply"]["message_id"]
        assert branch["reply"]["reply_to"] == branch["request"]["message_id"]
        assert complete["result"]["outputs"][f"advice_{branch['role']}"] == branch["advice"]
    assert (
        sum(
            event == {"kind": "NodeCompleted", "path": f"{crew.ROOT_NAME}/inspect"}
            for event in continued["events"]
        )
        == 1
    )

    replayed = _process(db, "reply", run_id, other_role, other_request)
    (repeated,) = replayed["observations"]
    assert repeated["reply"]["command"]["replayed"] is True
    assert repeated["reply"]["message_id"] == complete["reply"]["message_id"]
    assert repeated["branches"] == complete["branches"]
    assert replayed["events"] == continued["events"]
    resubmitted = _process(db, "submit", str(repository), before, selected)
    assert resubmitted["run_id"] == run_id
    assert resubmitted["submission"]["command"]["replayed"] is True
    assert resubmitted["branches"] == complete["branches"]


async def test_recipe_reuses_compatible_channels_and_rejects_cross_run_reply(
    tmp_path: Path,
) -> None:
    repository, before, after = source_commits(tmp_path, {FILE: BEFORE}, {FILE: AFTER})
    change = crew.prepare_crew(repository, before, after, FILE)
    channels = (CHANNEL_ID, "example/crew-alternate-first", "example/crew-alternate-second")
    journal = SqliteJournal(tmp_path / "review.db")
    mailboxes = {channel: MailboxChannel(journal, channel_id=channel) for channel in channels}
    catalog = {
        channel: CapabilityDescriptor(
            capability_id=channel,
            kind="channel.mailbox",
            revision="1",
            channel_profile=mailbox.profile,
            endpoint=ChannelEndpoint(
                lane=f"crew-{index}",
                interaction="advice",
                recipient_actor_id=OPERATOR.actor_id,
            ),
        )
        for index, (channel, mailbox) in enumerate(mailboxes.items())
    }
    system = Constructicon(journal=journal, catalog=catalog, capabilities=mailboxes)
    control = ControlPlane(system=system, store=journal)
    try:
        standard = await crew.submit(system, control, change, key="standard-crew")
        alternate = await crew.submit(
            system, control, change, key="alternate-crew", channels=(channels[1], channels[2])
        )
        standard_id, alternate_id = RunId(standard["run_id"]), RunId(alternate["run_id"])
        original = _messages(control, standard)
        reassigned = _messages(control, alternate)
        assert original[0].envelope.payload == reassigned[0].envelope.payload
        assert [row["capability_id"] for row in standard["bindings"]] == [CHANNEL_ID, CHANNEL_ID]
        assert [row["capability_id"] for row in alternate["bindings"]] == list(channels[1:])
        assert standard["graph_hash"] != alternate["graph_hash"]
        assert standard["manifest_hash"] != alternate["manifest_hash"]
        first = system.manifest_for_run(standard_id)
        second = system.manifest_for_run(alternate_id)
        assert first.resolved_connections == second.resolved_connections
        assert first.resolved_components == second.resolved_components
        assert first.input_hash == second.input_hash

        with pytest.raises(ValueError, match="batch_membership_invalid"):
            batch.retained_batch(system, control, standard_id)
        with pytest.raises(ValueError, match="crew_request_not_in_run"):
            await crew.reply(
                system,
                control,
                alternate_id,
                request_id=original[0].message_id,
                advice=ANSWERS["first"],
                key="alternate-first",
            )
        assert crew.observe(system, control, alternate_id) == _without_submission(alternate)
        assert crew.observe(system, control, standard_id) == _without_submission(standard)

        finished = []
        for label, run_id, messages in (
            ("alternate", alternate_id, reassigned),
            ("standard", standard_id, original),
        ):
            for role, message in zip(crew.ROLES, messages, strict=True):
                response = await crew.reply(
                    system,
                    control,
                    run_id,
                    request_id=message.message_id,
                    advice=ANSWERS[role],
                    key=f"{label}-{role}",
                )
                assert not response["reply"]["command"]["replayed"]
            assert response["result"]["status"] == "succeeded"
            finished.append({row["role"]: row["advice"]["advice"] for row in response["branches"]})
        assert finished == [ANSWERS, ANSWERS]
    finally:
        await control.shutdown()


def _without_submission(response: dict) -> dict:
    return {
        key: value for key, value in response.items() if key not in {"submission", "wait_status"}
    }
