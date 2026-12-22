"""The terminal and the canvas name one stalled role, and its printed step works."""

import asyncio
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path
from types import SimpleNamespace

import pytest
from examples import change_review_batch as batch
from examples import change_review_crew as crew
from examples import change_review_report as report
from examples import run_view
from examples.change_review import assemble_local

from constructicon.core.address import RunId
from constructicon.core.control import RunOrigin
from constructicon.core.graph import Connection, Graph, GraphNode, Loop, Ref
from constructicon.core.identity import Digest
from constructicon.core.ports import Port
from constructicon.core.run import RunStatus
from tests.conftest import FakeClock, InjectedCrash, atomic
from tests.e2e.test_change_review_batch_example import source_commits
from tests.runtime.test_loops import (
    CONTINUE,
    SEED,
    STATE,
    loop_graph,
    register_loop_component,
)

ROOT = Path(__file__).parents[2]
CRASH = "channels_reply.after_domain_mutation"
CHILD = """
import importlib, os, sys
import examples.change_review as single
original = single.ControlPlane
def injected(**kwargs):
    def probe(name):
        if name == sys.argv[2]:
            os._exit(19)
    return original(**kwargs, command_ttl_s=0.01, fault_probe=probe)
if sys.argv[2]:
    single.ControlPlane = injected
raise SystemExit(importlib.import_module(sys.argv[1]).main(sys.argv[3:]))
"""


def child(module: str, *arguments: object, crash_at: str = "", code: int = 0) -> str:
    done = subprocess.run(
        [sys.executable, "-c", CHILD, module, crash_at, *map(str, arguments)],
        cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", timeout=90, check=False,
    )
    assert done.returncode == code, (done.returncode, done.stdout, done.stderr)
    return done.stdout


def rows(state: Path) -> list[str]:
    uri = f"{(state / 'review.db').as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        return sorted(connection.iterdump())


def text_callouts(text: str) -> list[dict[str, str]]:
    blocks = text.rstrip().split("\n\n")[1:-1]
    return [{k: json.loads(v) for k, v in (row.split(": ", 1) for row in block.splitlines())}
            for block in blocks]


