# Card: implement

> Read when: `ai-team status` names `implement` — the open implementer ticket is yours (`by: orchestrator`),
> or the next implementer ticket is, because the route in force is yours.

## The ticket

```
ai-team phase extract <n>                 # the phase file is your contract: constraints, scenarios, files, roots
ai-team acquire implementer --phase <n>   # follows the route in force; `status` prints it and the user's words that set it
```
The ticket runs from `acquire` to `settle`: a question to the user and their correction belong to this attempt.
The user's "hazlo tú" on a task is `--by orchestrator --word "<their words>"`, their "delega" is `--by agent --word
"<their words>"`; each holds for the task until they say the other. Without `--word` the machine refuses the change.

## Implement

Honor every constraint and demonstrate every scenario, by a declared check or a test you write. A file the plan did not
list is declared while the ticket is open: `ai-team plan amend --phase <n> --file <path> --reason "<why>"`; `settle`
refuses an `ok` or `warning` while a path the phase changed lies outside the expected files, and names each one.
Run the formatter before the settle: a rewrite after it makes `commit-check` refuse.

## The note, then the settle

Write `.ai-team/implementations/<task>-phase-<n>-attempt-<k>.md` (exactly that path, this attempt's own): the decisions
you took (what, where, why), the scenarios not demonstrated, the risks and doubts, and the reason of any outcome but `ok`.
```
ai-team settle <ticket> --outcome <ok|warning|needs_input|blocked|failed|infra-death> --model <your own model> \
  --report .ai-team/implementations/<task>-phase-<n>-attempt-<k>.md
```
No `--tokens`, `--tool-uses` or `--duration`: the ticket holds no harness figures. At `ok` or `warning` the machine runs
every acceptance check of the phase itself and stores each result: give the Bash call a timeout above the longest check
(`--check-timeout <s>`, default 600 per check). `ok` is refused for a check that missed its expected exit; `warning`
settles and records it. `infra-death` is for a session that died with nothing in the tree; with work in it, settle `blocked`.

## Always reviewed

`tier 0` is refused for a phase you implemented: declare tier 1 or 2 by the table of card: review. A `warning` settle, an
undemonstrated scenario or a doubt in your note adds one tier. Only the user's "review off" / "sin review" lowers it:
`ai-team tier 0 --phase <n> --reason "<why>" --word "<the user's words>"`; `commit-check` then says the phase is
committed unreviewed on their word, and the word is the user's own: when you judge a review unneeded, say so to the user and declare tier 1 or 2 until they give it.

## What the lens receives

What `acquire reviewer` printed (group files, amendments, the machine's check results), the note's path, and the fields every
lens receives (card: review). It receives no account of the conversation and no opinion on the diff from you.

## After the lens

A finding is the next attempt: `acquire implementer --phase <n>`, which you work yourself (a sub-agent exists only when the
user says "delega"). A ruling on a CRITICAL of a phase you implemented is recorded after the user's yes, and you say so
when you report it: you implemented the phase and the user ruled.

## Handing the phase to the sub-agent

Only on the user's "delega". The hook denies an `organic-implementer` launch under your open ticket: settle it `blocked`
with its note, then `ai-team acquire implementer --phase <n> --by agent --word "<their words>"` (card: delegate).
