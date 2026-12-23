# Card: classify

> Read when: a request arrives and `ai-team status` shows no task in progress.

Every request is classified **aloud**, before any file is touched:

| Class | Signal | What happens |
|---|---|---|
| question / probe | the user wants an answer or an experiment | answer or try it; nothing is saved |
| bounded change | you can settle it after reading 1–3 files yourself | four lines in chat, the user's yes, one task with one phase |
| large change | anything else: new flow, several surfaces, unknown territory | design first (card: design) |

In doubt, the heavier class. Mid-task a class only goes up. If a "bounded" change needs a 4th file to understand, it was large: say so and switch.

## Bounded change

1. Read the 1–3 files yourself. Ask the user the questions one at a time: the most blocking one, with your recommendation; the next comes after the answer, optionally with one line saying how many remain.
2. Write the four lines in chat, in the user's language:
   **objective** (the observable result) · **decisions** (invariants in plain words, each with
   how it is demonstrated) · **check** (a runnable command) · **out of scope**. A decision that
   classifies an external system's response carries the sample body verbatim, or says "no
   sample available" so the implementer asks for one.
3. Wait for the yes. An explicit advance approval in the request ("apruebo de antemano",
   "no me preguntes", "sin confirmar") IS the yes: write the four lines aloud and go on. Then pass
   them to the machine in English — the plan is what the implementer reads, you or the sub-agent (`_shared/common-rules.md` → Principle 7):
   ```
   ai-team new <slug> --kind bounded
   ai-team plan generate --objective "…" --decision "…" [--decision "…"] --check "…" --failure "…" [--check "…" --failure "…"] --out-of-scope "…" --file <path> [--file <path>]
   ```
   The machine runs each `--check` now and records its calibration; `--failure` says how the check
   fails (a known failure's signature when it is green today, why it is red today otherwise). A
   check that takes minutes needs the Bash call's own `timeout` raised above the default. Read the
   `!` lines it prints: a red-today check is the phase's own gap, or a pre-existing failure to fix
   or drop before implementing.
4. Who implements follows the kind. On a bounded task you implement the phase yourself under an implementer ticket; on a large task the implementer sub-agent does. `ai-team status` names the card: implement or delegate.

## Large change

```
ai-team new <slug> --kind large
```
Then card: design. A large change starts with the design, even when it looks clear.

**A request that carries a design path** is a large change whose design is written: `ai-team new <slug> --kind large --design '<path>'`, then `ai-team status` (a draft: card design · approved: card plan, scope pass included, since this session mapped nothing).
Before that scope pass, show the user the carried-approval lines `new` printed, with their `Check:` commands.

## The user's word wins

"hazlo tú" / "do it yourself" with no task in progress → you implement inline, alone; the machine's only line is
your saying so. On a task it is `--by orchestrator --word "<their words>"` at the next `acquire implementer`, and
"delega" is `--by agent --word "<their words>"`, even for a small thing; each holds for the task until they say the
other. "review off" / "sin review" holds for the task: declare each phase's tier 0 with `ai-team tier 0 --phase <n> --reason
"<why>" --word "<their words>"` (on a phase you implemented it is the only way to tier 0); nothing is reported as reviewed
while it is off. "review on" ends it: declare every phase not yet committed tier 1 or 2. Their word is final.

## Decision test

A constraint is an invariant, not a mechanism: if the sentence stays true when the
implementer rewrites the function from scratch, it is a decision; otherwise it is a
mechanism and does not belong in the four lines (a regex, a `startswith`, a file layout).
