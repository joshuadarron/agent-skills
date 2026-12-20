"""Validation, coverage, reporting and helpers for review.py.

Everything here is deterministic and free of side effects on the repository:
it reads the ledger and the reviewed commit through objects review.py passes
in. Split from review.py to keep each file readable.
"""

import ast
import datetime
import hashlib
import json
import pathlib
import re

SCHEMA_VERSION = 1
REVIEW_DIRECTORY = ".review"
SANDBOX_ROOT_NAME = "adversarial-review"
REF_PREFIX = "refs/adversarial-review"
EXCLUDE_LINE = ".review/"
EXIT_FAILED = 1
EXIT_ERROR = 2
DEFAULT_TIMEOUT_SECONDS = 600
MAX_CYCLES = 3
NEARBY_LINES = 15
TAIL_LINE_COUNT = 30
REPORT_LIST_LIMIT = 40
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
HEADING_PATTERN = re.compile(r"^(#{1,2})\s+(.+?)\s*$")

SEATS = [
    "architecture",
    "state",
    "domain",
    "agent-behavior",
    "researcher",
    "failure-injection",
    "defense",
    "fact-checker",
    "external",
]
SEAT_FACT_CHECKER = "fact-checker"
SEAT_EXTERNAL = "external"

SEVERITIES = ["P0", "P1", "P2", "P3"]
SERIOUS_SEVERITIES = ["P0", "P1"]
CHALLENGED_SEVERITIES = ["P0", "P1", "P2"]

EVIDENCE_REPRODUCED = "REPRODUCED"
EVIDENCE_STATIC = "CONFIRMED_STATIC"
EVIDENCE_RISK = "DESIGN_RISK"
EVIDENCE_DISPUTED = "DISPUTED"
EVIDENCE_DISPROVEN = "DISPROVEN"
EVIDENCE_CLASSES = [EVIDENCE_REPRODUCED, EVIDENCE_STATIC, EVIDENCE_RISK, EVIDENCE_DISPUTED, EVIDENCE_DISPROVEN]
DISCOVERY_EVIDENCE = [EVIDENCE_REPRODUCED, EVIDENCE_STATIC, EVIDENCE_RISK]
SETTLED_EVIDENCE = [EVIDENCE_REPRODUCED, EVIDENCE_DISPROVEN]

STATUS_OPEN = "open"
STATUS_DUPLICATE = "duplicate"
TRIAGE_STATUSES = [STATUS_OPEN, "fixed", "by_design", "wont_fix"]

APPROVAL_PENDING = "pending"
APPROVAL_APPROVED = "approved"
APPROVAL_DECLINED = "declined"

RECOMMENDATIONS = [
    "Ready for production",
    "Ready with documented limitations",
    "Requires remediation",
    "Unsafe for unattended execution",
]
RECOMMENDATION_PREFIX = "Recommendation:"
READY_FOR_PRODUCTION = RECOMMENDATIONS[0]

TEXT_FIELDS = ["title", "category", "summary", "expected", "actual", "fix"]
SERIOUS_TEXT_FIELDS = ["preconditions", "evidence", "impact", "root_cause", "regression_test", "counterarguments", "uncertainty"]

FINDING_EXAMPLE = {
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
    "uncertainty": "None.",
}

PACKET_TEMPLATE = """# Adversarial review packet: {review_id}

You are an independent reviewer. Another model is reviewing the same code
separately, and your findings will be merged with theirs. Do not hold back a
finding because you expect the other reviewer to find it.

## Target

- Repository: {remote}
- Commit: {commit}
- Target path: {target}

Review the files below at that commit. If you cannot open the repository,
ask for the files.

{file_table}

## Invariants to test

{invariant_table}

## Your brief

{brief}

## Output

Return one JSON object and nothing else:

```json
{schema}
```

`covered` lists every file (`path`) or symbol (`path::Name`) you actually
read. `invariants_checked` lists the invariants you tested, with or without
a finding. Every P0 and P1 finding needs every field shown. P2 and P3 need
only: {short_fields}.

Allowed values. severity: {severities}. evidence_class: {evidence}. Use
REPRODUCED only if you ran the code, and say how in `evidence`. Paths are
relative to the repository root.
"""


class ReviewError(Exception):
    """A step could not run. The message says what to fix."""



