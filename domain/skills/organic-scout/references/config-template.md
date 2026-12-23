# config.yaml Template

Annotated YAML template for `.ai-team/config.yaml`. Fill in values detected during bootstrap
mode.

> **Format**: every block below uses `<placeholder>` or `{placeholder}` syntax for values the
> scout fills in. Inline comments list common alternatives (e.g. `e.g. typescript | php | go
> | ...`). The template names no canonical stack — it adapts to whatever the target project
> uses.

> **Canonical key set**: the orchestrator's Config Refresh Check (Session Init in
> `_shared/cards/classify.md`) diffs existing project configs against this template's
> top-level keys and offers to append the missing ones. When adding a key here, give it a
> safe-absent default (every consumer keeps working when the key is missing) so pre-existing
> projects upgrade additively on their next session.

```yaml
project:
  name: "{detected from project manifest (package.json / composer.json / Cargo.toml / go.mod / pyproject.toml / Gemfile) or directory name}"
  type: "{app | library | monorepo}"

stack:
  languages:
    - name: "{language}"        # e.g. typescript | php | go | rust | python | ruby
      version: "{version}"
    # Repeat the block per detected language.
  frameworks:
    - name: "{framework}"       # e.g. react | next | vue | angular | svelte | astro | nestjs | symfony | laravel | django | flask | rails
      version: "{version}"
    # Repeat the block per detected framework. Omit the list entirely if no framework is detected.
  testing:
    - name: "{test runner}"     # e.g. vitest | jest | mocha | playwright | cypress | phpunit | pytest | rspec | go test
    # Repeat the block per detected test runner.
  styling:
    - name: "{styling}"         # e.g. tailwind | sass | css-modules | styled-components | plain-css | none
      version: "{version}"      # omit if not versioned
    # Repeat the block per detected styling tool.
  package_manager: "{pm}"       # Options: pnpm | yarn | bun | npm | composer | cargo | go | pip | poetry | bundler

conventions:
  # Extract from existing config files (lint config, formatter config, editor config, language strictness flags).
  # Each entry is a one-line constraint that downstream delegations must respect.
  - "{constraint}"
  # Common examples (replace with detected): "max line length 120", "no default exports", "snake_case file names", "PSR-4 autoloading", "Conventional Commits", "strict mode enabled".

commit_strategy: auto  # orchestrator's own commit-creation step: auto = commits at each objective's
                       # close without pausing; manual = presents the staged file set and waits for
                       # user confirmation before committing (_shared/cards/commit.md)

# protocol: true
#   Optional, safe-absent default: false. A top-level boolean: with true, a session opened in this
#   repository starts with the ai-team protocol on. The SessionStart hook (Claude Code) reads this
#   key alone and, with no task in progress, names the `ai-team` skill; with a task in progress the
#   protocol is on whatever the key holds. The key turns the protocol on and nothing else: approvals
#   and the user's words still come from the user. `true` or `false`; `~`, `null` or an empty value
#   read as absent; any other value leaves the protocol off and the hook names its line. The key is
#   `protocol:` at the start of its line, followed by a space or the end of the line. A line written
#   otherwise (`protocol:true`, `Protocol:`, a byte-order mark before it) is not the key: the hook
#   prints nothing about it and the protocol stays off, as the machine reads `strict_tdd`.

# strict_tdd: true
#   Optional, safe-absent default: false. The orchestrator appends the
#   STRICT TDD MODE directive to organic-implementer delegations only when three
#   conditions hold together: strict_tdd: true, test_commands.unit is declared
#   below, and the objective changes behavior in a testable artifact the
#   declared runner can exercise (never prose/docs/config/templates/skill
#   definitions). strict_tdd: true with test_commands.unit absent sends no
#   directive -- the orchestrator tells the user and records the gap in the
#   task's design notes, never inventing a runner command. organic-implementer then
#   returns tdd_cycles evidence for each red -> green cycle
#   (red -> green -> triangulate -> refactor).

# structure.test_mirror (below, under `structure:`)
#   Optional, safe-absent; required once strict_tdd: true. It declares where each source file's
#   unit test lives; the machine reads it, never infers it, and adds the mirror of every expected
#   file (file and edit root) to the plan. Block-style list only; the flow form `{source: ...}`
#   is refused. `source: .` means the project root; `tests: .` is refused.
#   When strict_tdd: true and the key is absent, `plan generate` / `plan amend` refuse and print
#   this block -- read the test layout once (one source file and its test) and add it:
#     structure:
#       test_mirror:
#         - source: "<source directory>/"
#           tests: "<mirrored test directory>/"
#           suffix: "<optional stem suffix>"   # or prefix: "<optional stem prefix>"
#   Examples, one convention each (the extension is kept as it is):
#     - source: "src/"       # src/Domain/Flag.php -> tests/Unit/Domain/FlagTest.php
#       tests: "tests/Unit/"
#       suffix: "Test"
#     - source: "app/"       # app/flags.py -> tests/test_flags.py
#       tests: "tests/"
#       prefix: "test_"

# test_commands:
#   unit: "{command}"       # e.g. "npm test" | "pytest" | "phpunit"
#   security: "{command}"   # e.g. "npm audit" | "composer audit"
#   Optional. `unit` is the strict_tdd test runner the orchestrator cites, also re-run by
#   organic-reviewer's verification lens when acceptance_checks don't already cover it.
#   `security` is the dependency auditor organic-security reads in code-audit mode; omit
#   if not configured.

# review_gates:
#   - name: "{gate-id}"      # e.g. coverage, migration-lint
#     command: "{command}"   # e.g. "npm run coverage -- --min 80"; exit 0 = pass. The threshold
#                             # lives inside the command / project config, not in this key.
#     blocking: true          # optional, default true
#   Optional, safe-absent. Objective review gates executed by organic-reviewer's verification
#   lens alongside the phase's acceptance_checks re-run — exit code
#   only. A failing gate lands in `lenses.correctness.findings[]` citing this gate's own
#   declaration line — always a resolvable citation. Findings carry their own per-finding
#   `confidence`; the orchestrator's downstream triage is the filter, never a suppression rule
#   at the lens (see `_shared/result-envelope.md` → Review Receipt). A failing blocking gate
#   (blocking: true, or blocking absent) is a CRITICAL finding (verdict: review-blocked);
#   blocking: false is a MAJOR finding (verdict: review-gated) that needs a ruling or a deferral. An unrunnable gate is
#   omitted from `verification` and noted in `risks` — never fabricated pass/fail. Calibration
#   (`_shared/evidence-protocol.md` -> Rule 7): whoever hand-adds a gate here first runs it
#   against a known-failing state (or a synthetic fixture) to confirm it CAN fail, and runs it
#   twice to rule out a cached green; a zero-work result (e.g. "0 files analyzed", "no tests
#   matched") is never accepted as a passing gate. See config/schema.yaml for the full field
#   reference.

# retro: on-signal
#   Optional, safe-absent default: on-signal. Read by the orchestrator when `ai-team close` flips a task to
#   `done` (_shared/cards/close.md), to decide whether to delegate organic-retro:
#     always     -> delegate organic-retro unconditionally at task close
#     on-signal  -> delegate only when >=1 signal fired this task: >=2 attempts on a phase, an infra-death,
#                   a red blocking review_gates gate, or a single delegation reporting >300k
#                   tokens
#     off        -> never delegate organic-retro
#   Absent from config.yaml behaves exactly like an explicit on-signal.

structure:
  source: "src/"
  tests: "src/**/*.test.ts"
  components: "src/components/"
  # Detected from actual directory structure. Common variations:
  #   source: "src/" | "app/" | "lib/" | "packages/{name}/src/"
  #   tests:  "**/*.spec.ts" | "tests/" | "__tests__/"

architecture:
  style: "{detected style}"
  # Options: ddd | hexagonal | mvc | layered | modular | unknown
  layers:
    - name: "{layer}"
      path: "{path}"
    # ddd example:
    #   - name: domain      path: src/*/domain/
    #   - name: application path: src/*/application/
    #   - name: infrastructure path: src/*/infrastructure/
    # layered example:
    #   - name: controllers path: src/controllers/
    #   - name: services    path: src/services/
    #   - name: entities    path: src/entities/
  bounded_contexts:
    - name: "{context}"
      path: "{path}"
    # Empty list [] when project is not DDD/hexagonal or single-domain
  patterns:
    - "{pattern}"
    # Values: cqrs | repository-pattern | event-driven | event-sourcing |
    #         mediator | factory-pattern | role-based-access | saga
    # Empty list [] when no patterns detected

# model_overrides:
#   Optional, safe-absent (defaults live in the adapter's agent files and _shared/cards/delegate.md -> "Model
#   Routing"). Project-level override of the default model per delegated worker.
#   organic-reviewer: opus     # e.g. upgrade from the sonnet default
#   Worker names: organic-implementer | organic-reviewer | organic-security |
#   organic-scout | organic-retro.

# rules:
#   Optional, safe-absent. Free-text custom rules for AI agents, added by hand
#   (not written by scout bootstrap).
#   - "{rule}"
#   Examples: "Never use default exports", "Database queries go through repository pattern".
```

