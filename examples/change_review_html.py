"""An offline snapshot of the review report, with optional local annotations."""

from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from examples.change_review_report import Report

ACTIONS = {
    "split_change": "Inspect the pinned change manually or choose a smaller commit range.",
    "restore_inventory": "Open the same commit pair in the original checkout to recover scope.",
    "review_failure": "Inspect the stopped run before deciding whether to start again.",
    "resume_original": "If interrupted, replay the original command with its arguments and key.",
    "refresh_observation": "Refresh status and check the incomplete observation.",
    "answer_request": "Answer the outstanding request using its original identifier.",
    "inspect_pinned_files": "Check the uncovered files at the pinned commits.",
    "edit_selection": "Check the pinned files and edit selection.json before submitting.",
    "check_open_claims": "Run an independent check on the open claims.",
    "record_decision": "Check the advice and record a private decision.",
    "follow_decision": "Consult the recorded decision and its supporting checks.",
    "no_python_changes": "Check the non-Python scope separately.",
}

_STYLE = """
*{box-sizing:border-box}body{margin:auto;padding:3vw;max-width:1100px;background:#f6f5ef;
color:#192e31;font:16px/1.45 system-ui,sans-serif}header,section,article,footer{padding:1rem 2rem}
header,footer,.row,section{display:flex;align-items:center;gap:1rem;justify-content:space-between}
header,footer{padding-inline:0;flex-wrap:wrap}header,b,small,footer{font:600 .8rem/1.5 monospace}
small,header{letter-spacing:.06em;text-transform:uppercase}main{border:1px solid #c5cfca;
background:white;border-radius:16px;overflow:hidden}section{align-items:start;padding-block:1.6rem;
background:#143337;color:#fff}section small{color:#a4e6d6}section b{font-size:1rem}
h1{font-size:clamp(1.6rem,4vw,2.5rem);letter-spacing:-.035em;margin:.2rem 0}
h2{font-size:1.1rem;margin:0}p{margin:.4rem 0}
.next{background:#ffe5c5;border-left:6px solid #dd6419}
.row{border-top:1px solid #e0e5df;font-size:.92rem}.row>div{flex:1;min-width:0}
.row>div:first-child{flex:1.4}small{display:block;color:#4b6666}
strong,code,p{overflow-wrap:anywhere}
svg{width:30px;height:26px;vertical-align:middle;margin-right:.5rem}
.ok{color:#09684e}.gap{color:#924005}.tag{background:#275154;padding:.4rem .8rem;border-radius:8px}
@media(max-width:660px){section,.row{display:block}article,section{padding:1rem}
.row>div{margin:.35rem 0}.tag{display:inline-block;margin-top:.5rem}header{font-size:.72rem}}
"""


def _icon(role: str) -> str:
    drawing = {
        "inspect": '<path d="M3 21h24M8 21v-9l5-6h5M22 12l5 5"/><circle cx="19" cy="8" r="5"/>',
        "first": '<path d="M3 19V5h16l7 7v7H11l-5 4v-4zM8 10h7M8 14h11"/>',
        "second": '<path d="M4 17V9l5-5h15v13h-4v5l-6-5zM9 9h10M9 13h6"/>',
    }
    return ('<svg viewBox="0 0 30 26" aria-hidden="true" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linejoin="round">'
            + drawing.get(role, drawing["first"]) + '</svg>')


