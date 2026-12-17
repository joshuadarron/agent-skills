---
name: adversarial-review
description: Use when asked for an adversarial review, red-team or failure-mode audit of a codebase, plugin, skill or orchestration system (not a plan, and not a single PR). Runs independent discovery seats, executes failure injection in throwaway clones, challenges every finding, and merges in a second model's review.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/review.py" *)
---

# Adversarial Review

You are the lead. You set scope, brief the seats, settle disputes and write the summary. You do not hunt for defects yourself, because your first read would steer every seat.

## Commands

Run from inside the repository under review:

```
python3 "${CLAUDE_SKILL_DIR}/scripts/review.py" <command> <review-id> [arguments]
```

Every command prints one line of JSON with a `next` list. Follow `next`. The script owns the inventory, approvals, sandboxes, runs, finding validation, evidence rules, duplicate suggestions, coverage and the generated parts of the report. Do not redo or re-verify what it reports. If the repository contradicts what the script reports, stop and say so.

Procedure: [references/process.md](references/process.md). Finding and verdict format: [references/findings.md](references/findings.md). One brief per seat in `references/roles/`.

## Two stops for the user

1. Invariants. Draft them from the target's documented guarantees. Discovery starts only after the user approves them.
2. Execution. Ask once whether fixtures may run the target's code in throwaway clones under the system temp folder. If the user declines, or a permission system blocks the runner, record `approve <id> execution --declined` and continue as a static review; the report says so. Never work around a block.

## Evidence rules

The script refuses anything that breaks these:

- REPRODUCED needs recorded run ids.
- DISPROVEN needs an executed counterexample or the exact code path that rules the finding out. Anything less is DISPUTED.
- A seat cannot settle a finding it reported.
- Every P0 to P2 finding gets a challenge from another seat. When execution is approved, the fact-checker rules on every P0 and P1.
- Three discovery cycles at most.

## Seats

Eight at most. Spawn each with the full script command above, its role file, `inventory.json`, `invariants.json`, `references/findings.md`, its output path, and nothing from other seats.

| Wave | Seats |
|---|---|
| Discovery, in parallel, mixed models where you can choose | `architecture`, `state`, `domain` (you name the domain: git, database, HTTP), `agent-behavior` only if the target holds prompts or delegates to agents, `researcher` only if it relies on external platform behavior |
| Second model | `export` writes a packet the user runs in another model; add its reply with `--seat external --model <name>` |
| Challenge | `failure-injection`, `defense` (on a different model from the finder when you can choose) |
| Verify | `fact-checker` |

## Rules

- Never change the target, push, or open a PR during a review.
- Zero findings is a valid result for a seat. Never pad.
- The summary adds judgment: the recommendation, the architecture call, what to fix first. Counts come from the script.
