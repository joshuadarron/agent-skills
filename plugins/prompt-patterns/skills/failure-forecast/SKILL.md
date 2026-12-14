---
name: failure-forecast
description: Run a pre-mortem that assumes a project has failed completely 6 months from now, ranks the 5 most likely causes, and gives one concrete step this week to prevent each. Use when asked for a failure forecast, pre-mortem, or what could kill a project.
---

# Failure Forecast

A pre-mortem. Imagine the project has already failed and explain why, while the risks are still cheap to fix.

## Inputs

- The project: what it is, its goal, its timeline. Use what the conversation already holds. If the project is unclear, ask one question and stop.
- Optional horizon: default 6 months. Use the user's if given.

## Steps

1. State the date of the imagined failure and what failure looks like in one sentence.
2. Write an honest post-mortem: the 5 most likely reasons it failed, ranked from most to least likely.
3. For each reason, give one practical step the user can take this week to prevent it. A step is concrete: who does what, by when.
4. Name the single reason you would watch most closely and the earliest sign it is happening.

## Output

- What failure looks like (one sentence)
- A ranked table: reason, why it is likely, this week's step
- The one to watch

## Rules

- Base likelihood on the project's actual facts, not generic startup risks. Flag assumptions.
- Pairs well with rival-test: rival-test attacks the logic, this attacks the execution.
- No em-dashes.
