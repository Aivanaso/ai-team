#!/usr/bin/env python3
"""`ai-team <verb>` -- command line of the task state machine (domain/skills/_shared/machine.md).

Exit codes: 0 done · 1 refused (a condition is not met; the message names what is missing)
· 2 usage or I/O error.
"""

import argparse
import json
import os
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai_team import engram, hook  # noqa: E402
from ai_team.debt import fix as debt_fix  # noqa: E402
from ai_team.design import append_decisions, approve as approve_design, design_problems, entry_problems, load_design  # noqa: E402
from ai_team.machine import LENS_KINDS, Machine, ROUTES, TICKET_KINDS, printable_word, ticket_by  # noqa: E402
from ai_team.config import load_config  # noqa: E402
from ai_team.calibration import DEFAULT_TIMEOUT_S, calibrate_by_running  # noqa: E402
from ai_team.plan import (  # noqa: E402
    amend, amend_decisions, build_inline_plan, build_plan, load_plan, load_scope_report, nfc_notes, printable_line, render_phase, render_plan,
    write_text,
)
from ai_team.receipt import validate_report  # noqa: E402
from ai_team.store import AI_TEAM_DIR, MachineError, Store, find_root  # noqa: E402
from ai_team.summary import summarize  # noqa: E402


def _root(args):
    if args.root:
        root = os.path.realpath(args.root)
        if not os.path.isdir(os.path.join(root, AI_TEAM_DIR)):
            raise MachineError("%s has no %s/ directory" % (root, AI_TEAM_DIR), 2)
        return root
    root = find_root(os.getcwd())
    if root is None:
        raise MachineError("no %s/ directory found upward from %s -- this is not an ai-team project" % (AI_TEAM_DIR, os.getcwd()), 2)
    return root


def _task(store, task_id=None, allow_done=False):
    if task_id:
        return store.load(task_id)
    task = store.current()
    if task is None:
        if allow_done:
            done = [t for t in store.list_tasks() if t["status"] == "done"]
            if done:
                return done[-1]
        raise MachineError("no active task -- `ai-team status` shows what exists, `ai-team new <slug> --kind bounded|large` opens one")
    return task


MAX_CHECK_TIMEOUT_S = 86400  # a day: a larger value overflows the time type `subprocess` converts it to
PHASE_CARRIED_KEYS = ("baseline", "tier_word", "tier_word_after")
APPROVAL_WAY_OUT = "way out: set `status: draft`, complete the file, and approve it after the user's yes (`ai-team design approve <path>`)"
# constant texts. The sentence is a line of its own, the last one, so it is handed over as it is: its one variable is
# the path, between single quotes, as the last token; it carries no approval
HAND_OVER_LABEL = "hand this to the repository's thread:"
HAND_OVER = "Use the ai-team protocol (/ai-team) to open a large task with the design at '%s'"


def _sync_phases(task, plan):
    """The task JSON mirrors the plan's phases; attempts and commits survive a regeneration."""
    existing = {p["n"]: p for p in task["phases"]}
    phases = []
    for entry in plan["phases"]:
        old = existing.get(entry["n"])
        phases.append({
            "n": entry["n"],
            "title": entry["title"],
            "status": old["status"] if old else "pending",
            "attempts": old["attempts"] if old else 0,
            "tier": old["tier"] if old else None,
            "tier_reason": old["tier_reason"] if old else None,
            "commit": old["commit"] if old else None,
            "amendments": old["amendments"] if old else [],
        })
        for key in PHASE_CARRIED_KEYS:  # absent until the machine writes them; a regeneration keeps what it wrote
            if old and key in old:
                phases[-1][key] = old[key]
    task["phases"] = phases


# --- design paths ------------------------------------------------------------------
def _design_form(store, typed):
    """The stored form an entry verb validates, records and prints. An outside path is stored only when it is one
    unchanged printable line: it goes as it is into the plan header, the phase file and `status`. A relative path that
    climbs above the root is refused, so the directory a command runs from never decides which outside file it is."""
    if not os.path.isabs(typed) and os.path.normpath(typed).split(os.sep)[0] == os.pardir:
        here, from_root = (os.path.normpath(os.path.join(base, typed)) for base in (os.getcwd(), store.root))
        named = printable_line(here) if here == from_root else "%s (read from this directory) or %s (read from the project root)" % (
            printable_line(here), printable_line(from_root))
        raise MachineError("design %s is a relative path that climbs above the project root -- pass the file's absolute path: %s"
                           % (printable_line(typed), named), 2)
    stored = store.design_form(typed)
    if os.path.isabs(stored) and printable_line(stored) != stored:
        raise MachineError("design %s resolves outside the project to a path that is not one printable line (it holds a newline, tab, "
                           "control character or run of spaces) -- rename it, then pass the new path" % printable_line(typed), 2)
    return stored


