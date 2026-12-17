# dev-swarm

An on-demand development swarm for Claude Code. One session acts as the lead: it decides how much parallelism a task deserves, spins up workers in git worktrees for that task only, and ends at an integration branch and a PR for a human to merge.

Most tasks never fan out. The skill routes each request to the lowest tier that fits:

| Tier | What runs |
|------|-----------|
| 0. Single agent | The lead does the work itself |
| 1. Read fan-out | Read-only subagents for exploration, impact analysis, audits |
| 2. Write fan-out | Worktree workers with disjoint file ownership, gates, review, integration |
| 3. Hosted handoff | Plan and ledger only, then stop for a hosted runner |

No agent ever merges to the default branch.

## How it is split

The model does the judgment. A script does everything that has one right answer.

| Part | File | In context |
|------|------|------------|
| Routing and rules | `skills/dev-swarm/SKILL.md` | When the skill triggers (about 340 words) |
| Tier 2 procedure | `skills/dev-swarm/references/run.md` | Only when a run reaches tier 2 |
| Orchestrator | `skills/dev-swarm/scripts/swarm.py` | Never. It is executed, and prints one line of JSON per step |

The lead writes the plan, the context each worker needs, the review and the call after each wave. `swarm.py` validates the plan, creates branches and worktrees, gates each task, integrates each wave, keeps the ledger and tells the lead what to do next.

## Install in Claude Code

```
/plugin marketplace add joshuadarron/claude-plugins
/plugin install dev-swarm@joshuadarron-plugins
```

Or: `npx skills add joshuadarron/claude-plugins --skill dev-swarm -a claude-code -g`

Works alongside the `dev-standards` plugin: the reviewer applies `pr-review` and `code-taste` when they are installed.

## Prerequisites in the target repo

- Python 3.9 or later and git 2.31 or later.
- A runnable test command with a passing, non-flaky baseline. Without one, `start` refuses and the skill stays at tier 0 or 1.
- Test artifacts are gitignored. The gate fails a task whose worktree has uncommitted or untracked files.
- If workers need gitignored files (`node_modules`, `.env`), set `commands.setup` in the plan. It runs in each new worktree with `SWARM_ROOT` pointing at the main checkout.
- Optional: `gh` for opening the final PR.

## Commands

All take the run id as their first argument and run from the repository root.

| Command | What it does |
|---------|--------------|
| `validate` | Checks `plan.json`: ids, checks, wave sizes, dependencies, and that no file belongs to two tasks in one wave |
| `start` | Requires a clean tree, runs the test command twice, refuses a red or flaky baseline, creates `swarm/<run-id>/integration` and commits the ledger |
| `fanout` | Creates one worktree per ready task from the integration tip (`swarm/<run-id>/<task>`) and writes each worker brief. Also reopens tasks that were sent back |
| `gate <task>` | Fails uncommitted work, an empty branch, files outside the task's `owns`, a failing check or failing lint |
| `review <task> <verdict>` | Records the reviewer's verdict, findings and `needs_human` flag |
| `integrate` | Merges the approved tasks and runs build and test once for the wave. On failure, retests one task at a time and sends back the ones that break |
| `replan` | Swaps tasks nobody has started for the ones in an edited `plan.json` |
| `resume` | Makes an interrupted run safe to continue. Uncommitted work is saved as a snapshot commit, never deleted |
| `status` | Prints task states and the next steps |
| `note "<text>"` | Appends the lead's decision to `progress.md` |
| `close <outcome>` | Removes clean worktrees, commits the ledger and prints the PR head and base. `done` is refused unless every task was integrated |

## Design notes

- **Test runs.** A three-task wave costs three full suite runs: two for the baseline and one at integration. Workers and gates run only the task's own check. The suite never runs twice on the same code.
- **Integration only moves to tested commits.** Merges happen on a trial branch (`swarm/<run-id>/trial`). The integration branch is moved forward only after the suite passes, so a failed or interrupted integration leaves it where it was, and nothing is ever reverted. The rollback point is the integration branch itself, which survives a crash.
- **Worktrees.** They live in `.swarm/worktrees/<run-id>/<task>` and are created by the script from the integration branch, so a worker always has the spec and every earlier wave. They do not depend on the harness's `worktree.baseRef` setting.
- **Pinned commits.** The gate reads the commit before it runs anything, fails if the branch moved while the checks ran, and records that one commit. Integration merges that exact commit and refuses a branch that has moved since.
- **One writer at a time.** Every command that writes the ledger takes a lock on the run, so two gates started together both record their result. Read-only commands (`validate`, `status`) do not wait.

## The ledger

All run state lives in `.swarm/<run-id>/` and is committed on the integration branch:

```
plan.json         the lead's plan
run.json          run state, the source of truth (schema_version 2)
spec.md           goal, acceptance criteria, decisions with reasons
progress.md       timestamped log
tasks/<id>.md     worker briefs
logs/             full command output per attempt (not committed)
report.md         final summary
```

`run.json` is the contract with a future hosted runner. Any breaking change bumps `schema_version`.

## Tests

```
python3 plugins/dev-swarm/tests/skills/dev-swarm/scripts/test_swarm.py
```

The tests drive the CLI against throwaway git repositories. They live outside the skill folder so they are not packaged.

## Releasing changes

Edit the skill, bump `version` in `.claude-plugin/plugin.json`, and open a PR. CI validates the skill and fails the PR if the version wasn't bumped. Merging to master publishes a `dev-swarm-v<version>` release with the ZIP attached.

## Changes in 0.2.1

A second review from u/Jargster found six more problems in 0.2.0. All six reproduced, and each now has a regression test.

- Two gates run at once could overwrite each other's result in `run.json`. Writing commands now take a lock.
- The rollback point for an integration lived only in the process's memory. Merges now happen on a trial branch and the integration branch moves only to tested commits.
- The gate recorded the commit after testing, so a commit landing mid-check went through untested. The commit is now pinned first, verified afterwards, and merged by its exact SHA. The gate also fails a worktree that is on the wrong branch.
- `close done` was accepted, and recommended, when tasks had failed. It now requires every task to be integrated.
- `replan` validated new tasks without the started tasks it keeps, so two workers could own one file. It now validates them together.
- A failed setup left its worktree behind, and the next attempt skipped setup. The worktree is now removed on failure.

## Changes in 0.2.0

Thanks to u/Jargster on r/ClaudeCoding for the review that prompted this release.

- Moved orchestration out of the prompt and into `scripts/swarm.py`. `SKILL.md` went from about 2,100 words to about 340.
- Fixed branch names. `swarm/<run-id>` and `swarm/<run-id>/t1` cannot both exist in git; the integration branch is now `swarm/<run-id>/integration`.
- Workers now start from the integration tip with the ledger committed, instead of wherever the harness based its worktree.
- The gate now fails uncommitted work and empty branches.
- Replaced revert-on-failure with reset-before-commit, which fixes re-merging a reworked branch.
- `resume` keeps unfinished work instead of recreating worktrees.
- Cut full suite runs for a three-task wave from 11 to 3.