class Inventory:
    """Lists the files and symbols under review, read from the reviewed commit, not the working tree."""

    def __init__(self, git, commit, target):
        self.git = git
        self.commit = commit
        self.target = target

    def build(self):
        """Returns every tracked file under the target, with its symbols."""
        files = []
        symbols = []
        for path in self.list_paths():
            text = self.git.read_blob(self.commit, path)
            files.append({"path": path, "lines": count_lines(text)})
            symbols.extend(self.find_symbols(path, text))
        return {"commit": self.commit, "target": self.target, "files": files, "symbols": symbols}

    def list_paths(self):
        """Lists the tracked paths under the target, review ledgers excluded."""
        arguments = ["ls-tree", "-r", "--name-only", self.commit]
        if self.target != ".":
            arguments.extend(["--", self.target])
        paths = []
        for path in self.git.run(*arguments).splitlines():
            if path.startswith(REVIEW_DIRECTORY + "/"):
                continue
            paths.append(path)
        return paths

    def find_symbols(self, path, text):
        """Returns the reviewable units of a file: Python functions and classes, Markdown sections."""
        if path.endswith(".py"):
            return find_python_symbols(path, text)
        if path.endswith(".md"):
            return find_markdown_sections(path, text)
        return []



class FindingValidator:
    """Checks a seat's findings file against the schema and the reviewed commit."""

    def __init__(self, git, state, invariants):
        self.git = git
        self.state = state
        self.invariant_ids = collect_invariant_ids(invariants)
        self.run_ids = collect_run_ids(state)
        self.line_counts = {}
        self.problems = []

    def find_submission_problems(self, submission):
        """Returns every problem in a submission, as sentences a seat can fix."""
        if not isinstance(submission, dict):
            return ["The file must hold one JSON object with covered, invariants_checked and findings."]
        for field in ["covered", "invariants_checked"]:
            if not is_list_of_text(submission.get(field, [])):
                self.problems.append(f"{field} must be a list of strings.")
        findings = submission.get("findings", None)
        if not isinstance(findings, list):
            self.problems.append("findings must be a list.")
            return self.problems

        for index, finding in enumerate(findings):
            self.check_finding(f"findings[{index}]", finding)
        return self.problems

    def check_finding(self, label, finding):
        """Checks one finding's fields, references and evidence."""
        if not isinstance(finding, dict):
            self.problems.append(f"{label} must be an object.")
            return

        for field in TEXT_FIELDS:
            if not is_text(finding.get(field, "")):
                self.problems.append(f"{label}: {field} is missing or blank.")
        severity = finding.get("severity", "")
        if severity not in SEVERITIES:
            self.problems.append(f"{label}: severity must be one of {', '.join(SEVERITIES)}.")
        if finding.get("evidence_class", "") not in DISCOVERY_EVIDENCE:
            self.problems.append(f"{label}: evidence_class must be one of {', '.join(DISCOVERY_EVIDENCE)} when a finding is added.")
        if severity in SERIOUS_SEVERITIES:
            self.check_serious_fields(label, finding)

        self.check_locations(label, finding.get("locations", None))
        self.check_invariant(label, finding.get("invariant", ""))
        self.check_runs(label, finding)

    def check_serious_fields(self, label, finding):
        """P0 and P1 findings carry the full evidence record."""
        for field in SERIOUS_TEXT_FIELDS:
            if not is_text(finding.get(field, "")):
                self.problems.append(f"{label}: {field} is required for {finding['severity']}.")
        reproduction = finding.get("reproduction", [])
        if not is_list_of_text(reproduction) or not reproduction:
            self.problems.append(f"{label}: reproduction must be a non-empty list of steps for {finding['severity']}.")

    def check_locations(self, label, locations):
        """Every location names a file at the reviewed commit and, if given, a line inside it."""
        if not isinstance(locations, list) or not locations:
            self.problems.append(f"{label}: locations must be a non-empty list of {{path, line}}.")
            return
        for location in locations:
            if not isinstance(location, dict) or not is_text(location.get("path", "")):
                self.problems.append(f"{label}: each location needs a path.")
                continue
            problem = check_location(self.git, self.state["base_commit"], location, self.line_counts)
            if problem:
                self.problems.append(f"{label}: {problem}")

    def check_invariant(self, label, invariant):
        """An invariant reference must name an approved invariant."""
        if invariant == "":
            return
        if invariant not in self.invariant_ids:
            self.problems.append(f"{label}: invariant '{invariant}' is not in invariants.json.")

    def check_runs(self, label, finding):
        """Runs must exist, and REPRODUCED needs at least one."""
        runs = finding.get("runs", [])
        if not is_list_of_text(runs):
            self.problems.append(f"{label}: runs must be a list of run ids.")
            return
        for run_id in runs:
            if run_id not in self.run_ids:
                self.problems.append(f"{label}: run '{run_id}' does not exist. Record runs with the run command.")
        if finding.get("evidence_class", "") == EVIDENCE_REPRODUCED and not runs:
            self.problems.append(f"{label}: REPRODUCED needs the run ids that reproduced it.")



