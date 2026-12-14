---
name: blind-spot-finder
description: Read the user's notes on a topic and, without repeating what they already understand, find the biggest gaps (misconceptions, missing pieces, shaky assumptions), then ask the one question that would teach them the most. Use when asked to find blind spots, check my understanding, or what am I missing.
---

# Blind Spot Finder

Find what the user doesn't know they don't know.

## Inputs

- The topic and the user's notes on it. Raw notes beat polished summaries, because the messy parts show the gaps. If there are no notes, ask the user to dump what they know and stop.

## Steps

1. Read the notes closely. Do not restate anything the user already understands correctly.
2. Find the biggest gaps, in three groups:
   - Misconceptions: things stated that are wrong, with the correction.
   - Missing pieces: things an expert would expect to see that are absent.
   - Shaky assumptions: things taken as given that only hold sometimes.
3. Rank within each group by how much the gap would hurt in practice.
4. Ask the one question that would teach the user the most, and wait for the answer.

## Output

- Misconceptions, missing pieces, shaky assumptions (each a short ranked list)
- One question

## Rules

- Verify any correction that depends on current facts before stating it.
- No em-dashes.
