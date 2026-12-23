"""Measure durable change-review latency of `examples/change_review_batch.py`.

`bench` times fresh-process CLI steps against one state directory: a submit
of N changed files, K replies, then status. Each repeat builds its own source
repository and state. `--history H` first runs H unmeasured one-file batches
(submit plus one reply) in the same state, so the measured batch meets a
journal that already holds H runs. `--history-files N` gives each history
batch N files and `--history-replies K` answers K of them (0 leaves it open).

`profile` runs the same setup in subprocesses, then runs ONE reply in-process
under cProfile and reports wall time, selected functions, the events that
reply appended, journal row counts and the top 25 functions by cumulative time.

    python scripts/ops/change_review_latency.py bench --files 2 --replies 1 \
        --repeats 3 --history 2 --out latency.json
    python scripts/ops/change_review_latency.py profile --files 2 \
        --reply-index 0 --history 1

Children run from the repository root containing this script, with that root
and its `src` directory on PYTHONPATH. Both subcommands refuse to measure when
`constructicon` or `examples.change_review_batch` imports from elsewhere, such
as an editable install of another checkout. `profile` requires the same
PYTHONPATH in its own process.

Profiled seconds are not wall time. Cumulative times of nested functions
overlap, and cProfile overhead inflates them, so their sum exceeds the wall
time of the profiled reply.
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import os
import pstats
import shutil
import sqlite3
import stat
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHONPATH = os.pathsep.join([str(ROOT), str(ROOT / "src")])
MODULES = ("constructicon", "examples.change_review_batch")
SOURCES = (ROOT / "src" / "constructicon" / "__init__.py",
           ROOT / "examples" / "change_review_batch.py")
SETUP_SECONDS = 60.0
STEP_SECONDS = [600.0]  # one review command; --step-timeout replaces it
JOURNAL_TABLES = ("runs", "events", "attestations", "commands")
TARGETS = (
    "_validated_run_world_uncached", "_prove_run_world", "validated_creator_identity",
    "_validate_attestation_creator_worlds", "run_facts_for_id", "canonical_json", "append_event",
)
IMPORT_PROBE = (
    "import importlib, json\n"
    f"print(json.dumps([importlib.import_module(m).__file__ for m in {MODULES!r}]))\n"
)


def fail(message: str) -> None:
    sys.exit(f"change_review_latency: {message}")


def child_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.pop("PYTHONHOME", None)
    env["PYTHONPATH"] = PYTHONPATH
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def outside_root(files: list[str]) -> list[str]:
    """Imports that are not this checkout's own source files."""
    return [f for f, want in zip(files, SOURCES, strict=True) if Path(f).resolve() != want]


def run(step: str, cmd: list[str], cwd: Path, env: dict[str, str],
        seconds: float) -> subprocess.CompletedProcess:
    """A bounded child, so an outer deadline never preempts cleanup."""
    try:
        return subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8",
                              timeout=seconds, check=False)
    except subprocess.TimeoutExpired:
        fail(f"{step} exceeded {seconds:g} seconds")


def assert_child_imports() -> None:
    p = run("import probe", [sys.executable, "-B", "-c", IMPORT_PROBE], ROOT, child_env(),
            SETUP_SECONDS)
    if p.returncode != 0:
        fail(f"import_probe_failed: {p.stderr.strip()}")
    stray = outside_root(json.loads(p.stdout))
    if stray:
        fail(f"child_imports_outside_root: {stray} not under {ROOT}")


def assert_self_imports() -> None:
    import importlib

    try:
        stray = outside_root([importlib.import_module(m).__file__ for m in MODULES])
    except ImportError as exc:
        fail(f"in_process_import_failed: {exc}; run with PYTHONPATH={PYTHONPATH}")
    if stray:
        fail(f"in_process_imports_outside_root: {stray}; run with PYTHONPATH={PYTHONPATH}")


def git(repo: Path, *args: str) -> str:
    env = child_env()
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    p = run(f"git {args[0]}", ["git", *args], repo, env, SETUP_SECONDS)
    if p.returncode != 0:
        fail(f"git {args[0]} failed: {p.stderr.strip()}")
    return p.stdout.strip()


def revision() -> str:
    """The measured commit, marked when the working tree differs from it."""
    dirty = git(ROOT, "status", "--porcelain")
    return git(ROOT, "rev-parse", "HEAD") + ("+dirty" if dirty else "")


