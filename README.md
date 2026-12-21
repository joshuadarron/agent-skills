<p align="center">
  <img src="assets/banner.svg" alt="agent-skills" width="100%"/>
</p>

<div align="center">

_The Claude Code skills I use every day, built so that scripts do the mechanical work and the model does the thinking._

</div>

<p align="center">
  <a href="https://github.com/joshuadarron/agent-skills/actions/workflows/release-skills.yml"><img src="https://img.shields.io/github/actions/workflow/status/joshuadarron/agent-skills/release-skills.yml?branch=master&label=release&logo=githubactions&logoColor=white" alt="Release"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License"/></a>
  <a href="CONTRIBUTING.md"><img src="https://img.shields.io/badge/PRs-welcome-34d399.svg" alt="PRs welcome"/></a>
</p>

## Quick start

Pick your agent. Every skill is a plain [Agent Skills](https://agentskills.io/specification) folder, so the same repo serves all three. Only Claude Code is tested so far; [docs/hosts.md](docs/hosts.md) has the full steps and test status for each host.

### Claude Code (Anthropic)

Two commands, inside Claude Code:

```
/plugin marketplace add joshuadarron/agent-skills
/plugin install dev-swarm@joshuadarron-agent-skills
```

Swap `dev-swarm` for any plugin in the table below. If a skill does not show up, run `/reload-plugins` or restart Claude Code.

### Codex (OpenAI)

```
npx skills add joshuadarron/agent-skills --skill rival-test -a codex -g
```

The skill lands in `~/.agents/skills`. Run `/skills` to see it, or type `$rival-test` to call it by name.

### Gemini (Google)

```
npx skills add joshuadarron/agent-skills --skill rival-test -a antigravity -g
```

This targets Antigravity CLI, which replaced Gemini CLI in June 2026. Call the skill with `/rival-test`. If you are still on Gemini CLI, use `-a gemini-cli` and check with `/skills list`.

For Codex and Gemini, add a `--skill` flag per skill you want and drop `-g` to install into the current project only. `dev-swarm`, `adversarial-review` and `pr-review` run scripts, so install those from the [Releases](https://github.com/joshuadarron/agent-skills/releases) ZIPs instead, as [docs/hosts.md](docs/hosts.md) describes.

### Then just ask

Skills trigger from plain language:

```
Use dev-swarm to add rate limiting to the API.
Review PR 142.
Rival test this plan.
```

## Plugins

| Plugin | Skills | What you get |
|---|---|---|
| [`dev-swarm`](plugins/dev-swarm) | `dev-swarm` | A dev team sized to the task. Most work stays with one agent. When it splits cleanly, workers run in git worktrees and a script gates, integrates and tests their output. Ends at a PR for you to merge |
| [`adversarial-review`](plugins/adversarial-review) | `adversarial-review` | A review team that tries to break your code instead of reading it. Independent seats find defects, fixtures run the code in throwaway clones, every finding gets challenged, and a second model's review merges in. Ends at a report and a findings file for the fix loop |
| [`dev-standards`](plugins/dev-standards) | `code-taste`, `pr-review` | Code that reads like a book, and a PR review that runs deterministic checks first and always lands on approve or request changes |
| [`daily-brief`](plugins/daily-brief) | `daily-brief`, `tracker-update` | A nightly record of what you worked on, pulled from your tools into a doc, plus a consistent Notion tracker format |
| [`prompt-patterns`](plugins/prompt-patterns) | `rival-test`, `failure-forecast`, `roundtable`, `scorecard`, `consultant`, `research-team`, `backward-planner`, `eighty-twenty-shortcut`, `blind-spot-finder`, `three-levels`, `sharp-edit` | Eleven thinking prompts you call by name. `roundtable` runs a committee of persona agents; `research-team` runs researchers, a skeptic and a verifier |
| [`gtm-writing`](plugins/gtm-writing) | `opinion-essay` | Plans, drafts and reviews an opinion essay for a technical audience |

Each plugin folder has its own README with details.

## Other ways to install

**From a shell**, without opening Claude Code:

```
claude plugin marketplace add joshuadarron/agent-skills
claude plugin install dev-swarm@joshuadarron-agent-skills
```

**One skill only**, no plugin:

```
npx skills add joshuadarron/agent-skills --skill rival-test -a claude-code -g
```

**In the Claude app** (no Claude Code): download a skill's ZIP from [Releases](https://github.com/joshuadarron/agent-skills/releases), then open Plugins in the sidebar, click Add, then Upload plugin. If your sidebar still shows Customize, use Customize > Skills > + > Create skill > Upload a skill. Code execution must be on (Settings > Capabilities). `dev-swarm`, `adversarial-review` and `pr-review` need a shell and git, which the app does not have, so there they can only run their fallbacks.

**On other hosts** (ChatGPT, Codex, Gemini CLI, your own API client): the same ZIPs are portable [Agent Skills](https://agentskills.io/specification) folders. [docs/hosts.md](docs/hosts.md) has the steps for each host and says plainly what was tested. So far that is Claude Code only.

## Requirements

| Plugin | Needs |
|---|---|
| All | A host that reads Agent Skills. [Claude Code](https://code.claude.com/docs) is the one tested |
| `dev-swarm` | Python 3.9+, git 2.31+, a host that can spawn subagents, and a repo with a passing test command |
| `adversarial-review` | Python 3.9+, git, and a host that can spawn subagents |
| `dev-standards` | The `gh` CLI, signed in, for `pr-review` |
| `daily-brief` | Connectors for the tools you want covered (Drive, Calendar, Gmail, Slack, Notion, GitHub) |

Installing a skill grants it no tools. When something a skill needs is missing, it says what it skipped and what it did instead. [docs/hosts.md](docs/hosts.md) lists each skill's fallback.

## How these are built

Two rules shape every skill here:

1. **Deterministic first.** If a step has one right answer, a script does it. The skill text holds only what needs judgment.
2. **Context is a budget.** A skill loads the least it can: a short description, a small body, and reference files that open only when needed.

`dev-swarm` is the clearest example. A code review of its first version found real git bugs and a 2,100-word prompt doing work a script should do. Version 0.2.0 moved that work into a tested Python script and cut the prompt to about 340 words. The lessons from that review are written down in [AGENTS.md](AGENTS.md).

## Repo layout

```
.claude-plugin/marketplace.json   the marketplace catalog
plugins/<name>/
  .claude-plugin/plugin.json      name, version, description
  README.md
  skills/<skill>/
    SKILL.md                      what the model reads when the skill triggers
    references/                   loaded only when needed
    scripts/                      executed, never loaded into context
  tests/                          mirrors the skill tree, not packaged
scripts/build_skills.py           builds dist/: portable skills, ZIPs and catalog.json
scripts/package-skills.sh         validates and zips one plugin's skills
scripts/validate_skill.py         YAML frontmatter, link and em-dash checks used by both
scripts/release-plugins.sh        stages everything, then publishes per-plugin releases
scripts/check_plugin_version.py   PR version-bump check
docs/hosts.md                     install steps and test status for each host
dist/                             build output, not committed
tests/scripts/                    tests for the scripts above
AGENTS.md                         rules for changing skills (CLAUDE.md imports it)
```

## Build and test

The skills are edited in `plugins/<name>/skills/<skill>/` and nowhere else. Everything under `dist/` is generated from them.

```
python3 -m pip install -r requirements-dev.txt                       # PyYAML, for the validator
python3 scripts/validate_skill.py plugins/*/skills/*                 # validate every skill
python3 scripts/build_skills.py build dist                           # build all skills, ZIPs and the catalog
python3 scripts/build_skills.py build dist --collection daily-brief  # build one collection
python3 scripts/build_skills.py build dist --skill rival-test        # package one skill
bash scripts/package-skills.sh plugins/daily-brief /tmp/dist         # one plugin's release ZIPs
python3 -m unittest discover -s tests/scripts                        # tests for the scripts above
```

A build is all or nothing: every skill is validated, written, zipped and read back in a staging folder before `dist/` changes. The tests need bash, git and Python 3.9+. On Windows, run them under WSL.

## Contributing

Bug reports, fixes and new scripts that replace prose are all welcome. See [CONTRIBUTING.md](CONTRIBUTING.md), and read [AGENTS.md](AGENTS.md) before changing a skill.

## Notices

This is a personal project by [Joshua Phillips](https://github.com/joshuadarron). It is not affiliated with or endorsed by Anthropic. The skills run with your permissions on your machine and accounts, so read a skill before you install it.

## License

[MIT](LICENSE)
