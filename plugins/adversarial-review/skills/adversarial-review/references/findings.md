# Findings and verdicts

## Findings file

One JSON object per seat:

```json
{
  "covered": ["scripts/swarm.py", "scripts/swarm.py::SwarmRun.gate", "SKILL.md::Rules"],
  "invariants_checked": ["I3", "I4"],
  "findings": [
    {
      "title": "Rename out of an unowned file passes the gate",
      "severity": "P1",
      "category": "ownership",
      "locations": [{"path": "scripts/swarm.py", "line": 533}],
      "invariant": "I4",
      "evidence_class": "CONFIRMED_STATIC",
      "summary": "git diff --name-only lists only the destination of a rename.",
      "expected": "The gate fails because an unowned file was deleted.",
      "actual": "The gate passes.",
      "fix": "Diff with --no-renames so both paths are checked.",
      "runs": [],
      "source_id": "",
      "preconditions": "A task owns the destination path only.",
      "reproduction": ["git mv other.txt owned.txt", "commit", "run the gate"],
      "evidence": "Line 533 runs git diff --name-only without --no-renames.",
      "impact": "A worker can delete files it does not own.",
      "root_cause": "Rename detection is on by default.",
      "regression_test": "test_gate_fails_rename_from_unowned_path",
      "counterarguments": "The reviewer diff still shows the rename.",
      "uncertainty": "None."
    }
  ]
}
```

- `covered`: every file (`path`) or symbol (`path::Name`, names as in `inventory.json`) you actually read. Coverage is computed from this, so list only what you read.
- Every finding needs: title, severity, category, locations, evidence_class, summary, expected, actual, fix.
- P0 and P1 also need: preconditions, reproduction (a list of steps), evidence, impact, root_cause, regression_test, counterarguments, uncertainty.
- `locations` paths are relative to the repository root and must exist at the reviewed commit. `line` is optional and must be inside the file.
- `invariant` is an id from `invariants.json`, or empty.
- `runs` lists ids from the `run` command. REPRODUCED requires at least one.
- `source_id` keeps an outside id (for example `ADV-005`) when importing another review.

## Severity

| Severity | Meaning |
|---|---|
| P0 | Incorrect output accepted, repository integrity lost, work lost, or false success |
| P1 | Broken workflow, invalid verification, failed recovery, unbounded execution |
| P2 | Recoverable reliability problem, needless intervention, inconsistent behavior |
| P3 | Minor usability, documentation or maintainability issue |

## Evidence classes

| Class | Means | Who may set it |
|---|---|---|
| REPRODUCED | Shown by running the code. Cites run ids | Any seat when adding; only another seat on a verdict |
| CONFIRMED_STATIC | Established by reading the code, path and line given | Any seat |
| DESIGN_RISK | Plausible, needs conditions not shown | Any seat |
| DISPUTED | Conflicting evidence, unresolved | Verdicts only |
| DISPROVEN | Shown wrong by a run, or by the exact code path that rules it out | Verdicts only, never by a seat that reported it |

A disproof that rests on one tried input is not a disproof. If you tried `main` and the finding is about any other branch, it is DISPUTED at best.

## Verdicts file

A JSON list:

```json
[
  {"finding": "F-003", "evidence_class": "REPRODUCED", "runs": ["rename-1"], "note": "Gate passed with src/b.txt deleted."},
  {"finding": "F-007", "evidence_class": "DISPROVEN", "code_path": "scripts/swarm.py:612", "note": "Line 612 refuses an empty diff before the check runs."},
  {"finding": "F-009", "evidence_class": "DISPUTED", "severity": "P2", "note": "Needs a lead-made commit; rare and visible in status."}
]
```

`note` is required. `severity` is optional and changes the rating, with the note as the reason.
