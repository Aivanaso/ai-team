---
title: "The app exposes a DEBUG switch, off by default"
created_at: "2026-12-23T09:00:00Z"
status: approved
map_report: ""
security: not-needed
---
## Objective

`src/app.py` exposes a `DEBUG` constant, off by default, that later code can read.

## Context

The application is one module, and it holds a single constant (`src/app.py:1`).

## Questions and answers

- Is the switch read from the environment? -- "No, a constant is enough".

## Approaches considered

1. **Chosen: a module constant.** It matches the constant the module already holds.
2. An environment variable -- rejected: nothing sets one today.

## Design

### Components and flow

`src/app.py` gains `DEBUG = False` after `VALUE`.

### Errors and edge cases

- The module is imported twice -- the constant keeps its value.

### Named surfaces

- `src/app.py:1` -- the new constant

### External conditions to preserve

- `VALUE` stays 1 (`src/app.py:1`).

## Decisions

- `DEBUG` is off unless the code changes. Demonstrated: the check of phase 1.

## Security

Not applicable: a constant with no input, no permission and no data.

## Out of scope

- Reading the switch anywhere.

## Phases

### Phase 1 — The switch

Delivers: the `DEBUG` constant in `src/app.py`.
Scenarios:
- Given the module, when it is imported, then `DEBUG` is false and `VALUE` is 1.
Check: `python3 -c "import sys; sys.path.insert(0, 'src'); import app; assert app.DEBUG is False and app.VALUE == 1"`
