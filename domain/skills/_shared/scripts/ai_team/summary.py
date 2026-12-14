"""`ai-team summary`: what the recorded tasks of a project add up to. Reads the task JSONs and
returns text; it writes nothing. A figure the JSON does not hold (a null, an absent key) is
`not recorded` and never adds as zero; the tokens and the duration of a resumed implementer
(an agent's attempts 2-4 after an agent's attempt) are cumulative over the attempts before them,
so they are listed apart and stay out of every mean and total (machine.md, Verbs). The two routes
are listed apart: an implementer ticket without `by` reads as the agent's (`ticket_by`), and the
orchestrator's tickets hold no harness figures, so their line shows the time from issue to settle."""

from datetime import datetime

from ai_team.machine import LENS_KINDS, OUTCOMES, RESUME_ATTEMPTS, TICKET_KINDS, ticket_by

NOT_RECORDED = "not recorded"
NO_TASK_LINE = "no recorded task under .ai-team/tasks -- nothing to summarize"
ORCHESTRATOR_LABEL = "orchestrator implementer"
LABELS = tuple(label for kind in TICKET_KINDS for label in ((kind, ORCHESTRATOR_LABEL) if kind == "implementer" else (kind,)))


def _plural(count, noun):
    return "%d %s%s" % (count, noun, "" if count == 1 else "s")


def _is_resumed_implementer(ticket):
    """An agent's implementer ticket at attempts 2-4 resumes the previous attempt's agent; it is fresh when the
    phase's previous attempt was the orchestrator's (the routes are annotated by `_settled`)."""
    return (ticket["kind"] == "implementer" and ticket["_route"] == "agent" and ticket.get("attempt") in RESUME_ATTEMPTS
            and ticket["_previous_route"] != "orchestrator")


def _latest_route(task, phase, attempt):
    """The route of the phase's latest implementer ticket at `attempt`; None when the task holds none."""
    found = [ticket_by(t) for t in task["tickets"]
             if t["kind"] == "implementer" and t.get("phase") == phase and t.get("attempt") == attempt]
    return found[-1] if found else None


def _annotated(task, ticket):
    """A copy of the ticket with the route that worked it (implementer only) and the route of the phase's previous attempt."""
    is_implementer = ticket["kind"] == "implementer"
    attempt = ticket.get("attempt")
    previous = _latest_route(task, ticket.get("phase"), attempt - 1) if is_implementer and isinstance(attempt, int) else None
    return {**ticket, "_route": ticket_by(ticket) if is_implementer else None, "_previous_route": previous}


def _label(ticket):
    return ORCHESTRATOR_LABEL if ticket["_route"] == "orchestrator" else ticket["kind"]


def _settled(tasks):
    return [_annotated(task, t) for task in tasks for t in task["tickets"] if t.get("settled_at") is not None]


def _timestamp(text):
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None


def _seconds_between(start, end):
    """Whole seconds from `start` to `end`, both machine timestamps; None when either is absent, unreadable or the span is negative."""
    first, last = _timestamp(start), _timestamp(end)
    if first is None or last is None or last < first:
        return None
    return int((last - first).total_seconds())


def _figures_of(tickets, key):
    """The figures the tickets hold under `key`; a ticket without one contributes nothing."""
    return [t[key] for t in tickets if t.get(key) is not None]


def _describe_figures(values, counted, unit=""):
    """`mean 1500 · total 3000`, with `(k of n recorded)` when some tickets hold no figure."""
    if not values:
        return NOT_RECORDED
    text = "mean %d%s · total %d%s" % (round(sum(values) / len(values)), unit, sum(values), unit)
    if len(values) < counted:
        text += " (%d of %d recorded)" % (len(values), counted)
    return text


def _describe_outcomes(tickets):
    counts = {}
    for ticket in tickets:
        outcome = ticket.get("outcome") or NOT_RECORDED
        counts[outcome] = counts.get(outcome, 0) + 1
    known = [o for o in OUTCOMES if o in counts]
    extra = sorted(o for o in counts if o not in OUTCOMES)
    return ", ".join("%s %d" % (o, counts[o]) for o in known + extra)


def _figure_or_not_recorded(ticket, key, unit=""):
    value = ticket.get(key)
    return NOT_RECORDED if value is None else "%d%s" % (value, unit)


def _describe_resumed(ticket):
    return "tokens %s, duration %s" % (
        _figure_or_not_recorded(ticket, "tokens"), _figure_or_not_recorded(ticket, "duration_s", "s"))


def _kind_lines(tickets):
    lines = []
    for label in LABELS:
        of_label = [t for t in tickets if _label(t) == label]
        if not of_label:
            continue
        if label == ORCHESTRATOR_LABEL:
            elapsed = [_seconds_between(t.get("issued_at"), t.get("settled_at")) for t in of_label]
            lines.append("%-24s %4d  %s | elapsed: %s | tokens: %s" % (
                label, len(of_label), _describe_outcomes(of_label),
                _describe_figures([e for e in elapsed if e is not None], len(of_label), "s"), NOT_RECORDED))
            continue
        fresh = [t for t in of_label if not _is_resumed_implementer(t)]
        lines.append("%-24s %4d  %s | duration: %s | tokens: %s" % (
            label, len(of_label), _describe_outcomes(of_label),
            _describe_figures(_figures_of(fresh, "duration_s"), len(fresh), "s"),
            _describe_figures(_figures_of(fresh, "tokens"), len(fresh))))
    resumed = [t for t in tickets if _is_resumed_implementer(t)]
    if resumed:
        lines.append("resumed implementer      %s, tokens and duration cumulative per ticket, outside every mean and total above: %s"
                     % (_plural(len(resumed), "ticket"), "; ".join(_describe_resumed(t) for t in resumed)))
    return lines