def _entry_design(store, stored, typed):
    """The design that `stored` names, when it may be recorded: a regular file with `status: draft` or `approved`,
    and outside the project `security:` too, so that a note which only holds a status is not taken for a design."""
    shown = printable_line(typed)
    if not os.path.isfile(store.abs(stored)):
        raise MachineError("design %s must be an existing regular file" % shown, 2)
    design = load_design(store.abs(stored))
    if design["status"] not in ("draft", "approved"):
        raise MachineError("%s does not parse as a design: its frontmatter needs `status: draft` (see _shared/design-format.md)" % shown, 2)
    if os.path.isabs(stored) and design["security"] not in ("pending", "not-needed", "done"):
        raise MachineError("%s does not parse as a design: outside the project its frontmatter also needs `security: pending`, "
                           "`not-needed` or `done` (see _shared/design-format.md)" % shown, 2)
    return design


def _refuse_unfit_approval(store, stored, design, typed):
    """A file that says `approved` is recorded only when it meets every entry rule; a draft is completed after it is
    recorded."""
    if design["status"] != "approved":
        return
    problems = entry_problems(design, os.path.realpath(store.abs(stored)))
    if problems:
        raise MachineError("design %s says `status: approved` and is not recorded:\n  - %s\n%s"
                           % (printable_line(typed), "\n  - ".join(printable_line(p) for p in problems), APPROVAL_WAY_OUT))


def _real_file(store, stored):
    """The stored form of the file a stored path leads to, links followed: two spellings of one file give one answer."""
    return store.design_form(store.abs(stored))


def _shown_command(command):
    """A `Check:` command as the text the shell will get: printable ASCII as it is, every other character as its
    escape, nothing collapsed or dropped. A no-break space or a blank glyph shown as a space would pass for a blank
    the shell does not see."""
    return "".join(char if " " <= char <= "~" else char.encode("unicode_escape").decode("ascii") for char in command)


def _print_carried_approval(design):
    """An outside design recorded already approved: its checks are commands `plan generate` runs, so print them."""
    if design["status"] != "approved":
        return
    print("  ! the approval came with the file, not from `ai-team design approve` here; `ai-team plan generate` runs its Check: commands:")
    for phase in design["phases"]:
        for check in phase["checks"]:
            print("    phase %d: %s" % (phase["n"], _shown_command(check)))


# --- verbs -------------------------------------------------------------------------
def cmd_status(args):
    store = Store(_root(args))
    machine = Machine(store)
    task = store.load(args.task) if args.task else store.current()
    if args.json:
        payload = machine.status_json(task) if task else {"task": None, "moment": "classify", "card": machine.card_path("classify"),
                                                          "paused": [t["task"] for t in store.paused()]}
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    print(machine.status_text(task))
    paused = store.paused()
    if paused:
        print("Paused: %s" % ", ".join("%s (%s)" % (t["task"], t.get("pending_question") or "no question recorded") for t in paused))
    return 0


def cmd_new(args):
    store = Store(_root(args))
    design = outside = None
    if args.design:
        design = _design_form(store, args.design)
        if os.path.isabs(design):  # an inside path is recorded even before its file exists
            outside = _entry_design(store, design, args.design)
            _refuse_unfit_approval(store, design, outside, args.design)
    task = store.new_task(args.slug, args.kind, design)
    print("created task %s (%s) at %s" % (task["task"], task["kind"], store.rel(store.task_path(task["task"]))))
    if outside:
        print("design %s recorded (status %s, security %s)" % (design, outside["status"], outside["security"]))
        _print_carried_approval(outside)
    if args.kind == "large" and outside:
        if outside["status"] == "draft" and not entry_problems(outside, os.path.realpath(design)):
            # complete as it arrived: nothing to map or write, and its real path fits between single quotes
            print("next: the design arrived complete -- card design from section 3, the security gate → the user's yes in "
                  "this thread → `ai-team design approve '%s'`" % design)
        elif outside["status"] == "draft":
            print("next: scout-map pass → brainstorm → complete %s → `ai-team design approve <path>`" % design)
        else:
            print("next: `ai-team status` lists what the approved design allows")
    elif args.kind == "large":
        attach = "" if design else " → `ai-team design attach <path>` (records the draft; the threat-model needs it)"
        print("next: scout-map pass → brainstorm → write .ai-team/designs/%s.md%s → `ai-team design approve <path>`" % (task["task"], attach))
    else:
        print("next: four approved lines → `ai-team plan generate --objective ... --decision ... --check ... --failure ... --file ...`")
    return 0


