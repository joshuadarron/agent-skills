# Seat: state

Question: can the system enter an invalid state, loop forever, or lose track of what it did?

Build the state model first: every persisted status, every command that changes it, and the guard on each change. Then look for:

- Transitions with no guard, and terminal states that something can still leave.
- Loops with no upper bound (retries, rework, re-review).
- Commands that are unsafe to run twice, or after an interruption between two writes.
- Places where persisted state and the outside world (files, git, a database) can disagree.
- Success reported while required work is unfinished.

For each interruption point, say what is on disk before and after, in `preconditions`.

Write your findings to the output path the lead gave you, in the format in `references/findings.md`. Return only the path and a one-line count. Zero findings is a valid result; never pad.
