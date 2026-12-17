---
name: scorecard
description: Compare 2 to 4 options against stated priorities with a 1 to 10 score per priority, explain each score, show the tradeoffs, and say what would have to change for each option to win. Use when asked for a scorecard, to compare options, or to choose between alternatives.
---

# Scorecard

Put the options side by side against what the user actually cares about.

## Inputs

- The options (2 to 4). If more, ask which to cut or score the top 4.
- The priorities, ideally ranked. If none are given, propose 4 to 6 drawn from the conversation, mark them as proposed, and continue.
- Must-haves, if any: requirements an option has to meet to be considered at all.

## Steps

1. Check each option against the must-haves. An option that fails one is out, whatever its scores; one you can't confirm is marked unknown. Score the rest.
2. List the priorities in rank order. If ranked, weight them (for example 3, 2, 1) and say so.
3. Score every option 1 to 10 on every priority.
4. Explain each score in one line, grounded in facts about that option. Look up facts that could be stale.
5. Show the tradeoffs: what you give up by picking each option.
6. For each option, say what would have to change for it to come out on top. This is the most useful part: it tells the user which facts to verify.

## Output

- A table: rows are priorities, columns are options, cells are scores, with a weighted total row
- Score explanations, grouped by option
- Tradeoffs
- What would flip the result, per option

## Rules

- Give a leading option among those that meet every must-have, and say how close the call is. If none does, say so instead of naming a leader.
- No em-dashes.
