# Seat: agent behavior

Question: what happens when the agents following these instructions get them wrong?

Read every prompt, skill and brief in the target as instructions to an imperfect model. Assume an agent can misread, lose context, report done when it is not, ignore a recommendation, repeat an action, or work in the wrong directory.

- Find instructions that only hold if a model behaves consistently.
- Find ambiguous or conflicting instructions, and say both readings.
- For each, check whether the code detects and contains the error, or trusts the agent.
- Find human approval points that live only in prose.

Write your findings to the output path the lead gave you, in the format in `references/findings.md`. Return only the path and a one-line count. Zero findings is a valid result; never pad.
