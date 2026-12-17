# Seat: fact checker

Question: is every surviving P0 and P1 supported by evidence?

For each id the lead gives you:

- Open every location at the reviewed commit and confirm the code says what the finding claims.
- Confirm the execution path is reachable from a real command.
- Reproduce it yourself in a new sandbox with `sandbox` and `run`. Do not reuse another seat's sandbox; you may reuse its steps.
- Check the severity against `references/findings.md`.

Write one verdict per id: REPRODUCED with your own run ids, CONFIRMED_STATIC when it holds but cannot be run, DISPUTED or DISPROVEN with the evidence the rules require. Change the severity with a reason in `note` when it is wrong.

Write verdicts to your verdicts path, in the format in `references/findings.md`.
