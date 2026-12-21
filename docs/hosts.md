# Installing on each host

Every skill here is a folder in the [Agent Skills format](https://agentskills.io/specification): a `SKILL.md` with `name` and `description`, plus any scripts and references it needs. Claude Code installs the folders straight from this repository as plugins. Every other host gets the portable copies, either as ZIPs from [Releases](https://github.com/joshuadarron/agent-skills/releases) or built locally:

```
python3 -m pip install -r requirements-dev.txt
python3 scripts/build_skills.py build dist
```

That writes `dist/skills/<name>/` (one folder per skill), `dist/archives/<name>.zip` and `dist/catalog.json`.

## What "works" means here

Four things can each succeed or fail on their own, and this page reports them separately:

1. **Discovery.** The host lists the skill as installed.
2. **Activation.** The host loads `SKILL.md` for a prompt, by name or by matching its description.
3. **Execution.** The skill's steps run: a script starts, a connector answers, a subagent spawns.
4. **Verified output.** Someone compared the result with what the skill promises.

A skill can be discovered and still lack the tools it needs. A skill that is missing from a slash menu has not necessarily failed to parse: some hosts list skills elsewhere or only activate them by description. Check the host's own listing and run the validator before concluding anything.

Installing a skill grants it nothing. A ZIP holds instructions and files. Shell access, `gh`, web search, connectors and subagents come from the host and from what you allow there. `allowed-tools` exists only in the Claude Code source of three skills; the portable copies leave it out, and `catalog.json` records it for reference.

## What was tested

Tested on 2026-12-20 at the commit this page ships with. "Not tested" means nobody ran it, not that it fails.

| Host | Version | Discovery | Activation | Execution | Output |
|---|---|---|---|---|---|
| Claude Code | 2.1.353, Windows 11 | Tested: marketplace add and all six plugin installs in an empty profile | Not tested at this commit | Not tested through a session at this commit | Not tested |
| Claude app | | Not tested | Not tested | Not tested | Not tested |
| ChatGPT | | Not tested | Not tested | Not tested | Not tested |
| Codex CLI | not installed on the test machine | Not tested | Not tested | Not tested | Not tested |
| Gemini CLI | not installed on the test machine | Not tested | Not tested | Not tested | Not tested |
| Grok API and other API clients | | No native install is documented | Not tested | Not tested | Not tested |

Claude Code evidence, exactly as run:

```
CLAUDE_CONFIG_DIR=<empty folder> claude plugin validate .
CLAUDE_CONFIG_DIR=<empty folder> claude plugin marketplace add <path to this checkout>
CLAUDE_CONFIG_DIR=<empty folder> claude plugin install <name>@joshuadarron-agent-skills     # for each of the six names
CLAUDE_CONFIG_DIR=<empty folder> claude plugin list
```

Result: validation passed, the marketplace was added as `joshuadarron-agent-skills`, and `dev-standards`, `daily-brief`, `dev-swarm`, `adversarial-review`, `gtm-writing` and `prompt-patterns` each installed and showed as enabled. The profile had no sign-in, so no prompt was sent.

Separately, the offline tests copy the portable `dev-swarm`, `adversarial-review` and `pr-review` folders to a path with spaces outside any project, remove every `CLAUDE_` variable, and run the two Python CLIs and `checks.sh` (against a stub `gh`) from there. That ran on Ubuntu under WSL with Python 3.14 and Git 2.53. It shows the files work after being moved. It is a fixture, not a host, and it says nothing about whether any host finds or loads them.

## What each skill needs

`catalog.json` holds this per skill under `capabilities` and `fallback`. In short:

| Skill | Needs for its full mode | Without it |
|---|---|---|
| `dev-swarm` | Shell, Python 3.9+, Git 2.31+ with worktrees, subagents | Works as one agent when the task fits; otherwise returns a plan and the blocker |
| `adversarial-review` | Shell, Python 3.9+, Git, subagents; a second model you run yourself | A labeled single-reviewer result; never an invented second opinion |
| `pr-review` | Shell, `gh` signed in with access to the pull request | A limited review of a diff you supply, with no verdict |
| `daily-brief` | A connector or CLI per source; Google Drive and Notion to save | Skips and names missing sources; returns a draft if it cannot save |
| `tracker-update` | A Notion connector that can edit the tracker | Returns a proposed update and changes nothing |
| `research-team`, `roundtable` | Subagents and web search | Labeled sequential analysis; unsourced claims marked as assumptions |
| `opinion-essay` | Web search for the research steps | Uses the evidence you supply; marks other claims `[unverified]` |
| The other ten | Nothing | n/a |

## Claude Code

Source: [skills](https://code.claude.com/docs/en/skills), [discover plugins](https://code.claude.com/docs/en/discover-plugins), checked 2026-12-19.

- **Prerequisites:** Claude Code. For the script-backed skills: Python 3.9+, Git 2.31+, and `gh` for `pr-review`.
- **Install:**
  ```
  /plugin marketplace add joshuadarron/agent-skills
  /plugin install dev-swarm@joshuadarron-agent-skills
  ```
  From a shell, use `claude plugin marketplace add` and `claude plugin install` with the same arguments.
- **Invoke by name:** `/dev-swarm:dev-swarm`, or ask for the skill by name in a prompt.
- **Smoke prompt:** `Use the three-levels skill to explain what a hash function is.`
- **Expected:** three explanations (for a 12 year old, a smart beginner and an expert), each with an example, and a closing analogy.
- **Script check:** in any git repository, `Use dev-swarm to fix a typo in the README.` Expected: it states tier 0 with a one-line reason and makes the edit itself, with no worktrees.
- **Troubleshooting:** run `/reload-plugins` or restart. `claude plugin list` shows what is installed and enabled. `claude plugin validate .` in a checkout checks the manifests.
- **Remove:** `claude plugin uninstall dev-swarm`, then `claude plugin marketplace remove joshuadarron-agent-skills` if you want the marketplace gone too.

## Claude app

Source: [Using Skills in Claude](https://support.claude.com/en/articles/12512180-using-skills-in-claude), checked 2026-12-19. Not tested by this project.

- **Prerequisites:** "Code execution and file creation" turned on. On Enterprise, an owner must enable Skills.
- **Install:** download a skill's ZIP from Releases. Open Plugins in the sidebar, choose Add, then Upload plugin. In the older layout: Customize > Skills > + > Create skill > Upload a skill. Upload one ZIP per skill.
- **Invoke by name:** name the skill in your message.
- **Smoke prompt and expected result:** as for Claude Code.
- **Troubleshooting:** the ZIP must hold the skill folder at its root, which these do. Check that the skill is toggled on. The app has no local git or `gh`, so `dev-swarm`, `adversarial-review` and `pr-review` can only run their fallbacks there.
- **Remove:** open the skill, toggle it off, then choose Delete from its menu.

## ChatGPT

Source: [Skills in ChatGPT](https://help.openai.com/en/articles/20001066-skills-in-chatgpt), checked 2026-12-19. Not tested by this project.

- **Prerequisites:** an eligible Business, Enterprise, Healthcare or Edu workspace whose admin has enabled skills and skill uploads. The help page does not list other plans.
- **Install:** Plugins in the sidebar > Plugin Directory > Skills > Add > Upload from your computer. Upload one ZIP per skill.
- **Invoke by name:** type `@` and pick the skill.
- **Smoke prompt and expected result:** as for Claude Code.
- **Not confirmed:** the help page does not describe the archive layout it expects, so whether these ZIPs import as they are is unverified. Only an admin "Delete skill" is documented for removal.

## Codex CLI

Source: [Build skills](https://learn.chatgpt.com/docs/build-skills), checked 2026-12-19. Not tested by this project.

- **Prerequisites:** Codex CLI. No setting is needed to turn skills on.
- **Install:** copy a portable folder into a path Codex reads: `~/.agents/skills/<name>/` for you, or `.agents/skills/<name>/` in a repository.
  ```
  mkdir -p ~/.agents/skills
  unzip dev-swarm.zip -d ~/.agents/skills
  ```
  Or: `npx skills add joshuadarron/agent-skills --skill dev-swarm -a codex -g`. That command copies from the repository source, which still holds the Claude-only `${CLAUDE_SKILL_DIR}` in three skills. For `dev-swarm`, `adversarial-review` and `pr-review`, use the ZIP.
- **Invoke by name:** `/skills`, or type `$` and the skill's name.
- **Smoke prompt and expected result:** as for Claude Code.
- **Troubleshooting:** restart Codex if a new skill does not appear.
- **Remove:** the documentation describes disabling a skill with a `[[skills.config]]` entry (`enabled = false`) in `~/.codex/config.toml`. It does not describe removal; deleting the folder is the obvious step and is not confirmed there.

## Gemini CLI

Source: [Gemini CLI skills](https://geminicli.com/docs/cli/skills/), last updated 2026-04-30, checked 2026-12-19. That page says Gemini CLI was replaced by Antigravity CLI on 2026-06-18, so treat these steps as legacy. Not tested by this project.

For Antigravity CLI, the [skills CLI agent list](https://github.com/vercel-labs/skills/blob/main/docs/agents.md) (checked 2026-12-20) gives the agent id `antigravity` and the global folder `~/.gemini/config/skills/`: `npx skills add joshuadarron/agent-skills --skill rival-test -a antigravity -g`. The [Antigravity skills page](https://antigravity.google/docs/skills) says a skill is called with `/<skill-name>`. Not tested by this project.

- **Install:** `gemini skills install <path to dist/skills/<name>> --scope user`, or copy the folder into `~/.gemini/skills/` or `~/.agents/skills/`.
- **List:** `gemini skills list`, or `/skills list` in a session.
- **Invoke:** the model activates a skill itself and asks for consent. No explicit invocation syntax is documented.
- **Smoke prompt and expected result:** as for Claude Code.
- **Remove:** `gemini skills uninstall <name>`.

## Grok API and other API clients

Source: [xAI function calling](https://docs.grok.com/docs/guides/function-calling), checked 2026-12-19. Native skill installation through the API is not documented and is unverified. Nothing here was tested.

An application can use a skill without any install step:

1. Read `dist/catalog.json` and pick a skill. `capabilities` lists what each mode needs; `fallback` says what the skill does without it.
2. Send the text of `dist/skills/<name>/SKILL.md` as system instructions.
3. If your application gives the model a shell tool, unpack the skill folder somewhere the tool can read and replace `<skill-dir>` in the instructions with that absolute path. Keep the quotes around it.
4. Offer only the tools you mean to authorize, through the API's `tools` parameter. Offer none and the skill runs its fallback.
5. Reference files (`references/*.md`) are loaded on request: give the model a way to read them, or append the ones it asks for.

## Troubleshooting on any host

- **The skill is not listed.** Check the folder name equals `name` in `SKILL.md`, and that `SKILL.md` is directly inside it. Run `python3 scripts/validate_skill.py <folder>`.
- **The skill is listed but never activates.** Name it in the prompt. Activation by description is the host's decision.
- **A script path is not found.** The portable `SKILL.md` says `<skill-dir>` is the folder holding it. Give the host the absolute path if it cannot work it out. The skill is told to stop and report the path it tried.
- **A step was skipped.** Every workflow here is told to say which capability was missing, what it did instead, and what is still unverified. If a reply claims a step ran, look for its evidence: a script's JSON, a link, a recorded run.
