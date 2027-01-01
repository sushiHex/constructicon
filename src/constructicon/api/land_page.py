"""``constructicon-land --page``: one page about all branches, for a person who has it open.

It shows the entries of ``--list``, and first what needs that person. A name, a subject and
what a test printed can be anybody's text here, so each goes through ``_text``.
"""

from __future__ import annotations

import os
import shlex
import signal
import sqlite3
import tempfile
import time
from base64 import b64encode
from collections import Counter
from datetime import datetime
from hashlib import sha256
from html import escape
from pathlib import Path
from typing import Any

from constructicon.api.land import (
    LOST,
    Entry,
    Repair,
    Unready,
    _crews,
    _entries,
    _fixed,
    _has,
    _lines,
    _long,
    _parts,
    _places,
    _plain,
    _repairs,
    _reported_cost,
)
from constructicon.core.errors import ConstructiconError
from constructicon.substrate.git.checkout import short_name

NEWEST = 8  # Of the branches that nobody tried. A repository can have hundreds.
_OURS = '<meta name="generator" content="constructicon-land">'
_STYLE = """
:root{color-scheme:light dark;--bg:light-dark(#f4f1ea,#11171d);--card:light-dark(#fff,#1b242d);
--ink:light-dark(#1c2733,#e8edf2);--soft:light-dark(#52606d,#a7b4c0)}*{box-sizing:border-box}
body{margin:auto;max-width:72rem;padding:1rem;background:var(--bg);color:var(--ink);
font:1rem/1.45 system-ui,sans-serif;overflow-wrap:anywhere}h1{line-height:1.15;margin:.3rem 0 1rem;
font-size:clamp(1.5rem,5vw,2.4rem)}h2{font-size:1.15rem;margin:2rem 0 .6rem}h3{font-size:1rem}
p{margin:.25rem 0}h3,ul{margin:0;padding:0;list-style:none}small,li p:last-of-type{font-size:.88rem;
color:var(--soft)}pre{font:.86rem/1.5 ui-monospace,monospace;margin:.5rem 0 0;padding:.5rem .7rem;
white-space:pre-wrap;background:var(--bg);border:1px solid var(--soft);border-radius:6px}
p+pre,pre+pre{user-select:all}#old{position:sticky;top:0;z-index:1;padding:1rem;color:#fff;
background:#8c1d18;font-weight:700}#old[hidden]{display:none}.old main{filter:grayscale(1)}
.lane,.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,17rem),1fr));
gap:1rem;align-items:start}.lane>div{border-top:4px solid var(--soft);padding-top:.6rem}
.lane>.end{border-top:9px double}.car{position:relative;margin:.7rem 0 1.8rem;border:2px solid;
padding:.5rem .8rem .7rem;border-radius:9px 9px 3px 3px;background:var(--card);
box-shadow:0 11px 0 -3px var(--bg),0 14px 0 -3px var(--soft)}.car::before,.car::after{content:"";
position:absolute;left:14px;bottom:-10px;width:16px;height:16px;border-radius:50%;
border:3px dashed;background:var(--card)}
.car::after{left:auto;right:14px}@keyframes turn{to{transform:rotate(1turn)}}
@media(prefers-reduced-motion:no-preference){:root:not(.old) .running::before,
:root:not(.old) .running::after{animation:turn 3s linear infinite}}.card{--as:var(--soft);
background:var(--card);border-left:6px solid var(--as);border-radius:8px;padding:.8rem 1rem}
.card h3+p{font-weight:700;color:var(--as)}.card h3+p::before{content:"\\2713  "}
.bad{--as:light-dark(#b3261e,#ff9d92)}.card.bad h3+p::before{content:"!  "}
.take{--as:light-dark(#17653a,#7fd6a2)}.card.wait h3+p::before{content:"\\2026  "}
.live{--as:light-dark(#8a4b00,#ffc36b)}.card.live h3+p::before{content:"\\25B6  "}
.new{--as:light-dark(#2f4f9e,#a9c1ff);border-left-style:dashed}.card.new h3+p::before{
content:"\\25CB  "}.done{padding:.4rem .8rem;font-size:.85rem}
"""
# A reload would take away what somebody has marked to copy, so it waits while the page is new.
_SCRIPT = """{
const root=document.documentElement,all=document.querySelector("details");let n=0;
try{all.open=sessionStorage.land==="open"}catch{}
const look=()=>{const late=Math.abs(Date.now()-root.dataset.read)>10000;
if(late){root.className="old";document.getElementById("old").hidden=false}
if(++n>3&&(late||getSelection().isCollapsed)){
try{sessionStorage.land=all.open?"open":""}catch{}location.reload()}};
look();setInterval(look,1000)}
"""
_ALLOWED = " ".join(f"{kind}-src 'sha256-{b64encode(sha256(text.encode()).digest()).decode()}';"
                    for kind, text in (("style", _STYLE), ("script", _SCRIPT)))
