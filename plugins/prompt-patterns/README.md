# prompt-patterns

Reusable thinking prompts packaged as skills. Call one by name in plain language ("rival test this plan", "scorecard these three options", "run a roundtable on this", "put a research team on this") and Claude fills the template from the conversation instead of you pasting it.

| Job | Skill | What it does |
| --- | --- | --- |
| Stress-test a plan | `rival-test` | A hostile competitor attacks the 3 weakest assumptions, then you harden the plan |
| Stress-test a plan | `failure-forecast` | Pre-mortem: it failed in 6 months, here are the 5 likeliest causes and this week's fix for each |
| Make a decision | `roundtable` | A committee of persona agents (7 standing seats + 2 guests, one agent each, mixed models) researches, debates, votes, and gets a cold read |
| Make a decision | `scorecard` | 1 to 10 grid per priority, tradeoffs, and what would make each option win |
| Make a decision | `consultant` | Interview first (one question at a time), recommend second |
| Research | `research-team` | A lead plans and writes; scoped researchers, a skeptic and an independent verifier each do one job |
| Plan | `backward-planner` | Work back from the finish line to milestones and today's one action |
| Learn | `eighty-twenty-shortcut` | The 20% that drives most results, as a 30-day plan with tracking |
| Learn | `blind-spot-finder` | Dump your notes, get misconceptions and gaps back, plus one teaching question |
| Learn | `three-levels` | Explain at kid, beginner and expert level, then an analogy |
| Write | `sharp-edit` | Cut about 30%, keep the voice, list the changes and why |

## Chains that work

Run these in one chat so each step inherits the last one's context.

| Job | Chain |
| --- | --- |
| New project | backward-planner, then failure-forecast, then rival-test |
| Big decision | research-team for the facts, then roundtable to debate them, then scorecard on the finalists |
| New skill | eighty-twenty-shortcut, then three-levels per hard concept, then blind-spot-finder after week one |
| Content | draft it yourself, then sharp-edit, then rival-test on the argument the piece makes (what it asks the reader to believe or do) |

## The two multi-agent skills

`roundtable` and `research-team` both need a subagent tool (Claude Code, or a Claude session that can spawn agents). Without one they run their roles as sequential passes in one context and say so: the views are correlated and the checks are not clean-context.

- **roundtable** answers "what should we do?" It builds a fact base, seats one agent per persona on mixed models, runs an independent research round, a cross-examination and ballot round, a cold read, and a chair's report of who said what and why.
- **research-team** answers "what is true?" A lead writes a protocol before searching, scales the team to the question, gives each researcher a full task spec (objective, boundaries, sources, output file, budget), then runs a clean-context skeptic (competing hypotheses, disconfirming evidence) and a clean-context verifier that checks every load-bearing claim against its source. Only the lead writes the answer.

## Install in Claude

1. Download the ZIPs from the latest `prompt-patterns-v*` release on this repo's Releases page.
2. In Claude, open **Plugins** in the sidebar (or claude.ai/plugins), click **Add**, then **Upload plugin**, and upload each ZIP you want. If your sidebar still shows **Customize**, use **Customize > Skills > + > Create skill > Upload a skill** instead.
3. Code execution must be on: **Settings > Capabilities**. On Team and Enterprise plans an owner enables it.

## Install in Claude Code

```
npx skills add joshuadarron/claude-plugins --skill roundtable --skill research-team -a claude-code -g
```

Add a `--skill` flag per skill you want. `npx skills update` pulls newer versions later.

## Releasing changes

Edit the skills, bump `version` in `.claude-plugin/plugin.json`, and open a PR. CI validates the skills and fails the PR if the version wasn't bumped. Merging to master publishes a `prompt-patterns-v<version>` release with one ZIP per skill.

## Other hosts

In Claude Code this collection installs as a plugin: `/plugin install prompt-patterns --marketplace joshuadarron/claude-plugins`, or `/plugin marketplace add joshuadarron/claude-plugins` and then `/plugin install prompt-patterns@joshuadarron-plugins`.

The release ZIPs are portable Agent Skills folders, one skill each, for hosts other than Claude Code. Nine of the eleven skills need nothing but text. `roundtable` and `research-team` use subagents and web search when the host has them, and otherwise run as labeled sequential analysis. Steps for each host, and what has and has not been tested: [docs/hosts.md](../../docs/hosts.md). Only Claude Code has been tested so far.
