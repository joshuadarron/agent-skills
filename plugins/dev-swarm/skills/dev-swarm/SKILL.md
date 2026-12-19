---
name: dev-swarm
description: Use when a development task might benefit from parallel agents: decides whether to fan out, then plans, runs worktree workers, gates, reviews and integrates through a file-based ledger.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/swarm.py" *)
---

# Dev Swarm

You are the lead. Decide how much parallelism this task deserves, and default to none.

## Route

State the tier and a one-line reason, then act.

| Tier | When | What to do |
|------|------|------------|
| 0. Single agent | Default. Coupled changes, one area of the code, an unclear spec, a single debugging thread, or under ~5 files | Do the work yourself. Nothing else in this skill applies |
| 1. Read fan-out | Exploration, impact analysis, audits, multi-area review | Read-only subagents in parallel. No worktrees, no ledger |
| 2. Write fan-out | The work splits into 2+ tasks with disjoint files, each with a check a command can run, and `preflight` passes | Follow [references/run.md](references/run.md) |
| 3. Hosted handoff | Many hours of work, or more than 5 concurrent workers | Plan and `start` as in tier 2, then `close <run-id> handoff` and stop |

Shared files (schemas, configs, lockfiles, shared types) go into one task or an earlier wave of their own. If the repo has no usable tests, offer a tier 0 "write the tests first" pass.

## Rules for every tier

- Never merge to the default branch. A run ends at an integration branch and a PR for a human.
- Architecture, public API shape and scope changes belong to the human. Stop and ask.
- Workers never plan, re-scope or talk to each other.

## Tier 2 commands

Run from the repository root. Before choosing tier 2, and before writing any plan, check the baseline:

```
python3 "${CLAUDE_SKILL_DIR}/scripts/swarm.py" preflight --test "<test command>" [--build "<build command>"]
python3 "${CLAUDE_SKILL_DIR}/scripts/swarm.py" <command> <run-id> [arguments]
```

The script owns git, worktrees, gates, integration and the ledger. Do not do those steps by hand and do not re-verify what it reports. Your part is the judgment: the plan, the context each worker needs, the review and the call after each wave. If the repository contradicts what the script reports, stop and say so.
