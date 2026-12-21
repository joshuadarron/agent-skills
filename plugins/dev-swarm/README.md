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
| Orchestrator | `skills/dev-swarm/scripts/swarm.py`, `swarm_core.py` | Never. It is executed, and prints one line of JSON per step |

The lead writes the plan, the context each worker needs, the review and the call after each wave. `swarm.py` validates the plan, creates branches and worktrees, gates each task, integrates each wave, keeps the ledger and tells the lead what to do next.

## Execution sequence

The lead picks one tier up front, defaulting to the lowest that fits. Only that tier runs. Tier 3 borrows tier 2's plan and `start`, then hands off; tier 2 drops to tier 0 or 1 if `start` refuses the baseline.

```mermaid
flowchart TD
    lead["Lead routes the task<br/>states tier and reason"]
    lead --> t0["Tier 0: single agent<br/>default choice"]
    lead --> t1["Tier 1: read fan-out<br/>explore, audit, review"]
    lead --> t2["Tier 2: write fan-out<br/>disjoint files, tested repo"]
    lead --> t3["Tier 3: hosted handoff<br/>hours of work, or 5+ workers"]
    t0 --> r0["Lead does the work<br/>no ledger"]
    t1 --> r1["Read-only subagents at once<br/>no worktrees"]
    t2 --> r2["Wave loop<br/>next diagram"]
    t3 --> r3["Plan and start<br/>then close handoff"]

    classDef lead fill:#EFEFEF,stroke:#5E5E5E,color:#2C2C2C
    classDef spawns fill:#EEEDFE,stroke:#534AB7,color:#26215C
    classDef leaves fill:#FAEEDA,stroke:#854F0B,color:#412402
    class lead,t0,r0 lead
    class t1,r1,t2,r2 spawns
    class t3,r3 leaves
```

Tier 2 runs setup once, then one loop per wave. Waves never overlap: a task only depends on tasks in earlier waves.

```mermaid
flowchart TD
    plan["Plan<br/>spec.md, plan.json"] --> validate["validate<br/>owners, waves"]
    validate --> approval["Approval stop<br/>approve mode only"]
    approval --> start["start<br/>baseline run twice"]
    start -. "red or flaky baseline" .-> drop["Drop to tier 0 or 1"]
    start --> fanout

    subgraph wave ["Each wave"]
        fanout["fanout<br/>worktree and brief per task"]
        fanout --> w1["Worker t1<br/>own worktree"]
        fanout --> w2["Worker t2<br/>own worktree"]
        fanout --> w3["Worker t3<br/>own worktree"]
        w1 --> g1["gate t1<br/>pinned commit"]
        w2 --> g2["gate t2<br/>pinned commit"]
        w3 --> g3["gate t3<br/>pinned commit"]
        g1 -. "fail: 3 tries" .-> w1
        w1 -.-> ask["Worker question<br/>escalate, rule: 2 max"]
        ask -. "ruling" .-> w1
        g1 --> reviewer["Reviewer, one per wave<br/>other model, read-only"]
        g2 --> reviewer
        g3 --> reviewer
        reviewer -. "changes: 2 rounds" .-> fanout
        reviewer --> integrate["integrate<br/>one suite run per wave"]
        integrate -. "rejected: 2 max" .-> fanout
    end

    integrate --> judge["Judge<br/>lead's call, recorded with note"]
    judge -- "continue" --> fanout
    judge -- "replan" --> replan["replan<br/>edit plan.json, then fanout"]
    judge -- "done" --> external["external-review<br/>optional, draft PR"]
    external -. "changes: fix wave" .-> replan
    external --> done["close done<br/>repository invariants, then PR"]
    judge -- "stop" --> stopped["close stopped<br/>report, stop"]

    classDef script fill:#E1F5EE,stroke:#0F6E56,color:#04342C
    classDef worker fill:#EEEDFE,stroke:#534AB7,color:#26215C
    classDef review fill:#FAECE7,stroke:#993C1D,color:#4A1B0C
    classDef lead fill:#EFEFEF,stroke:#5E5E5E,color:#2C2C2C
    class validate,start,fanout,g1,g2,g3,integrate,done script
    class w1,w2,w3 worker
    class reviewer review
    class plan,approval,judge,replan,stopped,drop,ask lead
    class external review
    style wave fill:none,stroke:#878787,stroke-dasharray:4 4
```

Teal steps are `swarm.py`, purple are worker subagents, coral is the reviewer subagent, gray is the lead. Spawning happens in two places per wave: the lead spawns every worker in one message right after `fanout` (3 by default, 5 at most via `limits.max_concurrent`), and spawns one reviewer once the wave's gates pass. Gates fire one at a time as each worker reports. Dashed lines send work back: a gate failure goes straight to the same worker, while review changes and integration rejections go through `fanout`, which reopens the task with the reason in its brief. A worker's question goes to the lead through `escalate` and comes back as a ruling in its brief. When the plan sets `external_review`, an outside reviewer checks the whole run on a draft PR before `close done`, and its change requests become a fix wave.