## Detection Heuristics Summary

### Stack markers (scan project root in order)

| File | Detects |
|------|---------|
| `package.json` | Node.js, framework (react/next/vue/angular/svelte/nestjs), package manager |
| `tsconfig.json` | TypeScript |
| `composer.json` | PHP, framework (symfony/laravel) |
| `go.mod` | Go |
| `Cargo.toml` | Rust |
| `pyproject.toml` / `requirements.txt` | Python |
| `Gemfile` | Ruby |
| `turbo.json` / `pnpm-workspace.yaml` / `lerna.json` | Monorepo tooling |
| `vitest.config.*` / `jest.config.*` | Testing framework |
| `tailwind.config.*` | Tailwind CSS |

### Package manager (lock file precedence)

| Lock file | Package manager |
|-----------|----------------|
| `pnpm-lock.yaml` | pnpm |
| `yarn.lock` | yarn |
| `bun.lockb` / `bun.lock` | bun |
| `package-lock.json` | npm |
| `composer.lock` | composer |

### Architecture style signals

| Directory pattern | Infers |
|-------------------|--------|
| `domain/`, `application/`, `infrastructure/` nested inside feature folders | `ddd` |
| Top-level `domain/`, `application/`, `infrastructure/`, `presentation/` | `hexagonal` |
| Flat `controllers/`, `services/`, `models/`, `views/` | `mvc` |
| Flat `controllers/`, `services/`, `entities/`, `repositories/` | `layered` |
| Feature folders with mixed concerns | `modular` |
| No clear pattern | `unknown` |

### Code patterns signals

| File naming pattern | Pattern |
|---------------------|---------|
| `*Command.{ts,php}` + `*Handler.{ts,php}` | `cqrs` |
| `*Query.{ts,php}` + `*QueryHandler.{ts,php}` | `cqrs` (read side) |
| `*Event.{ts,php}` + `*Listener.{ts,php}` | `event-driven` |
| `*Repository.{ts,php}` interface + impl in different layer | `repository-pattern` |
| `*Saga.{ts,php}` or `*Projection.{ts,php}` | `event-sourcing` |
| `@nestjs/cqrs` usage | `mediator` |
