# The `ai-team` machine

> One JSON per task under `.ai-team/tasks/`. The machine owns what must always happen
> (timestamps, ticket conditions, attempt counts, receipt validation, the balance); the
> orchestrator keeps only what needs judgment. Design note: `retros/old/_diseno__2026-09-05-rediseno-orquestador.md` §5, §8, §10.

Runs anywhere inside a project that has an `.ai-team/` directory (the CLI walks up from
the working directory). Python 3 standard library only. Installed copy:
`~/.claude/skills/_shared/scripts/ai-team`.

## Vocabulary

| Word | Meaning |
|---|---|
| task | the whole user request; one JSON, `kind: bounded \| large`, `status: active \| paused \| done` |
| design | what and why — `.ai-team/designs/<task>.md`, approved by the user (`status: approved` in its frontmatter); none for a bounded task |
| plan | how — `.ai-team/plans/<task>.md`, **generated** from the design plus the scout's scope report; one section per phase |
| phase | a deliverable slice of the plan; carries files, roots, checks, constraints; `status: pending \| implementing \| reviewing \| committed` |
| ticket | permission for one sub-agent launch; `kind: scout-map \| security-threat-model \| scout-scope \| implementer \| reviewer \| security-audit \| retro` |
| attempt | implementer cycle inside a phase; 1 = fresh; 2-4 = resume the same implementer with the findings (`SendMessage`); 5-6 = fresh implementer, stronger model; 7 = denied, reopen the design |
| ruling | the orchestrator's recorded adjudication of one open finding after the attempts are spent |
| balance | the settled tickets: tokens, tool uses, duration, outcome — computed on demand from the tickets |

## Verbs