## Install in Claude Code

```
/plugin marketplace add joshuadarron/agent-skills
/plugin install dev-swarm@joshuadarron-agent-skills
```

Or: `npx skills add joshuadarron/agent-skills --skill dev-swarm -a claude-code -g`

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
| `preflight --test "<cmd>" [--build "<cmd>"]` | Runs the build once and the tests twice on the committed code before routing, and says which tiers are open. Writes only inside the git directory. `start` reuses a passing result for the same code and commands |
| `escalate <task> "<question>"` | Parks a task on a worker's question. Keeps its work as a snapshot commit and uses no gate attempt. A third question on one task fails it |
| `rule <task> "<ruling>"` | Answers the open question, writes the ruling into the brief and reopens the task. `--fail` fails it instead, for the lead to split or replan |
| `review <task> <verdict>` | Records the reviewer's verdict, findings and `needs_human` flag |
| `integrate` | Merges the approved tasks and runs build and test once for the wave. On failure, retests one task at a time and sends back the ones that break |
| `external-review <verdict>` | Records an outside PR reviewer's verdict on the whole run, pinned to the code it saw. With `--task`, records its verdict on one deep task, pinned to that task's gated commit. Only when the plan sets `external_review` |
| `replan` | Swaps tasks nobody has started for the ones in an edited `plan.json` |
| `resume` | Makes an interrupted run safe to continue. Uncommitted work is saved as a snapshot commit, never deleted |
| `status` | Prints task states and the next steps |
| `note "<text>"` | Appends the lead's decision to `progress.md` |
| `close <outcome>` | Removes clean worktrees, commits the ledger and prints the PR head and base. `done` is refused unless every task was integrated and, when `external_review` is set, the reviewer passed the current code |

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

## Changes in 0.3.3

Portability. No change to the script or the ledger.

- The description is folded YAML. It held an unquoted `: `, which the old line matcher accepted and a YAML parser rejects.
- The skill declares what tier 2 needs (`compatibility`, `metadata.parallel-requires`) and its fallback, and says so in the body: with no shell, worktrees or subagents it works at tier 0 when the task fits, and otherwise returns the plan and the blocker.
- Release ZIPs are portable copies: `${CLAUDE_SKILL_DIR}` becomes `<skill-dir>` with a note on resolving it, and `allowed-tools` is left out.
- The tests can run against an installed copy (`SWARM_SCRIPT_PATH`), which the relocation test uses.

## Changes in 0.3.2

Fixes from the first measured run (F1 to F5, Dec 18; F6 not measured), each with tests that failed first.

- **`preflight` before routing.** On F5 the lead picked tier 2 without checking the baseline. It wrote a spec and a plan, and only the refusal in `start` stopped it, a detour of about $0.36. Checking the baseline has one right answer, so it is now a command: the build once, the tests twice, on the committed code. Tier 2 requires a passing `preflight`.
- **A flaky or failing baseline goes to tier 0.** `preflight`'s next step says to do the work at tier 0, name the flaky or failing test in the report, leave `.swarm/` alone, and not fix or quarantine the test unless asked. `preflight` writes its cache and logs inside the git directory, so a tier 0 commit cannot pick them up.
- **Fewer repeated suite runs.** Of 0.3.1's 10 repeats on F1 to F5, 4 were the planned double baseline. Three avoidable ones are now covered: `start` reuses a passing `preflight` instead of running the suite again, and the lead is told not to run it before `start`; the reviewer brief says not to run the check or the suite; `close done` returns a `next` step that names the tested commit and says to open the PR without running the suite again.

SKILL.md: 353 to 369 words (the tier 2 condition and the `preflight` command line).

## Changes in 0.3.1

Per-task deep review, so the expensive part of Rod's process (an outside reviewer on each change) applies only where it pays.

- A task can set `"review_depth": "deep"`. The key is `review_depth`, not `review`, because the ledger already uses `review` for the verdict. Validation refuses other values, and refuses a deep task when the plan has no `external_review` to send it to.
- After a deep task passes the gate, the lead pushes its branch, opens a draft PR into the integration branch, and records the outside verdict with `external-review <verdict> --task <id>`.
- `review <task> approve` is refused until the outside reviewer has passed the exact commit the task was gated at. Rework means a new gated commit, which needs its own pass, the same pinning rule the integration step uses.
- Outside change requests send the task back with the findings in its brief, and fail it after `limits.max_external_rounds`.
- Standard tasks are unchanged and never wait on the outside reviewer. The run-level review from 0.3.0 still runs once on the integration PR.

Why a setting instead of a tier: tiers sort work by how much parallelism it deserves, and review depth is a separate question. A three-file permissions fix is tier 0 by size and still deserves the deep path.

## Changes in 0.3.0

Two ideas taken from Rod's named-pipes process (a Fable lead, five Opus workers and CodeRabbit on every PR), each with tests that failed first.