def _phase_authors(task):
    """Who implemented each phase of the task, by the phase's implementer tickets: `orchestrator`, `agent` or `mixed`."""
    routes = {}
    for t in task["tickets"]:
        if t["kind"] == "implementer":
            routes.setdefault(t.get("phase"), set()).add(ticket_by(t))
    return {n: next(iter(found)) if len(found) == 1 else "mixed" for n, found in routes.items()}


def _task_author(task):
    found = {ticket_by(t) for t in task["tickets"] if t["kind"] == "implementer"}
    if not found:
        return "no implementer ticket"
    return next(iter(found)) if len(found) == 1 else "mixed"


def _first_lens(task, phase_n):
    """`reviewer t3 review-clear` for the phase's first lens ticket; `none` when no lens ticket was issued."""
    lenses = [t for t in task["tickets"] if t["kind"] in LENS_KINDS and t.get("phase") == phase_n]
    if not lenses:
        return "none"
    first = lenses[0]
    return "%s %s %s" % (first["kind"], first.get("id"), first.get("verdict") or NOT_RECORDED)


def _dispositions_by_author(task, authors):
    """`phases implemented by <author> (n, m): R rulings, D deferrals` per author, for the rulings and the deferrals
    recorded against the lens tickets of the phases that author implemented."""
    phase_of = {t.get("id"): t.get("phase") for t in task["tickets"]}
    lines = []
    for author in ("orchestrator", "agent", "mixed"):
        phases = sorted(n for n, who in authors.items() if who == author and n is not None)
        if not phases:
            continue
        rulings = sum(1 for r in task.get("rulings") or [] if phase_of.get(r.get("ticket")) in phases)
        deferred = sum(len(t.get("deferred") or []) for t in task["tickets"]
                       if t["kind"] in LENS_KINDS and t.get("phase") in phases)
        lines.append("  rulings and deferrals, phases implemented by %s (%s): %s, %s" % (
            author, ", ".join(str(n) for n in phases), _plural(rulings, "ruling"), _plural(deferred, "deferral")))
    return lines or ["  rulings and deferrals: no phase implemented"]


def _unreviewed_line(task):
    """The phases at tier 0 on the user's word (`tier_word` on the phase, the key `commit-check` reads)."""
    unreviewed = [str(p.get("n")) for p in task["phases"] if p.get("tier") == 0 and p.get("tier_word")]
    if not unreviewed:
        return "  unreviewed on the user's word: none"
    return "  unreviewed on the user's word: %s (%s)" % (_plural(len(unreviewed), "phase"), ", ".join(unreviewed))


def _task_lines(task):
    lines = ["%s (%s, %s)" % (task["task"], task.get("kind", NOT_RECORDED), task.get("status", NOT_RECORDED))]
    elapsed = _seconds_between(task.get("created_at"), task.get("closed_at"))
    lines.append("  implemented by: %s" % _task_author(task))
    lines.append("  elapsed from creation to close: %s" % (NOT_RECORDED if elapsed is None else "%ds" % elapsed))
    if not task["phases"]:
        lines.append("  no phase planned")
    for phase in task["phases"]:
        attempts = phase.get("attempts")
        shown = "attempts %s" % NOT_RECORDED if attempts is None else _plural(attempts, "attempt")
        lines.append("  phase %s: %s, %s, first lens ticket: %s -- %s" % (
            phase.get("n"), shown, _plural(len(phase.get("amendments") or []), "amendment"),
            _first_lens(task, phase.get("n")), phase.get("title", "")))
    lines += _dispositions_by_author(task, _phase_authors(task))
    lines.append(_unreviewed_line(task))
    return lines


def _most_other_than_ok(tickets):
    """The ticket kinds (the orchestrator's implementer apart) with the most settled tickets whose outcome is not `ok`, with that count."""
    counts = {label: sum(1 for t in tickets if _label(t) == label and t.get("outcome") != "ok") for label in LABELS}
    most = max(counts.values())
    if most == 0:
        return [], 0
    return [label for label in LABELS if counts[label] == most], most


def _verdict_line(tickets):
    kinds, count = _most_other_than_ok(tickets)
    if not kinds:
        return "Most outcomes other than ok: none -- no outcome other than ok among the settled tickets"
    each = " each" if len(kinds) > 1 else ""
    return "Most outcomes other than ok: %s (%d%s)" % (", ".join(kinds), count, each)


def recent_tasks(tasks, last=None):
    """The tasks oldest first; `last` keeps the N most recent by creation time (task id breaks ties)."""
    ordered = sorted(tasks, key=lambda t: (t.get("created_at") or "", t["task"]))
    return ordered[-last:] if last else ordered


def summarize(tasks, last=None):
    """The summary as a list of lines for the tasks of one project."""
    if not tasks:
        return [NO_TASK_LINE]
    chosen = recent_tasks(tasks, last)
    tickets = _settled(chosen)
    scope = "the last %d of %d" % (len(chosen), len(tasks)) if last and last < len(tasks) else "all"
    lines = ["ai-team summary -- %s (%s)" % (_plural(len(chosen), "task"), scope), "", "Settled tickets per kind"]
    lines += ["  " + line for line in _kind_lines(tickets)] or ["  no settled ticket"]
    lines += ["", "Tasks"]
    for task in chosen:
        lines += ["  " + line for line in _task_lines(task)]
    lines += ["", _verdict_line(tickets)]
    return lines
