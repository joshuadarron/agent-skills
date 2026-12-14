# prompt-patterns

Ten reusable thinking prompts packaged as skills. Call one by name in plain language ("rival test this plan", "scorecard these three options", "run a roundtable on this") and Claude fills the template from the conversation instead of you pasting it.

| Job | Skill | What it does |
| --- | --- | --- |
| Stress-test a plan | `rival-test` | A hostile competitor attacks the 3 weakest assumptions, then you harden the plan |
| Stress-test a plan | `failure-forecast` | Pre-mortem: it failed in 6 months, here are the 5 likeliest causes and this week's fix for each |
| Make a decision | `roundtable` | A committee of persona agents (7 standing seats + 2 guests, one agent each, mixed models) researches, debates, votes, and gets a cold read |
| Make a decision | `scorecard` | 1 to 10 grid per priority, tradeoffs, and what would make each option win |
| Make a decision | `consultant` | Interview first (one question at a time), recommend second |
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
| Big decision | consultant, then roundtable, then scorecard on the finalists |
| New skill | eighty-twenty-shortcut, then three-levels per hard concept, then blind-spot-finder after week one |
| Content | draft it yourself, then sharp-edit, then rival-test on the core claim |

## Roundtable

`roundtable` is the heavy one. It needs a subagent tool (Claude Code, or a Claude session that can spawn agents). It builds a fact base, seats one agent per persona on mixed models, runs an independent research round, a cross-examination and ballot round, a cold read of the recommendation, and a chair's report of who said what and why. Without subagents it runs the seats as sequential passes and flags that the views are correlated.

## Install in Claude

1. Download the ZIPs from the latest `prompt-patterns-v*` release on this repo's Releases page.
2. In Claude, go to **Customize > Skills > + > Create skill > Upload a skill**. Upload each ZIP you want and toggle it on.

## Install in Claude Code

```
npx skills add <this repo> --skill roundtable --skill rival-test -a claude-code -g
```

Add a `--skill` flag per skill you want. `npx skills update` pulls newer versions later.

## Releasing changes

Edit the skills, bump `version` in `.claude-plugin/plugin.json`, and open a PR. CI validates the skills and fails the PR if the version wasn't bumped. Merging to master publishes a `prompt-patterns-v<version>` release with one ZIP per skill.