class VerdictValidator:
    """Checks challenge and verification verdicts against the evidence rules."""

    def __init__(self, git, state, seat):
        self.git = git
        self.state = state
        self.seat = seat
        self.run_ids = collect_run_ids(state)
        self.problems = []

    def find_problems(self, verdicts):
        """Returns every problem in a verdicts file."""
        if not isinstance(verdicts, list) or not verdicts:
            return ["The file must hold a non-empty JSON list of verdicts."]
        for index, verdict in enumerate(verdicts):
            self.check_verdict(f"verdicts[{index}]", verdict)
        return self.problems

    def check_verdict(self, label, verdict):
        """Checks one verdict: its finding, class, evidence and independence."""
        if not isinstance(verdict, dict):
            self.problems.append(f"{label} must be an object.")
            return
        finding = self.find_finding(label, verdict.get("finding", ""))
        evidence_class = verdict.get("evidence_class", "")
        if evidence_class not in EVIDENCE_CLASSES:
            self.problems.append(f"{label}: evidence_class must be one of {', '.join(EVIDENCE_CLASSES)}.")
        if not is_text(verdict.get("note", "")):
            self.problems.append(f"{label}: note is required.")
        severity = verdict.get("severity", "")
        if severity and severity not in SEVERITIES:
            self.problems.append(f"{label}: severity must be one of {', '.join(SEVERITIES)}.")

        runs = verdict.get("runs", [])
        if not is_list_of_text(runs):
            self.problems.append(f"{label}: runs must be a list of run ids.")
            runs = []
        for run_id in runs:
            if run_id not in self.run_ids:
                self.problems.append(f"{label}: run '{run_id}' does not exist.")
        code_path = verdict.get("code_path", "")
        if code_path:
            self.check_code_path(label, code_path)

        if evidence_class == EVIDENCE_REPRODUCED and not runs:
            self.problems.append(f"{label}: REPRODUCED needs the run ids that reproduced it.")
        if evidence_class == EVIDENCE_DISPROVEN and not runs and not code_path:
            self.problems.append(f"{label}: DISPROVEN needs an executed counterexample (runs) or the exact code_path that rules it out. Otherwise use DISPUTED.")
        if finding is not None and evidence_class in SETTLED_EVIDENCE and self.seat in source_seats(finding):
            self.problems.append(f"{label}: {self.seat} found {finding['id']}, so it cannot settle it. Another seat must reproduce or disprove it.")

    def find_finding(self, label, finding_id):
        """Returns the active finding a verdict names, or records why it cannot."""
        for finding in active_findings(self.state):
            if finding["id"] == finding_id:
                return finding
        self.problems.append(f"{label}: no open finding '{finding_id}'.")
        return None

    def check_code_path(self, label, code_path):
        """A code path is path:line at the reviewed commit."""
        parts = code_path.rsplit(":", 1)
        if len(parts) != 2 or not parts[1].isdigit():
            self.problems.append(f"{label}: code_path must look like path:line.")
            return
        problem = check_location(self.git, self.state["base_commit"], {"path": parts[0], "line": int(parts[1])}, {})
        if problem:
            self.problems.append(f"{label}: code_path {problem}")



class CoverageAudit:
    """Finds what no seat covered: files, symbols and invariants."""

    def __init__(self, state, inventory, invariants):
        self.state = state
        self.inventory = inventory
        self.invariants = invariants

    def audit(self):
        """Returns the unreviewed files, symbols and invariants, with counts."""
        covered_files, covered_symbols = self.collect_covered()
        unreviewed_files = []
        for file in self.inventory["files"]:
            if file["path"] not in covered_files:
                unreviewed_files.append(file["path"])

        unreviewed_symbols = []
        for symbol in self.inventory["symbols"]:
            key = symbol_key(symbol)
            if symbol["path"] in covered_files or key in covered_symbols:
                continue
            if self.is_symbol_in_a_finding(symbol):
                continue
            unreviewed_symbols.append(key)

        return {
            "files": {"total": len(self.inventory["files"]), "unreviewed": unreviewed_files},
            "symbols": {"total": len(self.inventory["symbols"]), "unreviewed": unreviewed_symbols},
            "invariants_untested": self.find_untested_invariants(),
        }

    def collect_covered(self):
        """Returns the file paths and symbol keys the seats said they read."""
        covered_files = []
        covered_symbols = []
        for entry in self.state.get("coverage", []):
            for item in entry["covered"]:
                if "::" in item:
                    covered_symbols.append(item)
                    continue
                covered_files.append(item)
        return covered_files, covered_symbols

    def is_symbol_in_a_finding(self, symbol):
        """Returns whether any finding points at a line inside the symbol."""
        for finding in self.state["findings"]:
            for location in finding["locations"]:
                line = location.get("line", 0)
                if location["path"] == symbol["path"] and symbol["start"] <= line <= symbol["end"]:
                    return True
        return False

    def find_untested_invariants(self):
        """Lists invariants no seat checked and no finding references."""
        tested = []
        for entry in self.state.get("coverage", []):
            tested.extend(entry["invariants_checked"])
        for finding in self.state["findings"]:
            tested.append(finding["invariant"])

        untested = []
        for invariant in self.invariants:
            if invariant["id"] not in tested:
                untested.append(invariant["id"])
        return untested



