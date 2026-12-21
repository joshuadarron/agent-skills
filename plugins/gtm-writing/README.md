# gtm-writing

Writing skills for the GTM team.

| Skill | What it does |
| --- | --- |
| `opinion-essay` | Plans, drafts and reviews an opinion essay for developers, engineering leaders and technical buyers: one disputable claim stated early, first-hand support for every point, the strongest opposing view stated fairly, plain language, and a review pass that covers product placement, hype, machine-sounding prose and publishing risk |

## Where the rules come from

A research-team run (Dec 2026) measured 13 widely read tech opinion essays and collected guidance from Orwell, Paul Graham, The OpEd Project, university writing centers (Toulmin, UNC), Hacker News guidelines and Wikipedia's guide to signs of AI writing. A skeptic pass and two verifiers checked the findings. Rules with strong support are hard rules; thin evidence (contrarianism drives reach, named bylines raise credibility, calls to action hurt) is treated as a judgment call, and the skill says so.

The essays reviewed were by Paul Graham, Sean Goedecke, Dan Luu, Charity Majors, Andrej Karpathy, Simon Willison and Nikita Prokopov.

What the evidence does and does not show:

- **Well supported:** plain language, cutting words, concrete first-hand evidence, a clearly stated claim, a fair concession paragraph, and Hacker News norms on titles and promotion.
- **Thin:** that contrarian takes drive reach (mostly one writer's own account), that a named author raises credibility (expert opinion plus a survey sponsored by LinkedIn), and that calls to action hurt (no direct test).
- **Not found:** reliable evidence on length, timing, or LinkedIn and X tactics. The skill gives no rules for these.
- **Counterweight:** a founder's sharp public attack on a competitor can backfire badly, with lawsuits and staff departures in one well-documented case. That case is why the skill bans attacks on named companies and makes contrarianism a judgment call.

This section lives here and not in `SKILL.md` because it explains the rules to people. The skill only needs the rules.

## Install in Claude

1. Download `opinion-essay.zip` from the latest `gtm-writing-v*` release on this repo's Releases page.
2. In Claude, go to **Customize > Skills > + > Create skill > Upload a skill**, upload it and toggle it on.

## Install in Claude Code

```
npx skills add <this repo> --skill opinion-essay -a claude-code -g
```

## Releasing changes

Edit the skill, bump `version` in `.claude-plugin/plugin.json`, and open a PR. CI validates the skill and fails the PR if the version wasn't bumped. Merging to master publishes a `gtm-writing-v<version>` release.

## Other hosts

In Claude Code this collection installs as a plugin: `/plugin install gtm-writing --marketplace joshuadarron/agent-skills`, or `/plugin marketplace add joshuadarron/agent-skills` and then `/plugin install gtm-writing@joshuadarron-agent-skills`.

The release ZIPs are portable Agent Skills folders, one skill each, for hosts other than Claude Code. `opinion-essay` uses web search when the host has it. Without it, it works from the evidence you supply and marks other claims `[unverified]`. Steps for each host, and what has and has not been tested: [docs/hosts.md](../../docs/hosts.md). Only Claude Code has been tested so far.