| Verb | Effect |
|---|---|
| `status [--json]` | the task in progress, design status and security, phase N of M, open tickets, attempts used, pending question, **what is allowed now**, and the card for the current moment |
| `new <slug> --kind bounded\|large [--design <path>]` | creates the task JSON (slug is date-prefixed if it is not already) |
| `design attach <path>` | records a draft design as `task.design` of the large task in progress; the file must exist inside the project and carry `status: draft` or `approved` in its frontmatter; a task that already has another design refuses. Run it when the task was created without `--design` and before `acquire security-threat-model` |
| `design amend --phase n --reason "<why>" --decision "<text>"… (--file <path>… \| --no-files "<why>")` | adds a decision the approved design lacked, found mid-task (a review finding that needs a new rule before the next attempt): appends each `--decision` as a bullet under the design's `## Decisions`, appends it verbatim to the plan's constraints, and records an amendment carrying the decision texts and the file declaration on phase n (plan and JSON). The orchestrator passes exactly one declaration: one `--file` per file the decision makes the phase touch (widens the phase's expected files, test mirrors and allowed roots as `plan amend --file` does), or `--no-files "<why>"` when it touches none; neither or both refuses naming both flags. The design stays `approved`; a text the plan already holds as a constraint refuses, naming it; no design names `design attach`, no plan names `plan generate`. A refusal leaves the design, the plan and the task JSON byte-identical. Re-run `phase extract n` |
| `design approve <path>` | flips the design frontmatter to `status: approved` with `approved_at`; only after the user's "yes" |
| `plan generate [--scope <report.md> \| --scope-skipped "<why>"] [--check-timeout s]` | large: plan from the approved design plus the scope report's final fenced json block; the scout's calibrations travel into the plan, an un-run check becomes an open question. Under `--scope-skipped` the machine runs the design's checks itself. Bounded: `plan generate --objective … --decision … --check … --failure … --out-of-scope … --file …` (repeatable flags) writes a one-phase plan; the machine runs each `--check` now and records its calibration, `--failure` says how it fails (a known failure's signature when green today, why it is red today otherwise). A zero-work green or a timeout refuses the plan; a red-today check is printed with a `!` |
| `plan amend --phase n --reason "<why>" [--file p]… [--check c --failure f]… [--check-timeout s]` | widens a phase after an implementer `blocked` with a `scope_report`, or records a check the orchestrator ran after the scout could not; each `--check` runs now and is recorded calibrated; recorded in the plan and the JSON |
| `phase extract <n>` | writes `.ai-team/plans/<task>/phase-<n>.md`, the implementer's input; the first extract of a phase also records the phase's baseline (below), and a later extract leaves it as it is |
| `tier --phase n <0\|1\|2> --reason "<one line>" [--word "<the user's words>"]` | the evidence tier of the phase's diff, decided after the candidate exists. A tier only rises: once a lens ticket of the phase has been issued, or the phase is past its first attempt, a lower value is refused naming that ticket or attempt (declaring the tier the phase holds is accepted at any attempt, and a first declaration is corrected downward only before any lens ticket exists); a committed phase's tier is never lowered. The user's "review off" is the one way down: `tier 0 --word "<their words>"` stores the words on the phase as `tier_word` (cleared when a later tier is above 0), and `--word` goes with tier 0 only; it is stored as one line (whitespace runs collapse to one space) of at most 200 printable characters, and a longer or non-printable value is refused naming the limit |
| `acquire <kind> [--phase n]` | checks the conditions below and issues a ticket, or refuses saying what is missing. Prints how the attempt is launched: implementer 1 fresh · 2–4 resumed · 5–6 fresh on the stronger model; a lens at attempt ≥ 2 gets `delta pass -- inject prior_report <path>` when an earlier report exists, else `full pass -- inject prior_report: none` |
| `settle <ticket> --outcome … --model … [--tokens … --tool-uses … --duration …] [--report <path>] [--defer F-1,…]` | closes the ticket; the harness figures come with it as a set of three or not at all (none: the ticket stores null, shown as `not recorded`, never as zero; a partial set is refused naming the missing flags), and `--model` is required for every outcome but `infra-death`. Reviewer / security-audit: validates the report's receipt block first; scout-scope: validates every check's calibration first; a violating report does not settle. Implementer: records the tree fingerprint; lens: the tree must match the implementer's, else the ticket stays open. A lens ticket at attempt ≥ 2 reconciles its receipt's `closed` and `findings` against the prior settled ticket of the same kind and phase (skipping a report-less settlement): every prior MAJOR/CRITICAL is re-listed, closed with a citation, or already ruled/deferred, else settle refuses naming the finding; `closed` on an attempt-1 ticket is refused naming the attempt. `--defer` parks a MAJOR or MINOR finding in `tech-debt.md`; a CRITICAL id in `--defer` is refused, naming `ai-team ruling` |
| `figures <ticket> [--task <task>] --tokens <n> --tool-uses <n> --duration <s>` | records or replaces the three figures of a settled ticket, also when the task is done; every other field of the ticket stays as it was; an open ticket is refused naming `ai-team settle`; without `--task` it writes to the active task (else the latest done one), and its output names the task it wrote to |
| `ruling <ticket> --finding <id> --text "<why>" --cost-if-wrong "<what>"` | adjudicates one open finding of a settled lens ticket |
| `commit-check --phase n` | exit 0 when the phase may be committed: the working tree still holds what the final implementer ticket settled on the paths the phase can affect (its expected files, and every path it changed between its baseline and that settle; refused otherwise, naming the paths with a restore line each and the next attempt, `acquire implementer --phase n`; a ticket without a recorded tree is not compared and the verb prints `tree not compared`; a baseline git cannot read leaves the expected files compared, with the line `baseline unreadable: changed paths not listed`), and tier 0 with a clean implementer, or every lens receipt re-validates unchanged from the snapshot recorded at its settle, every CRITICAL is ruled and every MAJOR is ruled or deferred (a disposition satisfies a later finding of the same id only when its file matches, NFC-normalized, and the later severity is not higher). A tier-0 phase carrying the user's `tier_word` prints that it is committed unreviewed on the user's word. Only this verb and `phase done` fingerprint the tree: `status`, the SessionStart hook and the allowed-now list answer without it, so after a moved tree `status` still names `commit` and this verb states the refusal |
| `phase done <n> --commit <hash>` | records the commit and flips the phase to `committed` (runs `commit-check` first, tree comparison included: a formatter or hook that rewrites a file after the settle makes it refuse) |
| `debt fix --match "<text>" --commit <hash>` | flips matching `.ai-team/tech-debt.md` rows to `fixed (<hash>)` |
| `pause [--question "<one line>"]` / `resume [<task>]` | parks / reactivates a task |
| `close` | every phase committed, no open ticket, and every finding (any severity) of each phase's final-attempt lens receipt (reviewer, security-audit) fixed, deferred or ruled → `status: done`; one line per settled ticket without figures (an `infra-death` ticket excepted) names `ai-team figures <ticket> --task <closed task> …` (ticket ids restart in every task), and does not refuse; the lens kinds are read from the settled lens tickets, not from the tier. A deferral is recorded at the lens's settle (`ai-team settle <ticket> --defer <id>`), which has already passed at close, so an undisposed finding is refused by id naming `ai-team ruling <ticket> --finding <id> --text "..." --cost-if-wrong "..."` |
| `summary [--last N]` | read-only: for the project's recorded tasks (the N most recent with `--last`; one line and exit 0 when none is recorded) prints, per ticket kind, the settled tickets with their outcomes and the mean and total of duration and tokens; per task, the attempts of each phase; and last, the kind with the most outcomes other than `ok`. A figure the task JSON does not hold (a null, an absent key, an `infra-death` ticket) is shown as `not recorded` and never adds as zero; the tokens and the duration of a resumed implementer (attempts 2–4) are cumulative, so they are listed apart and stay out of every mean and total |
| `receipt check <report.md> [project_root]` | validates a review report's receipt block on its own (exit 0 / 1 VIOLATION / 2 ERROR) |
| `hook <pre-tool-use\|session-start>` | the Claude Code hook entry points; JSON on stdin |