def cmd_design_attach(args):
    store = Store(_root(args))
    task = _task(store)
    if task["kind"] != "large":
        raise MachineError("task %s is %s -- only a large task has a design" % (task["task"], task["kind"]))
    stored = _design_form(store, args.path)
    design = _entry_design(store, stored, args.path)
    _refuse_unfit_approval(store, stored, design, args.path)
    recorded = task.get("design")
    if recorded and _real_file(store, recorded) != _real_file(store, stored):
        raise MachineError("task already has design %s -- edit that file, or fix the path by hand in the task JSON" % recorded)
    # an inside path that now leads outside: record the outside file's own path, which `status` prints
    if not recorded or (os.path.isabs(stored) and not os.path.isabs(recorded)):
        task["design"] = stored
        store.save(task)
    print("design %s attached to %s (status %s, security %s)" % (task["design"], task["task"], design["status"], design["security"]))
    if os.path.isabs(stored):
        _print_carried_approval(design)
    return 0


def _arrival(design):
    """What the repository's thread does with a design that passed `design check`."""
    if design["status"] == "approved":
        return "it travels approved: the repository's thread starts at the plan"
    step = "runs the security pass and asks" if design["security"] == "pending" else "asks"
    return "it travels as a draft: the repository's thread %s for the approval" % step


def cmd_design_check(args):
    """Answers from any directory, with or without a ledger, and writes nothing. Every line passes `printable_line`
    but the command lines, which `_shown_command` escapes, whole and with their runs of spaces."""
    if not os.path.isfile(args.path):
        raise MachineError("design %s must be an existing regular file" % printable_line(args.path), 2)
    real = os.path.realpath(args.path)
    try:
        design = load_design(real)
    except MachineError as exc:
        raise MachineError(printable_line(exc), exc.code)
    problems = entry_problems(design, real)
    if problems:
        if design["status"] == "approved":
            problems.append(APPROVAL_WAY_OUT)
        for problem in problems:
            print(printable_line(problem))
        return 1
    print(printable_line("design %s is complete (status %s, security %s, %d decisions, %d phases)"
                         % (real, design["status"], design["security"], len(design["decisions"]), len(design["phases"]))))
    print(printable_line(_arrival(design)))
    print("the repository will run these Check: commands:")
    for phase in design["phases"]:
        for check in phase["checks"]:
            print("  phase %d: %s" % (phase["n"], _shown_command(check)))
    print(HAND_OVER_LABEL)
    print(printable_line(HAND_OVER % real))
    return 0


def cmd_design_amend(args):
    store = Store(_root(args))
    task = _task(store)
    if not task.get("design"):
        raise MachineError("task %s has no design to amend -- `ai-team design attach <path>` records it" % task["task"])
    if not task.get("plan"):
        raise MachineError("task %s has no plan -- `ai-team plan generate` first; before the plan, edit the design file itself" % task["task"])
    files = [path.strip() for path in args.file or []]
    given = list(files)
    no_files = args.no_files.strip() if args.no_files is not None else None
    if bool(files) == (no_files is not None):
        raise MachineError("design amend takes exactly one of `--file <path>` (one flag per file the decision makes the phase touch) "
                           "or `--no-files \"<why>\"` (the decision touches no file)")
    if any(not path for path in files) or (no_files is not None and (not no_files or "\n" in no_files)):
        raise MachineError("`--file` takes a path and `--no-files` takes one non-empty line saying why no file changes")
    decisions = [text.strip() for text in args.decision]
    if any(not text or "\n" in text for text in decisions):
        raise MachineError("each --decision must be one non-empty line of text -- pass `--decision \"<one line>\"`, one flag per decision")
    machine = Machine(store)
    machine_phase = machine.phase(task, args.phase)
    plan = load_plan(store.abs(task["plan"]))
    phase = amend_decisions(plan, args.phase, args.reason, decisions, files, no_files, load_config(store.root))
    files = phase["amendments"][-1]["files"]  # the declared paths as the plan stores them
    append_decisions(store.abs(task["design"]), decisions)
    # the task JSON entry is written no later than the plan: a lens reads the amendment from the JSON
    machine_phase["amendments"].append({"at": phase["amendments"][-1]["at"], "reason": phase["amendments"][-1]["reason"], "decisions": decisions,
                                         "files": files, "no_files": no_files, "ticket": machine.open_ticket_id(task, args.phase)})
    store.save(task)
    write_text(store.abs(task["plan"]), render_plan(plan))
    print("design %s amended with %d decision%s for phase %d, %s (re-run `ai-team phase extract %d`)" % (
        task["design"], len(decisions), "" if len(decisions) == 1 else "s", args.phase,
        "%d file%s declared" % (len(files), "" if len(files) == 1 else "s") if files else "no files: " + no_files, args.phase))
    for note in nfc_notes(given):
        print("  ! " + note)
    return 0


