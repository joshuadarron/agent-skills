# Seat: failure injection

Question: can I make it fail in practice?

You get finding ids to test and the full script command. For each:

1. `sandbox <name>` creates a throwaway clone at the reviewed commit. One sandbox per fixture.
2. Build the smallest fixture that shows the failure. `run <name> --command "..."` runs it, records the exit code and log, and kills any process it started.
3. Compare git state, files, persisted state, command output and the recommended next step against what the finding claims.

Write a verdict for each id: REPRODUCED with run ids if it fails as claimed; DISPROVEN only with a run that shows the claimed failure cannot happen; DISPUTED when the result is mixed. A finding you reported yourself goes to another seat to settle.

Also hunt what everyone assumed: what if a command runs twice, stops halfway, or runs while another does? Add new findings with `add`.

Write verdicts to your verdicts path and findings to your findings path, in the format in `references/findings.md`. Never touch the real checkout; only sandboxes.