- **Workers can ask mid-task.** Before, a worker that hit an open question could only guess or report blocked, and the task came back after the gate or review. Now it commits what it has and reports `question`. The lead runs `escalate`, decides, and runs `rule`, which writes the answer into a Rulings section of the brief so a new worker on that brief has it too. Asking uses no gate attempt. A third question on one task fails it (`limits.max_escalations`, default 2), because by then the plan is what needs fixing. Rulings that change scope, a public API or the architecture still go to the human.
- **Optional external PR review.** Set `external_review` in the plan (for example `"coderabbit"`) and the run gains a step after the last wave: push the integration branch to a draft PR, wait for the reviewer, record its verdict with `external-review`. Change requests turn into a fix wave through `replan`. A pass is pinned to the code it reviewed, so `close done` is refused until the reviewer passes the final code. After `limits.max_external_rounds` change requests (default 2) the run stops for a person. Unlike Rod's setup, the external review runs once per run, not once per commit.

`swarm.py` is split into the entry point and `swarm_core.py` (constants, ledger, git, validation, integration) so each file stays under the size the GitHub connector moves in one call. Behavior is unchanged by the split.

`run.json` gains `external_review`, `external_reviews` and per-task `escalations`. The change is additive, so `schema_version` stays 2. SKILL.md is unchanged; the procedure lives in `references/run.md`.

## Changes in 0.2.3

Docs only. The README gains an execution sequence section with two diagrams: how the lead routes a task to a tier, and the tier 2 wave loop with its spawn points and send-back caps. No script or skill text changed.

## Changes in 0.2.2

An adversarial review of 0.2.0 raised 34 findings. Nine were already fixed in 0.2.1. Ten more reproduced against 0.2.1, and each now has a regression test that failed before its fix.

- A rename let a task delete a file it did not own, because the gate saw only the new name. The gate diff now ignores renames, so both paths are checked. (ADV-005)
- A task could be sent back by review forever. After `limits.max_review_rounds` change requests (default 2) it fails and comes back to the lead. (ADV-006)
- Validation compared patterns only against files that already exist, so `src/new/` and `src/new/file.ts` passed. Patterns are now compared with each other, including files not created yet. (ADV-007)
- `close` committed the ledger on whatever branch was checked out. It now requires the integration branch. (ADV-010)
- A closed run still accepted `fanout`, `gate`, `integrate` and the rest. Every command that changes a run now refuses a closed one. (ADV-016)
- The baseline ran the tests without the build, then recorded the tree as tested. The baseline now runs the build too. (ADV-020)
- An owns pattern like `*` let a worker rewrite `.swarm/`, and the merge would carry it into the ledger. The gate now fails any change under `.swarm/`. (ADV-021)
- An empty commit passed the gate when the check already passed on the base. The gate now requires a file change. (ADV-022)
- A second review overwrote the first review's `needs_human` flag. Flags now accumulate. (ADV-026)
- A blank `check` and `owns` given as a string passed validation. Task fields are now type-checked. (ADV-034)

A second review, run by a Claude adversarial-review swarm against 0.2.0 (R-numbered, 42 findings, none executed), overlapped most of the above. Six of its findings were still open in this branch and are fixed here, each with a test that failed first:

- A task rejected at integration (conflict or failing suite) could loop forever. After `limits.max_integration_rejections` (default 2) it fails. (R-06)
- A check or lint that rewrote files passed the gate, so the gated commit never passed lint. The gate now fails a worktree left dirty by its own checks. (R-04)
- Paths with brackets, such as Next.js `app/[slug]/page.tsx`, and non-ASCII names failed the ownership gate. Exact paths now match before fnmatch, and git prints paths unquoted. (R-20)
- `limits` values were not type-checked, so `null` crashed later or disabled the timeout. Each limit must now be a known name with a whole number of 1 or more. (R-26)
- A run id containing `/` passed ref checks but broke the ledger and exclude paths. Run ids now follow the task id rules. (R-42)
- A damaged `run.json` raised a traceback instead of JSON. Missing keys are reported, and any unexpected error still prints JSON with exit 2. (R-41)

`close` also checks the repository against the ledger before it reports anything: on the integration branch, clean checkout, every integrated task's gated commit on the branch, and the suite passed on the final commit. It prints these as `invariants`.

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

## Other hosts

In Claude Code this collection installs as a plugin: `/plugin install dev-swarm --marketplace joshuadarron/agent-skills`, or `/plugin marketplace add joshuadarron/agent-skills` and then `/plugin install dev-swarm@joshuadarron-agent-skills`.

The release ZIPs are portable Agent Skills folders, one skill each, for hosts other than Claude Code. Tiers 2 and 3 need a shell, Python 3.9+, Git 2.31+ with worktrees and a host that can spawn subagents. Without them the skill works as one agent when the task fits, and otherwise returns a plan and the blocker. Steps for each host, and what has and has not been tested: [docs/hosts.md](../../docs/hosts.md). Only Claude Code has been tested so far.
