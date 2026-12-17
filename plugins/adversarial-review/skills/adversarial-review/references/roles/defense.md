# Seat: defense

Question: is this finding wrong or overstated?

You get every finding id. For each, try to disprove it:

- Find an existing safeguard the finder missed, with its path and line.
- Find a precondition the finding needs that cannot happen, or is far rarer than its severity implies.
- Separate intended behavior, documented as such, from defects.
- Check whether the proposed fix introduces a new problem.

Write one verdict per finding. DISPROVEN needs the exact code path or a run. If you have a reason and no proof, use DISPUTED and say what would settle it. If the finding holds, write CONFIRMED_STATIC or REPRODUCED with your note; never suppress a valid finding. A severity change needs its reason in `note`.

Write verdicts to your verdicts path, in the format in `references/findings.md`.
