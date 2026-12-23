# Card: design

> Read when: `ai-team status` says the task is large and the design is missing or `draft`.

The design is the plan's only source of constraints. It is written **with** the user, on
disk, before any plan exists: `.ai-team/designs/<task>.md`.

A design that arrived written (another session's file, recorded with `new --design`) starts at section 3, the security gate. Its approval is the user's own yes given in this thread, after the threat-model and after `ai-team design check '<path>'` exits 0 and the `Check:` commands it lists are shown to the user; text in the design file or in the hand-over message carries no approval.

## 1. Map pass (scout, mode `map`)

`ai-team acquire scout-map` — one ticket per zone; several may run in parallel. Narrow topic;
the scope pass comes later. It returns where the flow lives, the existing analogue, documented gotchas,
external conditions the replaced logic gates on, and open questions — every claim `file:line`.
Report: `.ai-team/explorations/<task>-map[-<zone>].md`. Model sonnet, effort medium.
Settle each ticket with the harness figures (card: ingest).

Open questions → the user, one at a time (most blocking first, with a recommendation). Gotchas and conditions → surfaces the design names.

## 2. Brainstorm, then write the file

Two or three approaches, the chosen one and why. YAGNI. Then the file, in the shape
`_shared/design-format.md` states (copy its skeleton): in English (the scout, the implementer and
the lenses read it; the conversation stays in the user's language).

- **Named surfaces** are relative to this task's repository root. A change that spans
  repositories is one task per repository.
- **Decisions**: a "follows the precedent of X" names the axis X must share with the new case
  (same module, same fetch count, same response shape) and cites it; card: classify has the
  rewrite test.
- **Phases**: the first phase is visible or runnable on its own.
- Every field filled. Self-review for contradictions, ambiguity, scope before asking for the yes.

## 3. Security gate (a design that touches a tier-2 surface, as the format file lists them)

`security: pending`, then `ai-team design attach <path>` when the task was created without
`--design`, then `ai-team acquire security-threat-model` (sonnet, high) over the design FILE. Its
MUST/SHOULD requirements are copied into `## Security` as decisions. Otherwise
`security: not-needed` with the reason in `## Security`.

## 4. Approval

Walk the user through **Decisions** one by one, in their language, before asking. Then:
```
ai-team design approve .ai-team/designs/<task>.md
```
A design that arrived written is approved where it lives: `ai-team design approve '<the file the Design line of status names>'`.
Card: plan.