_LOOK = "repaired, not tested: look at it first"  # A crew changed more than the program.
_FAILS = "has a failing test, repair it"  # --fix wrote the test, and no repair landed.
# The first words of a state, and its class. What needs the person comes first.
_KINDS = {"refused": "bad", "nothing decided": "bad", "interrupted": "bad", _LOOK: "bad",
          _FAILS: "bad", "landed, wait": "take", "running": "live", "waiting": "wait",
          "not tried": "new", "": "done"}


def _text(value: str) -> str:
    return escape(_plain(value))


def _item(kind: str, name: str, *lines: str, todo: str = "") -> str:
    return (f'<li class="{kind}"><h3>{_text(name)}</h3>' + "".join(
        f"<p>{_text(line)}</p>" for line in lines if line) + f"<pre>{_text(todo)}</pre>"
        * bool(todo) + "</li>")


def _economics(done: list[Repair]) -> str:
    """Include unsuccessful work in the cost of each recorded landing."""
    landed = sum(run.landed for run in done)
    cost, known, calls = _reported_cost(done, landed)
    return (f"{landed} of {len(done)} recorded runs landed. "
            f"Crew-reported cost per landing including unsuccessful runs: {cost}. "
            f"{known} of {calls} recorded crew calls reported USD. "
            "Billing and manual interventions are not tracked.")


