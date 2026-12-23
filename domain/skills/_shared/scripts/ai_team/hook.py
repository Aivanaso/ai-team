"""Claude Code hook entry points. JSON payload on stdin; the machine protects the
orchestrator from forgetting, not from sabotage: every internal error fails OPEN with one
line on stderr, never a traceback and never a block the orchestrator cannot explain.

pre-tool-use  PreToolUse on `Agent`: acts only when tool_input.subagent_type starts with
              `organic-`; walks up from the payload's cwd to `.ai-team/`; requires an open
              ticket of a compatible kind, and an open implementer ticket whose `by` is
              `orchestrator` is not compatible with an `organic-implementer` launch. Denies with a JSON permissionDecision whose reason
              names the exact command to run; with no ticket open and the orchestrator's route in force it names the
              orchestrator's own `acquire implementer` and the card, and a task it cannot read as expected is a deny naming `status`.
session-start SessionStart (startup|clear|compact): silent when there is no `.ai-team/`. With a
              task in progress it prints `status` and names the `ai-team` skill, so the
              orchestrator wakes up with the live state and its rules; the config is not opened.
              With a ledger and no task it reads the config's `protocol` key, and no other. True:
              the protocol is on, one line says so and names the `ai-team` skill. Otherwise the
              protocol is off and one line says so and how the user turns it on; a value that is
              not a boolean adds one line naming the config's line number. Paused tasks follow in
              both cases.
"""

import json
import sys

from ai_team.config import read_protocol
from ai_team.machine import AGENT_KINDS, Machine, ticket_by
from ai_team.store import MachineError, Store, find_root, launcher


def _deny(reason):
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }})


ORDER = ("You (the orchestrator) run these commands yourself with Bash, now and in this order; "
         "do not report them to the user and do not ask the user to run them.")


def _acquire_hint(machine, task, kinds, bin_):
    current = machine.current_phase(task)
    commands = []
    for kind in kinds:
        if kind in ("implementer", "reviewer", "security-audit") and current is not None:
            commands.append("%s acquire %s --phase %d" % (bin_, kind, current["n"]))
        else:
            commands.append("%s acquire %s" % (bin_, kind))
    return " or ".join("`%s`" % c for c in commands)


def _orchestrator_route_deny(machine, bin_, task, agent):
    """No ticket is open and the route in force is the orchestrator's: the phase is implemented by the orchestrator itself,
    and a sub-agent launch needs the user's words. The reason informs and names both ways."""
    current = machine.current_phase(task)
    phase = str(current["n"]) if current is not None else "<n>"
    return ("ai-team: no open ticket for %s on task %s, and the route in force is the orchestrator's: you implement the "
            "phase yourself. `%s status` names the next step; `%s acquire implementer --phase %s` issues your ticket, then work "
            "the phase by %s. To launch the sub-agent instead, only on the user's \"delega\": "
            "`%s acquire implementer --phase %s --by agent --word \"<the user's words>\"`, then relaunch it."
            % (agent, task["task"], bin_, bin_, phase, machine.card_path("implement"), bin_, phase))


def _orchestrator_deny(machine, bin_, task, ticket):
    """An open implementer ticket whose `by` is `orchestrator` is the orchestrator's own work: a sub-agent launch under it is
    not authorised. The reason informs and names the two steps that hand the phase to the sub-agent."""
    note = machine.note_path(task, ticket)
    return ("ai-team: ticket %s (implementer, phase %s, attempt %s) is open and is the orchestrator's: you implement this phase yourself, so "
            "launching `organic-implementer` under it is not authorised. To hand the phase to the sub-agent, in this order: "
            "(1) write %s and settle the ticket blocked: `%s settle %s --outcome blocked --model <m> --report %s`; "
            "(2) `%s acquire implementer --phase %s --by agent --word \"<the user's words>\"` -- the user's words, because the route changes -- "
            "then launch the sub-agent."
            % (ticket["id"], ticket["phase"], ticket["attempt"], note, bin_, ticket["id"], note, bin_, ticket["phase"]))


def pre_tool_use(payload):
    """Return (exit_code, stdout, stderr)."""
    if payload.get("tool_name") != "Agent":
        return 0, "", ""
    tool_input = payload.get("tool_input") or {}
    agent = tool_input.get("subagent_type") if isinstance(tool_input, dict) else None
    if not isinstance(agent, str) or not agent.startswith("organic-"):
        return 0, "", ""
    root = find_root(payload.get("cwd") or ".")
    if root is None:
        return 0, "", ""
    store = Store(root)
    machine = Machine(store)
    kinds = AGENT_KINDS.get(agent, ())
    if not kinds:
        return 0, "", ""
    task = store.current()
    try:
        return _decide(machine, task, store, kinds, agent, root)
    except KeyError as exc:
        # a task JSON this machine cannot read as it expects: deny and name `status`, never an error and never a silent allow
        name = task.get("task") if isinstance(task, dict) else None
        return 0, _deny("ai-team: the task %s cannot be read as expected (missing field %s) -- `%s status` shows the state "
                        "and what to repair before a sub-agent launch." % (name or "in progress", exc, launcher())), ""


