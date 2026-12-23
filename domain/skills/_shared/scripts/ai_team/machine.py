"""Ticket conditions, attempts, settlement, commit gate, status. The judgment stays with the
orchestrator; what must always happen lives here (design note §8, §10, §13, §14).
"""

import hashlib
import os
import subprocess
import unicodedata

from ai_team import debt, engram, worktree
from ai_team.calibration import DEFAULT_TIMEOUT_S, calibrate_by_running, expected_exit
from ai_team.design import load_design, set_frontmatter
from ai_team.plan import load_plan, load_scope_report, phase_of, printable_line
from ai_team.receipt import closed_of, derived_verdict, findings_of, validate_report
from ai_team.store import MachineError, utc_now

TICKET_KINDS = ("scout-map", "security-threat-model", "scout-scope", "implementer", "reviewer", "security-audit", "retro")
LENS_KINDS = ("reviewer", "security-audit")
SEVERITY_RANK = {"MINOR": 0, "MAJOR": 1, "CRITICAL": 2}
GATED_SEVERITIES = ("MAJOR", "CRITICAL")
OUTCOMES = ("ok", "warning", "needs_input", "blocked", "failed", "infra-death")
GOOD = ("ok", "warning")
MAX_ATTEMPTS = 6
RESUME_ATTEMPTS = (2, 3, 4)
FRESH_STRONGER_ATTEMPTS = (5, 6)
AGENT_KINDS = {
    "organic-scout": ("scout-map", "scout-scope"),
    "organic-security": ("security-threat-model", "security-audit"),
    "organic-implementer": ("implementer",),
    "organic-reviewer": ("reviewer",),
    "organic-retro": ("retro",),
}
_UNSET = object()
CARDS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "cards")


def _nfc(value):
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else value


WORD_LIMIT = 200


def one_line(text):
    """Whitespace runs, newlines included, collapse to one space: a stored line is one line."""
    return " ".join(text.split())


def printable_word(text):
    """The user's stored review-off words as one printed line: whitespace collapsed, at most
    WORD_LIMIT characters, every character printable -- the rule `declare_tier` accepts a word by.
    A stored value that breaks it (written by hand into the task JSON) prints with its
    non-printable characters escaped, and the escaped line still fits the limit."""
    out, size = [], 0
    for char in one_line(str(text)):
        shown = char if char.isprintable() else char.encode("unicode_escape").decode("ascii")
        if size + len(shown) > WORD_LIMIT:
            break
        out.append(shown)
        size += len(shown)
    return "".join(out)


def user_word(word, purpose):
    """The user's own words, stored as one line: whitespace collapsed, at most WORD_LIMIT printable characters.
    `purpose` completes "the user's own words for ..." in the refusal (exit 2: a flag misused)."""
    word = one_line(word)
    if not word:
        raise MachineError("--word carries the user's own words for %s -- quote them, or leave --word out" % purpose, 2)
    if not word.isprintable():
        shown = "".join(c if c.isprintable() else c.encode("unicode_escape").decode("ascii") for c in word[:WORD_LIMIT])
        raise MachineError("--word holds a character that is not printable (in %s) -- quote the user's words again with printable characters only, "
                           "on one line" % shown, 2)
    if len(word) > WORD_LIMIT:
        raise MachineError("--word is at most %d characters (got %d) -- quote the user's words shortened to that, on one line"
                           % (WORD_LIMIT, len(word)), 2)
    return word


ROUTES = ("orchestrator", "agent")


def ticket_by(ticket):
    """Who works under an implementer ticket: `orchestrator` or `agent`. A ticket without the field
    (written before the route existed) reads as the agent's, wherever it is read."""
    return "orchestrator" if ticket.get("by") == "orchestrator" else "agent"


def _orchestrators(ticket):
    return ticket["kind"] == "implementer" and ticket_by(ticket) == "orchestrator"


def check_line(check):
    """One recorded check result as one printed line: the command, the exit it expected, the exit it gave
    (RED when they differ) and the digest. Command and digest come from the plan and from process output,
    so both print through `printable_line`: one line, non-printable characters escaped, nothing cut (the
    verdict of a long command sits at its end)."""
    code, expected = check["exit_code"], check["expected_exit"]
    return "check `%s`: expected exit %d, exit %d%s -- %s" % (
        printable_line(check["command"]), expected, code, " (RED)" if code != expected else "", printable_line(check["digest"]))