def cmd_design_approve(args):
    store = Store(_root(args))
    stored = _design_form(store, args.path)
    if os.path.isabs(stored):
        _entry_design(store, stored, args.path)
    elif not os.path.isfile(store.abs(stored)):
        raise MachineError("design %s must be an existing regular file" % printable_line(args.path), 2)
    real = _real_file(store, stored)  # the approval goes into the file itself, never over a link
    task = store.current()
    if task is not None and task.get("design") and _real_file(store, task["design"]) != real:
        raise MachineError("task %s already has design %s, and %s is a different file -- approve the recorded one, or fix the path "
                           "by hand in the task JSON" % (task["task"], printable_line(task["design"]), printable_line(real)))
    if os.path.isabs(real) and (task is None or task["kind"] != "large"):
        first = "" if task is None else "close or `ai-team pause` the task in progress, then "
        raise MachineError("design %s is outside the project and no large task is in progress to record its approval -- "
                           "%s`ai-team new <slug> --kind large --design %s`" % (real, first, shlex.quote(real)))
    design = approve_design(store.abs(real))
    if task is not None and task.get("design") != real:
        task["design"] = real
        store.save(task)
    print("design %s approved (%d decisions, %d phases)" % (real, len(design["decisions"]), len(design["phases"])))
    engram.mirror(
        "ai-team design approved: %s" % (design["title"] or real),
        "Decisions:\n- " + "\n- ".join(design["decisions"]) + "\nPhases: " + "; ".join(p["title"] for p in design["phases"]),
        "decision", store.root,
    )
    return 0


def _paired_checks(args):
    """Each `--check` pairs with one `--failure`: how the check fails -- the signature of a
    known failure when it is green today, why it is red today otherwise."""
    checks = args.check or []
    failures = args.failure or []
    if len(checks) != len(failures):
        raise MachineError(
            "each --check pairs with one --failure \"<how it fails: a known failure's signature if it is green today, "
            "why it is red today otherwise>\" (got %d --check, %d --failure)" % (len(checks), len(failures)), 2)
    return list(zip(checks, failures))


def _runner(store, args):
    timeout_s = getattr(args, "check_timeout", None) or DEFAULT_TIMEOUT_S
    return lambda command, failure: calibrate_by_running(command, failure, store.root, timeout_s)