def _page(repo: Path, state: Path, known: dict[str, Any], ended: bool = False) -> str:
    read = datetime.now().astimezone()
    entries, takes, held, refs = _entries(repo, state, known)
    crews, lost = _crews(state)
    try:
        done = _repairs(state, known)
    except (ConstructiconError, sqlite3.Error):
        done, lost = [], LOST
    busy = {name for crew in crews for name in crew.names}
    targets = [entry.target for entry in entries if entry.target]
    target = "refs/heads/main" if "refs/heads/main" in refs or not targets else targets[-1]
    main = short_name(target)

    def those(*which: str) -> dict[str, list[str]]:
        """Some branches, the newest first, each with its commit, date and subject."""
        lines = _fixed(repo, "for-each-ref", *which, "--sort=-committerdate", "--format=%(refname:"
                       "lstrip=2) %(objectname) %(committerdate:unix) %(contents:subject)",
                       "refs/heads", now=tuple(refs.items())) if target in refs else ""
        return {line.split(" ")[0]: line.split(" ", 3)[1:] for line in lines.split("\n") if line}

    inside = those(f"--merged={target}")
    outside = those(*(f"--no-merged={ref}" for ref in (target, f"refs/constructicon/{main}")
                      if ref in refs))
    newest = {name: entry for entry in entries for name in entry.branches if name != main}
    tried = {entry.commit for entry in entries}
    fresh = [(name, Entry(_LOOK if f"Repair {name}" == f"{subject}-repair" else
                          _FAILS if subject == f"Test for {name}" else "not tried",
                          commit, datetime.fromtimestamp(int(date)), subject, ()))
             for name, (commit, date, subject) in outside.items() if commit not in tried]
    fresh.sort(key=lambda item: item[1].state not in (_LOOK, _FAILS))
    most = NEWEST + sum(entry.state in (_LOOK, _FAILS) for _, entry in fresh)
    repairs = dict(fresh) | newest
    cards: dict[str, list[str]] = {kind: [] for kind in _KINDS.values()}
    named: dict[str, list[str]] = {}
    for name, entry in (*sorted(newest.items(), key=lambda item: item[1].began, reverse=True),
                        *fresh[:most]):
        now, todo = entry.state, ""
        # Of a run that did not finish, or met a conflict, nobody knows for which branch it was.
        onto = short_name(entry.target) or (
            main if {*targets} <= {target} else "BRANCH")
        if now == "already landed":
            now = "landed, dropped" if name in outside else f"landed, waits for {main}"
        kind = next(kind for start, kind in _KINDS.items() if now.startswith(start))
        if name in inside and kind not in ("live", "wait"):
            now = f"landed, in {main}" if "landed" in now else f"{now}, but in {main}"
            kind = "done"
        elif now == _LOOK:
            todo = f"git show --remerge-diff {entry.commit[:12]}"
        elif now in ("interrupted", "not tried") or (now == "refused" and entry.command):
            todo = " ".join((  # With the commit in place of a name that a shell could run.
                "constructicon-land", name if shlex.quote(name) == name else entry.commit[:12],
                *["--why"] * (now == "refused"), *["--onto", shlex.quote(onto)] * (onto != "main"),
                "--", entry.command or "COMMAND"))
        elif now == "refused" and entry.why.startswith("merge-conflict") and (
                shlex.quote(name) == name):
            waits = any(other.state == f"landed, waits for {onto}" for other in entries)
            todo = f"git switch {name} && git merge " + (
                refs[f"refs/constructicon/{onto}"] if waits else shlex.quote(onto))
        if entry.state == "refused" and (repair := repairs.get(f"{name}-repair")) and _has(
                repo, repair.commit, entry.commit):
            if repair.target in ("", entry.target) and (  # It can be refused for another one.
                    repair.state.startswith(("landed, in", "landed, waits")) or (
                    repair.state == "already landed" and f"{name}-repair" not in outside)):
                now, kind = f"repaired in {name}-repair", "done"
            todo = "" if kind == "done" or repair.state == _LOOK else todo
        if name in busy and kind not in ("live", "wait", "done"):  # Nobody else has to act.
            now, kind, todo = "a crew works on it", "live", ""
        named.setdefault(now, []).append(name)
        cards[kind].append(_item(
            f"card {kind}", name, now, entry.subject, entry.why, f"{entry.commit[:12]}, "
            f"{entry.began:%d %b %H:%M}" + (
                "" if entry.took is None else f", took {_long(entry.took)}") + (
                f": {_parts(entry.spent, entry.took)}" if entry.spent else ""), todo=todo))

    def cars(state: str, said: str) -> str:
        return "<ul>" + "".join(_item(
            f"car {state}", ", ".join(entry.branches) or entry.commit[:12], entry.subject,
            f"{said} {entry.began:%d %b %H:%M}, {_long((read - entry.began).total_seconds())} ago",
        ) for entry in entries if entry.state == state) + "</ul>"

    needs = [f"{named[now][0]} was {word}" if len(named[now]) == 1 else
             f"{len(named[now])} branches were {word}" for now, word in (
                 ("refused", "refused"), ("nothing decided", "not decided"),
                 ("interrupted", "interrupted"), (_LOOK, "not looked at"),
                 (_FAILS, "left with a failing test")) if now in named]
    ends = [entry.state for entry in entries if entry.state.startswith("landed, waits for ")]
    if ready := sum(takes.get(at[len("landed, waits for "):], ("",))[0] == "take" for at in ends):
        needs.append(f"{ready} landing{' waits' if ready == 1 else 's wait'} for you")
    if doubts := sum(kind == "doubt" for kind, _ in takes.values()):
        needs.append(f"{doubts} landing{'s' * (doubts > 1)} did not pass a later command")
    first = _text(" and ".join(needs) or "Nothing needs you") + "."
    said = "".join(f"<p>{_text(line)}</p>" if line[0] != " " else f"<pre>{_text(line[4:])}</pre>"
                   for _, text in takes.values() for line in text.split("\n") if line)
    lane = "The lane is free." if held is None else "" if any(
        entry.state == "running" for entry in entries) else (
        f"A landing starts or ends, or a --why works, for {_long(read.timestamp() - held)}.")
    working = "".join(_item(
        "car running", crew.branch, crew.doing, f"since {crew.began:%d %b %H:%M}, for "
        f"{_long((read - crew.began).total_seconds())}", crew.command) for crew in crews)
    working = f"<div><h3>Crews at work</h3><ul>{working}</ul></div>" if crews else ""
    stops = "".join(f'<div class="end"><h3>{_text(at[0].upper() + at[1:])}</h3>{cars(at, "tested")}'
                    "</div>" for at in dict.fromkeys((f"landed, waits for {main}", *ends)))
    good, bad = ([entry for entry in entries if entry.took is not None
                  and ("landed" in entry.state) == landed] for landed in (True, False))

    def together(some: list[Entry]) -> str:
        """The time of some landings, and of those that say it, what it went to."""
        parts, told = Counter[str](), [entry for entry in some if entry.spent]
        for entry in told:
            parts.update(entry.spent)
        parts["runs"] -= len(told) - 1  # So it says how often the command ran once more.
        return _long(sum(entry.took or 0 for entry in some)) + (
            f" ({_parts(parts, sum(entry.took or 0 for entry in told))})" if told else "")

    crewed = "<br>".join(_text(
        f"{each.began:%d %b %H:%M}  {each.branch}, {'landed' if each.landed else 'did not land'} "
        f"after {_long(each.took)}: {each.used}") for each in done)
    if done:
        crewed = (f"<h3>Repairs by crews</h3><p>{_text(_economics(done))}</p>"
                  f"<pre>{crewed}</pre>")
    died = sum(entry.state == "interrupted" and entry.took is None for entry in entries)
    more = (f"There is no branch {main}, so this cannot say which branches were not tried."
            if target not in refs else f"{len(fresh) - most} more branches were not tried. These "
            "are the newest." if len(fresh) > most else "")
    return f"""<!doctype html>
<html lang="en" data-read="{read.timestamp() * 1000:.0f}"{' class="old"' if ended else ''}>
<meta charset="utf-8">{_OURS}
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; {_ALLOWED}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<noscript><meta http-equiv="refresh" content="3"></noscript>
<title>{first} {_text(repo.name)}</title><style>{_STYLE}</style>
<p id="old" role="alert"{'' if ended else ' hidden'}>Nobody rewrites this page any more. It shows
what was true on {read:%d %b %Y at %H:%M:%S}.</p>
<main><small>{_text(repo.name)}, read on {read:%d %b %Y at %H:%M:%S}.<noscript> If that is more
than 10 seconds ago, nobody rewrites this page any more.</noscript></small><h1>{first}</h1>{said}
<p>{_text(lost)}</p>
<h2>The lane</h2><div class="lane">{working}<div><h3>Waiting, in no fixed order</h3>
{cars("waiting", "came")}</div><div><h3>Tested now</h3>{cars("running", "began")}<p>{lane}</p></div>
{stops}</div><h2>Branches</h2><ul class="cards">{"".join(map("".join, cards.values()))}</ul>
<p>{_text(more)}</p><h2>Where the time went</h2><p>{len(good)} landed, in {together(good)}
together. {len(bad)} did not, in {together(bad)}.{f" {died} died at some moment." * bool(died)}
</p>{crewed}<details><summary>All {len(entries)} landings, the newest last</summary>
<pre>{"<br>".join(
    map(_text, _lines(entries)))}</pre></details></main><script>{_SCRIPT}</script></html>
"""