def _int_field(name, value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise MachineError("--%s must be a non-negative integer (got %r)" % (name, value), 2)
    return value


FIGURE_FLAGS = (("tokens", "--tokens"), ("tool_uses", "--tool-uses"), ("duration_s", "--duration"))


def _figures(tokens, tool_uses, duration_s):
    """The three harness figures as one set: all three given (each a non-negative integer) or none
    of them (stored as null, shown as `not recorded`). A partial set is refused, naming the missing
    flags and the verb that records them."""
    given = {"tokens": tokens, "tool_uses": tool_uses, "duration_s": duration_s}
    if all(value is None for value in given.values()):
        return None, None, None
    missing = [flag for key, flag in FIGURE_FLAGS if given[key] is None]
    if missing:
        raise MachineError(
            "the figures come as a set of three: missing %s -- pass all of --tokens --tool-uses --duration, or none "
            "of them and record them later with `ai-team figures <ticket> --tokens <n> --tool-uses <n> --duration <s>`"
            % " ".join(missing), 2)
    return (_int_field("tokens", tokens), _int_field("tool-uses", tool_uses), _int_field("duration", duration_s))


class Machine:
    def __init__(self, store):
        self.store = store

    # --- lookups -------------------------------------------------------------------
    def design_of(self, task):
        """The task's design, or None: none recorded, no regular file at its path, or a file that cannot be read
        or decoded -- `status` then says `unreadable` and the hooks keep answering."""
        if not task.get("design"):
            return None
        path = self.store.abs(task["design"])
        if not os.path.isfile(path):
            return None
        try:
            return load_design(path)
        except MachineError:
            return None

    def _refuse_unreadable_design(self, task):
        """A design that is there and cannot be read ends `acquire` with its path and the read error (exit 2),
        where `design_of` would let the ticket conditions call it missing or not approved."""
        if task.get("design") and os.path.isfile(self.store.abs(task["design"])):
            load_design(self.store.abs(task["design"]))

    def phase(self, task, n):
        for phase in task["phases"]:
            if phase["n"] == n:
                return phase
        raise MachineError("task %s has no phase %s (phases: %s)" % (
            task["task"], n, ", ".join(str(p["n"]) for p in task["phases"]) or "none -- run `ai-team plan generate`"))

    def current_phase(self, task):
        for phase in task["phases"]:
            if phase["status"] != "committed":
                return phase
        return None

    def open_tickets(self, task):
        return [t for t in task["tickets"] if t["settled_at"] is None]

    def tickets(self, task, kind, phase=None, attempt=None, settled=None):
        out = []
        for ticket in task["tickets"]:
            if ticket["kind"] != kind:
                continue
            if phase is not None and ticket["phase"] != phase:
                continue
            if attempt is not None and ticket["attempt"] != attempt:
                continue
            if settled is True and ticket["settled_at"] is None:
                continue
            if settled is False and ticket["settled_at"] is not None:
                continue
            out.append(ticket)
        return out

    def ticket(self, task, ticket_id):
        for ticket in task["tickets"]:
            if ticket["id"] == ticket_id:
                return ticket
        raise MachineError("task %s has no ticket %s" % (task["task"], ticket_id))

    # --- conditions ----------------------------------------------------------------
    def conditions(self, task, kind, phase_n, by=None, word=None):
        """Every reason the ticket cannot be issued now; an empty list means allowed. `by` and `word` are the
        flags of `acquire implementer` (`--by`, `--word`)."""
        if kind not in TICKET_KINDS:
            return ["unknown ticket kind %r (kinds: %s)" % (kind, ", ".join(TICKET_KINDS))]
        missing = []
        if kind == "retro":
            if task["status"] != "done":
                missing.append("task is %s -- retro runs after `ai-team close`" % task["status"])
        elif task["status"] != "active":
            missing.append("task is %s -- `ai-team resume` first" % task["status"])

        opens = self.open_tickets(task)
        if kind == "scout-map":
            blocking = [t for t in opens if t["kind"] != "scout-map"]
        else:
            # one ticket at a time -- the two review lenses included: they audit one working
            # tree, and a mutation probe by one is a phantom defect for the other
            blocking = opens
        for ticket in blocking:
            missing.append("ticket %s (%s) is open -- settle it first" % (ticket["id"], ticket["kind"]))

        design = self.design_of(task)
        if kind == "security-threat-model":
            if design is None:
                missing.append("no design file (task.design is %r) -- `ai-team design attach <path>` records the draft design" % task.get("design"))
            else:
                if design["status"] == "approved":
                    missing.append("the design is already approved -- the threat-model runs on the draft")
                if design["security"] != "pending":
                    missing.append("design frontmatter says security: %s -- a threat-model needs security: pending" % design["security"])
        elif kind == "scout-scope":
            if design is None or design["status"] != "approved":
                missing.append("design must be approved (`ai-team design approve <path>`)")
        elif kind == "implementer":
            missing += self._implementer_conditions(task, design, phase_n)
            missing += self._route_conditions(task, phase_n, by, word)
        elif kind in LENS_KINDS:
            missing += self._lens_conditions(task, kind, phase_n)
        if kind != "implementer" and (by is not None or word is not None):
            missing.append("--by and --word belong to `acquire implementer` (they name who implements a phase) -- leave them out of `acquire %s`" % kind)
        return missing

    def default_route(self, task):
        """The route of a task that holds no implementer ticket yet: the orchestrator's on a bounded task, the agent's on
        a large one. A task in flight keeps the route its tickets name when this changes, since `route_in_force` reads
        the tickets first."""
        return "orchestrator" if task["kind"] == "bounded" else "agent"

    def route_in_force(self, task):
        """`(by, words)`: who implements under the next implementer ticket -- the `by` of the task's latest implementer
        ticket, whatever its phase -- and the user's words that set it, found on the latest ticket of the unbroken run of
        that route that carries any (None when none was given)."""
        issued = self.tickets(task, "implementer")
        if not issued:
            return self.default_route(task), None
        route = ticket_by(issued[-1])
        for ticket in reversed(issued):
            if ticket_by(ticket) != route:
                break
            if ticket.get("by_word"):
                return route, ticket["by_word"]
        return route, None

    def _route_conditions(self, task, phase_n, by, word):
        """`--by` names who implements this attempt. The route in force is the default; naming the other route is the
        user's word and carries it in `--word`."""
        phase = "--phase %d" % phase_n if phase_n is not None else "--phase <n>"
        if by is None:
            if word is None:
                return []
            return ["--word goes with --by: it carries the user's words for the route you name -- `ai-team acquire implementer %s --by <orchestrator|agent> --word \"<the user's words>\"`" % phase]
        if by not in ROUTES:
            return ["--by is `orchestrator` or `agent` (got %r)" % by]
        in_force, _ = self.route_in_force(task)
        if by != in_force and word is None:
            return ["the route in force is `%s`; `--by %s` changes it, and only the user's words do that -- "
                    "`ai-team acquire implementer %s --by %s --word \"<the user's words>\"`" % (in_force, by, phase, by)]
        return []

    def _implementer_conditions(self, task, design, phase_n):
        missing = []
        if task["kind"] == "large":
            if design is None or design["status"] != "approved":
                missing.append("large task: the design must be approved first")
            if not task.get("scope_report") and not task.get("scope_skipped"):
                missing.append("large task: settle a scout-scope ticket with --report, or `plan generate --scope-skipped \"<why>\"`")
        if not task.get("plan") or not task["phases"]:
            missing.append("no plan yet -- `ai-team plan generate`")
            return missing
        if phase_n is None:
            missing.append("--phase n is required")
            return missing
        try:
            phase = self.phase(task, phase_n)
        except MachineError as exc:
            return missing + [str(exc)]
        if phase["status"] == "committed":
            missing.append("phase %d is already committed" % phase_n)
        for earlier in task["phases"]:
            if earlier["n"] < phase_n and earlier["status"] != "committed":
                missing.append("phase %d is not committed yet -- phases are delivered in order" % earlier["n"])
        if phase["attempts"] >= MAX_ATTEMPTS:
            missing.append(
                "phase %d has used its %d attempts -- reopen the design (set `status: draft`, amend `%s`, `design approve` on the "
                "user's yes, `plan generate`)"
                % (phase_n, MAX_ATTEMPTS, task.get("design") or "the design")
            )
        return missing + self._calibrated_check_conditions(task, phase_n)

    def _calibrated_check_conditions(self, task, phase_n):
        """A phase reaches an implementer only with at least one calibrated acceptance check:
        a phase whose every check was demoted to an open question would settle `ok` having
        verified nothing."""
        try:
            phase = phase_of(load_plan(self.store.abs(task["plan"])), phase_n)
        except MachineError as exc:
            return [str(exc)]
        if phase["acceptance_checks"]:
            return []
        demoted = [q for q in phase["open_questions"] if q.startswith("not calibrated:")]
        return [
            "phase %d has no calibrated acceptance check -- %s. Run one yourself and record it: "
            "`ai-team plan amend --phase %d --reason \"...\" --check \"<cmd>\" --failure \"<how it fails>\"`"
            % (phase_n, "; ".join(demoted) if demoted else "the plan declares none", phase_n)
        ]

    def _lens_conditions(self, task, kind, phase_n):
        missing = []
        if phase_n is None:
            return ["--phase n is required"]
        try:
            phase = self.phase(task, phase_n)
        except MachineError as exc:
            return [str(exc)]
        if phase["tier"] is None:
            missing.append("tier not declared for phase %d -- `ai-team tier --phase %d <0|1|2> --reason \"...\"`" % (phase_n, phase_n))
        elif phase["tier"] == 0:
            missing.append("phase %d is tier 0 -- no reviewer; run `ai-team commit-check --phase %d`" % (phase_n, phase_n))
        elif kind == "security-audit" and phase["tier"] != 2:
            missing.append("phase %d is tier %d -- security-audit runs at tier 2 only" % (phase_n, phase["tier"]))
        attempt = phase["attempts"]
        impl = self._latest(self.tickets(task, "implementer", phase_n, attempt, settled=True))
        if attempt == 0 or impl is None:
            missing.append("no settled implementer ticket for phase %d attempt %d" % (phase_n, attempt))
        elif impl["outcome"] not in GOOD:
            missing.append("implementer attempt %d settled %s -- a lens reviews an ok/warning candidate" % (attempt, impl["outcome"]))
        done = self._latest(self.tickets(task, kind, phase_n, attempt, settled=True))
        if done is not None and done["verdict"] is not None:
            missing.append("%s already settled for attempt %d (%s) -- next: `ai-team acquire implementer --phase %d` or `commit-check`"
                           % (kind, attempt, done["verdict"], phase_n))
        return missing

    @staticmethod
    def _latest(tickets):
        return tickets[-1] if tickets else None

    def _tree_unchanged_since_implementer(self, task, ticket, tree):
        """A lens settles on the tree the implementer settled: the fingerprint recorded on the
        implementer ticket of the same attempt must match the tree now."""
        impl = self._latest(self.tickets(task, "implementer", ticket["phase"], ticket["attempt"], settled=True))
        if impl is None or not impl.get("tree") or tree is None or impl["tree"] == tree:
            return
        changed = worktree.changed_between(self.store.root, impl["tree"], tree)
        restore = worktree.restore_commands(impl["tree"], changed)
        raise MachineError(
            "the working tree changed while ticket %s was open -- %s. A lens leaves the tree exactly as the "
            "implementer settled it (a mutation probe ends with a byte-for-byte restore). The ticket stays open; "
            "restore, then settle again:\n  %s"
            % (ticket["id"], worktree.describe(changed) if changed else "paths unknown",
               "\n  ".join(restore) if restore else "(git could not name the paths: compare against `git status`)"))

    # --- verbs ---------------------------------------------------------------------
    def acquire(self, task, kind, phase_n, by=None, word=None, notes=None):
        if kind in ("scout-map", "security-threat-model", "scout-scope", "retro"):
            phase_n = None
        elif phase_n is None:
            current = self.current_phase(task)
            phase_n = current["n"] if current else None
        if word is not None:
            word = user_word(word, "changing the route")
        if kind in ("security-threat-model", "scout-scope", "implementer"):
            self._refuse_unreadable_design(task)
        missing = self.conditions(task, kind, phase_n, by, word)
        if missing:
            raise MachineError("acquire %s refused:\n  - %s" % (kind, "\n  - ".join(missing)))
        attempt = None
        route = None
        issue_tree = None
        if kind == "implementer":
            phase = self.phase(task, phase_n)
            route = by or self.route_in_force(task)[0]
            if route == "orchestrator":
                issue_tree = worktree.fingerprint(self.store.root)  # the tree the attempt starts from: its `infra-death` is compared with it
                if issue_tree is None:
                    raise MachineError(
                        "acquire implementer refused: the ticket would be the orchestrator's, and git cannot fingerprint the working tree, so it "
                        "could not hold the tree of its issue and its phase could not hold a baseline: %s; then run the same `ai-team acquire "
                        "implementer --phase %d ...` again" % (self._fingerprint_cause(), phase_n))
                if not self._record_baseline(phase, issue_tree) and not phase.get("baseline"):
                    head = self._head_tree()
                    if head is None:  # fingerprint above needed HEAD, so this is a race: refuse as the unreadable tree does
                        raise MachineError("acquire implementer refused: git cannot read the tree of the last commit (HEAD): %s; then run the same "
                                           "`ai-team acquire implementer --phase %d ...` again" % (self._fingerprint_cause(), phase_n))
                    phase["baseline"] = head
                    if notes is not None:
                        notes.append("phase %d had no baseline (its first attempt could not record one): the tree of the last commit is its baseline now, "
                                     "so every path that differs from the last commit counts as changed by the phase, the work of earlier attempts "
                                     "included" % phase_n)
            else:
                self._record_baseline(phase)  # fingerprints only for the phase's first attempt, when it has no baseline yet
            phase["attempts"] += 1
            phase["status"] = "implementing"
            attempt = phase["attempts"]
        elif kind in LENS_KINDS:
            phase = self.phase(task, phase_n)
            phase["status"] = "reviewing"
            attempt = phase["attempts"]
        ticket = {
            "id": "t%d" % (len(task["tickets"]) + 1),
            "kind": kind,
            "phase": phase_n,
            "attempt": attempt,
            "issued_at": utc_now(),
            "settled_at": None,
            "outcome": None,
            "model": None,
            "tokens": None,
            "tool_uses": None,
            "duration_s": None,
            "report": None,
            "verdict": None,
            "findings": None,
            "deferred": [],
            "tree": None,
        }
        if kind == "implementer":
            ticket["by"] = route
            if word is not None:
                ticket["by_word"] = word
            if route == "orchestrator":
                ticket["issue_tree"] = issue_tree
        task["tickets"].append(ticket)
        self.store.save(task)
        return ticket

    def _head_tree(self):
        """The tree id of the last commit (HEAD), or None when git cannot read it."""
        done = subprocess.run(["git", "-C", self.store.root, "rev-parse", "--verify", "--quiet", "HEAD^{tree}"],
                              capture_output=True, text=True, check=False)
        tree = done.stdout.strip()
        return tree if done.returncode == 0 and worktree.is_tree_id(tree) else None

    def _record_baseline(self, phase, tree=_UNSET):
        """The phase's baseline is the tree at its first `phase extract` or first `acquire
        implementer`, whichever comes first, and is written once: a phase past its first attempt
        or one that already holds a baseline keeps what it has. A tree git cannot fingerprint
        leaves the phase without one. Returns whether a baseline was written (the caller saves)."""
        if phase.get("baseline") or phase["attempts"] > 0:
            return False
        if tree is _UNSET:
            tree = worktree.fingerprint(self.store.root)
        if tree is None:
            return False
        phase["baseline"] = tree
        return True

    def record_baseline(self, task, phase_n):
        if self._record_baseline(self.phase(task, phase_n)):
            self.store.save(task)

    def open_ticket_id(self, task, phase_n):
        """The id of the ticket open on phase n -- the implementer's when there is one -- else None."""
        opens = [t for t in self.open_tickets(task) if t["phase"] == phase_n]
        chosen = [t for t in opens if t["kind"] == "implementer"] or opens
        return chosen[0]["id"] if chosen else None

    def _expected_paths(self, task, phase_n):
        """The expected-file paths of the plan's phase; MachineError when the plan cannot be read."""
        if not task.get("plan"):
            raise MachineError("the task has no plan")
        try:
            return [f["path"] for f in phase_of(load_plan(self.store.abs(task["plan"])), phase_n)["expected_files"]]
        except (KeyError, TypeError) as exc:
            raise MachineError("the plan's phase %d does not list its expected files (%s)" % (phase_n, exc))

    def phase_changes(self, task, phase, tree, strict=False):
        """`(entries, outside, notes)`: the `(status, path)` pairs the phase changed between its
        baseline and `tree`, those among them the plan's expected files do not cover, and the lines that
        say what could not be compared. A phase with no baseline is not a failure: the machine says so
        and lists nothing. With `strict` the comparison fails closed, raising a MachineError that names
        what is missing: the plan cannot be loaded, the phase has no expected files, or git cannot name
        the paths between a recorded baseline and the tree."""
        n = phase["n"]
        try:
            expected = self._expected_paths(task, n)
        except MachineError as exc:
            if strict:
                raise MachineError("the plan cannot be loaded, so the changed paths cannot be compared with the expected files: %s" % exc)
            return [], [], ["plan cannot be loaded: changed paths not compared"]
        if strict and not expected:
            raise MachineError("phase %d has no expected files, so a changed path has nothing to be compared with -- declare them: "
                               "`ai-team plan amend --phase %d --file <path> --reason \"<why>\"`" % (n, n))
        if tree is None:
            if strict:
                raise MachineError("git cannot fingerprint the working tree, so the changed paths cannot be compared -- make every file "
                                   "readable (`git -C %s add -A -n` names the one that fails), then run the verb again" % worktree.shell_quote(self.store.root))
            return [], [], ["tree not compared: git cannot fingerprint the working tree"]
        baseline = phase.get("baseline")
        if not baseline:
            return [], [], ["no baseline recorded for phase %d: changed paths not listed" % n]
        entries = worktree.phase_entries(self.store.root, baseline, tree)
        if entries is None:
            if strict:
                raise MachineError(
                    "git cannot name the paths phase %d changed: its baseline %s cannot be read, or git names no path for the two "
                    "trees that differ -- repair the object database (`git -C %s fsck`), then settle again"
                    % (n, baseline, worktree.shell_quote(self.store.root)))
            return [], [], ["baseline unreadable: changed paths not listed"]
        return entries, [path for _, path in entries if not worktree.covers(expected, path)], []

    def lens_scope_lines(self, task, ticket):
        """The lines `acquire` prints under a lens ticket: the group files -- the phase's expected
        files, then every path it changed (a deleted one marked, since a lens cannot read it) -- and
        the amendments made since the implementer ticket was issued, each with its files, reason and
        ticket. Never raises: the ticket is already issued, so what cannot be read is said instead."""
        phase = self.phase(task, ticket["phase"])
        impl = self._latest(self.tickets(task, "implementer", phase["n"], phase["attempts"], settled=True))
        try:
            expected = self._expected_paths(task, phase["n"])
        except MachineError as exc:
            return ["group_files: unknown -- the plan cannot be loaded (%s); read the phase file's expected files" % exc]
        entries, notes = [], []
        if impl is None or not impl.get("tree"):
            notes.append("tree not compared: the implementer ticket recorded no tree, so changed paths are not listed")
        else:
            entries, _, notes = self.phase_changes(task, phase, impl["tree"])
        status_of = {path: status for status, path in entries}
        listed = list(dict.fromkeys(worktree.strip_dot(path) for path in expected))
        listed += [path for _, path in entries if path not in listed]
        lines = list(notes)
        lines.append("group_files (the phase's expected files, then every path it changed outside them), one path per line, as named on disk:")
        lines.append("  a name in single quotes is that name read literally; a name in $'...' is bash escape form (\\xNN is one byte); "
                     "a [deleted] path is confirmed absent, not read")
        for path in listed:
            lines.append("  %s%s" % (worktree.display(path), "  [deleted]" if status_of.get(path) == "D" else ""))
        first = self._latest(self.tickets(task, "implementer", phase["n"])[:1])
        if first is not None:
            since = [a for a in phase.get("amendments") or [] if a.get("at", "") >= first["issued_at"]]
            if since:
                lines.append("amendments since ticket %s was issued, the phase's first implementer ticket (files the author added to the "
                             "plan are additions by the author):" % first["id"])
            for amendment in since:
                files = amendment.get("files") or []
                declared = ("files: " + ", ".join(worktree.display(f) for f in files)) if files else "no files"
                lines.append("  %s ticket %s: %s -- %s" % (amendment.get("at", "?"), amendment.get("ticket") or "none",
                                                           printable_word(amendment.get("reason", "")), declared))
        return lines

    def lens_check_lines(self, task, ticket):
        """The lines `acquire` prints under a lens ticket when the attempt under review was the orchestrator's: the
        checks the machine ran at its settle, as recorded, and the path of its implementation note. An
        agent's attempt prints nothing. Never raises."""
        phase = self.phase(task, ticket["phase"])
        impl = self._latest(self.tickets(task, "implementer", phase["n"], phase["attempts"], settled=True))
        if impl is None or not _orchestrators(impl):
            return []
        lines = ["the attempt under review is the orchestrator's (ticket %s): the machine's recorded results of the phase's checks, and its note:" % impl["id"]]
        try:
            lines += [check_line(c) for c in impl.get("checks") or []]
        except (KeyError, TypeError):
            lines.append("recorded checks unreadable: read the ticket's `checks` in the task JSON")
        if not impl.get("checks"):
            lines.append("no check results are recorded on it")
        lines.append("implementation note: %s (sha256 %s)" % (worktree.display(impl.get("report") or "none"), impl.get("report_sha256") or "none"))
        return lines

    def outside_lines(self, task, phase_n, outside):
        """The lines that word the paths `phase_changes` found outside the expected files: a path that
        equals an expected entry only after normalization gets the remedy that works (rename the file to
        the declared spelling), as does any name that is not in NFC (rename it to its NFC spelling) -- a
        declaration is stored in NFC and cannot cover either; every other path gets the `plan amend` line
        that declares it. Same words whichever route reads them."""
        expected = self._expected_paths(task, phase_n)
        twins = {path: worktree.spelling_twin(expected, path) for path in outside}
        lines = []
        for path in outside:
            if twins[path] is not None:
                lines.append("changed under another spelling: %s equals the expected entry %s only after normalization -- rename the "
                             "file to the declared spelling (declarations are stored in NFC, so no declaration can cover it)"
                             % (worktree.display(path), worktree.display(twins[path])))
            elif not worktree.is_nfc(path):
                lines.append("changed under a name that is not in NFC: %s -- rename the file to its NFC spelling %s (declarations are "
                             "stored in NFC, so no declaration can cover it)" % (worktree.display(path), worktree.display(worktree.normalize(path))))
        plain = [path for path in outside if twins[path] is None and worktree.is_nfc(path)]
        if plain:
            lines.append("changed outside the expected files: %s -- declare what belongs to the phase with "
                         "`ai-team plan amend --phase %d --file <path> --reason \"<why>\"`"
                         % (", ".join(worktree.display(path) for path in plain), phase_n))
        return lines

    def _agent_settle_notes(self, task, ticket, outcome, tree):
        """What the settle of an implementer ticket prints about the paths the phase changed. It informs
        and refuses nothing: whatever the comparison could not do is said in a line."""
        if tree is None:
            return ["tree not compared: git cannot fingerprint the working tree"]
        if outcome not in GOOD:
            return []
        _, outside, notes = self.phase_changes(task, self.phase(task, ticket["phase"]), tree)
        if outside:
            notes += self.outside_lines(task, ticket["phase"], outside)
        return notes

    def attempt_hint(self, task, ticket):
        """The line printed under an issued ticket: how this attempt is worked."""
        kind, attempt = ticket["kind"], ticket["attempt"]
        if attempt is None:
            return None
        if kind == "implementer":
            if ticket_by(ticket) == "orchestrator":
                return ("attempt %d: you implement this phase yourself, under this ticket -- read the card %s, then settle the ticket "
                        "with your implementation note" % (attempt, self.card_path("implement")))
            if attempt in RESUME_ATTEMPTS:
                start = self._agent_run_start(task, ticket["phase"], attempt)
                if start is not None:
                    return "attempt %d: resume the attempt-%d implementer (SendMessage) with the findings" % (attempt, start)
                return ("attempt %d: fresh implementer (sonnet) -- the previous attempt was the orchestrator's, so no agent exists "
                        "to resume" % attempt)
            if attempt in FRESH_STRONGER_ATTEMPTS:
                return "attempt %d: fresh implementer on the stronger model (opus)" % attempt
            return "attempt 1: fresh implementer (sonnet)"
        if kind in LENS_KINDS and attempt >= 2:
            return self._lens_prior_hint(task, kind, ticket["phase"], attempt)
        return None

    def _agent_run_start(self, task, phase_n, attempt):
        """The attempt at which the agent resumable at `attempt` was launched: the first of the unbroken run of agent
        attempts that ends with the phase's previous one. None when the previous attempt was the orchestrator's (no
        agent exists to resume). A phase whose earlier tickets are not on record reads as an agent run from attempt 1."""
        def of(n):
            return self._latest(self.tickets(task, "implementer", phase_n, n))
        previous = of(attempt - 1)
        if previous is not None and _orchestrators(previous):
            return None
        start = attempt - 1
        while start > 1 and of(start - 1) is not None and not _orchestrators(of(start - 1)):
            start -= 1
        return start

    def _prior_lens_ticket(self, task, kind, phase_n, attempt):
        """The latest settled ticket of this lens kind and phase, from an earlier attempt, that
        carries a validated report -- skipping a report-less settlement (blocked/failed before
        reaching review). Shared by the attempt hint and the `closed` reconciliation (security
        MUST F-5: both read the same source)."""
        earlier = [t for t in self.tickets(task, kind, phase_n, settled=True) if t["attempt"] < attempt and t.get("report")]
        return earlier[-1] if earlier else None

    def _lens_prior_hint(self, task, kind, phase_n, attempt):
        """Attempt ≥ 2 of a lens is a delta pass over the earlier report -- when one exists. An
        earlier attempt that settled before reaching review left none, and the lens runs a full
        pass with `prior_report: none` instead of deducing that from an absent path."""
        prior = self._prior_lens_ticket(task, kind, phase_n, attempt)
        if prior is not None:
            return "attempt %d: delta pass -- inject prior_report %s and its delta_scope" % (attempt, prior["report"])
        impls = [t for t in self.tickets(task, "implementer", phase_n, settled=True) if t["attempt"] < attempt]
        why = "; ".join("attempt %d settled %s" % (t["attempt"], t["outcome"]) for t in impls) or "no earlier attempt reached review"
        return "attempt %d: full pass -- no earlier %s report exists for this phase (%s); inject prior_report: none" % (attempt, kind, why)

    def settle(self, task, ticket_id, outcome, model=None, tokens=None, tool_uses=None,
               duration_s=None, report=None, defer=(), check_timeout_s=DEFAULT_TIMEOUT_S):
        ticket = self.ticket(task, ticket_id)
        if ticket["settled_at"] is not None:
            raise MachineError("ticket %s was already settled at %s" % (ticket_id, ticket["settled_at"]))
        if outcome not in OUTCOMES:
            raise MachineError("--outcome must be one of %s (got %r)" % (", ".join(OUTCOMES), outcome), 2)
        kind = ticket["kind"]
        orchestrated = _orchestrators(ticket)
        if orchestrated:
            self._refuse_figures(ticket, tokens, tool_uses, duration_s)
        if outcome != "infra-death":
            if not model:
                raise MachineError("--model is required (the harness reports it)", 2)
            if not orchestrated:
                tokens, tool_uses, duration_s = _figures(tokens, tool_uses, duration_s)
        data = None
        notes = []
        report_rel = None
        report_sha256 = None
        if report:
            report_rel = self.store.rel(report)
            if orchestrated:
                self._check_note_path(task, ticket, report_rel)
            if not self.store.contained(report_rel) or not os.path.isfile(self.store.abs(report_rel)):
                raise MachineError("--report %s must be an existing file inside the project" % report_rel)
            if orchestrated:
                report_sha256 = self._note_digest(ticket, report_rel)
        elif orchestrated and outcome != "infra-death":
            raise MachineError(
                "an orchestrator ticket settled %s needs its implementation note (decisions taken, scenarios not demonstrated, risks, and "
                "the reason of an outcome other than ok): write it at %s and pass `--report %s`"
                % (outcome, self._note_path(task, ticket), self._note_path(task, ticket)))
        elif kind in LENS_KINDS + ("scout-scope",) and outcome in GOOD:
            raise MachineError("a %s ticket settled %s needs --report <path.md>" % (kind, outcome))
        if orchestrated and outcome == "infra-death":
            notes += self._refuse_moved_tree(task, ticket)
        checks = None
        if orchestrated and outcome in GOOD:
            checks = self._run_checks(task, ticket["phase"], check_timeout_s)  # before the fingerprint: a check may write files
        tree = None
        if kind == "implementer" or kind in LENS_KINDS:
            tree = worktree.fingerprint(self.store.root)
        if orchestrated and tree is None:
            raise self._unfingerprintable(ticket)
        if kind in LENS_KINDS:
            self._tree_unchanged_since_implementer(task, ticket, tree)
        if kind == "implementer" and not orchestrated:
            notes += self._agent_settle_notes(task, ticket, outcome, tree)
        if orchestrated and outcome in GOOD:
            notes += self._orchestrator_settle_gate(task, ticket, outcome, tree, checks)
        if kind in LENS_KINDS and report_rel:
            code, out, err, data = validate_report(self.store.abs(report_rel), self.store.root)
            if code != 0:
                raise MachineError("report %s does not validate -- the ticket stays open, relaunch the lens:\n%s"
                                   % (report_rel, "\n".join(out + err)), code)
            is_fragment = data.get("kind") == "security-fragment"
            if kind == "reviewer" and is_fragment:
                raise MachineError("a reviewer report must carry a full receipt, not a security fragment")
            if kind == "security-audit" and not is_fragment:
                raise MachineError('a security-audit report must carry a fragment (kind: "security-fragment")')
            ticket["verdict"] = derived_verdict(data)
            ticket["findings"] = findings_of(data)
            notes += self._reconcile_closed(task, ticket, kind, data)
            notes += out
        if kind == "scout-scope" and outcome in GOOD:
            try:
                load_scope_report(self.store.abs(report_rel))
            except MachineError as exc:
                raise MachineError("%s\n-- the ticket stays open, relaunch the scout with these lines" % exc)
            task["scope_report"] = report_rel
            task["scope_skipped"] = None
        if kind == "security-threat-model" and outcome in GOOD and task.get("design"):
            set_frontmatter(self.store.abs(task["design"]), {"security": "done"})
            notes.append("design frontmatter: security: done")
        if kind == "implementer" and outcome == "infra-death":
            self.phase(task, ticket["phase"])["attempts"] -= 1
            notes.append("infra-death does not count as an attempt")
        ticket.update({
            "settled_at": utc_now(), "outcome": outcome, "model": model, "tokens": tokens,
            "tool_uses": tool_uses, "duration_s": duration_s, "report": report_rel, "tree": tree,
        })
        if orchestrated:
            ticket["report_sha256"] = report_sha256
            if checks is not None:
                ticket["checks"] = checks
        if defer:
            if not ticket["findings"]:
                raise MachineError("--defer needs a lens ticket with a validated receipt")
            known = {f["id"]: f for f in ticket["findings"]}
            unknown = [d for d in defer if d not in known]
            if unknown:
                raise MachineError("--defer names findings not in the receipt: %s" % ", ".join(unknown))
            critical = [d for d in defer if known[d]["severity"] == "CRITICAL"]
            if critical:
                raise MachineError(
                    "--defer refuses CRITICAL %s -- a CRITICAL finding is ruled, never deferred: "
                    "`ai-team ruling %s --finding %s --text \"...\" --cost-if-wrong \"...\"`"
                    % (", ".join(critical), ticket_id, critical[0])
                )
            rows = debt.append_findings(os.path.join(self.store.ai_team, "tech-debt.md"), report_rel, [known[d] for d in defer])
            ticket["deferred"] = list(defer)
            notes.append("%d row(s) appended to .ai-team/tech-debt.md" % rows)
            engram.mirror(
                "ai-team debt: %s" % task["task"],
                "Deferred %s from %s (task %s)" % (", ".join(defer), report_rel, task["task"]),
                "decision", self.store.root,
            )
        self.store.save(task)
        return ticket, notes

    @staticmethod
    def _refuse_figures(ticket, tokens, tool_uses, duration_s):
        """An orchestrator ticket holds no harness figures: the machine records the times it observes."""
        given = [flag for (_, flag), value in zip(FIGURE_FLAGS, (tokens, tool_uses, duration_s)) if value is not None]
        if given:
            raise MachineError("ticket %s is the orchestrator's: it holds no harness figures, so %s is refused -- settle it without "
                               "--tokens --tool-uses --duration (the machine records when it was issued and settled)"
                               % (ticket["id"], " ".join(given)), 2)

    @staticmethod
    def _note_path(task, ticket):
        return ".ai-team/implementations/%s-phase-%d-attempt-%d.md" % (task["task"], ticket["phase"], ticket["attempt"])

    note_path = _note_path

    def _check_note_path(self, task, ticket, report_rel):
        """The implementation note is the attempt's own: exactly its path, never an earlier attempt's or another file."""
        expected = self._note_path(task, ticket)
        if report_rel != expected:
            raise MachineError("--report %s is not this attempt's implementation note -- the note of ticket %s (phase %d attempt %d) is "
                               "exactly `%s`: write it there and pass `--report %s`"
                               % (worktree.display(report_rel), ticket["id"], ticket["phase"], ticket["attempt"], expected, expected))

    def _note_digest(self, ticket, report_rel):
        path = self.store.abs(report_rel)
        if os.path.islink(path):
            raise MachineError("the implementation note %s is a symbolic link -- write it as a regular file at that path" % report_rel)
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()

    def _refuse_moved_tree(self, task, ticket):
        """`infra-death` says the session died with nothing to show: an orchestrator ticket whose tree moved
        since its issue left work, so it settles `blocked` with a note and counts as an attempt. A ticket
        that recorded no tree at issue cannot tell, so it is refused the same way: the attempt and its
        authorship stay on record."""
        issued = ticket.get("issue_tree")
        note = self._note_path(task, ticket)
        if not issued:
            raise MachineError(
                "ticket %s is the orchestrator's and holds no tree of its issue (git could not fingerprint the tree when it was issued), so "
                "whether the session that died left work cannot be told and `infra-death` is refused: settle it `blocked` with its note "
                "(write %s, then `ai-team settle %s --outcome blocked --model <m> --report %s`); a blocked attempt counts as an attempt"
                % (ticket["id"], note, ticket["id"], note))
        now = worktree.fingerprint(self.store.root)
        if now is None:
            raise self._unfingerprintable(ticket)
        if now == issued:
            return []
        changed = worktree.changed_between(self.store.root, issued, now)
        raise MachineError(
            "ticket %s is the orchestrator's and the working tree moved since it was issued (%s) -- the session that died left work, "
            "so `infra-death` is refused: settle it `blocked` with its note (write %s, then `ai-team settle %s --outcome blocked "
            "--model <m> --report %s`); a blocked attempt counts as an attempt"
            % (ticket["id"], worktree.describe(changed) if changed else "paths unknown", note, ticket["id"], note))

    def _fingerprint_cause(self):
        """Why git cannot fingerprint the working tree, in the words git gives, and the command that repairs it. The
        reported line is printed through `printable_word`, so a file name holding a control character never
        reaches the terminal raw."""
        root = self.store.root
        quoted = worktree.shell_quote(root)
        env = dict(os.environ, LC_ALL="C")

        def git(*args):
            return subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True, errors="replace", check=False, env=env)
        if git("rev-parse", "--git-dir").returncode != 0:
            return "the project is not a git repository -- run `git -C %s init` and make its first commit" % quoted
        if git("rev-parse", "--verify", "--quiet", "HEAD^{commit}").returncode != 0:
            return "the repository has no commit (git cannot read HEAD) -- make its first commit: `git -C %s add -A && git -C %s commit -m <message>`" % (quoted, quoted)
        dry = git("add", "-A", "-n")
        lines = [line for line in (dry.stderr or "").splitlines() if line.strip()]
        reported = printable_word(lines[0]) if lines else "no reason"
        return "git reports: %s -- make every file readable (`git -C %s add -A -n` shows what fails)" % (reported, quoted)

    def _unfingerprintable(self, ticket):
        """An orchestrator ticket never settles over a tree nobody compared: git cannot fingerprint it, so the settle
        is refused whatever its outcome, naming the cause git reports and the command that repairs it."""
        return MachineError("ticket %s is the orchestrator's and git cannot fingerprint the working tree, so nothing can be compared and the settle "
                            "is refused (the ticket stays open): %s; then run `ai-team settle %s ...` again"
                            % (ticket["id"], self._fingerprint_cause(), ticket["id"]))

    def _run_checks(self, task, phase_n, timeout_s):
        """The machine runs every acceptance check of the phase and returns what each did: the command, the
        exit it expected, the exit it gave and the digest of its output. A timeout or a zero-work green
        refuses (calibration.py names the check and, for a timeout, `--check-timeout`)."""
        try:
            checks = phase_of(load_plan(self.store.abs(task["plan"])), phase_n)["acceptance_checks"]
        except (MachineError, KeyError, TypeError) as exc:
            raise MachineError("the plan cannot be loaded, so the acceptance checks of phase %d cannot be run: %s" % (phase_n, exc))
        if not checks:
            raise MachineError("phase %d declares no acceptance check, so the machine has nothing to run -- record one: "
                               "`ai-team plan amend --phase %d --reason \"...\" --check \"<cmd>\" --failure \"<how it fails>\"`" % (phase_n, phase_n))
        results = []
        for check in checks:
            expect = check.get("expect")
            if expected_exit(expect) is None:
                raise MachineError("check `%s` of phase %d carries no `exit N` expectation (%r), so its result cannot be judged -- "
                                   "re-record it with `ai-team plan amend --check`" % (printable_line(check.get("command")), phase_n, expect))
            ran = calibrate_by_running(check["command"], None, self.store.root, timeout_s, expect=expect)
            results.append({"command": check["command"], "expected_exit": expected_exit(expect),
                            "exit_code": ran["calibration"]["exit_code"], "digest": ran["calibration"]["digest"]})
        return results

    def _orchestrator_settle_gate(self, task, ticket, outcome, tree, checks):
        """What stands between an orchestrator's `ok` or `warning` and the settle: the file comparison
        against the phase baseline, failing closed (S5), the paths the phase changed outside its expected
        files, and, at `ok`, any check that missed its expected exit. Raises with every reason at once;
        returns the lines to print when it settles."""
        phase = self.phase(task, ticket["phase"])
        _, outside, notes = self.phase_changes(task, phase, tree, strict=True)
        reasons = self.outside_lines(task, ticket["phase"], outside) if outside else []
        red = [c for c in checks if c["exit_code"] != c["expected_exit"]]
        if outcome == "ok":
            reasons += ["%s -- fix it, or settle `warning` to keep the red check on the ticket" % check_line(c) for c in red]
        if reasons:
            raise MachineError("settle %s refused, the ticket stays open:\n  - %s" % (ticket["id"], "\n  - ".join(reasons)))
        return notes + [check_line(c) for c in checks]

    def figures(self, task, ticket_id, tokens=None, tool_uses=None, duration_s=None):
        """Records or replaces the three figures of a settled ticket, also when the task is done;
        every other field of the ticket stays as it was."""
        ticket = self.ticket(task, ticket_id)
        if _orchestrators(ticket):
            raise MachineError("ticket %s is the orchestrator's: it holds no harness figures, so there is nothing to record on it" % ticket_id, 2)
        if ticket["settled_at"] is None:
            raise MachineError("ticket %s is still open -- `ai-team settle %s --outcome <...> --model <m>` closes it; "
                               "figures are recorded on a settled ticket" % (ticket_id, ticket_id), 2)
        values = _figures(tokens, tool_uses, duration_s)
        if values[0] is None:
            raise MachineError("figures needs the three: --tokens <n> --tool-uses <n> --duration <s>", 2)
        ticket["tokens"], ticket["tool_uses"], ticket["duration_s"] = values
        self.store.save(task)
        return ticket

    def declare_tier(self, task, phase_n, tier, reason, word=None):
        """A tier only rises. Once a lens ticket of the phase exists, or the phase is past its first
        attempt, a lower value is refused; declaring the tier the phase holds is always accepted.
        The user's "review off" (`tier 0 --word "<their words>"`) is the one way down: the words are
        stored on the phase as `tier_word` and `commit-check` prints them."""
        if tier not in (0, 1, 2):
            raise MachineError("tier must be 0, 1 or 2", 2)
        if not reason or not reason.strip():
            raise MachineError("--reason is required: review cost is never unexplained", 2)
        if word is not None:
            word = user_word(word, "turning the review off")
            if tier != 0:
                raise MachineError("--word is the user's review-off: it goes with `tier 0`, not tier %d" % tier, 2)
        phase = self.phase(task, phase_n)
        impl = self._latest(self.tickets(task, "implementer", phase_n, phase["attempts"], settled=True))
        if impl is None:
            raise MachineError("tier is decided from the candidate's diff -- settle the implementer ticket of phase %d first" % phase_n)
        if tier == 0 and word is None:
            authored = self._authored(task, phase_n)
            if authored:
                raise MachineError(
                    "phase %d has an attempt by the orchestrator (ticket %s) -- that work is always reviewed, so tier 0 is refused: declare "
                    "tier 1 (or 2). When the user asked to turn the review off, pass their words: "
                    "`ai-team tier --phase %d 0 --reason \"...\" --word \"<the user's words>\"`" % (phase_n, authored[0]["id"], phase_n))
        if phase["status"] == "committed" and phase["tier"] is not None and tier < phase["tier"]:
            raise MachineError(
                "phase %d is committed at tier %d -- a committed phase's tier is never lowered (tier %d would "
                "skip a lens its commit already passed); raising it is allowed" % (phase_n, phase["tier"], tier)
            )
        if phase["tier"] is not None and tier < phase["tier"] and word is None:
            final = self._tier_is_final(task, phase)
            if final:
                raise MachineError(
                    "phase %d is at tier %d and %s -- a tier only rises, so tier %d is refused. Raising it is allowed; "
                    "when the user asked to turn the review off, pass their words: "
                    "`ai-team tier --phase %d 0 --reason \"...\" --word \"<the user's words>\"`"
                    % (phase_n, phase["tier"], final, tier, phase_n)
                )
        phase["tier"] = tier
        phase["tier_reason"] = reason.strip()
        if tier != 0:
            phase.pop("tier_word", None)
            phase.pop("tier_word_after", None)
        elif word is not None:
            phase["tier_word"] = word
            phase["tier_word_after"] = len(task["tickets"])  # the word covers the tickets issued so far, not a later one
        self.store.save(task)
        return phase

    def _authored(self, task, phase_n):
        """The orchestrator's implementer tickets of the phase that count as authorship: any attempt, issued, except
        an `infra-death` one -- that settle is refused when the tree moved, so one that settled left no work. The
        `tier` verb and `commit-check` read this one set."""
        return [t for t in self.tickets(task, "implementer", phase_n) if _orchestrators(t) and t["outcome"] != "infra-death"]

    def _tier_is_final(self, task, phase):
        """What makes the phase's tier final: the lens ticket already issued, or the attempt the
        phase is on; None while the first declaration may still be corrected."""
        lenses = [t for kind in LENS_KINDS for t in self.tickets(task, kind, phase["n"])]
        if lenses:
            first = min(lenses, key=lambda t: int(t["id"][1:]))
            return "lens ticket %s (%s) was issued" % (first["id"], first["kind"])
        if phase["attempts"] >= 2:
            return "the phase is on attempt %d" % phase["attempts"]
        return None

    def ruling(self, task, ticket_id, finding, text, cost_if_wrong):
        ticket = self.ticket(task, ticket_id)
        if ticket["settled_at"] is None or not ticket["findings"]:
            raise MachineError("ticket %s is not a settled lens ticket with findings" % ticket_id)
        ids = {f["id"] for f in ticket["findings"]}
        if finding not in ids:
            raise MachineError("ticket %s has no finding %s (findings: %s)" % (ticket_id, finding, ", ".join(sorted(ids))))
        if not text or not cost_if_wrong:
            raise MachineError("--text and --cost-if-wrong are both required", 2)
        entry = {"at": utc_now(), "ticket": ticket_id, "finding": finding, "text": text, "cost_if_wrong": cost_if_wrong}
        task["rulings"].append(entry)
        self.store.save(task)
        return entry

    def _ruled(self, task, ticket_id):
        return {r["finding"] for r in task["rulings"] if r["ticket"] == ticket_id}

    def _dispositions(self, task, kind, phase_n):
        """Every ruling or deferral recorded against a settled ticket of this kind and phase,
        resolved through that ticket's OWN findings snapshot to (NFC id, NFC file, severity,
        is_ruling) -- the identity a later finding of the same id is checked against
        (security MUST F-1: file must match and the later severity must not be higher)."""
        out = []
        for ticket in self.tickets(task, kind, phase_n, settled=True):
            by_id = {f["id"]: f for f in (ticket.get("findings") or [])}
            for finding_id in self._ruled(task, ticket["id"]):
                found = by_id.get(finding_id)
                if found:
                    out.append((_nfc(found["id"]), _nfc(found["file"]), found["severity"], True))
            for finding_id in ticket.get("deferred") or []:
                found = by_id.get(finding_id)
                if found:
                    out.append((_nfc(found["id"]), _nfc(found["file"]), found["severity"], False))
        return out

    @staticmethod
    def _dispositioned(dispositions, finding):
        """A disposition satisfies `finding` only when its id and file (NFC) match and its
        severity is not lower than the finding's; a CRITICAL is satisfied by a ruling only,
        since a deferral on a CRITICAL is refused at settle and never reaches this list."""
        fid, ffile, frank = _nfc(finding["id"]), _nfc(finding["file"]), SEVERITY_RANK[finding["severity"]]
        for did, dfile, dseverity, is_ruling in dispositions:
            if did != fid or dfile != ffile or SEVERITY_RANK[dseverity] < frank:
                continue
            if finding["severity"] == "CRITICAL" and not is_ruling:
                continue
            return True
        return False

    def _unaccounted_reason(self, ticket_id, prior_id, finding):
        """One line per prior MAJOR/CRITICAL a delta receipt drops without accounting for it --
        the three ways that actually settle this ticket (a CRITICAL is never deferred)."""
        options = ["re-list %s under findings" % finding["id"]]
        if finding["severity"] == "MAJOR":
            options[0] += " (then `ai-team settle %s --defer %s` if it stays)" % (ticket_id, finding["id"])
        options.append("add it to closed: [{\"id\": %r, \"file\": ..., \"line\": ...}]" % finding["id"])
        options.append('`ai-team ruling %s --finding %s --text "..." --cost-if-wrong "..."`' % (prior_id, finding["id"]))
        disposed_how = "closed nor ruled" if finding["severity"] == "CRITICAL" else "closed, ruled nor deferred"
        return "%s (%s, from %s) is neither re-listed, %s -- %s" % (
            finding["id"], finding["severity"], prior_id, disposed_how, ", ".join(options)
        )

    def _reconcile_closed(self, task, ticket, kind, data):
        """A delta pass (attempt >= 2) accounts for every MAJOR/CRITICAL the prior settled lens
        ticket of the same kind and phase reported: re-listed under `findings`, closed with a
        citation, or already ruled/deferred (`_dispositioned`, which matches by id, file and
        severity). `closed` is for a delta pass only -- settle owns this discriminator (open
        question resolved 2026-09-20T19:03:49Z), not `receipt.py`, which stays ticket-free.
        Returns the notes to print; raises on refusal (before any write)."""
        closed = closed_of(data)
        if ticket["attempt"] < 2:
            if closed:
                raise MachineError(
                    "ticket %s is attempt %d -- closed is for a delta pass (attempt >= 2 of the same "
                    "lens kind and phase); a fresh attempt reports findings only" % (ticket["id"], ticket["attempt"])
                )
            return []
        prior = self._prior_lens_ticket(task, kind, ticket["phase"], ticket["attempt"])
        if prior is None:
            # No earlier report-carrying ticket of this lens kind and phase exists: this
            # settles as a full pass in effect (nothing to reconcile against), the same as an
            # attempt-1 ticket -- `closed` names nothing real and is refused identically.
            if closed:
                raise MachineError(
                    "ticket %s: closed names id(s) but no earlier %s report exists for phase %d -- "
                    "this settles as a full pass (nothing to reconcile `closed` against); relist "
                    "under findings instead" % (ticket["id"], kind, ticket["phase"])
                )
            return ["ticket %s: no earlier settled %s report for phase %d -- closed reconciliation "
                    "did not run (this settles as a full pass)" % (ticket["id"], kind, ticket["phase"])]
        prior_findings = {f["id"]: f for f in (prior.get("findings") or [])}
        prior_ids_nfc = {_nfc(fid) for fid in prior_findings}
        unknown = sorted({c["id"] for c in closed if c.get("id") and _nfc(c["id"]) not in prior_ids_nfc})
        if unknown:
            raise MachineError(
                "ticket %s: closed names id(s) %s not reported by %s -- closed accounts for a prior "
                "finding, it does not introduce one" % (ticket["id"], ", ".join(unknown), prior["id"])
            )
        closed_ids_nfc = {_nfc(c["id"]) for c in closed if c.get("id")}
        current_ids_nfc = {_nfc(f["id"]) for f in ticket["findings"]}
        dispositions = self._dispositions(task, kind, ticket["phase"])
        unresolved = [
            f for fid, f in prior_findings.items()
            if f["severity"] in GATED_SEVERITIES
            and _nfc(fid) not in current_ids_nfc
            and _nfc(fid) not in closed_ids_nfc
            and not self._dispositioned(dispositions, f)
        ]
        if unresolved:
            reasons = [self._unaccounted_reason(ticket["id"], prior["id"], f) for f in unresolved]
            raise MachineError(
                "ticket %s does not account for every MAJOR/CRITICAL finding of %s:\n  - %s"
                % (ticket["id"], prior["id"], "\n  - ".join(reasons))
            )
        return []

    def _lens_gate(self, task, kind, phase):
        ticket = self._latest(self.tickets(task, kind, phase["n"], phase["attempts"], settled=True))
        if ticket is None:
            return ["no settled %s ticket for attempt %d" % (kind, phase["attempts"])]
        if ticket["outcome"] not in GOOD or not ticket["report"]:
            return ["%s %s settled %s without a report" % (kind, ticket["id"], ticket["outcome"])]
        code, out, err, data = validate_report(self.store.abs(ticket["report"]), self.store.root)
        if code != 0:
            return ["%s report %s no longer validates: %s" % (kind, ticket["report"], "; ".join(out + err))]
        live_verdict = derived_verdict(data)
        live_findings = findings_of(data)
        if live_findings != ticket["findings"]:
            return ["%s report %s differs from the findings/verdict snapshot recorded at settle for ticket %s "
                     "-- restore the report to the content it had at settle, or open the next attempt "
                     "(`ai-team acquire implementer --phase %d`) and review again"
                     % (kind, ticket["report"], ticket["id"], phase["n"])]
        if live_verdict != ticket["verdict"]:
            return ["%s ticket %s stores verdict %s, which predates the three-valued verdict; its findings now "
                     "derive %s -- open the next attempt (`ai-team acquire implementer --phase %d`) and review again"
                     % (kind, ticket["id"], ticket["verdict"], live_verdict, phase["n"])]
        dispositions = self._dispositions(task, kind, phase["n"])
        reasons = []
        for f in live_findings:
            if f["severity"] not in GATED_SEVERITIES or self._dispositioned(dispositions, f):
                continue
            if f["severity"] == "CRITICAL":
                reasons.append(
                    "%s %s CRITICAL %s without a ruling (`ai-team ruling %s --finding %s --text \"...\" "
                    "--cost-if-wrong \"...\"`)" % (kind, ticket["id"], f["id"], ticket["id"], f["id"])
                )
            else:
                reasons.append(
                    "%s %s MAJOR %s without a ruling or a deferral (`ai-team ruling %s --finding %s --text \"...\" "
                    "--cost-if-wrong \"...\"` or `ai-team settle %s --defer %s`)"
                    % (kind, ticket["id"], f["id"], ticket["id"], f["id"], ticket["id"], f["id"])
                )
        return reasons

    def commit_check(self, task, phase_n, compare_tree=False, notes=None):
        """`(ok, reasons)`. `compare_tree` adds the comparison of the working tree with what the final
        implementer ticket settled (S1); only the `commit-check` and `phase done` verbs ask for it,
        so `status`, the SessionStart hook and the allowed-now list answer without fingerprinting.
        `notes`, a list the caller passes, receives the informing lines the verb prints."""
        phase = self.phase(task, phase_n)
        notes = [] if notes is None else notes
        reasons = []
        if phase["status"] == "committed":
            return False, ["phase %d is already committed (%s)" % (phase_n, phase["commit"])]
        for ticket in self.open_tickets(task):
            if ticket["phase"] == phase_n:
                reasons.append("ticket %s (%s) is still open" % (ticket["id"], ticket["kind"]))
        impl = self._latest(self.tickets(task, "implementer", phase_n, phase["attempts"], settled=True))
        if phase["attempts"] == 0 or impl is None:
            reasons.append("no settled implementer ticket for phase %d" % phase_n)
        elif impl["outcome"] not in GOOD:
            reasons.append("implementer attempt %d settled %s" % (phase["attempts"], impl["outcome"]))
        elif compare_tree:
            reasons += self._note_reasons(task, phase, impl)
            reasons += self._review_off_reasons(task, phase)
            reasons += self._tree_reasons(task, phase, impl, notes)
        if phase["tier"] is None:
            reasons.append("tier not declared -- `ai-team tier --phase %d <0|1|2> --reason \"...\"`" % phase_n)
        else:
            if phase["tier"] == 0 and phase.get("tier_word"):
                notes.append("phase %d is committed unreviewed on the user's word: \"%s\"" % (phase_n, printable_word(phase["tier_word"])))
            if phase["tier"] >= 1:
                reasons += self._lens_gate(task, "reviewer", phase)
            if phase["tier"] == 2:
                reasons += self._lens_gate(task, "security-audit", phase)
        return (not reasons), reasons

    def _review_off_reasons(self, task, phase):
        """D10 at the commit point: a phase that holds tier 0 and has an orchestrator-authored attempt is committed only
        when the user's review-off word was given after that attempt's ticket was issued. A word stored while
        every attempt was the agent's (`tier_word_after` below the ticket's number) does not cover it."""
        if phase["tier"] != 0:
            return []
        covered = phase.get("tier_word_after") if phase.get("tier_word") else 0
        covered = covered if isinstance(covered, int) and not isinstance(covered, bool) else 0
        bare = [t for t in self._authored(task, phase["n"]) if int(t["id"][1:]) > covered]
        if not bare:
            return []
        return ["phase %d holds tier 0 but ticket %s is an attempt by the orchestrator, and that work is always reviewed -- declare the "
                "tier: `ai-team tier --phase %d 1 --reason \"...\"` (or 2); when the user asked to turn the review off after it, pass "
                "their words: `ai-team tier --phase %d 0 --reason \"...\" --word \"<the user's words>\"`"
                % (phase["n"], bare[0]["id"], phase["n"], phase["n"])]

    def _note_reasons(self, task, phase, impl):
        """An orchestrator's attempt is committed with the implementation note it settled: the note's
        SHA-256 recorded at settle must still be the file's."""
        if not _orchestrators(impl):
            return []
        note, recorded = impl.get("report"), impl.get("report_sha256")
        if not note or not recorded:
            return ["ticket %s records no implementation note digest -- open the next attempt (`ai-team acquire implementer --phase %d`)"
                    % (impl["id"], phase["n"])]
        try:
            with open(self.store.abs(note), "rb") as handle:
                live = hashlib.sha256(handle.read()).hexdigest()
        except OSError:
            live = None
        if live == recorded:
            return []
        return ["the implementation note %s of ticket %s %s -- restore it to what was settled, or open the next attempt "
                "(`ai-team acquire implementer --phase %d`)"
                % (note, impl["id"], "is gone" if live is None else "changed after the settle", phase["n"])]

    def _tree_reasons(self, task, phase, impl, notes):
        """A phase is committed on the tree that was settled: the paths it can affect -- its expected
        files and every path it changed between its baseline and the settle -- still hold what the
        final implementer ticket recorded. A path outside that set is never named."""
        recorded = impl.get("tree")
        if not recorded:
            notes.append("tree not compared: ticket %s recorded no tree" % impl["id"])
            return []
        now = worktree.fingerprint(self.store.root)
        if now is None:
            return ["the working tree cannot be fingerprinted now, so it cannot be compared with what ticket %s settled -- "
                    "make `git -C <root> add -A` work again (a repository with a commit), then re-run" % impl["id"]]
        if now == recorded:
            return []
        try:
            expected = [f["path"] for f in phase_of(load_plan(self.store.abs(task["plan"])), phase["n"])["expected_files"]]
        except MachineError as exc:
            return ["the plan cannot be loaded, so the tree cannot be compared with what ticket %s settled: %s" % (impl["id"], exc)]
        changed_by_phase = []
        if phase.get("baseline"):
            listed = worktree.phase_changed(self.store.root, phase["baseline"], recorded)
            if listed is None:
                notes.append("baseline unreadable: changed paths not listed")
            else:
                changed_by_phase = listed
        entries = worktree.diff_entries(self.store.root, recorded, now)
        if entries is None:
            return ["git could not compare the working tree with what ticket %s settled -- re-run `commit-check`; "
                    "if it persists, open the next attempt (`ai-team acquire implementer --phase %d`)" % (impl["id"], phase["n"])]
        moved = ["%s\t%s" % entry for entry in entries if worktree.covers(expected + changed_by_phase, entry[1])]
        if not moved:
            return []
        restore = worktree.restore_commands(recorded, moved)
        return [
            "the working tree no longer holds what ticket %s settled -- changed since: %s. A phase is committed on the tree "
            "that was settled: restore the paths, or open the next attempt (`ai-team acquire implementer --phase %d`):\n  %s"
            % (impl["id"], ", ".join(worktree.display(line.partition("\t")[2]) for line in moved), phase["n"], "\n  ".join(restore))
        ]

    def phase_done(self, task, phase_n, commit):
        ok, reasons = self.commit_check(task, phase_n, compare_tree=True)
        if not ok:
            raise MachineError("phase %d may not be recorded as committed:\n  - %s" % (phase_n, "\n  - ".join(reasons)))
        completed = subprocess.run(
            ["git", "-C", self.store.root, "rev-parse", "--verify", "--quiet", "%s^{commit}" % commit],
            capture_output=True, text=True, check=False,
        )
        if completed.returncode != 0:
            raise MachineError("commit %r not found in %s" % (commit, self.store.root))
        phase = self.phase(task, phase_n)
        phase["commit"] = completed.stdout.strip()
        phase["status"] = "committed"
        self.store.save(task)
        return phase

    def _undisposed_findings(self, task):
        """One line per finding, of any severity, in the final attempt's lens receipt of a
        committed phase that `_dispositioned` does not satisfy -- the same criterion as
        commit-check, widened from MAJOR/CRITICAL to every severity: close succeeds when each
        finding is fixed (absent from the final receipt), deferred or ruled. The lens kinds
        come from the settled lens tickets themselves, not from the mutable `phase["tier"]`.
        Every lens ticket is settled by now, so a deferral (recorded at the lens's settle) has
        already passed and the ruling is the verb available."""
        lines = []
        for phase in task["phases"]:
            for kind in ("reviewer", "security-audit"):
                ticket = self._latest(self.tickets(task, kind, phase["n"], phase["attempts"], settled=True))
                if ticket is None:
                    continue
                dispositions = self._dispositions(task, kind, phase["n"])
                for f in ticket.get("findings") or []:
                    if not self._dispositioned(dispositions, f):
                        lines.append(
                            "phase %d %s %s %s %s: `ai-team ruling %s --finding %s --text \"...\" --cost-if-wrong \"...\"` "
                            "(a deferral is recorded at the lens's settle, `ai-team settle %s --defer %s`, "
                            "which has already passed)"
                            % (phase["n"], kind, ticket["id"], f["severity"], f["id"],
                               ticket["id"], f["id"], ticket["id"], f["id"])
                        )
        return lines

    def close(self, task):
        if task["status"] != "active":
            raise MachineError("task %s is %s" % (task["task"], task["status"]))
        if not task["phases"]:
            raise MachineError("task %s has no phases -- nothing was planned" % task["task"])
        pending = [p["n"] for p in task["phases"] if p["status"] != "committed"]
        if pending:
            raise MachineError("phases not committed: %s" % ", ".join(str(n) for n in pending))
        if self.open_tickets(task):
            raise MachineError("open tickets: %s" % ", ".join(t["id"] for t in self.open_tickets(task)))
        undisposed = self._undisposed_findings(task)
        if undisposed:
            raise MachineError(
                "findings of the final attempt without a ruling or a deferral:\n  - %s" % "\n  - ".join(undisposed)
            )
        task["status"] = "done"
        task["closed_at"] = utc_now()
        self.store.save(task)
        balance = self.balance(task)
        engram.mirror(
            "ai-team task closed: %s" % task["task"],
            "kind %s · %d phases · %d tickets · %s tokens · %d attempts · commits %s" % (
                task["kind"], len(task["phases"]), balance["tickets"], balance["tokens"],
                balance["attempts"], ", ".join(p["commit"][:10] for p in task["phases"])),
            "decision", self.store.root,
        )
        return balance

    def figureless(self, task):
        """One line per settled ticket that holds no figures (an infra-death ticket never has any, and an
        orchestrator's ticket has none to record),
        naming the verb that supplies them and the task it writes to (ticket ids restart in every task)."""
        return [
            "ticket %s (%s) holds no figures: `ai-team figures %s --task %s --tokens <n> --tool-uses <n> --duration <s>`"
            % (t["id"], t["kind"], t["id"], task["task"])
            for t in task["tickets"]
            if t["settled_at"] is not None and t["outcome"] != "infra-death" and not _orchestrators(t)
            and any(t.get(key) is None for key, _ in FIGURE_FLAGS)
        ]

    def pause(self, task, question):
        if task["status"] != "active":
            raise MachineError("task %s is %s" % (task["task"], task["status"]))
        task["status"] = "paused"
        task["pending_question"] = question
        self.store.save(task)

    def resume(self, task):
        if task["status"] != "paused":
            raise MachineError("task %s is %s, not paused" % (task["task"], task["status"]))
        if self.store.current() is not None:
            raise MachineError("task %s is active -- one active task at a time" % self.store.current()["task"])
        task["status"] = "active"
        task["pending_question"] = None
        self.store.save(task)

    # --- views ---------------------------------------------------------------------
    def balance(self, task):
        settled = [t for t in task["tickets"] if t["settled_at"] is not None]
        per_kind = {}
        for ticket in settled:
            per_kind[ticket["kind"]] = per_kind.get(ticket["kind"], 0) + 1
        return {
            "tickets": len(settled),
            "tokens": sum(t["tokens"] or 0 for t in settled),
            "tool_uses": sum(t["tool_uses"] or 0 for t in settled),
            "duration_s": sum(t["duration_s"] or 0 for t in settled),
            "attempts": sum(p["attempts"] for p in task["phases"]),
            "per_kind": per_kind,
            "outcomes": {o: sum(1 for t in settled if t["outcome"] == o) for o in OUTCOMES if any(t["outcome"] == o for t in settled)},
        }

    def findings_trend(self, task, phase):
        """Finding counts per attempt from the reviewer receipts; a non-decreasing step is a warning."""
        counts = []
        for attempt in range(1, phase["attempts"] + 1):
            ticket = self._latest(self.tickets(task, "reviewer", phase["n"], attempt, settled=True))
            if ticket is not None and ticket["findings"] is not None:
                counts.append((attempt, len(ticket["findings"])))
        warnings = []
        for (a1, c1), (a2, c2) in zip(counts, counts[1:]):
            if c2 >= c1 and c1 > 0:
                warnings.append("findings did not decrease between attempts %d (%d) and %d (%d) -- the fix class is wrong: reopen the design" % (a1, c1, a2, c2))
        return counts, warnings

    def allowed_now(self, task):
        allowed = []
        denied = []
        current = self.current_phase(task)
        phase_n = current["n"] if current else None
        for kind in TICKET_KINDS:
            n = phase_n if kind in ("implementer",) + LENS_KINDS else None
            missing = self.conditions(task, kind, n)
            label = kind + (" --phase %d" % n if n is not None else "")
            if missing:
                denied.append((label, missing[0]))
            else:
                hint = ""
                if current is not None and (kind == "implementer" or kind in LENS_KINDS):
                    attempt = current["attempts"] + (1 if kind == "implementer" else 0)
                    line = self.attempt_hint(task, {"kind": kind, "attempt": attempt, "phase": current["n"],
                                                    "by": self.route_in_force(task)[0]})
                    hint = " (%s)" % line if line else ""
                allowed.append("acquire %s%s" % (label, hint))
        for ticket in self.open_tickets(task):
            allowed.append("settle %s" % ticket["id"])
        if current is not None:
            ok, _ = self.commit_check(task, phase_n)
            if ok:
                allowed.append("commit-check --phase %d → git commit → phase done %d --commit <hash>" % (phase_n, phase_n))
        elif task["phases"] and task["status"] == "active":
            allowed.append("close")
        return allowed, denied

    def moment(self, task):
        if task is None:
            return "classify"
        if task["status"] == "done":
            return "close"
        design = self.design_of(task)
        if task["kind"] == "large" and (design is None or design["status"] != "approved"):
            return "design"
        if not task["phases"]:
            return "plan"
        current = self.current_phase(task)
        if current is None:
            return "close"
        opens = self.open_tickets(task)
        if opens:
            own = [t for t in opens if t["phase"] == current["n"] and _orchestrators(t)]
            return "implement" if own else "ingest"
        next_step = "implement" if self.route_in_force(task)[0] == "orchestrator" else "delegate"
        impl = self._latest(self.tickets(task, "implementer", current["n"], current["attempts"], settled=True))
        if current["attempts"] == 0 or impl is None:
            return next_step
        if impl["outcome"] not in GOOD:
            return next_step
        ok, _ = self.commit_check(task, current["n"])
        if ok:
            return "commit"
        return "review"

    def card_path(self, name):
        return os.path.join(CARDS_DIR, name + ".md")

    def status_json(self, task):
        design = self.design_of(task)
        current = self.current_phase(task)
        allowed, denied = self.allowed_now(task)
        warnings = []
        if current is not None:
            _, warnings = self.findings_trend(task, current)
        return {
            "task": task["task"], "kind": task["kind"], "status": task["status"],
            "pending_question": task.get("pending_question"),
            "design": {"path": task.get("design"), "status": design["status"] if design else None,
                       "security": design["security"] if design else None},
            "plan": task.get("plan"), "scope_report": task.get("scope_report"), "scope_skipped": task.get("scope_skipped"),
            "phases": task["phases"], "current_phase": current["n"] if current else None,
            "open_tickets": self.open_tickets(task), "allowed": allowed, "denied": denied,
            "warnings": warnings, "balance": self.balance(task),
            "moment": self.moment(task), "card": self.card_path(self.moment(task)),
            "route": dict(zip(("by", "word"), self.route_in_force(task))),
        }

    def _route_line(self, task):
        """Who implements under the next implementer ticket, and the user's words that set it."""
        route, word = self.route_in_force(task)
        if word:
            return "Route: %s · set on the user's words: \"%s\"" % (route, printable_word(word))
        if not self.tickets(task, "implementer"):
            return "Route: %s (the default; no implementer ticket yet)" % route
        return "Route: %s (no words recorded)" % route

    def status_text(self, task):
        if task is None:
            return "ai-team: no task in progress. Classify the request aloud: question · bounded change · large change.\nCard: classify → %s" % self.card_path("classify")
        view = self.status_json(task)
        design = view["design"]
        lines = ["Task: %s (%s, %s)" % (view["task"], view["kind"], view["status"])]
        if view["pending_question"]:
            lines[-1] += " · pending question: %s" % view["pending_question"]
        design_text = "none" if not design["path"] else (design["status"] or "unreadable")
        if design["security"]:
            design_text += ", security %s" % design["security"]
        if design["path"] and os.path.isabs(design["path"]):  # outside the project
            design_text += ", file %s" % printable_line(design["path"])
        plan_text = "%d phases" % len(task["phases"]) if task["phases"] else "none"
        if task["kind"] == "bounded":
            scope_text = "n/a (bounded)"
        elif view["scope_report"]:
            scope_text = "report %s" % view["scope_report"]
        elif view["scope_skipped"]:
            scope_text = "skipped: %s" % view["scope_skipped"]
        else:
            scope_text = "missing"

        lines.append("Design: %s · Plan: %s · Scope: %s" % (design_text, plan_text, scope_text))
        current = self.current_phase(task)
        if current is not None:
            phase_line = 'Phase %d/%d "%s": %s · attempts %d/%d' % (
                current["n"], len(task["phases"]), current["title"], current["status"], current["attempts"], MAX_ATTEMPTS)
            if current["tier"] is not None:
                phase_line += " · tier %d (%s)" % (current["tier"], current["tier_reason"])
            lines.append(phase_line)
        elif task["phases"]:
            lines.append("Phases: %d/%d committed" % (len(task["phases"]), len(task["phases"])))
        if task["phases"]:
            lines.append(self._route_line(task))
        for ticket in view["open_tickets"]:
            extra = "" if ticket["phase"] is None else ", phase %d, attempt %s" % (ticket["phase"], ticket["attempt"])
            lines.append("Open: %s (%s%s) since %s" % (ticket["id"], ticket["kind"], extra, ticket["issued_at"][11:]))
        for warning in view["warnings"]:
            lines.append("Warning: %s" % warning)
        lines.append("Allowed now: %s" % (" · ".join(view["allowed"]) or "nothing"))
        if view["denied"]:
            lines.append("Denied: %s" % " · ".join("%s (%s)" % (label, reason) for label, reason in view["denied"]))
        balance = view["balance"]
        lines.append("Balance: %d tickets settled · %d tokens · %d tool uses · %ds" % (
            balance["tickets"], balance["tokens"], balance["tool_uses"], balance["duration_s"]))
        lines.append("Card: %s → %s" % (view["moment"], view["card"]))
        return "\n".join(lines)