def cmd_plan_generate(args):
    store = Store(_root(args))
    task = _task(store)
    machine = Machine(store)
    if machine.open_tickets(task):
        raise MachineError("settle the open tickets before regenerating the plan")
    runner = _runner(store, args)
    if task["kind"] == "bounded" or args.objective:
        if task["kind"] == "large":
            raise MachineError("a large task generates its plan from the approved design, not from --objective")
        plan, notes = build_inline_plan(task, args.objective, args.decision or [], _paired_checks(args),
                                        args.out_of_scope or [], args.file or [], runner, load_config(store.root))
        task["scope_report"] = None
        task["scope_skipped"] = plan["scope_skipped"]
    else:
        if not task.get("design"):
            raise MachineError("task has no design -- `ai-team design approve <path>` records it")
        design_rel = task["design"]
        design = load_design(store.abs(design_rel))
        problems = design_problems(design, outside=os.path.isabs(_real_file(store, design_rel)))
        if problems:
            raise MachineError("design %s is not ready:\n  - %s" % (design_rel, "\n  - ".join(problems)))
        scope = None
        scope_rel = args.scope and store.rel(args.scope) or task.get("scope_report")
        skipped = args.scope_skipped or (None if scope_rel else task.get("scope_skipped"))
        if scope_rel and not args.scope_skipped:
            if not store.contained(scope_rel) or not os.path.isfile(store.abs(scope_rel)):
                raise MachineError("scope report %s must be an existing file inside the project" % scope_rel, 2)
            scope = load_scope_report(store.abs(scope_rel))
        elif not skipped:
            raise MachineError("large task: pass --scope <scout report.md> (its final json block) or --scope-skipped \"<why the map pass already covers every file>\"")
        plan, notes = build_plan(task, design, design_rel, scope=scope, scope_rel=scope_rel if scope else None,
                                 scope_skipped=None if scope else skipped, runner=runner,
                                 config=load_config(store.root))
        task["scope_report"] = scope_rel if scope else None
        task["scope_skipped"] = None if scope else skipped
    plan_rel = os.path.join(AI_TEAM_DIR, "plans", task["task"] + ".md")
    write_text(store.abs(plan_rel), render_plan(plan))
    task["plan"] = plan_rel
    _sync_phases(task, plan)
    store.save(task)
    print("plan written: %s (%d phase%s)" % (plan_rel, len(plan["phases"]), "" if len(plan["phases"]) == 1 else "s"))
    for phase in plan["phases"]:
        print("  phase %d — %s: %d files, %d calibrated check%s" % (
            phase["n"], phase["title"], len(phase["expected_files"]), len(phase["acceptance_checks"]),
            "" if len(phase["acceptance_checks"]) == 1 else "s"))
    for note in notes:
        print("  ! " + note)
    return 0


def cmd_plan_amend(args):
    store = Store(_root(args))
    task = _task(store)
    if not task.get("plan"):
        raise MachineError("no plan to amend")
    plan = load_plan(store.abs(task["plan"]))
    phase, notes = amend(plan, args.phase, args.reason, args.file or [], _paired_checks(args), _runner(store, args),
                        load_config(store.root))
    machine = Machine(store)
    entry = phase["amendments"][-1]
    # the task JSON entry (files and the open ticket) is written no later than the plan: a lens reads it from the JSON
    machine.phase(task, args.phase)["amendments"].append(
        {"at": entry["at"], "reason": entry["reason"], "files": entry["files"], "ticket": machine.open_ticket_id(task, args.phase)})
    store.save(task)
    write_text(store.abs(task["plan"]), render_plan(plan))
    print("phase %d amended: %s (re-run `ai-team phase extract %d`)" % (args.phase, entry["reason"], args.phase))
    for note in notes:
        print("  ! " + note)
    return 0


def cmd_phase_extract(args):
    store = Store(_root(args))
    task = _task(store)
    if not task.get("plan"):
        raise MachineError("no plan -- `ai-team plan generate` first")
    plan = load_plan(store.abs(task["plan"]))
    out_rel = os.path.join(AI_TEAM_DIR, "plans", task["task"], "phase-%d.md" % args.n)
    write_text(store.abs(out_rel), render_phase(plan, args.n, task["plan"]))
    Machine(store).record_baseline(task, args.n)
    print(out_rel)
    return 0


def cmd_phase_done(args):
    store = Store(_root(args))
    task = _task(store)
    phase = Machine(store).phase_done(task, args.n, args.commit)
    print("phase %d committed: %s" % (args.n, phase["commit"]))
    return 0


def cmd_tier(args):
    store = Store(_root(args))
    task = _task(store)
    phase = Machine(store).declare_tier(task, args.phase, args.tier, args.reason, args.word)
    print("phase %d: tier %d (%s)" % (args.phase, phase["tier"], phase["tier_reason"]))
    if phase["tier"] == 0 and phase.get("tier_word"):
        print("review off on the user's word: \"%s\" -- stored on the phase; `commit-check` will say so" % printable_word(phase["tier_word"]))
    return 0


