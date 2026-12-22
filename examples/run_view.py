"""Watch one retained run and name its stalled role in the terminal and on a canvas.

Both views render the same read-only observation. The page is rewritten on every
tick. The terminal prints again when the run changes. Watching starts no worker.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from constructicon.api import Constructicon
from constructicon.api.control import ControlPlane
from constructicon.core.address import RunId, ScopePath
from constructicon.core.control import ControlCode, ControlRejected
from constructicon.core.identity import Digest
from constructicon.core.manifest import SELF_BINDING, ExecutionManifest
from constructicon.core.ports import GraphInputAddress, NodePortAddress, PortAddress
from constructicon.core.run import DependencyReport, InvocationStatus, ParkedUnit, RunStatus
from examples import change_review_batch as batch
from examples import change_review_crew as crew
from examples.change_review import OPERATOR, checked
from examples.change_review_batch_text import _json
from examples.change_review_html import _HEAD, _STYLE, ACTIONS, visible
from examples.change_review_report import next_step

STEPS = {
    **ACTIONS,
    "no_recorded_action": "Inspect the limit. No recorded action resumes this role.",
}
FINAL = {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED}
TITLE = "<title>Run view"
Edge = tuple[str, str]


@dataclass(frozen=True)
class Role:
    """One component or loop, with the step it needs when it is stalled."""

    path: str
    component: str | None
    state: str
    since: datetime | None = None
    reason: str | None = None
    request: Digest | None = None
    blocked_by: tuple[str, ...] = ()
    step: str | None = None


@dataclass(frozen=True)
class RunView:
    run_id: RunId
    status: RunStatus
    liveness: str
    observed_at: datetime
    through_event_seq: int
    partial: bool
    since: datetime
    step: str | None
    roles: tuple[Role, ...]
    edges: tuple[Edge, ...]
    effects: str = "unrecorded"
    recipe: str | None = None


def _step(status: RunStatus, *, live: bool, partial: bool = False,
          answered: bool, waiting: bool) -> str | None:
    step = next_step(status, live=live, partial=partial, answered=answered, waiting=waiting)
    return "no_recorded_action" if step is None and status is RunStatus.PARKED else step


def _edges(manifest: ExecutionManifest, paths: set[str]) -> tuple[Edge, ...]:
    """Sealed data flow between roles. A loop stands for its own body inputs."""
    bodies = {loop.body_scope: loop.scope.render() for loop in manifest.resolved_loops}

    def role(address: PortAddress) -> str | None:
        if isinstance(address, NodePortAddress):
            path = address.scope.child(address.node).render()
            return path if path in paths else None
        return bodies.get(address.scope) if isinstance(address, GraphInputAddress) else None

    found: dict[Edge, None] = {}
    entries = [binding for loop in manifest.resolved_loops for binding in loop.initial_bindings]
    for binding in (*manifest.resolved_connections, *entries):
        for source in binding.sources:
            ends = role(source), role(binding.destination)
            if ends[0] and ends[1] and ends[0] != ends[1]:
                found[ends[0], ends[1]] = None
    return tuple(found)


def _recipe(system: Constructicon, control: ControlPlane, run_id: RunId, name: str) -> str | None:
    """Name a recipe only when its own reader accepts the run. A graph can copy a name."""
    readers = {batch.ROOT_NAME: batch.retained_batch, crew.ROOT_NAME: crew._retained}
    if name not in readers:
        return None
    try:
        readers[name](system, control, run_id)
    except ValueError:
        return None
    return name


def observe(
    system: Constructicon, control: ControlPlane, journal: batch._BatchJournal, run_id: RunId,
    *, now: datetime,
) -> RunView:
    """Read status, sealed graph, events and stored replies at one journal snapshot."""
    with journal.observation():
        summary = checked(control.runs_status(OPERATOR, run_id))
        manifest = system.manifest_for_run(run_id)
        events, through, partial = batch.events_for(control, run_id)
        recipe = _recipe(system, control, run_id, manifest.source_graph.name)
        recorded = batch.current_events(events)
        loops = {loop.scope: loop.member_order for loop in manifest.resolved_loops}
        members = {member for order in loops.values() for member in order}
        atomic = [b.scope for b in manifest.capability_bindings if b.binding == SELF_BINDING]
        current = {}
        for scope in (*atomic, *loops):
            path = scope.render()
            # A loop member's path carries one iteration. A plain name may end the same way.
            pattern = re.escape(path) + (r"\[\d+\]" if scope in members else "")
            found = [event for key, event in recorded.items() if re.fullmatch(pattern, key)]
            if found:
                current[path] = max(found, key=lambda event: event.seq)
        parked = {
            path: ParkedUnit.model_validate(event.payload) for path, event in current.items()
            if event.kind in {"NodeParked", "LoopParked", "LoopPolicyExhausted",
                              "LoopPolicyReobserved"}
        }
        requests = [unit.waiting_on for unit in parked.values() if unit.waiting_on is not None]
        replied = {}
        for request, reply in journal.answered_requests(requests).items():
            message = control.channels_message(OPERATOR, reply)
            replied[request] = None if isinstance(message, ControlRejected) else message.created_at
    # A resume parks an unanswered role again. Its wait began at the first park.
    asked: dict[str, datetime] = {}
    for event in events:
        if event.kind == "NodeParked" and event.payload is not None:
            asked.setdefault(str(event.payload["waiting_on"]), event.created_at)

    status, live = summary.status, summary.liveness == "live"
    components = {item.scope: item.component for item in manifest.resolved_components}

    def describe(scope: ScopePath) -> Role:
        path, component = scope.render(), components.get(scope)
        if partial:
            return Role(path, component, "unknown")
        event, unit = current.get(path), parked.get(path)
        state, since = "pending", event.created_at if event else None
        reason: str | None = None
        request: Digest | None = None
        blocked_by: tuple[str, ...] = ()
        if event is None:
            # The journal has no loop start event, so a loop takes its members' progress.
            seen = [m.render() for m in loops.get(scope, ()) if m.render() in current]
            blocked_by = tuple(m for m in seen if current[m].kind == "NodeFailed")
            if seen:
                state = "blocked" if blocked_by else "running" if live else "stopped"
        elif event.kind in batch.COMPLETED_EVENTS:
            state = "completed"
        elif event.kind == "NodeSkipped":
            state = "skipped"
        elif event.kind in {"NodeFailed", "LoopFailed"}:
            state = "failed"
        elif event.kind == "NodeStarted":
            state = ("stopped" if status is not RunStatus.RUNNING else
                     "running" if live else "interrupted")
        elif event.kind in {"NodeBlocked", "LoopBlocked"}:
            state = "blocked"
            blocked_by = tuple(
                p.path.scope.render()
                for p in DependencyReport.model_validate(event.payload).producers
                if p.status is not InvocationStatus.COMPLETED
            )
        elif unit is not None and unit.path.scope != scope:
            state, blocked_by = "blocked", (unit.path.scope.render(),)
        elif unit is not None:
            state, reason, request = "stopped", unit.reason, unit.waiting_on
            if request is not None and status not in FINAL:
                state = "reply_recorded" if request in replied else "waiting"
                since = replied.get(request) or asked.get(str(request), since)
        step = None
        if (state in {"waiting", "reply_recorded", "interrupted"}
                or (state, status) in {("failed", RunStatus.FAILED),
                                       ("stopped", RunStatus.PARKED)}):
            step = _step(status, live=live, answered=state == "reply_recorded",
                         waiting=state == "waiting")
        return Role(path, component, state, since, reason, request, blocked_by, step)

    roles = tuple(describe(scope) for scope in (*atomic, *loops))
    states = {role.state for role in roles}
    step = _step(status, live=live, partial=partial, answered="reply_recorded" in states,
                 waiting="waiting" in states)
    return RunView(
        run_id, status, summary.liveness, now, through, partial,
        events[-1].created_at if events else summary.created_at, step, roles,
        _edges(manifest, {role.path for role in roles}),
        summary.origin.effects if summary.origin else "unrecorded", recipe,
    )


def _command(view: RunView, role: Role) -> str | None:
    """The existing command that answers this role, when its recipe is known."""
    # A run started outside the control plane can have an identifier a shell would act on.
    if role.step != "answer_request" or not re.fullmatch(r"run-[0-9a-f]{32}", view.run_id):
        return None
    member = role.path.split("/")[1]
    if view.recipe == crew.ROOT_NAME:
        return (f"python -m examples.change_review_report --state STATE crew-reply "
                f"--run-id {view.run_id} --request-id {role.request} --advice ADVICE --key KEY")
    if view.recipe == batch.ROOT_NAME:
        return (f"python -m examples.change_review_batch --state STATE reply "
                f"--run-id {view.run_id} --file-id {member} --advice ADVICE --key KEY")
    return None


def _when(view: RunView, since: datetime | None) -> str | None:
    if since is None:
        return None
    seconds = max(0, int((view.observed_at - since).total_seconds()))
    hours, minutes = seconds // 3600, seconds // 60 % 60
    age = (f"{hours} h {minutes} min" if hours else
           f"{minutes} min {seconds % 60} s" if minutes else f"{seconds} s")
    return f"{since.isoformat(timespec='seconds')} ({age})"


def callouts(view: RunView) -> list[dict[str, str]]:
    """What each stalled role waits for and what to do. Both views print exactly this."""
    found: list[Mapping[str, str | None]] = [
        {
            "stalled_role": role.path, "state": role.state, "reason": role.reason,
            "request": str(role.request) if role.request else None,
            "since": _when(view, role.since), "next_step": role.step, "do": STEPS[role.step],
            "command": _command(view, role),
        }
        for role in sorted(view.roles, key=lambda role: role.step != view.step) if role.step
    ]
    if not found and view.step:
        found = [{"run": view.status.value, "since": _when(view, view.since),
                  "next_step": view.step, "do": STEPS[view.step]}]
    return [{name: value for name, value in item.items() if value} for item in found]


def render_text(view: RunView) -> str:
    """Quote every value, so a name can never add a line or a terminal control."""
    lines = ["Run view"]
    for name, value in (
        ("run_id", view.run_id), ("status", view.status.value), ("liveness", view.liveness),
        ("effects", view.effects),
        ("observed_at", view.observed_at.isoformat(timespec="seconds")),
        ("through_event_seq", view.through_event_seq), ("partial", view.partial),
        ("next_step", view.step),
    ):
        lines.append(f"{name}: {_json(value)}")
    for item in callouts(view):
        lines.append("")
        lines.extend(f"{name}: {_json(value)}" for name, value in item.items())
    lines += ["", "roles:"]
    for role in view.roles:
        blocked = f" blocked_by {_json(role.blocked_by)}" if role.blocked_by else ""
        lines.append(f"  {role.state}: {_json(role.path)}{blocked}")
    return "\n".join(lines) + "\n"


_CANVAS_STYLE = """
.next dl{display:grid;grid-template-columns:max-content 1fr;gap:.2rem 1.2rem;margin:.6rem 0}
.next dd{margin:0;overflow-wrap:anywhere;font-family:monospace}.next dt{color:#4b6666}
.graph{width:100%;height:auto;margin:0}.graph text{font:13px system-ui,sans-serif;fill:#192e31}
.graph .name{font-weight:700}.graph .dim{fill:#4b6666;font-size:11px}
.graph rect{fill:#fff;stroke:#8fa3a0;stroke-width:1.5}
.graph .blocked rect,.graph .pending rect,.graph .unknown rect{stroke-dasharray:5 4}
.graph .completed rect{fill:#e6f5ee;stroke:#09684e}.graph .running rect{stroke:#2550a0}
.graph .stalled rect{fill:#ffe5c5;stroke:#dd6419;stroke-width:3}
.graph path{fill:none;stroke:#8fa3a0;stroke-width:1.5}.graph marker path{fill:#8fa3a0}
"""
_WIDTH, _HEIGHT, _GAP_X, _GAP_Y = 250, 78, 60, 16


def _short(path: str) -> str:
    name = path.partition("/")[2] or path
    return name if len(name) <= 30 else f"{name[:14]}…{name[-15:]}"


def _graph(view: RunView) -> str:
    """Place each role one column after its latest source."""
    column = dict.fromkeys((role.path for role in view.roles), 0)
    for _ in view.roles:
        for source, target in view.edges:
            column[target] = min(max(column[target], column[source] + 1), len(column))
    rows: dict[int, int] = {}
    place = {}
    for path, x in column.items():
        place[path] = (8 + x * (_WIDTH + _GAP_X), 8 + rows.get(x, 0) * (_HEIGHT + _GAP_Y))
        rows[x] = rows.get(x, 0) + 1
    drawn = []
    for source, target in view.edges:
        (x1, y1), (x2, y2) = place[source], place[target]
        x1, y1, y2, bend = x1 + _WIDTH, y1 + _HEIGHT // 2, y2 + _HEIGHT // 2, _GAP_X // 2
        drawn.append(f'<path marker-end="url(#to)" '
                     f'd="M{x1} {y1}C{x1 + bend} {y1} {x2 - bend} {y2} {x2 - 10} {y2}"/>')
    for role in view.roles:
        x, y = place[role.path]
        detail = f"by {', '.join(map(_short, role.blocked_by))}" if role.blocked_by else (
            _when(view, role.since) or "")
        name = role.component or "loop"
        drawn.append(
            f'<g class="{role.state}{" stalled" if role.step else ""}">'
            f'<title>{visible(role.path)}</title>'
            f'<rect x="{x}" y="{y}" width="{_WIDTH}" height="{_HEIGHT}" rx="9"/>'
            f'<text class="name" x="{x + 12}" y="{y + 22}">{visible(_short(role.path))}</text>'
            f'<text class="dim" x="{x + 12}" y="{y + 38}">{visible(_short("/" + name))}</text>'
            f'<text x="{x + 12}" y="{y + 55}">{role.state.replace("_", " ")}</text>'
            f'<text class="dim" x="{x + 12}" y="{y + 70}">{visible(detail)}</text></g>'
        )
    width = max((x for x, _ in place.values()), default=0) + _WIDTH + 8
    height = max((y for _, y in place.values()), default=0) + _HEIGHT + 8
    return (f'<svg class="graph" viewBox="0 0 {width} {height}" role="img" '
            f'aria-label="Run graph"><defs><marker id="to" markerWidth="8" markerHeight="8" '
            f'refX="2" refY="4" orient="auto"><path d="M0 0L8 4L0 8z"/></marker></defs>'
            f'{"".join(drawn)}</svg>')


def render_canvas(view: RunView, interval: int | None) -> str:
    """The same callouts beside the sealed graph. A page cannot tell that its writer died."""
    observed = view.observed_at.isoformat(timespec="seconds")
    refresh = f'<meta http-equiv="refresh" content="{interval}">' if interval else ""
    age = (f"Rewritten every {interval} s. If this time is older than that, the watcher has "
           "stopped and this page is out of date." if interval else
           "The watcher has stopped. This page will not change.")
    panels = "".join(
        '<article class="next"><dl>' + "".join(
            f"<dt>{name.replace('_', ' ')}</dt><dd>{visible(value)}</dd>"
            for name, value in item.items()
        ) + "</dl></article>"
        for item in callouts(view)
    ) or "<article>Nothing is stalled.</article>"
    return f"""{_HEAD}{refresh}
{TITLE} · {view.status.value}</title><style>{_STYLE}{_CANVAS_STYLE}</style>
<header>Constructicon / Run view <span>event {view.through_event_seq}</span></header>
<main><section><div><small>Run</small><h1>{view.status.value}</h1>
<p><code>{escape(view.run_id)}</code></p>
<p>Liveness: {escape(view.liveness)} · Effects: {escape(view.effects)}</p></div>
<div><small>Observed</small><b>{observed}</b><p>{age}</p></div></section>
{panels}<article>{_graph(view)}</article></main>
<footer>Read only. This view starts no worker and changes no run.</footer></html>"""


def publish(canvas: Path, page: str) -> bool:
    """Replace our own page in one step, so a browser never reads half of it.

    Windows refuses to replace a file while another program reads it. Retry for
    a second, then report that the older page is still there.
    """
    handle, name = tempfile.mkstemp(prefix=".run-view-", dir=canvas.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(page)
        for _ in range(10):
            try:
                if canvas.exists() and TITLE.encode() not in canvas.read_bytes()[:1024]:
                    raise ValueError("canvas_is_another_file")
                os.replace(name, canvas)
                return True
            except PermissionError:
                time.sleep(0.1)
        print(json.dumps({"warning": "canvas_busy"}), file=sys.stderr, flush=True)
        return False
    finally:
        Path(name).unlink(missing_ok=True)


async def watch(args: argparse.Namespace) -> int:
    store, canvas, interval = args.state / "review.db", args.canvas, args.interval
    if not store.is_file():
        raise ValueError("review_store_missing")
    system, control, journal = batch.assemble_batch(store)
    shown = None
    try:
        while True:
            view = observe(system, control, journal, RunId(args.run_id), now=datetime.now(UTC))
            done = interval is None or view.status in FINAL
            published = publish(canvas, render_canvas(view, None if done else interval))
            # A stored reply changes a role without adding a run event. Ignore only the clock.
            if shown != (shown := replace(view, observed_at=view.since)):
                print(render_text(view), flush=True)
            if done:
                failed = view.step == "review_failure" or not published
                return 1 if failed else 2 if view.partial else 0
            try:
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                publish(canvas, render_canvas(view, None))
                raise
    finally:
        await control.shutdown()


def _interval(value: str) -> int:
    seconds = int(value)
    if not 1 <= seconds <= 3600:
        raise ValueError
    return seconds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--canvas", type=Path, required=True, help="local HTML page to replace")
    parser.add_argument("--interval", type=_interval, metavar="SECONDS",
                        help="keep watching; without it, observe once")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(watch(args))
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        # Exception text can hold local paths and retained content. Print only known reasons.
        reason = str(error)
        if ControlCode.RUN_UNKNOWN.value in reason:
            reason = "run_unknown"
        elif not re.fullmatch(r"(?:canvas|review|run)_[a-z_]{1,40}", reason):
            reason = "run_view_error"
        print(json.dumps({"error": reason}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
