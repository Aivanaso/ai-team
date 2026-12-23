# Card: delegate

> Read when: `ai-team status` names `delegate`: the next implementer ticket is a sub-agent's, on a large task or on a
> bounded one the user moved to the agent with "delega" (on your own route the card is implement).

```
ai-team phase extract <n>                 # writes .ai-team/plans/<task>/phase-<n>.md
ai-team acquire implementer --phase <n> --by agent --word "<the user's words>"   # the first agent ticket of a bounded task
ai-team acquire implementer --phase <n>   # every other agent ticket: the route in force is the agent's; the output names the attempt and the model
```
Moving a bounded task from your own route: settle your open ticket `blocked` with its note, then the first command.

| Attempt | Who | Model · effort |
|---|---|---|
| 1 | fresh `organic-implementer` | sonnet · high |
| 2–4 | **the same** implementer, resumed with `SendMessage` and the findings; a fresh one when the previous attempt was yours | (its own) |
| 5–6 | fresh implementer | opus · high |
| 7 | denied — reopen the design (amend, approve on the user's yes, regenerate) | — |

## The launch prompt (attempt 1, 5, 6)

Paths only — the agent reads the files itself. Shape:

1. `You are the organic-implementer executor. FIRST ACTION: read your skill at <install_dir>/skills/organic-implementer/SKILL.md.`
2. `## Skill and Protocol Paths` — the SKILL.md, `_shared/context-protocol.md`, `persistence-contract.md`, `common-rules.md`, `result-envelope.md`, `evidence-protocol.md`.
3. `## Injected Context` — `project_root`, `current_iso_utc`, `install_dir`, `phase_file` (the extracted path), `plan`, `design` (or `none`), `attempt`, `strict_tdd` (only when config says so and a test runner is declared).
4. `## Skills to load before work` — matching rows of `.ai-team/skill-registry.md`, when any.
5. The UNTRUSTED CONTENT tail (`_shared/common-rules.md` → Principle 6), verbatim.

The phase file IS the contract: objective, constraints, scenarios, checks, files, roots. The
prompt carries its path; the contract lives in the file. `Agent(model=…)` wins over the agent file's default.

## The resume message (attempts 2–4)

`SendMessage` to the attempt-1 agent: the reviewer's findings by id with `file:line`, the
case each fix must handle (the case, so the fix is theirs), the checks to re-run, "return a fresh
envelope". Batch every finding into one message.

## While it runs

Wait. The tree is the sub-agent's until it returns; your next read of it is the envelope.
When it returns: card: ingest.