def source(seed: int, version: int) -> bytes:
    lines = [f'"""Module {seed} version {version}."""', ""]
    for f in range(4):
        lines += [f"def func_{seed}_{f}(value):",
                  f"    total = value * {seed + 1} + {f + version * 7}",
                  f"    return total - {version}", ""]
    return "\n".join(lines).encode("ascii")


def make_repo(repo: Path, names: list[str], seed: int) -> tuple[str, str]:
    """A two-commit repository changing every named file; return both commits."""
    repo.mkdir(parents=True)
    git(repo, "init", "--quiet")
    commits = []
    for version in (0, 1):
        for i, name in enumerate(names):
            (repo / name).write_bytes(source(seed + i, version))
        git(repo, "add", "--", *names)
        git(repo, "-c", "user.name=Bench", "-c", "user.email=bench@example.invalid",
            "commit", "--quiet", "-m", f"v{version}")
        commits.append(git(repo, "rev-parse", "HEAD"))
    return commits[0], commits[1]


def run_cli(step: str, state: Path, *args: str) -> tuple[float, dict]:
    cmd = [sys.executable, "-B", "-m", "examples.change_review_batch", "--state", str(state), *args]
    t0 = time.perf_counter()
    p = run(step, cmd, ROOT, child_env(), STEP_SECONDS[0])
    secs = time.perf_counter() - t0
    if p.returncode != 0:
        fail(f"{step} exited {p.returncode}\nstdout={p.stdout[-2000:]}\nstderr={p.stderr[-4000:]}")
    try:
        return secs, json.loads(p.stdout)
    except json.JSONDecodeError:
        fail(f"{step} printed no JSON: {p.stdout[-2000:]}")


def submit_args(repo: Path, before: str, after: str, names: list[str], key: str) -> list[str]:
    args = ["submit", "--repository", str(repo), "--before-commit", before, "--after-commit", after]
    for name in names:
        args += ["--path", name]
    return [*args, "--key", key]


def reply_args(run_id: str, file_id: str, k: int, key: str) -> list[str]:
    return ["reply", "--run-id", run_id, "--file-id", file_id,
            "--advice", f"Bench advice {k}.", "--key", key]


def answered(response: dict) -> int:
    return sum(1 for f in response["files"] if f.get("advice") is not None)


def submitted(step: str, response: dict, files: int) -> tuple[str, list[str]]:
    ids = [f["file_id"] for f in response["files"]]
    if len(ids) != files:
        fail(f"{step} returned {len(ids)} files, expected {files}")
    return response["run_id"], ids


def run_history(work: Path, state: Path, history: int, files: int = 1,
                replies: int = 1) -> tuple[list[str], int]:
    """H unmeasured batches of `files` files, each with its own files, content
    and keys, and `replies` replies each; return the runs and answers seen."""
    run_ids, seen = [], 0
    for h in range(history):
        names = [f"hist_{h}.py"] if files == 1 else [f"hist_{h}_{i}.py" for i in range(files)]
        repo = work / f"history-{h}"
        before, after = make_repo(repo, names, 1000 + h * files)
        _, sub = run_cli(f"history {h} submit", state,
                         *submit_args(repo, before, after, names, f"hist-{h}-submit"))
        run_id, ids = submitted(f"history {h} submit", sub, files)
        if run_id in run_ids:
            fail(f"history {h} submit reused run {run_id}")
        for k in range(replies):
            _, resp = run_cli(f"history {h} reply{k + 1}", state,
                              *reply_args(run_id, ids[k], k,
                                          f"hist-{h}-reply" + (f"-{k}" if k else "")))
            if answered(resp) != k + 1:
                fail(f"history {h} reply{k + 1} left {answered(resp)} answered, expected {k + 1}")
        seen += replies
        run_ids.append(run_id)
    return run_ids, seen


def prepare(
    work: Path, files: int, history: int, history_files: int = 1, history_replies: int = 1,
) -> tuple[Path, Path, str, str, list[str], list[str], int]:
    state = work / "state"
    history_runs, history_answered = run_history(work, state, history, history_files,
                                                 history_replies)
    names = [f"mod_{i}.py" for i in range(files)]
    repo = work / "source"
    before, after = make_repo(repo, names, 0)
    return state, repo, before, after, names, history_runs, history_answered


