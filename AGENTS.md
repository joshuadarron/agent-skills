# Working in this repo

Skills and plugins for Claude Code. Each plugin lives in `plugins/<name>/` with a manifest (`.claude-plugin/plugin.json`), a README, and one folder per skill under `skills/`.

These rules come from real bugs and review feedback on this repo. Follow them when you add or change a skill.

## 1. Deterministic first

If a step has one right answer, it is a script. It is never a sentence in `SKILL.md`.

- Script it: git operations, validation, counting, date and time math, file layout, state transitions, API status checks, anything a test can assert.
- Keep in `SKILL.md`: only what needs judgment. Routing, planning, what context to hand a subagent, review, tradeoffs.
- A script prints short machine-readable output and names the next step. `SKILL.md` tells the model to act on that output and not to redo or re-verify it.
- Every script has tests in a mirrored `tests/` tree outside the skill folder. Add a regression test for every bug you fix.
- Models: `plugins/dev-swarm/skills/dev-swarm/scripts/swarm.py` and `plugins/dev-standards/skills/pr-review/checks.sh`.

## 2. Context is a budget

| Text | When it costs tokens | What belongs there |
|---|---|---|
| `description` | Every session | What the skill does and when to use it. Nothing about how |
| `SKILL.md` body | From the first trigger to the end of the session | Only what every invocation needs |
| `references/*.md` | When the model opens them | Procedures only some invocations need. Link them from `SKILL.md` |
| Scripts | Never (they run, they are not read) | Everything deterministic |
| Plugin README | Never | Rationale, history, evidence, install steps |

Do not write what the model does by default. Write decisions, house rules and limits it would not guess. When you change a `SKILL.md`, put the before and after word count in the PR.

## 3. Git gotchas

Each of these shipped as a bug in dev-swarm 0.1.0.

- Branches `a/b` and `a/b/c` cannot both exist. Give siblings a shared parent (`a/b/integration`, `a/b/t1`).
- Verify commits, not working trees. A check can pass on uncommitted work that never reaches the branch.
- Never undo a merge with `git revert` when the branch will be merged again. The re-merge skips the reverted commits. Test before the merge lands, or reset it.
- Do not assume where a harness bases a worktree. Create it yourself from the ref you mean.
- Never delete a worktree or branch that holds unfinished work. Commit a snapshot.
- Record the commit a check passed on, and refuse to merge anything else.
- Never run the same suite twice on the same code.

## 4. Packaging

- A skill's folder name equals the `name` in its frontmatter, and `description` is required. CI checks both.
- Frontmatter is parsed as YAML. Quote or fold (`>-`) any value that contains `: `. Metadata values are quoted strings.
- A skill that needs more than text declares it: `metadata.<mode>-requires` (a comma list from `CAPABILITIES` in `scripts/validate_skill.py`) plus `metadata.fallback`, and says in its body what it does when the capability is missing. The body is what the model follows; the metadata only feeds `catalog.json`.
- `plugins/<name>/skills/<skill>/` is the only source. `scripts/build_skills.py` generates the portable copies in `dist/`: it drops `allowed-tools` (recorded in the catalog, never granted) and turns `${CLAUDE_SKILL_DIR}` into `<skill-dir>`. Never edit `dist/` or commit it.
- A skill links only to files in its own folder. The validator rejects a link that leaves it or names a missing file.
- Any change under `plugins/<name>/` needs a version bump in that plugin's `plugin.json`. CI fails without it.
- Releases zip each skill folder on its own. Everything a skill needs at runtime lives inside its folder; tests live outside it.
- `${CLAUDE_SKILL_DIR}` is substituted in the `SKILL.md` body and in `allowed-tools`, not in reference files. Put the full command in `SKILL.md`.
- For skills that also upload to the Claude app, use only these frontmatter keys: `name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools`.

## 5. Standing rules

- No agent merges to `master`. Open a PR; a person merges it.
- A skill that acts on someone's accounts drafts and reports. It does not send, share or delete unless its README says so.
- Script code follows `plugins/dev-standards/skills/code-taste/SKILL.md`.
- No em-dashes in skill text or docs.

## Before you open a PR

```
python3 -m pip install -r requirements-dev.txt                            # once
python3 scripts/build_skills.py build /tmp/dist                           # every skill, ZIP and the catalog
bash scripts/package-skills.sh plugins/<name> /tmp/dist-plugin
python3 -m unittest discover -s tests/scripts                             # if you touched scripts/ or a SKILL.md
python3 plugins/dev-swarm/tests/skills/dev-swarm/scripts/test_swarm.py   # if you touched dev-swarm
```

Say in the PR what you ran and what you did not verify.
