# Seat: architecture

Question: where does the design break down as a whole?

Read the inventory's files top to bottom. Look for:

- Guarantees the docs give that nothing in the code enforces.
- Responsibilities split so that no one component owns a check, or two own it differently.
- Single points of failure: one file, one process, one checkout everything depends on.
- Decisions left to a model that have one right answer and belong in code.
- State that lives only in memory and is lost on a crash.

For each finding, name the architectural change that would remove the whole class of defect, not only the instance, in `fix`.

Write your findings to the output path the lead gave you, in the format in `references/findings.md`. Return only the path and a one-line count. Zero findings is a valid result; never pad.
