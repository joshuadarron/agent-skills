# dev-standards

Two skills. `code-taste` is the coding standard: code that reads top to bottom without decoding. `pr-review` reviews a GitHub pull request against it, runs deterministic checks first, and submits one verdict.

## Install

```
/plugin marketplace add joshuadarron/agent-skills
/plugin install dev-standards@joshuadarron-agent-skills
```

## What pr-review needs

A shell and the `gh` CLI, signed in with access to the pull request. `checks.sh` checks all three before anything else.

| Line from `checks.sh` | Meaning |
|---|---|
| `BLOCKING:` | Goes in the review as a blocking item |
| `NIT:` | Goes in as a nit |
| `OK:`, `INFO:` | Decided, nothing to act on |
| `UNKNOWN:` | The check could not be decided. It is never reported as passed |

Exit code 3 means `gh` is missing, signed out or cannot read the pull request, or the merge-conflict or CI check could not be decided. The skill then gives a limited review with no verdict and submits nothing. The same happens when you hand it only a diff.

## Tests

```
python3 plugins/dev-standards/tests/skills/pr-review/test_checks.py
```

The tests run `checks.sh` against a stub `gh`. They never reach GitHub.

## Changes in 1.2.0

- `checks.sh` checks its prerequisites first and prints `UNKNOWN:` for any check it could not decide. Before, a failed `gh` call printed `OK: No merge conflicts.` and `OK: No failing CI checks.`
- Mergeability that GitHub has not computed yet is `UNKNOWN:` (it was `INFO:`), and blocks the verdict.
- The script path in `SKILL.md` and in `allowed-tools` is quoted, so an install path with spaces works.
- `pr-review` has a limited-review mode for a supplied diff or a host without `gh`.

## Other hosts

In Claude Code this collection installs as a plugin: `/plugin install dev-standards --marketplace joshuadarron/agent-skills`, or `/plugin marketplace add joshuadarron/agent-skills` and then `/plugin install dev-standards@joshuadarron-agent-skills`.

The release ZIPs are portable Agent Skills folders, one skill each, for hosts other than Claude Code. `code-taste` needs nothing but text. `pr-review` needs a shell and `gh`; without them it gives a limited review with no verdict. Steps for each host, and what has and has not been tested: [docs/hosts.md](../../docs/hosts.md). Only Claude Code has been tested so far.