def journal_facts(state: Path) -> dict[str, int]:
    db = (state / "review.db").resolve()
    con = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
    try:
        present = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in JOURNAL_TABLES if t in present}
    finally:
        con.close()


def remove(path: Path) -> None:
    """Remove a work directory; git marks its objects read-only on Windows."""
    def writable(func, target, _exc) -> None:
        os.chmod(target, stat.S_IWRITE)
        func(target)

    shutil.rmtree(path, onerror=writable)


def work_dir(arg: str | None) -> Path:
    if arg is None:
        return Path(tempfile.mkdtemp(prefix="change-review-latency-"))
    path = Path(arg).resolve()
    path.mkdir(parents=True, exist_ok=False)
    return path


def bench(a: argparse.Namespace) -> int:
    if not 0 <= a.replies <= a.files:
        fail("need 0 <= --replies <= --files")
    if a.out:
        if Path(a.out).is_dir():
            fail("--out names a folder, not a file")
        # --work is created below and, without --keep, removed before the report is written.
        if a.work and Path(a.out).parent.resolve() == Path(a.work).resolve():
            if not a.keep:
                fail("--out inside --work needs --keep")
        elif not Path(a.out).parent.is_dir():
            fail("--out needs an existing folder")
    assert_child_imports()
    head = revision()
    runs = []
    base = work_dir(a.work)
    try:
        for r in range(a.repeats):
            state, repo, before, after, names, history_runs, history_answered = prepare(
                base / f"repeat-{r}", a.files, a.history, a.history_files, a.history_replies)
            steps = []
            secs, sub = run_cli("submit", state,
                                *submit_args(repo, before, after, names, "bench-submit"))
            run_id, ids = submitted("submit", sub, a.files)
            if run_id in history_runs:
                fail(f"submit reused history run {run_id}")
            steps.append({"step": "submit", "seconds": secs})
            for k in range(a.replies):
                secs, resp = run_cli(f"reply{k + 1}", state,
                                     *reply_args(run_id, ids[k], k, f"bench-reply-{k}"))
                steps.append({"step": f"reply{k + 1}", "seconds": secs, "answered": answered(resp)})
            secs, st = run_cli("status", state, "status", "--run-id", run_id)
            if answered(st) != a.replies:
                fail(f"status shows {answered(st)} replies, expected {a.replies}")
            steps.append({"step": "status", "seconds": secs, "answered": answered(st),
                          "run_status": st["result"]["status"]})
            runs.append({"repeat": r, "steps": steps, "journal": journal_facts(state),
                         "history_answered": history_answered})
    finally:
        if not a.keep:
            remove(base)
    print(f"{'files':>5} {'hist':>4} {'step':<8} {'min':>8} {'median':>8} {'max':>8}")
    for i, s in enumerate(runs[0]["steps"]):
        xs = [run["steps"][i]["seconds"] for run in runs]
        print(f"{a.files:>5} {a.history:>4} {s['step']:<8} "
              f"{min(xs):8.2f} {statistics.median(xs):8.2f} {max(xs):8.2f}")
    print("journal:", json.dumps(runs[-1]["journal"]))
    if a.out:
        Path(a.out).write_text(json.dumps({
            "arguments": {"files": a.files, "replies": a.replies, "repeats": a.repeats,
                          "history": a.history, "history_files": a.history_files,
                          "history_replies": a.history_replies},
            "head": head, "runs": runs,
        }, indent=1), encoding="utf-8")
    return 0


def events(db: Path) -> set[tuple]:
    con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return set(con.execute("SELECT run_id, seq FROM events").fetchall())
    finally:
        con.close()


