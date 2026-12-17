# Review procedure

`review.py <command>` below is the full invocation from SKILL.md, run from inside the repository under review. The review id comes right after the command and is left out below. Seat outputs go in `.review/<id>/findings/<seat>.json` and `.review/<id>/verdicts/<seat>.json`. The `.review/` folder is kept out of git status through `.git/info/exclude`.

## 1. Scope and inventory

Pick an id like `2026-12-16-dev-swarm`. Commit or stash any change under the target, then run `init --target <path>`. It records the commit, lists every tracked file under the target, and extracts Python functions, classes and methods and Markdown sections into `inventory.json`. Later steps read files at that commit, so edits made during the review do not change what is reviewed.

## 2. Invariants

Write `invariants.json`: a list of `{"id": "I1", "statement": "...", "source": "README.md, section Gates"}`. Take them from what the target promises: README, SKILL.md, docstrings, tests. Phrase each as something that must always hold ("A rejected task cannot remain on the integration branch"). Run `invariants`, show the table to the user, and after a yes run `approve invariants`. Editing the file later sends it back to pending.

## 3. Execution

Ask the user once: "May fixtures run the target's code and tests in throwaway clones under the system temp folder? Nothing touches this checkout." Then `approve execution`, or `approve execution --declined`. If a permission system refuses `sandbox` or `run` later, stop and ask; do not try another route.

## 4. Second model

Run `export`. It writes `.review/<id>/packet.md` with the file table, the invariants, the external brief and the JSON schema. Hand the path to the user to run in another model. When they bring the reply back, save it as a file and run `add <file> --seat external --model <name>`. If it fails validation, fix only the format the script names, never the substance.

## 5. Discovery

Spawn the discovery seats in one message. Each prompt holds: "Read <role file> and do the review", the full script command, and the paths in SKILL.md. Seats never see each other's files. When each reports, run `add <file> --seat <seat> --model <model>`. A rejected file goes back to its seat with the problems.

Then run `merge`. For each suggested group, decide whether it is one defect. If it is, run `dedupe <keep> <drop...>`; the script keeps every source, the most severe rating, and marks a disproof against a claim as DISPUTED.

## 6. Challenge

`status` lists the findings that need a challenge. Spawn `failure-injection` and `defense` with those ids and the finding records from `review.json`. Failure injection creates sandboxes with `sandbox <name>`, runs fixtures with `run <name> --command "..."`, may add new findings with `add`, and writes verdicts. Defense writes verdicts. Apply each file with `verdicts <file> --by <seat>`.

## 7. Verify

When execution is approved, spawn `fact-checker` on the P0 and P1 ids that `next` names. It checks every location and reproduces what it can in its own sandboxes, then writes verdicts.

## 8. Coverage and cycles

Run `coverage`. For material gaps (an unreviewed command path, an untested invariant), run `cycle` and spawn a targeted seat on just those surfaces, then repeat steps 5 to 7 for its findings. Three cycles is the cap; whatever is left goes in the report as a limitation.

## 9. Report

Write `.review/<id>/summary.md`. The first line is `Recommendation: <one of the four>`. Then: an executive summary, the architecture assessment, what holds up, a remediation order, and remaining risks. Do not restate counts; the script adds the tables. Run `report`. It refuses while any P0 or P1 lacks an independent challenge, while the fact-checker has not ruled on a P0 or P1 (when execution was approved), or when "Ready for production" contradicts a standing P0 or P1. It writes `report.md` and `findings.json`.

Deliver `report.md` to the user. Run `clean` to remove the sandboxes.

## After the review

`findings.json` feeds the fix loop: for each finding, write the failing regression test it names, then fix. Record outcomes with `triage <finding> fixed|by_design|wont_fix|open --note "..."` and rerun `report` to refresh the register.