def cmd_acquire(args):
    store = Store(_root(args))
    task = _task(store, args.task, allow_done=(args.kind == "retro"))
    machine = Machine(store)
    notes = []
    ticket = machine.acquire(task, args.kind, args.phase, by=args.by, word=args.word, notes=notes)
    line = "ticket %s issued: %s" % (ticket["id"], ticket["kind"])
    if ticket["phase"] is not None:
        line += " phase %d attempt %s" % (ticket["phase"], ticket["attempt"])
    if ticket["kind"] == "implementer" and ticket_by(ticket) == "orchestrator":
        line += " by orchestrator"
    print(line)
    for note in notes:
        print(note)
    hint = machine.attempt_hint(task, ticket)
    if hint:
        print(hint)
    if ticket["kind"] in LENS_KINDS:
        for scope_line in machine.lens_scope_lines(task, ticket) + machine.lens_check_lines(task, ticket):
            print(scope_line)
    if ticket["kind"] == "implementer" and ticket_by(ticket) == "orchestrator":
        note = machine.note_path(task, ticket)
        print("settle with: ai-team settle %s --outcome <ok|warning|needs_input|blocked|failed|infra-death> --model <your own model> --report %s "
              "[--check-timeout <s>] -- no harness figures; at ok or warning the machine runs the phase's checks, so give the Bash call a timeout "
              "above the longest check" % (ticket["id"], note))
        return 0
    print("settle with: ai-team settle %s --outcome <ok|warning|needs_input|blocked|failed|infra-death> --model <m> [--tokens <n> --tool-uses <n> --duration <s>]%s"
          % (ticket["id"], " --report <path.md>" if ticket["kind"] in ("reviewer", "security-audit", "scout-scope", "scout-map") else ""))
    return 0


def cmd_settle(args):
    store = Store(_root(args))
    task = _task(store, args.task, allow_done=True)
    if not 1 <= args.check_timeout <= MAX_CHECK_TIMEOUT_S:
        raise MachineError("--check-timeout takes 1 to %d seconds per check (got %d) -- pass `--check-timeout 600`, or leave it out for the default"
                           % (MAX_CHECK_TIMEOUT_S, args.check_timeout), 2)
    ticket, notes = Machine(store).settle(
        task, args.ticket, args.outcome, model=args.model, tokens=args.tokens, tool_uses=args.tool_uses,
        duration_s=args.duration, report=args.report, defer=[d for d in (args.defer or "").split(",") if d],
        check_timeout_s=args.check_timeout,
    )
    line = "ticket %s settled: %s" % (ticket["id"], ticket["outcome"])
    if ticket["verdict"]:
        line += " · verdict %s · %d finding(s)" % (ticket["verdict"], len(ticket["findings"] or []))
    print(line)
    for note in notes:
        print(note)
    return 0


def cmd_figures(args):
    store = Store(_root(args))
    task = _task(store, args.task, allow_done=True)
    ticket = Machine(store).figures(
        task, args.ticket, tokens=args.tokens, tool_uses=args.tool_uses, duration_s=args.duration)
    print("task %s ticket %s figures recorded: %d tokens · %d tool uses · %ds"
          % (task["task"], ticket["id"], ticket["tokens"], ticket["tool_uses"], ticket["duration_s"]))
    return 0


def cmd_ruling(args):
    store = Store(_root(args))
    task = _task(store)
    entry = Machine(store).ruling(task, args.ticket, args.finding, args.text, args.cost_if_wrong)
    print("ruling recorded for %s %s at %s" % (entry["ticket"], entry["finding"], entry["at"]))
    return 0


def cmd_commit_check(args):
    store = Store(_root(args))
    task = _task(store)
    notes = []
    ok, reasons = Machine(store).commit_check(task, args.phase, compare_tree=True, notes=notes)
    if ok:
        print("phase %d may be committed -- stage its files, `git commit`, then `ai-team phase done %d --commit <hash>`" % (args.phase, args.phase))
    else:
        print("phase %d may NOT be committed:" % args.phase)
        for reason in reasons:
            print("  - " + reason)
    for note in notes:
        print(note)
    return 0 if ok else 1


def cmd_debt_fix(args):
    store = Store(_root(args))
    flipped = debt_fix(os.path.join(store.ai_team, "tech-debt.md"), args.match, args.commit)
    print("%d row(s) flipped to fixed (%s)" % (flipped, args.commit))
    return 0 if flipped else 1


def cmd_pause(args):
    store = Store(_root(args))
    task = _task(store)
    Machine(store).pause(task, args.question)
    print("task %s paused%s" % (task["task"], " · question: %s" % args.question if args.question else ""))
    return 0


def cmd_resume(args):
    store = Store(_root(args))
    if args.task:
        task = store.load(args.task)
    else:
        paused = store.paused()
        if len(paused) != 1:
            raise MachineError("say which task: %s" % (", ".join(t["task"] for t in paused) or "none paused"))
        task = paused[0]
    Machine(store).resume(task)
    print("task %s resumed" % task["task"])
    return 0