def canvas_callouts(page: str) -> list[dict[str, str]]:
    return [
        {name.replace(" ", "_"): unescape(value)
         for name, value in re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", panel)}
        for panel in re.findall(r"<dl>(.*?)</dl>", page)
    ]


def start(tmp_path: Path, recipe: str) -> tuple[Path, str, list[str]]:
    """Submit one real change in a fresh process and return its stalled roles."""
    names = ("one.py", "two.py")
    pair = source_commits(tmp_path, dict.fromkeys(names, b""), dict.fromkeys(names, b"# new\n"))
    state = tmp_path / "state"
    commits = ("--repository", pair[0], "--before-commit", pair[1], "--after-commit", pair[2])
    if recipe == "batch":
        run = json.loads(child("examples.change_review_batch", "--state", state, "submit",
                               *commits, "--path", "one.py", "--path", "two.py", "--key", "start"))
        return state, run["run_id"], sorted(
            f"{batch.ROOT_NAME}/{file['file_id']}/review" for file in run["files"])
    child("examples.change_review_report", "--state", state, "open", *commits)
    (state / "selection.json").write_text('["one.py"]')
    run = json.loads(child("examples.change_review_report", "--state", state, "submit",
                           "--crew", "--key", "start"))
    return state, run["run_id"], [f"{crew.ROOT_NAME}/{role}/review" for role in crew.ROLES]


@pytest.mark.parametrize("recipe", ["batch", "crew"])
def test_printed_step_survives_a_crash_without_repeating_an_effect(
    recipe, tmp_path, capsys, monkeypatch,
):
    state, run_id, roles = start(tmp_path, recipe)
    canvas = tmp_path / "run.html"

    def forbidden(*args, **kwargs):
        pytest.fail("the view started recovery")

    monkeypatch.setattr("constructicon.api.run_host.RunHost.recover", forbidden)

    def look() -> list[dict[str, str]]:
        """Observe once. Both views agree, and no durable row changes."""
        before = rows(state)
        assert run_view.main(["--state", str(state), "--run-id", run_id,
                              "--canvas", str(canvas)]) == 0
        assert rows(state) == before
        captured = capsys.readouterr()
        assert not captured.err
        page = canvas.read_text(encoding="utf-8")
        found = text_callouts(captured.out)
        assert canvas_callouts(page) == found
        assert page.count(" stalled\"><title>") == sum("stalled_role" in item for item in found)
        assert "The watcher has stopped" in page and "http-equiv=\"refresh\"" not in page
        # The existing report derives its next action through the same function.
        code = report.main(["--state", str(state), "status", "--run-id", run_id])
        action = json.loads(capsys.readouterr().out)["next_action"]
        assert code in {0, 2} and (not found or action == found[0]["next_step"])
        return found

    def follow(item: dict[str, str], key: str, **options) -> str:
        """Run the printed command as an operator would, after filling its placeholders."""
        python, flag, module, *arguments = shlex.split(item["command"])
        assert (python, flag) == ("python", "-m")
        values = {"STATE": str(state), "ADVICE": f"Advice {key}.", "KEY": key}
        return child(module, *(values.get(word, word) for word in arguments), **options)

    waiting = look()
    assert sorted(item["stalled_role"] for item in waiting) == roles
    assert {(item["state"], item["reason"], item["next_step"]) for item in waiting} == {
        ("waiting", "awaiting_advisor", "answer_request")}
    assert len({item["request"] for item in waiting}) == 2

    first, second = waiting
    assert not follow(first, "first", crash_at=CRASH, code=19)
    interrupted = look()
    assert interrupted[0]["stalled_role"] == first["stalled_role"]
    assert interrupted[0]["state"] == "reply_recorded"
    assert interrupted[0]["next_step"] == "resume_original"
    assert interrupted[0]["request"] == first["request"]
    assert interrupted[1]["stalled_role"] == second["stalled_role"]
    assert interrupted[1]["next_step"] == "answer_request"

    follow(first, "first")
    (last,) = look()
    # The unanswered role parked again on resume. Its wait still began at the first park.
    assert {**last, "since": ""} == {**second, "since": ""}
    assert last["since"].split()[0] == second["since"].split()[0]
    follow(last, "second")
    assert look() == []
    assert "Nothing is stalled." in canvas.read_text(encoding="utf-8")

    finished = rows(state)
    follow(first, "first")
    follow(last, "second")
    assert rows(state) == finished
    _, control, _ = batch.assemble_batch(state / "review.db")
    events, _, _ = batch.events_for(control, RunId(run_id))
    done = [event.path for event in events if event.kind == "NodeCompleted"]
    assert len(done) == len(set(done)) and set(roles) < set(done)
    assert sum(event.kind == "RunSucceeded" for event in events) == 1
    with closing(sqlite3.connect(state / "review.db")) as connection:
        replies = connection.execute(
            "SELECT reply_to FROM channel_messages WHERE kind = 'reply'").fetchall()
        runs = connection.execute("SELECT run_id FROM runs").fetchall()
    assert sorted(row[0] for row in replies) == sorted(item["request"] for item in waiting)
    assert runs == [(run_id,)]


def test_watch_rewrites_the_page_until_the_run_ends(tmp_path, capsys):
    state, run_id, _ = start(tmp_path, "batch")
    canvas = tmp_path / "run.html"
    arguments = ["--state", str(state), "--run-id", run_id, "--canvas", str(canvas)]
    canvas.write_text("notes")
    assert run_view.main(arguments) == 1
    assert json.loads(capsys.readouterr().err) == {"error": "canvas_is_another_file"}
    assert canvas.read_text() == "notes"
    canvas.unlink()

    def page_after(previous: str) -> str:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            assert watcher.poll() is None, watcher.communicate()
            if canvas.exists():
                try:
                    page = canvas.read_text(encoding="utf-8")
                except PermissionError:
                    page = previous
                if page != previous:
                    return page
            time.sleep(0.05)
        pytest.fail("the watcher did not rewrite the page")

    watcher = subprocess.Popen(
        [sys.executable, "-m", "examples.run_view", *arguments, "--interval", "1"],
        cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8",
    )
    try:
        first = page_after("")
        assert '<meta http-equiv="refresh" content="1">' in first and "out of date" in first
        second = page_after(first)
        assert [item["request"] for item in canvas_callouts(second)] == [
            item["request"] for item in canvas_callouts(first)]
        for index, item in enumerate(canvas_callouts(first)):
            words = shlex.split(item["command"])
            values = {"STATE": str(state), "ADVICE": "Fine.", "KEY": f"answer-{index}"}
            child(words[2], *(values.get(word, word) for word in words[3:]))
        out, _ = watcher.communicate(timeout=60)
    finally:
        watcher.kill()
        watcher.wait()
    assert watcher.returncode == 0
    assert out.startswith("Run view\n") and 'status: "succeeded"' in out
    final = canvas.read_text(encoding="utf-8")
    assert "The watcher has stopped" in final and "http-equiv=\"refresh\"" not in final
    assert not list(tmp_path.glob(".run-view-*"))


def test_the_terminal_prints_each_change_and_not_the_clock(tmp_path, monkeypatch, capsys):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    waiting = run_view.Role("root/a", "a", "waiting", now, "awaiting_advisor",
                            step="answer_request")
    first = run_view.RunView(RunId("run-1"), RunStatus.PARKED, "not_applicable", now, 1, False,
                             now, "resume_original", (waiting, replace(waiting, path="root/b")), ())
    later = replace(first, observed_at=now + timedelta(minutes=5))
    # Two replies stored at once change a role without a new run event or another next step.
    answered = replace(later, roles=(waiting, replace(
        waiting, path="root/b", state="reply_recorded", step="resume_original")))
    views = [first, later, answered, replace(answered, status=RunStatus.SUCCEEDED, roles=())]
    looks = iter(views)
    printed = []

    async def nothing(*_):
        printed.append(capsys.readouterr().out)

    (tmp_path / "review.db").touch()
    world = None, SimpleNamespace(shutdown=nothing), None
    monkeypatch.setattr(run_view.batch, "assemble_batch", lambda _: world)
    monkeypatch.setattr(run_view, "observe", lambda *_, **__: next(looks))
    monkeypatch.setattr(run_view.asyncio, "sleep", nothing)
    args = SimpleNamespace(state=tmp_path, run_id="run-1", canvas=tmp_path / "run.html", interval=1)
    assert asyncio.run(run_view.watch(args)) == 0
    assert printed == [
        "" if view is later else f"{run_view.render_text(view)}\n" for view in views]


async def test_interrupted_watch_marks_the_page_stopped(tmp_path, monkeypatch, capsys):
    state = tmp_path / "state"
    state.mkdir()
    system, _, _ = build(state)
    hooks[:] = [lambda: None]
    await system._start_direct(chain(), {"seed": 1}, run_id=RunId("cancelled-watch"))
    monkeypatch.setattr(run_view, "FINAL", set())
    canvas = tmp_path / "run.html"
    args = run_view.argparse.Namespace(state=state, run_id="cancelled-watch", canvas=canvas,
                                       interval=600)
    replace_file = os.replace
    waiting = asyncio.Event()

    def busy(*names):
        raise PermissionError

    async def tick(_):
        waiting.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(run_view.time, "sleep", lambda _: None)
    monkeypatch.setattr(run_view.asyncio, "sleep", tick)

    async def interrupt(at_start, at_stop) -> str:
        waiting.clear()
        monkeypatch.setattr(run_view.os, "replace", at_start)
        task = asyncio.create_task(run_view.watch(args))
        async with asyncio.timeout(30):
            await waiting.wait()
        monkeypatch.setattr(run_view.os, "replace", at_stop)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not list(tmp_path.glob(".run-view-*"))
        return capsys.readouterr().err

    assert "canvas_busy" in await interrupt(busy, replace_file)
    assert "The watcher has stopped" in canvas.read_text(encoding="utf-8")
    # A page that stays locked keeps its own warning about age, and the interrupt still ends.
    assert "canvas_busy" in await interrupt(replace_file, busy)
    assert "this page is out of date" in canvas.read_text(encoding="utf-8")
    # Another file that takes the page's place while watching is never overwritten.
    canvas.write_text("notes")
    with pytest.raises(ValueError, match="canvas_is_another_file"):
        run_view.publish(canvas, "page")
    assert canvas.read_text() == "notes" and not list(tmp_path.glob(".run-view-*"))


SOURCE = Port(name="seed", type_id="view/Value", schema_hash="v1")
MIDDLE = Port(name="middle", type_id="view/Middle", schema_hash="v1")
LAST = Port(name="last", type_id="view/Last", schema_hash="v1")
hooks: list = []


async def work_impl(ctx, inputs):
    hooks.pop(0)()
    return {"middle": 1}


async def first_impl(ctx, inputs):
    hooks.pop(0)()
    return {"state": 1, "continue": True}


async def finish_impl(ctx, inputs):
    return {"last": 1}


def build(state: Path, clock: FakeClock | None = None):
    journal = batch._BatchJournal(state / "review.db")
    if clock is not None:
        journal._now = clock.now
    system, control = assemble_local(journal)
    for name, inputs, outputs, impl in (
        ("view/work", (SOURCE,), (MIDDLE,), work_impl),
        ("view/finish", (MIDDLE,), (LAST,), finish_impl),
    ):
        definition, _ = atomic(name, inputs, outputs, impl)
        system._promote_initial(component=name, version=system._register(definition, impl))
    return system, control, journal


def chain() -> Graph:
    return Graph(
        name="chain",
        nodes=(GraphNode(id="work", body=Ref(component="view/work")),
               GraphNode(id="finish", body=Ref(component="view/finish"))),
        connections=(Connection(src="work", dst="finish"),),
        inputs=(SOURCE,), outputs=(LAST,),
    )


def by_path(view: run_view.RunView) -> dict[str, run_view.Role]:
    return {role.path: role for role in view.roles}


async def test_a_recovered_role_is_not_stalled(tmp_path):
    clock = FakeClock()
    world = build(tmp_path, clock)
    system = world[0]
    run_id = RunId("recovered")
    live = []

    def look() -> run_view.RunView:
        return run_view.observe(*world, run_id, now=clock.now())

    def fail():
        raise RuntimeError("private failure text")

    hooks[:] = [fail, lambda: live.append(look())]
    result = await system._start_direct(chain(), {"seed": 1}, run_id=run_id)
    assert result.status is RunStatus.FAILED
    failed = look()
    work, finish = by_path(failed)["chain/work"], by_path(failed)["chain/finish"]
    assert (work.state, work.step) == ("failed", "review_failure") and failed.step == work.step
    assert (finish.state, finish.blocked_by, finish.step) == ("blocked", ("chain/work",), None)
    assert failed.edges == (("chain/work", "chain/finish"),)
    for output in (run_view.render_text(failed), run_view.render_canvas(failed, None)):
        assert "private failure text" not in output

    result = await system._resume_direct(run_id)
    assert result.status is RunStatus.SUCCEEDED
    (during,) = live
    assert (during.liveness, during.step) == ("live", None)
    assert {role.path: role.state for role in during.roles} == {
        "chain/work": "running", "chain/finish": "pending"}
    after = look()
    assert {role.state for role in after.roles} == {"completed"} and after.step is None
    assert run_view.callouts(during) == run_view.callouts(after) == []


async def test_a_lost_worker_names_the_role_it_was_running(tmp_path):
    clock = FakeClock()
    world = build(tmp_path, clock)

    def die():
        raise InjectedCrash

    hooks[:] = [die]
    run_id = RunId("lost")
    with pytest.raises(InjectedCrash):
        await world[0]._start_direct(chain(), {"seed": 1}, run_id=run_id)
    alive = run_view.observe(*world, run_id, now=clock.now())
    assert (alive.liveness, run_view.callouts(alive)) == ("live", [])
    clock.advance(3725)
    lost = run_view.observe(*world, run_id, now=clock.now())
    (item,) = run_view.callouts(lost)
    assert (item["stalled_role"], item["state"], item["next_step"]) == (
        "chain/work", "interrupted", "resume_original")
    assert item["since"].endswith("(1 h 2 min)") and "command" not in item


async def test_a_policy_limit_offers_no_false_recovery(tmp_path):
    clock = FakeClock()
    world = build(tmp_path, clock)
    system = world[0]
    component = register_loop_component(system)
    inner = loop_graph(component, max_iterations=2)
    loop = inner.nodes[0].body
    assert isinstance(loop, Loop)
    definition, _ = atomic("view/sink", (STATE,), (LAST,), finish_impl)
    system._promote_initial(
        component="view/sink", version=system._register(definition, finish_impl))
    graph = Graph(
        name="limit",
        nodes=(GraphNode(id="counter", body=loop),
               GraphNode(id="sink", body=Ref(component="view/sink"))),
        connections=(Connection(src="counter", dst="sink"),),
        inputs=inner.inputs, outputs=(LAST,),
    )
    assert SEED in inner.inputs
    run_id = RunId("limit")
    result = await system._start_direct(graph, {"seed": {"count": 0}, "limit": 9}, run_id=run_id)
    assert result.status is RunStatus.PARKED
    view = run_view.observe(*world, run_id, now=clock.now())
    (item,) = run_view.callouts(view)
    assert (item["stalled_role"], item["state"], item["reason"], item["next_step"]) == (
        "limit/counter", "stopped", "policy_exhausted", "no_recorded_action")
    roles = by_path(view)
    assert roles["limit/counter/body/$body"].state == "completed"
    assert roles["limit/sink"].blocked_by == ("limit/counter",)
    assert set(view.edges) == {("limit/counter", "limit/counter/body/$body"),
                               ("limit/counter", "limit/sink")}


async def test_exact_paths_keep_names_and_iterations_apart(tmp_path):
    clock = FakeClock()
    world = build(tmp_path, clock)
    system = world[0]

    def fail():
        raise RuntimeError

    # A plain node may end like an iteration, beside a node with the shorter name.
    hooks[:] = [lambda: None, fail]
    work, finish = chain().nodes
    named = chain().model_copy(update={
        "name": crew.ROOT_NAME,
        "nodes": (work, work.model_copy(update={"id": "work[0]"}), finish),
        "connections": (Connection(src="work", dst="finish"),),
    })
    await system._start_direct(named, {"seed": 1}, run_id=RunId("run-" + "0" * 32))
    view = run_view.observe(*world, RunId("run-" + "0" * 32), now=clock.now())
    roles = by_path(view)
    assert roles[f"{crew.ROOT_NAME}/work"].state == "completed"
    assert roles[f"{crew.ROOT_NAME}/work[0]"].state == "failed"
    assert view.recipe is None  # The name alone does not make this the crew recipe.

    # One member fails in the second iteration. The other completed only the first.
    hooks[:] = [lambda: None, fail]
    for name, inputs, outputs, impl in (
        ("view/first", (STATE,), (STATE, CONTINUE), first_impl),
        ("view/second", (STATE,), (LAST,), finish_impl),
    ):
        definition, _ = atomic(name, inputs, outputs, impl)
        system._promote_initial(component=name, version=system._register(definition, impl))
    body = Graph(
        name="body", inputs=(STATE,), outputs=(STATE, CONTINUE, LAST),
        nodes=(GraphNode(id="first", body=Ref(component="view/first")),
               GraphNode(id="second", body=Ref(component="view/second"))),
        connections=(),
    )
    graph = Graph(
        name="loop", inputs=(STATE,), outputs=(LAST,),
        nodes=(GraphNode(id="repeat", body=Loop(
            body=body, feedback={"state": "state"}, continue_from="continue",
            max_iterations=3)),),
    )
    run_id = RunId("skipped")
    result = await system._start_direct(graph, {"state": 1}, run_id=run_id)
    assert result.status is RunStatus.FAILED
    view = run_view.observe(*world, run_id, now=clock.now())
    roles = by_path(view)
    assert roles["loop/repeat/body/first"].state == "failed"
    assert roles["loop/repeat/body/second"].state == "skipped"
    assert roles["loop/repeat"].blocked_by == ("loop/repeat/body/first",)
    assert [item["stalled_role"] for item in run_view.callouts(view)] == [
        "loop/repeat/body/first"]


async def test_a_simulated_run_says_so(tmp_path, monkeypatch):
    world = build(tmp_path)
    run_id = RunId("simulated")
    hooks[:] = [lambda: None]
    await world[0]._start_direct(chain(), {"seed": 1}, run_id=run_id)
    summary = world[1].runs_status(run_view.OPERATOR, run_id)
    origin = RunOrigin(kind="counterfactual", actor_id="local:operator", command_id="command",
                       effects="simulated")
    assert run_view.observe(*world, run_id, now=datetime.now(UTC)).effects == "unrecorded"
    monkeypatch.setattr(world[1], "runs_status",
                        lambda *_: summary.model_copy(update={"origin": origin}))
    view = run_view.observe(*world, run_id, now=datetime.now(UTC))
    assert 'effects: "simulated"' in run_view.render_text(view)
    assert "Effects: simulated" in run_view.render_canvas(view, None)


async def test_one_snapshot_and_an_incomplete_one(tmp_path, monkeypatch):
    clock = FakeClock()
    world = build(tmp_path, clock)
    run_id = RunId("snapshot")

    def fail():
        raise RuntimeError

    hooks[:] = [fail, lambda: None]
    await world[0]._start_direct(chain(), {"seed": 1}, run_id=run_id)
    before = run_view.observe(*world, run_id, now=clock.now())
    read = batch.events_for
    other = build(tmp_path, clock)

    def advance_then_read(control, target):
        # Another connection finishes the run between the status read and the event read.
        thread = threading.Thread(target=lambda: asyncio.run(other[0]._resume_direct(run_id)))
        thread.start()
        thread.join()
        assert other[0].run_state(run_id).status is RunStatus.SUCCEEDED
        return read(control, target)

    with monkeypatch.context() as patch:
        patch.setattr(batch, "events_for", advance_then_read)
        assert run_view.observe(*world, run_id, now=clock.now()) == before
    assert run_view.observe(*world, run_id, now=clock.now()).step is None

    def truncated(control, target):
        events, through, _ = read(control, target)
        return events[:2], through, True

    monkeypatch.setattr(batch, "events_for", truncated)
    partial = run_view.observe(*world, run_id, now=clock.now())
    assert {role.state for role in partial.roles} == {"unknown"}
    (item,) = run_view.callouts(partial)
    assert item["next_step"] == "refresh_observation" and "stalled_role" not in item


def test_untrusted_names_cannot_add_a_line_or_a_tag():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    name = "root/<script>alert(1)</script>\n\x1b[31m\u202eend"
    role = run_view.Role(name, name, "waiting", now - timedelta(seconds=5), "awaiting_advisor",
                         Digest("sha256:" + "0" * 64), step="answer_request")
    view = run_view.RunView(RunId("run-1"), RunStatus.PARKED, "not_applicable", now, 1, False,
                            now, "answer_request", (role,), ())
    plain = replace(view, roles=(replace(role, path="root/plain", component="plain"),))
    for hostile, honest in (
        (run_view.render_text(view), run_view.render_text(plain)),
        (run_view.render_canvas(view, 5), run_view.render_canvas(plain, 5)),
    ):
        assert hostile.count("\n") == honest.count("\n")
        assert not {"\x1b", "\u202e"} & set(hostile)
    assert "<script" not in run_view.render_canvas(view, 5)
    # A printed command needs a run that the recipe's reader accepted, with a safe identifier.
    known = replace(role, path=f"{crew.ROOT_NAME}/first/review")
    accepted = replace(view, run_id=RunId("run-" + "0" * 32), recipe=crew.ROOT_NAME)
    assert run_view._command(accepted, known)
    assert run_view._command(replace(accepted, recipe=None), known) is None
    assert run_view._command(replace(accepted, run_id=RunId("run-1; reboot")), known) is None
