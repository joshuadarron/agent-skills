# Behavior cases

`cases.json` holds one representative prompt per skill, the behavior to look for, and prompts that belong to a neighboring skill.

## What is checked automatically

`tests/scripts/test_behavior_cases.py` runs offline and checks only text:

- Every skill has exactly one case with a prompt, at least two expected behaviors and at least one negative trigger.
- The ten text-only skills bundle no files, declare no requirements and name no commands.
- Every other skill declares its requirements and a fallback, and its `SKILL.md` still holds the sentences that say what to do when a capability is missing or a write fails.

These checks show that an instruction is present. They do not show that a model follows it.

## What is not checked

No live model evaluation has been run on these cases. Each row below is skipped, not passed.

| Evaluation | Status | Why |
|---|---|---|
| Trigger: each `prompt` activates its skill | Skipped | Needs a live host session per skill |
| Negative trigger: each `not_for` prompt activates the neighbor instead | Skipped | Needs a live host session |
| `expect` behaviors are observed in the reply | Skipped | Needs a model and a grader |
| daily-brief with an unavailable connector returns a draft | Skipped | Needs fake connectors wired into a host; none exist in this repo |
| tracker-update after a failed write does not write twice | Skipped | Same |
| Any host other than Claude Code | Skipped | See [docs/hosts.md](../../docs/hosts.md) |

To run one by hand: install the skill on a host, send the `prompt`, and compare the reply with `expect`. Record the host, its version, the date and the result in `docs/hosts.md`.