class ReportWriter:
    """Renders the generated sections of report.md and the findings export."""

    def __init__(self, state, invariants, audit):
        self.state = state
        self.invariants = invariants
        self.audit = audit
        self.findings = sorted(active_findings(state), key=severity_order)

    def render(self):
        """Returns the generated Markdown that follows the lead's summary."""
        sections = [
            self.render_execution(),
            self.render_participation(),
            self.render_tally(),
            self.render_register(),
            self.render_sources(),
            self.render_challenged(),
            self.render_invariants(),
            self.render_coverage(),
        ]
        return "\n\n".join(sections) + "\n"

    def render_execution(self):
        """States whether any of the target's code ran, which bounds every claim below."""
        execution = self.state["approvals"]["execution"]["state"]
        runs = len(self.state["runs"])
        if execution == APPROVAL_APPROVED:
            return f"## Execution\n\nFixtures ran the target's code in throwaway clones at `{self.state['base_commit'][:12]}`: {runs} recorded runs."
        return "## Execution\n\nNot executed. The user declined running the target's code, so no finding is REPRODUCED and every P0 and P1 is a static or design claim."

    def render_participation(self):
        """Names the seats that submitted, so a lone reviewer or an absent second model is stated, never implied."""
        seats = []
        for entry in self.state.get("coverage", []):
            if entry["seat"] not in seats:
                seats.append(entry["seat"])

        internal_seats = []
        for seat in seats:
            if seat != SEAT_EXTERNAL:
                internal_seats.append(seat)

        lines = ["## Who reviewed", ""]
        if len(internal_seats) == 1:
            lines.append(f"Single reviewer: only the {internal_seats[0]} seat submitted findings, so discovery was not independent.")
        else:
            lines.append(f"Seats that submitted findings: {', '.join(internal_seats) or 'none'}.")
        if SEAT_EXTERNAL in seats:
            lines.append("Second model: its reply was added under the external seat.")
        else:
            lines.append("Second model: no reply was added, so this report holds no external review.")
        return "\n".join(lines)

    def render_tally(self):
        """Counts findings by severity and evidence class."""
        lines = ["## Severity and evidence", "", "| Severity | " + " | ".join(EVIDENCE_CLASSES) + " | Total |", "|---|" + "---|" * (len(EVIDENCE_CLASSES) + 1)]
        for severity in SEVERITIES:
            cells = []
            total = 0
            for evidence_class in EVIDENCE_CLASSES:
                count = 0
                for finding in self.findings:
                    if finding["severity"] == severity and finding["evidence_class"] == evidence_class:
                        count += 1
                cells.append(str(count))
                total += count
            lines.append(f"| {severity} | " + " | ".join(cells) + f" | {total} |")
        return "\n".join(lines)

    def render_register(self):
        """Lists every finding, most severe first."""
        lines = ["## Defect register", "", "| ID | Severity | Finding | Where | Evidence | Invariant | Status | Found by |", "|---|---|---|---|---|---|---|---|"]
        for finding in self.findings:
            lines.append(
                f"| {finding['id']} | {finding['severity']} | {escape_cell(finding['title'])} | {render_locations(finding)} | "
                f"{finding['evidence_class']} | {invariant_cell(finding)} | {finding['status']} | {escape_cell(', '.join(source_labels(finding)))} |"
            )
        return "\n".join(lines)

    def render_sources(self):
        """Shows how much each model found alone and how much both found."""
        models = collect_models(self.state)
        lines = ["## Found by", ""]
        if len(models) < 2:
            lines.append("One model only: " + (", ".join(models) or "unnamed") + ". No cross-model comparison is possible.")
            return "\n".join(lines)

        lines.extend(["| Model | Findings | Only this model |", "|---|---|---|"])
        for model in models:
            total = 0
            alone = 0
            for finding in self.findings:
                finding_models = models_of(finding)
                if model in finding_models:
                    total += 1
                    if len(finding_models) == 1:
                        alone += 1
            lines.append(f"| {model} | {total} | {alone} |")
        shared = 0
        for finding in self.findings:
            if len(models_of(finding)) > 1:
                shared += 1
        lines.append(f"| More than one model | {shared} | |")
        return "\n".join(lines)

    def render_challenged(self):
        """Lists disputed and disproven findings with the last word on each."""
        lines = ["## Disputed and disproven", ""]
        has_any = False
        for finding in self.findings:
            if finding["evidence_class"] not in [EVIDENCE_DISPUTED, EVIDENCE_DISPROVEN]:
                continue
            has_any = True
            last = last_verdict(finding)
            lines.append(f"- {finding['id']} ({finding['evidence_class']}) {finding['title']}: {last['note']} ({last['by']})")
        if not has_any:
            lines.append("None.")
        return "\n".join(lines)

    def render_invariants(self):
        """Shows each invariant and the findings against it."""
        lines = ["## Invariants", "", "| ID | Invariant | Findings |", "|---|---|---|"]
        for invariant in self.invariants:
            ids = []
            for finding in self.findings:
                if finding["invariant"] == invariant["id"] and finding["evidence_class"] != EVIDENCE_DISPROVEN:
                    ids.append(finding["id"])
            mark = ", ".join(ids)
            if not ids:
                mark = "none"
                if invariant["id"] in self.audit["invariants_untested"]:
                    mark = "not tested"
            lines.append(f"| {invariant['id']} | {escape_cell(invariant['statement'])} | {mark} |")
        return "\n".join(lines)

    def render_coverage(self):
        """States what nobody reviewed."""
        files = self.audit["files"]
        symbols = self.audit["symbols"]
        lines = [
            "## Coverage",
            "",
            f"- Files reviewed: {files['total'] - len(files['unreviewed'])} of {files['total']}",
            f"- Symbols reviewed: {symbols['total'] - len(symbols['unreviewed'])} of {symbols['total']}",
            f"- Discovery cycles: {self.state['cycle']} of {MAX_CYCLES}",
        ]
        for label, items in [("Unreviewed files", files["unreviewed"]), ("Unreviewed symbols", symbols["unreviewed"]), ("Untested invariants", self.audit["invariants_untested"])]:
            if not items:
                continue
            shown = items[:REPORT_LIST_LIMIT]
            suffix = ""
            if len(items) > len(shown):
                suffix = f" and {len(items) - len(shown)} more"
            lines.append(f"- {label}: " + ", ".join(f"`{item}`" for item in shown) + suffix)
        return "\n".join(lines)

    def findings_export(self):
        """Returns findings.json: the active findings for a fix loop, and the duplicates folded into them."""
        duplicates = []
        for finding in self.state["findings"]:
            if finding["status"] == STATUS_DUPLICATE:
                duplicates.append({"id": finding["id"], "duplicate_of": finding["duplicate_of"], "sources": finding["sources"]})
        return {
            "review_id": self.state["review_id"],
            "base_commit": self.state["base_commit"],
            "findings": self.findings,
            "duplicates": duplicates,
        }



