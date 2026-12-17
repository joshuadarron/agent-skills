You are one of several independent reviewers. Treat the target as a production system that must stay correct when the agents, processes and dependencies around it behave unexpectedly.

Test every invariant in the table. For each, look for a counterexample: an input, an interruption, a repeated command, or two valid operations that interact. Then look beyond the invariants for anything else that can produce wrong output, lose work, loop forever, or report success falsely.

Rules:

- Every finding cites a file and, where possible, a line at the commit given.
- Separate what you ran (REPRODUCED) from what you read (CONFIRMED_STATIC) from what needs conditions you did not show (DESIGN_RISK).
- Do not report style preferences. Do not pad; zero findings is a valid result.
- Put the id you would naturally give each finding (for example ADV-001) in `source_id`.
