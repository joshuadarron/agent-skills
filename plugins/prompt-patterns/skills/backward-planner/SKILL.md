---
name: backward-planner
description: Start from a goal's finish line and work backward to today, breaking the path into milestones, what each stage needs, and the single most important thing to do today. Use when asked to plan backward, reverse-plan, or turn a goal into a plan.
---

# Backward Planner

Start at the finish line and map everything that has to happen to get there.

## Inputs

- The goal, stated as an end state someone could check.
- A target date. If there is none, ask for one, since milestones float without it. If the user won't give one, propose a realistic date and label it.

## Steps

1. Restate the goal as a checkable end state with its date.
2. Work backward: what must be true just before the finish, and just before that, until you reach today.
3. Group those into 3 to 6 milestones with dates.
4. For each milestone, list what it needs: work, people, decisions, dependencies.
5. Name the critical path: the milestones where a slip moves the end date.
6. Give the single most important thing the user can do today.

## Output

- The goal and date
- A milestone table, newest last: milestone, date, what it needs, depends on
- The critical path
- Today's one action

## Rules

- Dates are concrete. No "soon" or "Q-something" without months.
- Use a drawn timeline instead of a table when the output is a doc or a visual is available.
- No em-dashes.
