# gtm-writing

Writing skills for the GTM team.

| Skill | What it does |
| --- | --- |
| `opinion-essay` | Plans, drafts and reviews an opinion essay for developers, engineering leaders and technical buyers: one disputable claim stated early, first-hand support for every point, the strongest opposing view stated fairly, plain language, and a review pass that covers product placement, hype, machine-sounding prose and publishing risk |

## Where the rules come from

A research-team run (Dec 2026) measured 13 widely read tech opinion essays and collected guidance from Orwell, Paul Graham, The OpEd Project, university writing centers (Toulmin, UNC), Hacker News guidelines and Wikipedia's guide to signs of AI writing. A skeptic pass and two verifiers checked the findings. Rules with strong support are hard rules; thin evidence (contrarianism drives reach, named bylines raise credibility, calls to action hurt) is treated as a judgment call, and the skill says so.

## Install in Claude

1. Download `opinion-essay.zip` from the latest `gtm-writing-v*` release on this repo's Releases page.
2. In Claude, go to **Customize > Skills > + > Create skill > Upload a skill**, upload it and toggle it on.

## Install in Claude Code

```
npx skills add <this repo> --skill opinion-essay -a claude-code -g
```

## Releasing changes

Edit the skill, bump `version` in `.claude-plugin/plugin.json`, and open a PR. CI validates the skill and fails the PR if the version wasn't bumped. Merging to master publishes a `gtm-writing-v<version>` release.