def cmd_close(args):
    store = Store(_root(args))
    task = _task(store)
    machine = Machine(store)
    balance = machine.close(task)
    print("task %s done · %d tickets · %d tokens · %d attempts" % (task["task"], balance["tickets"], balance["tokens"], balance["attempts"]))
    for line in machine.figureless(task):
        print(line)
    print("next: `ai-team acquire retro` when a retrospective is wanted")
    return 0


def cmd_receipt_check(args):
    code, out, err, _ = validate_report(args.file, args.project_root)
    for line in out:
        print(line)
    for line in err:
        sys.stderr.write(line + "\n")
    return code


def cmd_summary(args):
    if args.last is not None and args.last < 1:
        raise MachineError("--last must be a positive number of tasks (got %d) -- pass `--last 3` or leave it out" % args.last, 2)
    print("\n".join(summarize(Store(_root(args)).list_tasks(), args.last)))
    return 0


def cmd_hook(args):
    return hook.main(args.event)


# --- parser ------------------------------------------------------------------------
def build_parser():
    parser = argparse.ArgumentParser(prog="ai-team", description="ai-team task state machine (see _shared/machine.md)")
    parser.add_argument("--root", help="project root (default: walk up from the working directory to .ai-team/)")
    sub = parser.add_subparsers(dest="verb", required=True)

    p = sub.add_parser("status", help="task in progress and what is allowed now")
    p.add_argument("--json", action="store_true")
    p.add_argument("--task")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("new", help="create a task")
    p.add_argument("slug")
    p.add_argument("--kind", choices=("bounded", "large"), required=True)
    p.add_argument("--design")
    p.set_defaults(func=cmd_new)

    design = sub.add_parser("design", help="design verbs").add_subparsers(dest="design_verb", required=True)
    p = design.add_parser("attach", help="record a draft design as the task's design (before the threat-model)")
    p.add_argument("path")
    p.set_defaults(func=cmd_design_attach)
    p = design.add_parser("check", help="prove a design file is complete (any directory, writes nothing)")
    p.add_argument("path")
    p.set_defaults(func=cmd_design_check)
    p = design.add_parser("amend", help="add a decision to the approved design mid-task (design file, plan constraints, task JSON)")
    p.add_argument("--phase", type=int, required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--decision", action="append", required=True, help="the decision text, one line; repeatable")
    p.add_argument("--file", action="append", help="a file the decision makes the phase touch (widens expected files and roots like `plan amend --file`); repeatable")
    p.add_argument("--no-files", help="why the decision makes the phase touch no file; exactly one of --file or --no-files is required")
    p.set_defaults(func=cmd_design_amend)
    p = design.add_parser("approve", help="flip a design to approved (after the user's yes)")
    p.add_argument("path")
    p.set_defaults(func=cmd_design_approve)

    plan = sub.add_parser("plan", help="plan verbs").add_subparsers(dest="plan_verb", required=True)
    p = plan.add_parser("generate", help="generate the plan from the design (+ scope report) or four inline lines")
    p.add_argument("--scope", help="scout scope report (.md with a final json block)")
    p.add_argument("--scope-skipped", help="why the scope pass is skipped")
    p.add_argument("--objective")
    p.add_argument("--decision", action="append")
    p.add_argument("--check", action="append", help="a command the machine runs now and records as calibrated; pairs with one --failure")
    p.add_argument("--failure", action="append", help="how the paired --check fails: a known failure's signature if it is green today, why it is red today otherwise")
    p.add_argument("--check-timeout", type=int, default=DEFAULT_TIMEOUT_S, help="seconds per --check run (default %d)" % DEFAULT_TIMEOUT_S)
    p.add_argument("--out-of-scope", action="append")
    p.add_argument("--file", action="append")
    p.set_defaults(func=cmd_plan_generate)
    p = plan.add_parser("amend", help="widen a phase with a recorded reason")
    p.add_argument("--phase", type=int, required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--file", action="append")
    p.add_argument("--check", action="append", help="a command the machine runs now and records as calibrated; pairs with one --failure")
    p.add_argument("--failure", action="append", help="how the paired --check fails: a known failure's signature if it is green today, why it is red today otherwise")
    p.add_argument("--check-timeout", type=int, default=DEFAULT_TIMEOUT_S, help="seconds per --check run (default %d)" % DEFAULT_TIMEOUT_S)
    p.set_defaults(func=cmd_plan_amend)

    phase = sub.add_parser("phase", help="phase verbs").add_subparsers(dest="phase_verb", required=True)
    p = phase.add_parser("extract", help="write the implementer's phase file")
    p.add_argument("n", type=int)
    p.set_defaults(func=cmd_phase_extract)
    p = phase.add_parser("done", help="record the phase's commit")
    p.add_argument("n", type=int)
    p.add_argument("--commit", required=True)
    p.set_defaults(func=cmd_phase_done)

    p = sub.add_parser("tier", help="declare the evidence tier of a phase's diff")
    p.add_argument("tier", type=int, choices=(0, 1, 2))
    p.add_argument("--phase", type=int, required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--word", help="the user's own words turning the review off; goes with tier 0, stored on the phase")
    p.set_defaults(func=cmd_tier)

    p = sub.add_parser("acquire", help="ask for a ticket")
    p.add_argument("kind", choices=TICKET_KINDS)
    p.add_argument("--phase", type=int)
    p.add_argument("--task")
    p.add_argument("--by", choices=ROUTES, help="implementer only: who works under the ticket; default the route in force (the latest implementer ticket's `by`)")
    p.add_argument("--word", help="implementer only: the user's own words moving the task to the other route; required with a --by that changes it, stored on the ticket")
    p.set_defaults(func=cmd_acquire)

    p = sub.add_parser("settle", help="close a ticket; the harness figures come with it or later with `figures` (an orchestrator's ticket holds none)")
    p.add_argument("ticket")
    p.add_argument("--outcome", required=True)
    p.add_argument("--model")
    p.add_argument("--tokens", type=int)
    p.add_argument("--tool-uses", type=int)
    p.add_argument("--duration", type=int)
    p.add_argument("--report")
    p.add_argument("--defer", help="comma-separated finding ids to park in tech-debt.md")
    p.add_argument("--check-timeout", type=int, default=DEFAULT_TIMEOUT_S,
                   help="seconds per acceptance check the machine runs when it settles an orchestrator's ticket (default %d)" % DEFAULT_TIMEOUT_S)
    p.add_argument("--task")
    p.set_defaults(func=cmd_settle)

    p = sub.add_parser("figures", help="record or replace the harness figures of a settled ticket")
    p.add_argument("ticket")
    p.add_argument("--tokens", type=int)
    p.add_argument("--tool-uses", type=int)
    p.add_argument("--duration", type=int, help="seconds")
    p.add_argument("--task")
    p.set_defaults(func=cmd_figures)

    p = sub.add_parser("ruling", help="adjudicate one open finding")
    p.add_argument("ticket")
    p.add_argument("--finding", required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--cost-if-wrong", required=True)
    p.set_defaults(func=cmd_ruling)

    p = sub.add_parser("commit-check", help="exit 0 when the phase may be committed")
    p.add_argument("--phase", type=int, required=True)
    p.set_defaults(func=cmd_commit_check)

    debt = sub.add_parser("debt", help="tech-debt verbs").add_subparsers(dest="debt_verb", required=True)
    p = debt.add_parser("fix", help="flip matching open rows to fixed (<hash>)")
    p.add_argument("--match", required=True)
    p.add_argument("--commit", required=True)
    p.set_defaults(func=cmd_debt_fix)

    p = sub.add_parser("pause", help="park the active task")
    p.add_argument("--question")
    p.set_defaults(func=cmd_pause)
    p = sub.add_parser("resume", help="reactivate a paused task")
    p.add_argument("task", nargs="?")
    p.set_defaults(func=cmd_resume)
    p = sub.add_parser("close", help="every phase committed → done")
    p.set_defaults(func=cmd_close)

    receipt = sub.add_parser("receipt", help="receipt verbs").add_subparsers(dest="receipt_verb", required=True)
    p = receipt.add_parser("check", help="validate a review report's receipt block")
    p.add_argument("file")
    p.add_argument("project_root", nargs="?", default=".")
    p.set_defaults(func=cmd_receipt_check)

    p = sub.add_parser("summary", help="what the project's recorded tasks add up to (read-only)")
    p.add_argument("--last", type=int, help="only the N most recent tasks")
    p.set_defaults(func=cmd_summary)

    p = sub.add_parser("hook", help="Claude Code hook entry point (JSON on stdin)")
    p.add_argument("event", choices=("pre-tool-use", "session-start"))
    p.set_defaults(func=cmd_hook)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except MachineError as exc:
        sys.stderr.write("ai-team: %s\n" % exc)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
