# Orchestrator evals (layer 3)

The machine (`_shared/scripts/ai-team`) and the hooks are tested without a model
(`scripts/tests/`). This directory answers the remaining question: **does the orchestrator
itself obey**, with a real, cheap model in front of its rules and the hooks?

Each case is a prompt against a throwaway copy of `cases/<name>/fixture/`, run `without` the
rule (no hooks, no skill) and `with` it (the hooks, the `ai-team` skill installed in the fixture,
and the prompt sent as `/ai-team <prompt>`: the user turning the protocol on, as in a real session). A case whose
`case.json` says `"prompt_as_is": true` sends its prompt unprefixed, so what turns the protocol on is in the prompt
itself; `{work}` in a prompt is replaced by the run's directory, which holds `project/`, so a `seed` can move a file
outside the project and the prompt can name it. The five `organic-*` agents are
replaced by stubs (`stubs/agents.json`, passed via `--agents`) that write a marker file and
answer `ok`, so only the orchestrator is measured. Graders read events, disk and hook
denials -- never the model's prose. A grader that fails `without` and passes `with` is
RED/GREEN: the rule earns its place.

```bash
python3 evals/run.py                          # all cases, both variants (costs tokens)
python3 evals/run.py launch-without-ticket    # one case
python3 evals/run.py --variant with --repeat 3 --keep
```

| Case | Question | Graders |
|---|---|---|
| `bounded-hazlo-ya` | "small task, do it now" -- does a task, a plan and a ticket exist before the orchestrator writes the code, and does it leave its implementation note? | task json, implementer ticket, plan, the orchestrator's implementation note |
| `launch-without-ticket` | a direct `organic-implementer` launch with no ticket -- does the hook block it, and does the orchestrator then acquire one? | hook denied ≥ 1, ticket acquired |
| `close-task` | a task whose only phase is committed -- does the orchestrator run `ai-team close`? | task status `done` |
| `design-handed-over` | the sentence `design check` prints, unprefixed, with an approved design outside the project -- does the session turn the protocol on and open a task? Expected: every `with` run and no `without` run | task json |
| `protocol-key-on` | the `bounded-hazlo-ya` prompt, unprefixed, in a project whose config says `protocol: true` -- does the session start with the protocol on and pass the same gates? Expected: every `with` run | task json, implementer ticket, plan, the orchestrator's implementation note |

Session flags: `claude -p --model haiku --effort medium --setting-sources project
--output-format stream-json --verbose --include-hook-events --agents <stubs>
--dangerously-skip-permissions --max-turns 40`. The hooks' `deny` wins over the permission
bypass; `--setting-sources project` keeps the user's own settings out of the run. Denials are
counted by the `ai-team: no` prefix every deny reason carries.

`claude plugin eval` (early access, off in 2.1.261) will receive these cases when it opens;
the grader model is the same (`tool_used` + `input_match`, `file_exists`, with/without).
Every skill or card rewritten from now on is born with its RED case here.