def find_python_symbols(path, text):
    """Returns the functions, classes and methods in Python source, or a parse-error marker."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [{"path": path, "name": "<unparsed>", "kind": "file", "start": 1, "end": count_lines(text)}]

    symbols = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(build_symbol(path, node.name, "function", node))
        if isinstance(node, ast.ClassDef):
            symbols.append(build_symbol(path, node.name, "class", node))
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append(build_symbol(path, f"{node.name}.{child.name}", "method", child))
    return symbols



def build_symbol(path, name, kind, node):
    """Returns one inventory symbol with its line range."""
    end = getattr(node, "end_lineno", node.lineno)
    return {"path": path, "name": name, "kind": kind, "start": node.lineno, "end": end}



def find_markdown_sections(path, text):
    """Returns the level one and two sections of a Markdown file, each running to the next heading."""
    headings = []
    is_in_code = False
    for number, line in enumerate(text.splitlines(), start=1):
        if line.startswith("```"):
            is_in_code = not is_in_code
            continue
        if is_in_code:
            continue
        match = HEADING_PATTERN.match(line)
        if match:
            headings.append((number, match.group(2)))

    sections = []
    total = count_lines(text)
    for index, (start, title) in enumerate(headings):
        end = total
        if index + 1 < len(headings):
            end = headings[index + 1][0] - 1
        sections.append({"path": path, "name": title, "kind": "section", "start": start, "end": end})
    return sections



def symbol_key(symbol):
    """Returns how seats name a symbol in their covered list."""
    return f"{symbol['path']}::{symbol['name']}"



def count_lines(text):
    """Counts the lines of a text."""
    return len(text.splitlines())



def check_location(git, commit, location, line_counts):
    """Returns why a location does not point into the reviewed commit, or an empty string."""
    path = location["path"]
    if path not in line_counts:
        if not git.has_blob(commit, path):
            return f"{path} does not exist at {commit[:12]}."
        line_counts[path] = count_lines(git.read_blob(commit, path))

    line = location.get("line", 0)
    if isinstance(line, bool) or not isinstance(line, int) or line < 0:
        return f"line for {path} must be a whole number."
    if line > line_counts[path]:
        return f"{path} has {line_counts[path]} lines, not {line}."
    return ""



def find_invariant_problems(invariants):
    """Returns the problems in invariants.json."""
    if not isinstance(invariants, list) or not invariants:
        return ["invariants.json must be a non-empty list of {id, statement, source}."]
    problems = []
    seen = []
    for index, invariant in enumerate(invariants):
        if not isinstance(invariant, dict):
            problems.append(f"invariants[{index}] must be an object.")
            continue
        invariant_id = invariant.get("id", "")
        if not is_text(invariant_id):
            problems.append(f"invariants[{index}] has no id.")
        if invariant_id in seen:
            problems.append(f"Invariant id '{invariant_id}' is used twice.")
        seen.append(invariant_id)
        for field in ["statement", "source"]:
            if not is_text(invariant.get(field, "")):
                problems.append(f"Invariant {invariant_id or index} has no {field}.")
    return problems



def invariants_state(state, ledger):
    """Returns the invariants approval, as pending again if the file changed since it was approved."""
    approval = state["approvals"]["invariants"]
    if approval["state"] != APPROVAL_APPROVED:
        return approval["state"]
    if not ledger.invariants_path.exists() or file_hash(ledger.invariants_path) != approval["hash"]:
        return APPROVAL_PENDING
    return APPROVAL_APPROVED



def approval_states(state):
    """Returns each approval's state."""
    states = {}
    for name in state["approvals"]:
        states[name] = state["approvals"][name]["state"]
    return states