def render(report: Report, names: dict[str, str], notes: dict[str, Any] | None,
           replies: dict[str, str] | None = None) -> str:
    """All raw text is opt-in and escaped only into text nodes."""
    view = report.assessment
    rows = []
    roles = [a for t in report.tracks for a in t.advisers]
    answers = f"{sum(a.answered for a in roles)}/{len(roles)} answers" if roles else "No requests"
    for i, t in enumerate(report.tracks, 1):
        label = escape(names.get(t.file_id, t.file_id[5:15]))
        change = {"two_sided": "Modified", "added": "Added", "deleted": "Deleted",
                  "unknown": "Unknown"}[t.change]
        inspection = "Inspected" if t.inspected else "Unconfirmed"
        if t.limited:
            inspection += " · Limited"
        branch = ""
        for a in t.advisers:
            state = a.status.replace("_", " ")
            if a.answered:
                state = "answered" if a.status == "succeeded" else "answered · " + state
            ident = f" · {str(a.request_id)[7:17]}" if a.request_id else ""
            branch += (f'<div class="{"ok" if a.answered else "gap"}">{_icon(a.role)}'
                       f'{a.role.title()} · {state}<small>{ident.lstrip(" ·")}</small></div>')
            if replies and str(a.request_id) in replies:
                branch += f'<p>{escape(replies[str(a.request_id)])}</p>'
        if not branch:
            inspection = "Outside run"
            branch = f'<span class="gap">{t.coverage.title()}</span>'
        rows.append(
            f'<article class="row"><div><small>{i:02} / {change}</small><strong>{label}</strong>'
            f'</div><div>{_icon("inspect")}{inspection}<small>{t.evidence.replace("_", " ")}'
            f'</small></div><div>{branch}</div></article>'
        )
    run = report.status.replace("_", " ").capitalize()
    if report.partial:
        run += " · Partial observation"
    if report.changed is None:
        headline = "Unknown scope · " + report.scope.replace("_", " ")
    elif not report.changed:
        headline = "No Python changes"
    elif report.outside:
        gaps = [t for t in report.tracks if t.coverage != "selected"]
        kind = "new files" if all(t.change == "added" for t in gaps) else "files"
        if report.outside == 1:
            kind = kind[:-1]
        headline = f"{report.outside} {kind} outside the run"
    else:
        headline = f"{report.selected} selected · {answers}"
    decision = view.decision or view.history
    verdict = "Awaiting assessment"
    details = ""
    rating = "Unrated"
    if decision:
        verdict = ("History only · " if view.history else "") + decision.decision.title()
        if decision.rating is not None:
            rating = f"{decision.rating}/10" + (" historical" if view.history else "")
        counts = decision.claim_counts
        details = (f"{counts.confirmed} confirmed · {counts.refuted} refuted · {counts.open} open")
        if view.reason:
            details += " · " + view.reason.replace("_", " ")
        usage = decision.usage
        if usage.source == "reported":
            details += " · Reported once " + " / ".join(
                f"{v if v is not None else '?'} {k}" for k, v in
                (("in", usage.input_tokens), ("out", usage.output_tokens),
                 ("s", usage.elapsed_seconds))
            )
    if notes:
        details += f'<p>{escape(notes["reason"])}</p>'
        if notes["rating"]["reason"]:
            details += f'<p>Rating · {escape(notes["rating"]["reason"])}</p>'
        for claim in notes["claims"]:
            details += "<p>" + " · ".join(
                f"{field.title()} {escape(claim[field])}" for field in
                ("disposition", "claim", "check", "result", "dissent") if claim[field]
            ) + "</p>"
    stamp = report.generated_at.strftime("%Y-%m-%d %H:%M:%S UTC")
    pins = (report.before_commit, report.after_commit)
    pair = " → ".join(pin[:10] if pin else "?" for pin in pins)
    count = report.changed if report.changed is not None else "?"
    event = report.through_event_seq if report.through_event_seq is not None else "—"
    mode = "Private" if names or notes or replies else "Redacted"
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Change review · {pair}</title><style>{_STYLE}</style>
<header><span>Constructicon / {mode} snapshot</span>
<span>{pair} · Event {event} · {stamp}</span></header>
<main><section><div><small>{run} / {verdict}</small><h1>{headline}</h1>
{count} Python paths · {report.selected} selected · {answers} · Tests outside run
<p>{details}</p></div><b class="tag">{rating}</b></section>
<article class="next"><small>Next action</small><h2>{ACTIONS[report.next_action]}</h2></article>
{''.join(rows)}</main>
<footer><span>{report.run_id or "No run"} · Usage {report.usage.replace("_", " ")}</span>
<span>Refresh with status · No approval granted</span></footer></html>"""
