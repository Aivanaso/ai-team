# ai-team — Claude Code Adapter

Install the ai-team framework — a task state machine, two hooks, nine orchestrator cards and
five sub-agent skills, plus the two skills of the main conversation — for use with Claude Code.

## Install

```bash
# Via adapter directly:
./adapters/claude-code/install.sh

# Or via the top-level selector:
./scripts/install.sh --adapter=claude-code
```

## Prerequisites

Claude Code installed. `python3` (standard library only) on `PATH`: it runs the machine
(`~/.claude/skills/_shared/scripts/ai-team`) that the hooks and the orchestrator call.

## What the install does

1. **Copies skills** from `domain/skills/` to `~/.claude/skills/{organic-implementer,organic-reviewer,organic-scout,organic-security,organic-retro}/` and `~/.claude/skills/_shared/` (protocols, `machine.md`, `cards/`, `scripts/ai-team` + the `ai_team/` package). The launcher is made executable and smoke-run.
2. **Rewrites skill paths** in the installed `.md` files — relative `skills/_shared/…` references become `~/.claude/skills/_shared/…`, idempotently.
3. **Copies agent files** to `~/.claude/agents/` (model and effort per worker live in their frontmatter).
4. **Registers two hooks** in `~/.claude/settings.json` through `merge-hooks.py`: `PreToolUse` on `Agent` (a sub-agent named `organic-*` needs an open ticket, else the launch is denied with the exact command to run) and `SessionStart` on `startup|clear|compact` (with a task in progress it prints `ai-team status` into the session's context and names the `ai-team` skill; with a ledger and no task it prints one line saying the protocol is off and how the user turns it on; outside a project it is silent). A backup `settings.json.bak-<UTC stamp>` is written first; every foreign hook and setting survives byte for byte; re-running is idempotent.
5. **Installs the two adapter skills** from `templates/skills/`: `ai-team` into `~/.claude/skills/ai-team/`, the orchestrator's rules, loaded when the user asks for the protocol; `ai-team-design` into `~/.claude/skills/ai-team-design/`, which writes a design for a repository's thread from a session with no `.ai-team/`.
6. **Removes the block older versions injected** into `~/.claude/CLAUDE.md` between `<!-- ai-team:orchestrator -->` markers. A file without the block is not rewritten, a missing file is not created, and a file with an opening marker and no closing one is left as it is with a warning.

User content outside the markers, and every hook not ours, is never modified.

## How a session runs

The protocol is off by default: a session carries none of the orchestrator's rules until the
user asks for them — `/ai-team`, "activa ai-team", "usa el protocolo". The skill then stays in
force for that session until the user turns it off. A later session has it on again only while
a task is in progress: the `SessionStart` hook prints the status and names the skill, so the
protocol survives a new session and a compaction in the middle of a task. In a repository
that has `.ai-team/` and no task, the hook prints one line saying the protocol is off and how it
turns on; a change made there without asking for the protocol passes none of its gates.

The skill tells the orchestrator to run `ai-team status` before any delegation and to read the
one card the moment names (`~/.claude/skills/_shared/cards/<card>.md`). The machine's
contract — verbs, ticket conditions, the task JSON, the inputs it parses — is
`~/.claude/skills/_shared/machine.md`.

## A design written outside the repository

A session with no `.ai-team/` above it (a workspace that holds several repositories) writes the
design with `/ai-team-design`: one file per repository, in the shape of
`~/.claude/skills/_shared/design-format.md`, proven complete by `ai-team design check <path>`. That
verb's last line is the sentence for the repository's thread: it names the protocol and the file's
path. The thread opens a large task on the file (`ai-team new <slug> --kind large --design '<path>'`)
and goes on from the plan when the design arrived approved, or from the security gate when it arrived
as a draft, whose approval is the user's yes given in that thread.

## Idempotency

Safe to re-run after pulling. The installer wipes and
re-copies each skill directory, writes `~/.claude/.ai-team-manifest` and prunes paths a newer
version no longer ships, and re-merges the hooks (removing its own handlers first, so two runs
give a byte-identical `settings.json`).

## Evals

`evals/run.py` (repo-local) runs the orchestrator against fixture projects with stub agents and
this checkout's hooks — see `evals/README.md`.

## Uninstall

```bash
python3 adapters/claude-code/merge-hooks.py ~/.claude/settings.json adapters/claude-code/templates/hooks.json --remove
```
Then delete
`~/.claude/skills/{organic-*,_shared,ai-team,ai-team-design}` and the framework's `~/.claude/agents/organic-*.md`.