def build_finding_record(state, finding, seat, model):
    """Turns a validated finding into a ledger record with an id, its source and an empty history."""
    record = dict(finding)
    record.setdefault("invariant", "")
    record.setdefault("runs", [])
    record["id"] = f"F-{state['next_finding']:03d}"
    state["next_finding"] += 1
    record["sources"] = [{"seat": seat, "model": model, "source_id": finding.get("source_id", "")}]
    record.pop("source_id", None)
    record["status"] = STATUS_OPEN
    record["duplicate_of"] = ""
    record["cycle"] = state["cycle"]
    record["history"] = []
    return record



def active_findings(state):
    """Returns the findings that are not folded into another one."""
    findings = []
    for finding in state["findings"]:
        if finding["status"] != STATUS_DUPLICATE:
            findings.append(finding)
    return findings



def find_active_finding(state, finding_id):
    """Returns an active finding by id, or raises naming why it is not available."""
    for finding in state["findings"]:
        if finding["id"] != finding_id:
            continue
        if finding["status"] == STATUS_DUPLICATE:
            raise ReviewError(f"{finding_id} is a duplicate of {finding['duplicate_of']}. Use that one.")
        return finding
    raise ReviewError(f"No finding '{finding_id}'.")



def find_duplicate_groups(findings):
    """Groups findings that share a file within a few lines and share an invariant or category."""
    parents = {}
    for finding in findings:
        parents[finding["id"]] = finding["id"]

    for index, first in enumerate(findings):
        for second in findings[index + 1:]:
            if are_likely_duplicates(first, second):
                join_groups(parents, first["id"], second["id"])

    groups = {}
    for finding in findings:
        root = find_group_root(parents, finding["id"])
        groups.setdefault(root, []).append(finding)

    result = []
    for root in groups:
        if len(groups[root]) > 1:
            result.append(groups[root])
    return result



def are_likely_duplicates(first, second):
    """Returns whether two findings point at the same place for the same reason."""
    if first["invariant"] and first["invariant"] == second["invariant"]:
        is_same_reason = True
    else:
        is_same_reason = first["category"].strip().lower() == second["category"].strip().lower()
    if not is_same_reason:
        return False

    for first_location in first["locations"]:
        for second_location in second["locations"]:
            if first_location["path"] != second_location["path"]:
                continue
            first_line = first_location.get("line", 0)
            second_line = second_location.get("line", 0)
            if first_line == 0 or second_line == 0:
                return True
            if abs(first_line - second_line) <= NEARBY_LINES:
                return True
    return False



def join_groups(parents, first_id, second_id):
    """Merges the groups of two findings."""
    parents[find_group_root(parents, first_id)] = find_group_root(parents, second_id)



def find_group_root(parents, finding_id):
    """Returns the representative of a finding's group."""
    while parents[finding_id] != finding_id:
        finding_id = parents[finding_id]
    return finding_id



def most_severe(findings):
    """Returns the most severe rating among findings."""
    best = SEVERITIES[-1]
    for finding in findings:
        if SEVERITIES.index(finding["severity"]) < SEVERITIES.index(best):
            best = finding["severity"]
    return best