Outcomes: `ok | warning | needs_input | blocked | failed | infra-death`. `infra-death` needs no figures and does not count as an attempt.

## Ticket conditions (`acquire`)

| Kind | Requires |
|---|---|
| scout-map | a task in progress |
| security-threat-model | a design in `draft` whose frontmatter says `security: pending`, recorded in the task (`new --design`, or `design attach <path>` when the task was created without it) |
| scout-scope | design `approved` |
| implementer | large: design `approved`; a plan with phase n; scope report recorded or skipped with a reason; earlier phases committed; fewer than 6 attempts on the phase (the 7th says "reopen the design"); at least one calibrated acceptance check on the phase (a phase whose checks were all demoted to open questions names them and the `plan amend --check … --failure …` that records one) |
| reviewer | tier ≥ 1 declared; the implementer ticket of the current attempt settled `ok` or `warning` |
| security-audit | as reviewer, tier 2 |
| retro | task `done` |

One ticket open at a time, with one exception: several `scout-map` tickets may be open together. The two review lenses run one after the other (`reviewer`, then `security-audit`): they audit one working tree, and a mutation probe by one would be a phantom defect for the other.

**Tree fingerprint.** `settle` of an implementer records the working tree's git tree id on the ticket (`tree`: tracked changes and untracked files, minus what the project ignores). `settle` of a lens computes it again and compares with the implementer ticket of the same attempt: a tree that moved names the paths and keeps the lens ticket open -- a mutation probe ends with a byte-for-byte restore. `commit-check` and `phase done` compare the tree again against the final-attempt implementer ticket, on the paths the phase can affect only.

**Phase baseline.** The phase's `baseline` is the tree id at its first `phase extract` or first `acquire implementer`, whichever comes first; it is written once, kept through every later attempt whatever its outcome and through `plan generate` / `plan amend`, and stored on the phase apart from the ticket's settle `tree`. A phase past its first attempt, or whose tree git cannot fingerprint, has none (the key is absent). The paths a phase changed are those that differ between its baseline and a settle tree and whose content in the settle tree is not HEAD's, so a file committed after the baseline is not the phase's work; paths are read NUL-separated and match an expected entry exactly, or by prefix for an entry ending in `/`. A stored `baseline` or `tree` that is not a full git object id never reaches git: it reads as an unreadable tree. A path the machine prints is one delimited token on one line (bare when made of ordinary characters, else quoted, bash `$'...'` when it holds a quote, a backslash or a control character); a restore line removes a path before writing its blob back (`rm -f -- <path> && git cat-file blob <tree>:<path> > <path>`), so it never writes through a symlink; the lines are for bash.

## Task JSON

```json
{
  "schema": 1, "task": "2026-09-05-slug", "kind": "large", "status": "active",
  "created_at": "…Z", "updated_at": "…Z", "closed_at": null,
  "design": ".ai-team/designs/2026-09-05-slug.md", "plan": ".ai-team/plans/2026-09-05-slug.md",
  "scope_report": ".ai-team/explorations/2026-09-05-slug-scope.md", "scope_skipped": null,
  "pending_question": null,
  "phases": [ { "n": 1, "title": "…", "status": "pending", "attempts": 0, "tier": null, "tier_reason": null, "commit": null, "amendments": [],
               "baseline": "<tree id, absent until recorded>", "tier_word": "<the user's review-off words, absent unless given>" } ],
  "tickets": [ { "id": "t1", "kind": "implementer", "phase": 1, "attempt": 1, "issued_at": "…Z", "settled_at": null,
                 "outcome": null, "model": null, "tokens": null, "tool_uses": null, "duration_s": null,
                 "report": null, "verdict": null, "findings": null, "deferred": [], "tree": null } ],
  "rulings": [ { "at": "…Z", "ticket": "t7", "finding": "F-2", "text": "…", "cost_if_wrong": "…" } ]
}
```

