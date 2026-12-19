# Tier 2: write fan-out

`swarm.py <command>` below is the full invocation from SKILL.md, run from the repository root. The run id always comes right after the command (`swarm.py gate <run-id> t1`) and is left out below. Every command prints one line of JSON with a `next` list. Follow `next`. Run `status` when unsure, and `resume` first after an interrupted session (it keeps all work).

## 1. Plan

Pick a run id like `2026-12-09-auth-refresh` and write two files in `.swarm/<run-id>/`.

`spec.md`: the goal, the acceptance criteria, and every decision already made with its reason. Workers read it with no other context.

`plan.json`:

```json
{
  "mode": "approve",
  "commands": { "test": "pnpm test", "lint": "pnpm lint", "build": "pnpm build", "setup": "pnpm install --frozen-lockfile && cp \"$SWARM_ROOT/.env\" ." },
  "tasks": [
    {
      "id": "t1",
      "title": "Add token refresh endpoint",
      "goal": "One or two sentences.",
      "wave": 1,
      "owns": ["src/auth/refresh.ts", "tests/auth/refresh.test.ts"],
      "reads": ["src/auth/session.ts"],
      "check": "pnpm test tests/auth/refresh.test.ts",
      "depends_on": [],
      "context": "The decisions and earlier results this task depends on, in full."
    }
  ]
}
```

- `owns`: the only files the task may change. Patterns are fnmatch style (`*` crosses folders, a trailing `/` owns a folder). No file belongs to two tasks in one wave.
- `check`: a command that passes only when the task is done.
- `context`: write it out. A one-line summary is how swarms produce pieces that do not fit together.
- `external_review` is optional: name an outside PR reviewer, such as `"coderabbit"`, to require its pass on the integration PR before `close done` (step 5).
- `review_depth` on a task is `standard` (default) or `deep`. Mark a task deep only when a mistake would be costly and no check can catch it: auth, permissions, isolation, tokens, payments. A deep task also goes to the `external_review` reviewer on its own (step 3.4).
- `lint`, `build` and `setup` are optional. `setup` runs in each new worktree, which starts without gitignored files such as `node_modules` or `.env`. Waves hold 3 tasks (5 at most, via `limits.max_concurrent`). Dependencies point to earlier waves.

Run `validate` and fix what it reports. In `approve` mode, show the plan as a short table and wait for approval. In `auto` mode, continue.

## 2. Start

`start` needs a clean tree. It reuses a passing `preflight` on the same code and commands, otherwise runs the test command twice, and refuses a red or flaky baseline. It creates and checks out `swarm/<run-id>/integration` and commits the ledger. If it refuses, drop to tier 0 or 1 and say why. Do not run the suite yourself before `start`.

## 3. Work the wave

1. `fanout` creates a worktree per ready task from the integration tip and writes each brief. Spawn one subagent per opened task, all in one message, with the prompt "Read <brief> and do the task." Do not add the harness's own worktree isolation; the worktree already exists.
2. If a worker reports `question`, run `escalate <task> "<question>"`. It keeps the worker's work and uses no attempt. Answer from `spec.md` and the plan, doing any research yourself, then run `rule <task> "<ruling>"`, which writes the ruling into the brief. Continue the same worker with the ruling if the harness lets you message it; otherwise spawn a new worker on the brief. If the answer changes scope, a public API or the architecture, stop and ask the human first. If the task cannot work as planned, `rule <task> "<reason>" --fail` and split or replan it. A third question on one task fails it (`limits.max_escalations`).
3. When a worker reports `done`, run `gate <task>`. It tests one pinned commit, and integration merges exactly that commit, so any later commit needs a new gate. On failure, send the same worker back with the `failure` object. A task that becomes `failed` or reports blocked comes back to you: split it, do it yourself, or stop and ask.
4. Spawn one read-only reviewer per wave, on a different model from the workers when you can choose. Give it `spec.md`, the briefs, and `git diff swarm/<run-id>/integration...swarm/<run-id>/<task>` for each task in review. It applies `pr-review` and `code-taste` if they are installed and returns, per task: a verdict, findings (most severe first, with file and line), and `needs_human` for anything touching auth, payments, data migrations, public APIs, security boundaries or deleted tests. Record it with `review <task> approve|changes_requested --findings "..." --needs-human "..."`. The reviewer never edits code and never runs the check or the suite: the gate ran the check and integration runs the suite. On `changes_requested` the worker answers once, by fixing or by disputing with evidence, and the reviewer decides. A second `changes_requested` fails the task (`limits.max_review_rounds`). For a deep task, also push its branch, open a draft PR into the integration branch, and record the outside verdict with `external-review pass|changes_requested --task <task> --findings "..."`. `approve` is refused until the outside reviewer has passed the exact gated commit. Its change requests send the task back like a review, and a re-gated task needs a fresh pass. A task fails after `limits.max_external_rounds` outside change requests.
5. `integrate` merges the approved tasks and runs build and test once for the wave. If that fails, it retests one task at a time, keeps the ones that pass and sends the others back. A task sent back twice here fails (`limits.max_integration_rejections`).
6. `fanout` reopens any task that was sent back, with the reason added to its brief.

## 4. Judge

After each wave, record your call with `note "<call>: <reason>"`:

- `continue`: the plan still holds. Run `fanout` for the next wave.
- `replan`: results changed the picture. Edit `plan.json` (tasks already started are kept as they are), run `replan`, and in `approve` mode show the new plan.
- `done`: the acceptance criteria in `spec.md` are met.
- `stop`: a task hit the attempt limit, two tasks in one wave failed, or a worker or reviewer raised an architecture, API or scope question.

## 5. External review

Only when the plan sets `external_review`. Once every task is integrated, push the integration branch and open a draft PR (or push to the one already open), wait for the reviewer, and record its verdict with `external-review pass|changes_requested --findings "..."`. Verify each finding against the code before acting on it. For changes, add fix tasks in a new wave to `plan.json`, run `replan` and work the wave as above, then push and record a new verdict: a pass only counts for the code it reviewed. After `limits.max_external_rounds` change requests (default 2), stop and ask.

## 6. Close

Write `.swarm/<run-id>/report.md`: what shipped, what failed and why, decisions workers made, `needs_human` items, and the final test result. Run `close done`, which is refused unless every task was integrated, or `close stopped`. Both check the repository against the ledger first; if one is refused, report the error to the user rather than repairing the branch by hand. Follow `next`: the suite already passed on the final code, so do not run it again. Open a PR from `pull_request.head` to `pull_request.base` (or mark the draft from step 5 ready) with the `needs_human` items at the top, or hand the branch to the user if PRs are not available.

The user can switch between `approve` and `auto` at any point. Record the change with `note`. `auto` skips the approval stops and still ends at a PR.