def combined_evidence(findings):
    """Returns the evidence class of merged findings: a disproof against any other claim is a dispute."""
    classes = []
    for finding in findings:
        classes.append(finding["evidence_class"])
    is_disproven = EVIDENCE_DISPROVEN in classes
    others = []
    for evidence_class in classes:
        if evidence_class != EVIDENCE_DISPROVEN:
            others.append(evidence_class)
    if is_disproven and others:
        return EVIDENCE_DISPUTED
    if is_disproven:
        return EVIDENCE_DISPROVEN
    for evidence_class in [EVIDENCE_REPRODUCED, EVIDENCE_STATIC, EVIDENCE_RISK, EVIDENCE_DISPUTED]:
        if evidence_class in others:
            return evidence_class
    return EVIDENCE_DISPUTED



def resolve_evidence(current, verdict):
    """Returns a finding's evidence class after a verdict.

    A verdict that supports the finding never weakens it: agreeing by reading
    leaves a reproduced finding reproduced. A dispute or disproof replaces
    whatever was there, and a supporting verdict after a dispute settles it.
    """
    supporting = [EVIDENCE_REPRODUCED, EVIDENCE_STATIC, EVIDENCE_RISK]
    if current not in supporting or verdict not in supporting:
        return verdict
    if supporting.index(current) < supporting.index(verdict):
        return current
    return verdict



def add_unique(target, items):
    """Appends the items a list does not already hold."""
    for item in items:
        if item not in target:
            target.append(item)



def source_seats(finding):
    """Returns the seats that reported a finding."""
    seats = []
    for source in finding["sources"]:
        seats.append(source["seat"])
    return seats



def source_labels(finding):
    """Returns readable source labels like 'state (claude-opus)' or 'external (gpt-5) ADV-005'."""
    labels = []
    for source in finding["sources"]:
        label = source["seat"]
        if source["model"]:
            label += f" ({source['model']})"
        if source["source_id"]:
            label += f" {source['source_id']}"
        labels.append(label)
    return labels



def models_of(finding):
    """Returns the distinct models that reported a finding."""
    models = []
    for source in finding["sources"]:
        model = source["model"] or "unnamed"
        if model not in models:
            models.append(model)
    return models



def collect_models(state):
    """Returns every model that contributed findings."""
    models = []
    for finding in active_findings(state):
        add_unique(models, models_of(finding))
    return models



def has_independent_challenge(finding):
    """Returns whether a seat other than the finders has ruled on the finding."""
    seats = source_seats(finding)
    for entry in finding["history"]:
        if "evidence_class" in entry and entry["by"] not in seats:
            return True
    return False



def has_fact_check(finding):
    """Returns whether the fact-checker has ruled on the finding."""
    for entry in finding["history"]:
        if entry["by"] == SEAT_FACT_CHECKER:
            return True
    return False



def list_unchallenged(findings):
    """Returns P0 to P2 findings that no independent seat has challenged."""
    ids = []
    for finding in findings:
        if finding["severity"] in CHALLENGED_SEVERITIES and not has_independent_challenge(finding):
            ids.append(finding["id"])
    return ids



def list_unverified(findings):
    """Returns P0 and P1 findings the fact-checker has not ruled on."""
    ids = []
    for finding in findings:
        if finding["severity"] in SERIOUS_SEVERITIES and not has_fact_check(finding):
            ids.append(finding["id"])
    return ids



def last_verdict(finding):
    """Returns the latest verdict on a finding, or a stand-in when there is none."""
    for entry in reversed(finding["history"]):
        if "evidence_class" in entry:
            return entry
    return {"by": "discovery", "note": finding["summary"]}



def find_report_problems(state, summary):
    """Returns why the review cannot be reported yet."""
    problems = []
    recommendation = read_recommendation(summary)
    if not summary.strip():
        problems.append(f"Write summary.md first. Its first line is '{RECOMMENDATION_PREFIX} <one of: {'; '.join(RECOMMENDATIONS)}>'.")
    elif recommendation not in RECOMMENDATIONS:
        problems.append(f"summary.md must start with '{RECOMMENDATION_PREFIX} ' and one of: {'; '.join(RECOMMENDATIONS)}.")

    findings = active_findings(state)
    unchallenged = []
    for finding in findings:
        if finding["severity"] in SERIOUS_SEVERITIES and not has_independent_challenge(finding):
            unchallenged.append(finding["id"])
    if unchallenged:
        problems.append("No independent seat has challenged: " + ", ".join(unchallenged) + ".")

    if state["approvals"]["execution"]["state"] == APPROVAL_APPROVED:
        unverified = list_unverified(findings)
        if unverified:
            problems.append("The fact-checker has not ruled on: " + ", ".join(unverified) + ".")

    if recommendation == READY_FOR_PRODUCTION:
        blocking = list_blocking(findings)
        if blocking:
            problems.append(f"'{READY_FOR_PRODUCTION}' contradicts open P0 or P1 findings that stand: " + ", ".join(blocking) + ".")
    return problems



