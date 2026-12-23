# Design file format

> The one statement of what a design file is. `ai-team design check <path>` proves a file has this
> shape; the walk through the decisions with the user proves its content (an unfilled skeleton passes).

One design serves one task of one repository, and is written in English. Where the file may live:
`_shared/machine.md` → "Where a design lives".

## Skeleton

Copy it to a file and replace every `<...>`. Each heading takes its own line.

```markdown
---
title: "<what is built, one line>"
created_at: "<ISO 8601 UTC>"
status: draft
map_report: ".ai-team/explorations/<task>-map.md"
security: pending
---
## Objective

<what changes, and for whom>

## Context

<where the work comes from and what the map pass found, with file:line>

## Questions and answers

- <question> -- <the user's answer, in their words>

## Approaches considered

1. **Chosen: <approach>.** <why>
2. <rejected approach> -- <why>

## Design

### Components and flow

<how it works>

### Errors and edge cases

- <case> -- <behaviour>

### Named surfaces

- `<path/to/file:1>` -- <what changes there>
- `<path/to/new_file>` (new) -- <what it holds>

### External conditions to preserve

- <behaviour that stays, with file:line>

## Decisions

- <an invariant in plain words>. Demonstrated: <the test or command that shows it>.

## Security

<with `not-needed`: `Not applicable: <why>`; after the security pass: one bullet per requirement>

## Out of scope

- <what this task leaves as it is>

## Phases

### Phase 1 — <title>

Delivers: <what exists when the phase is done>
Scenarios:
- Given <state>, when <action>, then <observable result>.
Check: `<command that proves the phase>`
```

## Frontmatter

`key: value` lines between `---` fences, at the top of the file.

| Key | Value |
|---|---|
| `title` | one line saying what is built |
| `created_at` | ISO 8601 UTC |
| `status` | `draft`, or `approved` once the user said yes |
| `map_report` | the map pass reports, separated by `, `: project-relative paths; an author working outside the repository writes the absolute paths of their own map reports, or `""` |
| `security` | `pending`, `not-needed` or `done` |
| `approved_at` | written by `ai-team design approve` |

## When `security` is `pending` and when `not-needed`

`pending` when the design touches a tier-2 surface: auth, crypto, secrets, payments, PII,
migrations/deletion, untrusted-input parsing, permission checks, public contracts, a blocking gate
of the review plane. The security pass runs on the draft, before the approval, and its
requirements enter as decisions. `done` is written by the settle of that pass.
Every other design is `not-needed`, with the reason in `## Security`.

## Shapes the machine reads

- **Named surface**: one bullet per file, `path:line` or `path (new)`, relative to the repository
  root, with no `..` segment. A path with no line number reads as a new file.
- **Decision**: one `- ` or `1.` bullet (an indented line continues it): an invariant in plain
  words plus how it is demonstrated. A plan needs at least one.
- **Phase**: `### Phase N — Title`, numbered 1..N in order, then `Delivers:`, `Scenarios:` with
  given/when/then bullets, and `Check:` with one backticked command per line or bullet. Each phase
  needs at least one scenario and one check.

## Spanish names the parser also takes

Sections `Objetivo`, `Contexto`, `Preguntas y respuestas`, `Enfoques considerados`, `Diseño`,
`Decisiones`, `Seguridad`, `Fuera de alcance`, `Fases`; sub-headings `Superficies nombradas`,
`Condiciones externas a conservar`; in a phase, `Fase N`, `Entrega:`, `Escenarios:`,
`Comprobación:`; in a named surface, `(nueva)` or `(nuevo)`.
