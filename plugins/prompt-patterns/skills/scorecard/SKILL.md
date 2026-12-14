---
name: scorecard
description: Compare 2 to 4 options against stated priorities with a 1 to 10 score per priority, explain each score, show the tradeoffs, and say what would have to change for each option to win. Use when asked for a scorecard, to compare options, or to choose between alternatives.
---

# Scorecard

Put the options side by side against what the user actually cares about.

## Inputs

- The options (2 to 4). If more, ask which to cut or score the top 4.
- The priorities, ideally ranked. If none are given, propose 4 to 6 drawn from the conversation, mark them as proposed, and continue.

## Steps

1. List the priorities in rank order. If ranked, weight them (for example 3, 2, 1) and say so.
2. Score every option 1 to 10 on every priority.
3. Explain each score in one line, grounded in facts about that option. Look up facts that could be stale.
4. Show the tradeoffs: what you give up by picking each option.
5. For each option, say what would have to change for it to come out on top. This is the most useful part: it tells the user which facts to verify.

## Output

- A table: rows are priorities, columns are options, cells are scores, with a weighted total row
- Score explanations, grouped by option
- Tradeoffs
- What would flip the result, per option

## Rules

- Give a leading option, and say how close the call is.
- No em-dashes.