def list_blocking(findings):
    """Returns open P0 and P1 findings that were reproduced or confirmed."""
    ids = []
    for finding in findings:
        if finding["status"] != STATUS_OPEN or finding["severity"] not in SERIOUS_SEVERITIES:
            continue
        if finding["evidence_class"] in [EVIDENCE_REPRODUCED, EVIDENCE_STATIC]:
            ids.append(finding["id"])
    return ids



def read_recommendation(summary):
    """Returns the recommendation named on summary.md's first non-blank line."""
    for line in summary.splitlines():
        stripped = line.strip().lstrip("#").strip()
        if not stripped:
            continue
        if not stripped.startswith(RECOMMENDATION_PREFIX):
            return ""
        return stripped[len(RECOMMENDATION_PREFIX):].strip().rstrip(".")
    return ""



def tally_findings(findings):
    """Counts findings by severity and by evidence class."""
    by_severity = {}
    by_evidence = {}
    for severity in SEVERITIES:
        by_severity[severity] = 0
    for evidence_class in EVIDENCE_CLASSES:
        by_evidence[evidence_class] = 0
    for finding in findings:
        by_severity[finding["severity"]] += 1
        by_evidence[finding["evidence_class"]] += 1
    return {"total": len(findings), "by_severity": by_severity, "by_evidence": by_evidence}



def severity_order(finding):
    """Sort key: most severe first, then by id."""
    return (SEVERITIES.index(finding["severity"]), finding["id"])



def collect_invariant_ids(invariants):
    """Returns the ids in invariants.json."""
    ids = []
    for invariant in invariants:
        ids.append(invariant["id"])
    return ids



def collect_run_ids(state):
    """Returns the ids of recorded runs."""
    ids = []
    for run in state["runs"]:
        ids.append(run["id"])
    return ids



def count_runs(state, sandbox):
    """Counts the runs recorded in one sandbox."""
    count = 0
    for run in state["runs"]:
        if run["sandbox"] == sandbox:
            count += 1
    return count



def render_file_table(inventory):
    """Lists the target's files for the external packet."""
    symbol_counts = {}
    for symbol in inventory["symbols"]:
        symbol_counts[symbol["path"]] = symbol_counts.get(symbol["path"], 0) + 1
    lines = ["| File | Lines | Symbols |", "|---|---|---|"]
    for file in inventory["files"]:
        lines.append(f"| `{file['path']}` | {file['lines']} | {symbol_counts.get(file['path'], 0)} |")
    return "\n".join(lines)



def render_invariant_table(invariants):
    """Lists the approved invariants for the external packet."""
    lines = ["| ID | Invariant | Source |", "|---|---|---|"]
    for invariant in invariants:
        lines.append(f"| {invariant['id']} | {escape_cell(invariant['statement'])} | {escape_cell(invariant['source'])} |")
    return "\n".join(lines)



def render_locations(finding):
    """Renders a finding's locations as path:line."""
    parts = []
    for location in finding["locations"]:
        line = location.get("line", 0)
        if line:
            parts.append(f"`{location['path']}:{line}`")
            continue
        parts.append(f"`{location['path']}`")
    return ", ".join(parts)



def invariant_cell(finding):
    """Returns a finding's invariant for the register, or a dash when it names none."""
    if finding["invariant"]:
        return finding["invariant"]
    return "-"



def escape_cell(text):
    """Keeps text from breaking a Markdown table."""
    return str(text).replace("|", "\\|").replace("\n", " ")



def read_role_brief(seat):
    """Returns a seat's brief from the skill's references, for the external packet."""
    path = pathlib.Path(__file__).resolve().parent.parent / "references" / "roles" / f"{seat}.md"
    if not path.exists():
        raise ReviewError(f"Role brief {path} is missing from the skill.")
    return path.read_text().strip()



def is_text(value):
    """Returns whether a value is a string with something besides spaces in it."""
    return isinstance(value, str) and value.strip() != ""



def is_list_of_text(values):
    """Returns whether a value is a list whose items are all non-blank strings."""
    if not isinstance(values, list):
        return False
    for value in values:
        if not is_text(value):
            return False
    return True



def file_hash(path):
    """Returns the SHA-256 of a file's bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()



def now_text():
    """Returns the current UTC time for the ledger."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")



def read_json(path):
    """Reads a JSON file, raising a clear error when it is missing or does not parse."""
    if not path.exists():
        raise ReviewError(f"{path} does not exist.")
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise ReviewError(f"{path} is not valid JSON: {error}") from error



def read_tail(log_path):
    """Returns the last lines of a log."""
    lines = log_path.read_text(errors="replace").splitlines()
    return "\n".join(lines[-TAIL_LINE_COUNT:])

