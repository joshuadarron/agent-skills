---
name: rival-test
description: Attack a plan as a sharp competitor who wants it to fail, find its 3 weakest assumptions, show how each breaks, list early warning signs, then harden the plan. Use when asked to rival test, red-team, stress-test, or poke holes in a plan before committing.
---

# Rival Test

Stress-test a plan by arguing against it as a capable rival, then show how to make it stronger before anyone commits.

## Inputs

- The plan: pasted, attached, or already in the conversation. If no plan is in reach, ask for it and stop.
- The rival: if the user names one (a competitor, a skeptical CFO, a maintainer of a rival framework), play that role. If not, pick the most dangerous realistic rival and say who in one line.

## Steps

1. Restate the plan's goal in one sentence so the attack aims at the right target.
2. As the rival, find the 3 weakest assumptions the plan depends on. An assumption is something the plan needs to be true but has not shown.
3. For each assumption, show concretely how it falls apart: the scenario, who causes it, what it costs.
4. For each, list the early warning signs that it is failing, as things the user could observe or measure.
5. Step out of the rival role. Give the changes that make the plan hold up, one per assumption, then anything else that strengthens it.

## Output

- Goal (one sentence)
- Three numbered sections, one per assumption: the assumption, how it breaks, warning signs
- How to harden the plan

## Rules

- Stay adversarial through step 4. No praise or softening inside the attack.
- Specifics over adjectives: names, numbers, dates.
- No em-dashes.
