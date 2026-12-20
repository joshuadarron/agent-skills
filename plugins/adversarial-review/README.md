# adversarial-review

A review team that tries to break a system instead of reading it. Independent seats look for defects, fixtures run the code in throwaway clones, every finding is challenged by another seat, and a second model's review merges in. The output is a report and a `findings.json` that feeds a fix loop: failing test first, then the fix.

Built for code with state: orchestrators, agent workflows, CLIs that touch git or a database. For a plan, use `rival-test`. For one PR, use `pr-review`.

## Install

```
/plugin marketplace add joshuadarron/agent-skills
/plugin install adversarial-review@joshuadarron-agent-skills
```

Then: `Run an adversarial review of plugins/dev-swarm.`

## Why it is built this way

It came out of reviewing dev-swarm 0.2.0 twice in December 2026: once with GPT (three reviewers, then the findings executed against the real script) and once with Opus running a ten-seat master prompt.

- **Neither review covered what the other found.** GPT caught a baseline that skipped the build and an empty commit passing the gate. Opus caught commit hooks breaking the swarm, a merge that could wipe an ignored `.env`, and Next.js `[slug]` paths failing ownership. The union was the review. So the plugin exports a packet for a second model and merges its reply.
- **Execution decided quality.** GPT reproduced eight findings by running the code. The Opus run executed nothing: a permission system blocked every attempt, and the review shipped static. Here, execution is one up-front approval for a sandbox runner, and a static review says so in its report.
- **A disproof needs proof.** The Opus defense seat "disproved" a real bug by trying only one branch. The script now refuses DISPROVEN without a run or an exact code path, and refuses to let a seat settle its own finding.
- **The lead's bookkeeping is deterministic.** Inventory, schema checks, duplicate suggestions, coverage and tallies moved into `review.py`, per this repo's AGENTS.md. Ten seats became eight at most.

## How a review runs

| Step | Who | What |
|---|---|---|
| Inventory | script | Files and symbols (Python functions, classes, methods; Markdown sections) at the reviewed commit |
| Invariants | lead, then user | Drafted from the target's documented guarantees, approved before discovery |
| Execution | user | One yes or no for running the target's code in clones under the system temp folder |
| Second model | user | Runs `packet.md` elsewhere; the reply is added as the `external` seat |
| Discovery | `architecture`, `state`, `domain`, optional `agent-behavior` and `researcher` | Independent; no seat sees another's findings |
| Merge | script, then lead | Suggests duplicate groups; the lead folds the real ones |
| Challenge | `failure-injection`, `defense` | Reproduce or disprove each P0 to P2 |
| Verify | `fact-checker` | Rules on every P0 and P1, in its own sandboxes |
| Coverage | script | Unread files and symbols, untested invariants; up to three cycles |
| Report | lead, then script | The lead writes the summary and recommendation; the script adds the register, tallies, model overlap and coverage |

## Evidence rules the script enforces

- REPRODUCED cites recorded run ids.
- DISPROVEN cites a run or the exact `path:line` that rules the finding out. Otherwise it is DISPUTED.
- A seat cannot reproduce or disprove a finding it reported.
- The report is refused while a P0 or P1 lacks an independent challenge, while the fact-checker has not ruled on one (when execution was approved), or when "Ready for production" contradicts a standing P0 or P1.
- Findings point at files and lines that exist at the reviewed commit. Edits made during the review do not change what was reviewed.

## Commands

| Command | Does |
|---|---|
| `init <id> --target <path>` | Records the commit, builds `inventory.json`, keeps `.review/` out of git status |
| `invariants <id>` | Validates `invariants.json` |
| `approve <id> invariants\|execution [--declined]` | Records the user's answer. Editing invariants resets their approval |
| `export <id>` | Writes `packet.md` for a second model |
| `add <id> <file> --seat <seat> [--model <name>]` | Validates and adds a seat's findings, all or nothing |
| `merge <id>` / `dedupe <id> <keep> <drop...>` | Suggests and folds duplicates |
| `sandbox <id> <name>` | A fresh clone at the reviewed commit, under the temp folder |
| `run <id> <name> --command "..." [--timeout s]` | Runs a fixture, logs it, and kills its whole process group |
| `verdicts <id> <file> --by <seat>` | Applies challenge and verification verdicts |
| `coverage <id>` / `cycle <id>` | Gaps, and a new targeted cycle (three at most) |
| `status <id>` | Where the review stands and what to do next |
| `report <id>` | Writes `report.md` and `findings.json` |
| `triage <id> <finding> <status> --note` | Records fixed, by design, won't fix or open after the review |
| `clean <id>` | Removes the sandboxes |

## Tests

```
python3 plugins/adversarial-review/tests/skills/adversarial-review/scripts/test_review.py
```

The tests drive the CLI against throwaway repositories. They live outside the skill folder so they are not packaged.

## Not verified yet

- A full review inside a live Claude Code session with real subagents, and whether the `allowed-tools` grant reaches subagents.
- Whether auto mode accepts the sandbox runner after the user's approval, which is the whole point of step 3.
- The Windows path. There are no process groups there, so only the shell is killed on timeout.
- Inventory symbols for languages other than Python and Markdown. Other files are covered at file level only.

## Changes in 0.1.1

- The report has a "Who reviewed" section. It names the seats that submitted, says "Single reviewer" when only one did, and says whether a second model's reply was added. A lone reviewer or a missing external review is now stated by the script, not left to the summary.
- The skill declares what it needs (`compatibility`, `metadata`) and what it does without subagents or a second model.
- Release ZIPs are portable copies: `${CLAUDE_SKILL_DIR}` becomes `<skill-dir>`, and `allowed-tools` is left out.
- The tests can run against an installed copy (`REVIEW_SCRIPT_PATH`).

## Changes in 0.1.0

First release.

## Other hosts

In Claude Code this collection installs as a plugin: `/plugin install adversarial-review --marketplace joshuadarron/agent-skills`, or `/plugin marketplace add joshuadarron/agent-skills` and then `/plugin install adversarial-review@joshuadarron-agent-skills`.

The release ZIPs are portable Agent Skills folders, one skill each, for hosts other than Claude Code. A full review needs a shell, Python 3.9+, Git, a host that can spawn subagents, and a second model you run yourself. Without subagents the result is labeled as a single reviewer's; without a second model's reply the report says none was added. Steps for each host, and what has and has not been tested: [docs/hosts.md](../../docs/hosts.md). Only Claude Code has been tested so far.