Timestamps are the machine's.

## Inputs the machine parses

**Design file** (`.ai-team/designs/<task>.md`): frontmatter `title`, `created_at`, `status: draft | approved`, `map_report`, `security: not-needed | pending | done`; sections by `## ` heading, Spanish or English names accepted (`Objetivo`/`Objective`, `Decisiones`/`Decisions`, `Seguridad`/`Security`, `Fuera de alcance`/`Out of scope`, `Fases`/`Phases`, and under `## Diseño`/`## Design` the sub-heading `### Superficies nombradas`/`### Named surfaces`). Each phase is a `### Fase N — Title` (or `### Phase N — Title`) block with the lines `Entrega:`/`Delivers:`, `Escenarios:`/`Scenarios:` followed by `- ` bullets, and `Check:` followed by one backticked command per line or bullet.

**Scope report** (scout, `mode: scope`): a Markdown report whose final fenced ```json block is
`{"kind": "scope-report", "phases": [{"n": 1, "expected_files": [{"action": "MODIFY", "path": "…", "evidence": "file:line"}], "acceptance_checks": [{"command": "…", "expect": "exit N", "calibration": {…}}], "constraints_candidates": ["…"], "open_questions": ["…"]}]}`.
Every phase of the design must appear. A phase absent from the report fails `plan generate`.

**Test mirror** (`structure.test_mirror` in `.ai-team/config.yaml`, read only when `strict_tdd: true`): a block-style list; each item is `- source: <dir>/` followed, indented under it, by `tests: <dir>/` and an optional `prefix:` or `suffix:` for the file stem (`source: .` is the project root; `tests: .`, the flow form `{source: …}` and any other key are refused). The mirror of a path is the first matching rule's test directory, the path below the source directory, the stem wrapped in prefix and suffix, and the extension unchanged; a path already under a test directory is a mirror, not a source. `plan generate` (large scoped, scope-skipped and bounded) and `plan amend` add the mirror of every expected file to `expected_files` -- MODIFY when it exists on disk, CREATE otherwise, evidence `test mirror of <path> (config structure.test_mirror)` -- and its directory to `allowed_edit_roots`; a mirror the scout listed keeps the scout's entry. Under `strict_tdd` with no rule the command refuses and prints the block to add; a malformed block raises an error naming its `config.yaml` line. `strict_tdd` null or empty reads as false.

**Calibration** of an acceptance check (scope report, plan, phase file) -- what the command did on the current tree:
- green today: `{"executed": true, "exit_code": N, "digest": "<last output lines>", "failure_signature": "<how a known failure shows>"}` with `exit_code` equal to `expect`'s N;
- red today: `{"executed": true, "exit_code": M, "digest": "…", "red_reason": "<why it fails now and that the phase turns it green>"}`;
- not run: `{"executed": false, "target": "file:line", "reason": "…"}` and no `expect` -- `plan generate` moves it to the phase's `open_questions`.
`expect` is always `exit N`. A digest that is a zero-work output (`No tests found`, `0 files analyzed`, `Tests: 0 total`) is refused. A phase whose design has checks and whose scope entry calibrates none and questions nothing fails `plan generate`. Checks the machine runs itself add `"tree": "<short HEAD>[+dirty]"`.

**Review report** (reviewer, security code-audit): a Markdown report whose final fenced ```json block is the Review Receipt (`result-envelope.md` → Review Receipt). Its `verdict` is three-valued -- `review-blocked` when a finding of any lens is CRITICAL, `review-gated` when the highest is MAJOR, `review-clear` otherwise -- and the machine stores the verdict derived from the findings at `settle`, for a full receipt and a security fragment alike; a written verdict that differs from the findings is a VIOLATION naming the expected value and the finding that sets it. `commit-check` and `close` decide from findings and dispositions, never from the stored verdict. A full receipt settled before this rule that reads a MAJOR with `review-clear` no longer validates: `commit-check` refuses it ("no longer validates") and the next step is `ai-team acquire implementer --phase <n>`, then review again on the next attempt.

## Engram mirror

`design approve`, `close` and `settle --defer` call `engram save` when the binary is on `PATH`; failure or a timeout prints one warning and the verb still exits 0. Nothing is ever read back from engram to decide.