def _write(file: Path, page: str) -> None:
    """Replace the page in one step, so that a browser never sees half of it."""
    if file.exists() and _OURS.encode() not in file.read_bytes()[:500]:
        raise Unready(f"{file} is something else, and this would replace it. Name a new file")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=file.parent,
                                     prefix=f".{file.name}-", delete=False) as new:
        new.write(page)
    for again in range(20, -1, -1):
        try:
            return os.replace(new.name, file)
        except PermissionError:  # Windows replaces no file while a browser reads it.
            if not again:
                os.unlink(new.name)
                raise
            time.sleep(0.05)


def watch(file: Path) -> None:
    """Rewrite the page until Ctrl+C. It only reads the repository and the landings."""
    (repo, _, state), known = _places(), dict[str, Any]()
    began = time.monotonic()
    try:
        _write(file, _page(repo, state, known))
        print(f"The page is {file.resolve()}\nOpen it in a browser. This rewrites it every 2 "
              "seconds until you press Ctrl+C.", flush=True)
        while True:
            time.sleep(max(0.1, began + 2 - time.monotonic()))  # A long history takes longer.
            began = time.monotonic()
            try:
                _write(file, _page(repo, state, known))
            except (OSError, sqlite3.Error, Unready) as exc:  # The page says that it is old.
                print(f"Not rewritten this time: {exc}", flush=True)
    except KeyboardInterrupt:
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # The last page says that it is the last.
        _write(file, _page(repo, state, known, ended=True))
        print("\nThe page is no longer rewritten, and says so.")