def _decide(machine, task, store, kinds, agent, root):
    candidates = [task] if task is not None else []
    if "retro" in kinds:
        candidates += [t for t in store.list_tasks() if t["status"] == "done"]
    bin_ = launcher()
    for candidate in candidates:
        for ticket in machine.open_tickets(candidate):
            if ticket["kind"] in kinds:
                if ticket["kind"] == "implementer" and ticket_by(ticket) == "orchestrator":
                    return 0, _deny(_orchestrator_deny(machine, bin_, candidate, ticket)), ""
                return 0, "", ""
    if task is None and "retro" not in kinds:
        if "implementer" in kinds:
            then = ("Then `%s acquire implementer --phase 1` on a bounded task and implement the phase yourself; the sub-agent is "
                    "launched only on the user's \"delega\" (`--by agent --word \"<the user's words>\"`, then relaunch it), and on a large "
                    "task once `%s status` allows it." % (bin_, bin_))
        else:
            then = "Then `%s acquire %s` and relaunch the sub-agent." % (bin_, " | ".join(kinds))
        return 0, _deny(
            "ai-team: no task in progress under %s -- a sub-agent launch needs a ticket. %s Bounded change: "
            "`%s new <slug> --kind bounded` then `%s plan generate --objective ... --decision ... --check ... --failure ... --file ...`; "
            "large change: `%s new <slug> --kind large` and follow `%s status`. %s"
            % (root, ORDER, bin_, bin_, bin_, bin_, then)
        ), ""
    if task is None:
        return 0, _deny("ai-team: no closed task to run a retro on. %s `%s close` first, then `%s acquire retro`." % (ORDER, bin_, bin_)), ""
    if ("implementer" in kinds and not machine.open_tickets(task) and machine.moment(task) == "implement"
            and machine.route_in_force(task)[0] == "orchestrator"):
        return 0, _deny(_orchestrator_route_deny(machine, bin_, task, agent)), ""
    return 0, _deny(
        "ai-team: no open ticket for %s on task %s. %s `%s status`, then %s; if it refuses, do what it names first, then relaunch the sub-agent."
        % (agent, task["task"], ORDER, bin_, _acquire_hint(machine, task, kinds, bin_))
    ), ""


PROTOCOL_OFF = (
    "ai-team (SessionStart hook): this repository has an ai-team ledger and no task in progress. The protocol is off "
    "until the `ai-team` skill loads in this session; the user loads it by asking for it (`/ai-team`), and from that "
    "moment the skill's rules govern the session. Before that, when the user asks for a change to this repository you "
    "may say, in one line, that the protocol is available."
)

# constant texts: what the hook prints enters the session's context, so no byte of the config is in them
PROTOCOL_KEY_ON = (
    "ai-team (SessionStart hook): this repository's `.ai-team/config.yaml` says `protocol: true`, so the protocol is on "
    "with no task in progress. Load the `ai-team` skill before anything else: it carries the orchestrator's rules."
)
PROTOCOL_UNREADABLE = (
    "ai-team (SessionStart hook): `.ai-team/config.yaml:%d` holds a `protocol` value the hook cannot read, so the "
    "protocol stays off; the key takes `true` or `false`."
)


def session_start(payload):
    root = find_root(payload.get("cwd") or ".")
    if root is None:
        return 0, "", ""
    store = Store(root)
    task = store.current()
    paused = store.paused()
    paused_line = ""
    if paused:
        paused_line = "\nPaused: %s" % ", ".join("%s (%s)" % (t["task"], t.get("pending_question") or "no question recorded") for t in paused)
    if task is None:
        on, unreadable_line = read_protocol(root)
        if on:
            return 0, PROTOCOL_KEY_ON + paused_line + "\n", ""
        notice = "\n" + PROTOCOL_UNREADABLE % unreadable_line if unreadable_line else ""
        return 0, PROTOCOL_OFF + notice + paused_line + "\n", ""
    text = Machine(store).status_text(task) + paused_line
    return 0, (
        "ai-team status (SessionStart hook; run the machine as `%s <verb>`):\n%s\n"
        "A task is in progress, so the protocol is on. Load the `ai-team` skill before anything else: it carries the orchestrator's rules.\n"
        % (launcher(), text)
    ), ""


def run(event, stdin_text):
    try:
        payload = json.loads(stdin_text) if stdin_text.strip() else {}
    except ValueError:
        return 0, "", "ai-team hook: stdin is not JSON -- allowed\n"
    if not isinstance(payload, dict):
        return 0, "", ""
    try:
        if event == "pre-tool-use":
            return pre_tool_use(payload)
        if event == "session-start":
            return session_start(payload)
        return 0, "", "ai-team hook: unknown event %r\n" % event
    except MachineError as exc:
        return 0, "", "ai-team hook: %s -- allowed\n" % exc
    except Exception as exc:  # noqa: BLE001 -- fail open
        return 0, "", "ai-team hook: %s: %s -- allowed\n" % (type(exc).__name__, exc)


def main(event):
    code, out, err = run(event, sys.stdin.read())
    if out:
        sys.stdout.write(out)
    if err:
        sys.stderr.write(err)
    return code