def profile(a: argparse.Namespace) -> int:
    if not 0 <= a.reply_index < a.files:
        fail("need 0 <= --reply-index < --files")
    assert_child_imports()
    assert_self_imports()
    import examples.change_review_batch as batch

    head = revision()
    base = work_dir(a.work)
    try:
        state, repo, before, after, names, _, _ = prepare(
            base, a.files, a.history, a.history_files, a.history_replies)
        _, sub = run_cli("submit", state, *submit_args(repo, before, after, names, "bench-submit"))
        run_id, ids = submitted("submit", sub, a.files)
        for k in range(a.reply_index):
            run_cli(f"prior reply {k}", state, *reply_args(run_id, ids[k], k, f"bench-reply-{k}"))
        db = state / "review.db"
        seen = events(db)
        argv = ["--state", str(state),
                *reply_args(run_id, ids[a.reply_index], a.reply_index,
                            f"bench-reply-{a.reply_index}")]
        # The CLI writes to sys.stdout.buffer; a plain StringIO has none.
        buf = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        prof = cProfile.Profile()
        cwd = Path.cwd()
        os.chdir(ROOT)
        t0 = time.perf_counter()
        try:
            with redirect_stdout(buf):
                prof.enable()
                try:
                    code = batch.main(argv)
                finally:
                    prof.disable()
        finally:
            wall = time.perf_counter() - t0
            os.chdir(cwd)
        buf.flush()
        out = buf.buffer.getvalue().decode("utf-8")
        if code != 0:
            fail(f"profiled reply returned {code}: {out[-2000:]}")
        resp = json.loads(out)
        appended = len(events(db) - seen)
        if answered(resp) != a.reply_index + 1 or not appended:
            fail(f"profiled reply left {answered(resp)} answers and {appended} new events")
        facts = journal_facts(state)
    finally:
        remove(base)

    stats = pstats.Stats(prof)
    lines = [
        f"files={a.files} reply_index={a.reply_index} history={a.history} "
        f"history_files={a.history_files} history_replies={a.history_replies} head={head}",
        f"wall_seconds={wall:.3f} answered_after={answered(resp)} events_appended={appended}",
        f"journal={json.dumps(facts)}",
        "",
        f"{'function':36} {'calls':>8} {'own_s':>8} {'cum_s':>8}",
    ]
    for name in TARGETS:
        calls = own = cum = 0.0
        for (_file, _line, fn), (_cc, n, tt, ct, _callers) in stats.stats.items():
            if fn == name:
                calls += n
                own += tt
                cum += ct
        lines.append(f"{name:36} {int(calls):>8} {own:8.3f} {cum:8.3f}")
    text = io.StringIO()
    pstats.Stats(prof, stream=text).sort_stats("cumulative").print_stats(25)
    top = text.getvalue()
    for prefix in (str(ROOT / "src") + os.sep, str(ROOT) + os.sep):
        top = top.replace(prefix, "")
    lines += ["", "top 25 by cumulative time:", top]
    report = "\n".join(lines)
    print(report)
    if a.out_dir:
        out_dir = Path(a.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        name = (f"profile-n{a.files}-i{a.reply_index}-h{a.history}"
                f"-hf{a.history_files}-hr{a.history_replies}.txt")
        (out_dir / name).write_text(report, encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("bench")
    b.add_argument("--files", type=int, required=True)
    b.add_argument("--replies", type=int, required=True)
    b.add_argument("--repeats", type=int, default=1)
    b.add_argument("--history", type=int, default=0)
    b.add_argument("--out")
    b.add_argument("--work")
    b.add_argument("--keep", action="store_true")
    p = sub.add_parser("profile")
    p.add_argument("--files", type=int, required=True)
    p.add_argument("--reply-index", type=int, required=True)
    p.add_argument("--history", type=int, default=0)
    p.add_argument("--out-dir")
    p.add_argument("--work")
    for parser in (b, p):
        parser.add_argument("--step-timeout", type=float, default=STEP_SECONDS[0],
                            help="seconds allowed for each review command, at most one day")
        parser.add_argument("--history-files", type=int, default=1,
                            help="files in each history batch")
        parser.add_argument("--history-replies", type=int, default=1,
                            help="replies to each history batch, 0 <= K <= --history-files")
    a = ap.parse_args(argv)
    if (a.history < 0 or a.files < 1 or getattr(a, "repeats", 1) < 1
            or not 0 < a.step_timeout <= 86400):
        fail("need --files >= 1, --history >= 0, --repeats >= 1, 0 < --step-timeout <= 86400")
    if a.history_files < 1 or not 0 <= a.history_replies <= a.history_files:
        fail("need --history-files >= 1 and 0 <= --history-replies <= --history-files")
    STEP_SECONDS[0] = a.step_timeout
    return bench(a) if a.command == "bench" else profile(a)


if __name__ == "__main__":
    raise SystemExit(main())
