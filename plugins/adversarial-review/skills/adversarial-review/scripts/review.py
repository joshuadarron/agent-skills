#!/usr/bin/env python3
"""Deterministic steps of an adversarial review.

The lead session makes the judgment calls: which seats to run, what each one
is told, how findings are judged, and the final recommendation. This script
does every step that has one right answer: the inventory, approval records,
throwaway sandboxes and the command runner, finding validation, evidence
rules, duplicate suggestions, coverage, and the generated parts of the
report. Standard library only, Python 3.9 or later.

Run from inside the repository under review:

    python3 review.py <command> <review-id> [arguments]

Every command prints one JSON object. Exit code 0 means the step passed,
1 means the step ran and found problems, 2 means it could not run.
"""

import argparse
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from review_core import (
    SCHEMA_VERSION,
    REVIEW_DIRECTORY,
    SANDBOX_ROOT_NAME,
    REF_PREFIX,
    EXCLUDE_LINE,
    EXIT_FAILED,
    EXIT_ERROR,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_CYCLES,
    ID_PATTERN,
    SEATS,
    SEAT_EXTERNAL,
    SEVERITIES,
    DISCOVERY_EVIDENCE,
    STATUS_DUPLICATE,
    TRIAGE_STATUSES,
    APPROVAL_PENDING,
    APPROVAL_APPROVED,
    APPROVAL_DECLINED,
    RECOMMENDATIONS,
    RECOMMENDATION_PREFIX,
    TEXT_FIELDS,
    FINDING_EXAMPLE,
    PACKET_TEMPLATE,
    ReviewError,
    Inventory,
    FindingValidator,
    VerdictValidator,
    CoverageAudit,
    ReportWriter,
    find_invariant_problems,
    invariants_state,
    approval_states,
    build_finding_record,
    active_findings,
    find_active_finding,
    find_duplicate_groups,
    most_severe,
    combined_evidence,
    resolve_evidence,
    add_unique,
    source_labels,
    list_unchallenged,
    list_unverified,
    find_report_problems,
    tally_findings,
    count_runs,
    render_file_table,
    render_invariant_table,
    read_role_brief,
    file_hash,
    now_text,
    read_json,
    read_tail,
)


def main():
    """Parses the command line, runs one command and prints its JSON result."""
    arguments = build_parser().parse_args()
    try:
        review = Review(pathlib.Path.cwd(), arguments.review_id)
        result = review.dispatch(arguments)
    except ReviewError as error:
        print_json({"ok": False, "error": str(error)})
        sys.exit(EXIT_ERROR)
    except Exception as error:
        print_json({"ok": False, "error": f"Unexpected {type(error).__name__}: {error}. Run status; stop and ask if it fails too."})
        sys.exit(EXIT_ERROR)

    print_json(result)
    if not result["ok"]:
        sys.exit(EXIT_FAILED)



def build_parser():
    """Builds the argument parser with one subcommand per step of a review."""
    parser = JsonArgumentParser(description="Deterministic steps of an adversarial review.")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init")
    init.add_argument("review_id")
    init.add_argument("--target", required=True)

    for name in ["invariants", "export", "merge", "coverage", "cycle", "status", "report", "clean"]:
        commands.add_parser(name).add_argument("review_id")

    approve = commands.add_parser("approve")
    approve.add_argument("review_id")
    approve.add_argument("what", choices=["invariants", "execution"])
    approve.add_argument("--declined", action="store_true")

    add = commands.add_parser("add")
    add.add_argument("review_id")
    add.add_argument("file")
    add.add_argument("--seat", required=True, choices=SEATS)
    add.add_argument("--model", default="")

    dedupe = commands.add_parser("dedupe")
    dedupe.add_argument("review_id")
    dedupe.add_argument("keep")
    dedupe.add_argument("drop", nargs="+")

    sandbox = commands.add_parser("sandbox")
    sandbox.add_argument("review_id")
    sandbox.add_argument("name")

    run = commands.add_parser("run")
    run.add_argument("review_id")
    run.add_argument("name")
    run.add_argument("--command", dest="shell_command", required=True)
    run.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)

    verdicts = commands.add_parser("verdicts")
    verdicts.add_argument("review_id")
    verdicts.add_argument("file")
    verdicts.add_argument("--by", required=True, choices=SEATS)

    triage = commands.add_parser("triage")
    triage.add_argument("review_id")
    triage.add_argument("finding")
    triage.add_argument("status", choices=TRIAGE_STATUSES)
    triage.add_argument("--note", required=True)

    return parser



def print_json(payload):
    """Prints a result object as one line of JSON, to keep the lead's context small."""
    print(json.dumps(payload))



class JsonArgumentParser(argparse.ArgumentParser):
    """An argument parser that reports usage errors as JSON, like every other failure."""

    def error(self, message):
        """Prints the usage error as JSON and exits with the could-not-run code."""
        print_json({"ok": False, "error": f"{self.prog}: {message}"})
        sys.exit(EXIT_ERROR)



class Review:
    """One adversarial review: its ledger, its sandboxes and the commands that move it forward."""

    def __init__(self, start_directory, review_id):
        if not ID_PATTERN.match(review_id):
            raise ReviewError(f"Review id '{review_id}' is invalid. Use lowercase letters, digits and hyphens.")
        self.review_id = review_id
        self.root = find_repository_root(start_directory)
        self.git = Git(self.root)
        self.ledger = Ledger(self.root, review_id)
        self.sandbox_root = pathlib.Path(tempfile.gettempdir()) / SANDBOX_ROOT_NAME / review_id

    def dispatch(self, arguments):
        """Runs the command named on the command line and returns its result."""
        command = arguments.command
        if command == "init":
            return self.init(arguments.target)
        if command == "invariants":
            return self.check_invariants()
        if command == "approve":
            return self.approve(arguments.what, arguments.declined)
        if command == "export":
            return self.export()
        if command == "add":
            return self.add(arguments.file, arguments.seat, arguments.model)
        if command == "merge":
            return self.merge()
        if command == "dedupe":
            return self.dedupe(arguments.keep, arguments.drop)
        if command == "sandbox":
            return self.sandbox(arguments.name)
        if command == "run":
            return self.run_command(arguments.name, arguments.shell_command, arguments.timeout)
        if command == "verdicts":
            return self.apply_verdicts(arguments.file, arguments.by)
        if command == "coverage":
            return self.coverage()
        if command == "cycle":
            return self.next_cycle()
        if command == "status":
            return self.status()
        if command == "report":
            return self.report()
        if command == "triage":
            return self.triage(arguments.finding, arguments.status, arguments.note)
        return self.clean()

    def init(self, target):
        """Records the commit under review and builds the inventory of the target."""
        if self.ledger.has_review():
            raise ReviewError(f"Review {self.review_id} already exists. Use status.")

        target_path = normalize_target(self.root, target)
        changed = self.git.changed_paths(target_path)
        if changed:
            raise ReviewError("The target has uncommitted changes. A review covers commits only: " + ", ".join(changed[:10]))

        base_commit = self.git.run("rev-parse", "HEAD")
        inventory = Inventory(self.git, base_commit, target_path).build()
        if not inventory["files"]:
            raise ReviewError(f"No tracked files under {target_path}.")

        ensure_exclude_line(self.git)
        self.git.run("update-ref", f"{REF_PREFIX}/{self.review_id}", base_commit)
        state = {
            "schema_version": SCHEMA_VERSION,
            "review_id": self.review_id,
            "target": target_path,
            "base_commit": base_commit,
            "created": now_text(),
            "approvals": {
                "invariants": {"state": APPROVAL_PENDING, "hash": ""},
                "execution": {"state": APPROVAL_PENDING, "hash": ""},
            },
            "cycle": 1,
            "next_finding": 1,
            "findings": [],
            "runs": [],
            "sandboxes": [],
            "merge_checked_at": 0,
            "coverage_checked_at": -1,
        }
        self.ledger.save_inventory(inventory)
        self.ledger.save_state(state)
        return {
            "ok": True,
            "base_commit": base_commit,
            "files": len(inventory["files"]),
            "symbols": len(inventory["symbols"]),
            "inventory": str(self.ledger.inventory_path),
            "next": self.next_actions(state),
        }

    def check_invariants(self):
        """Validates invariants.json, written by the lead from the target's documented guarantees."""
        state = self.ledger.load_state()
        problems = find_invariant_problems(self.ledger.load_invariants())
        return {"ok": len(problems) == 0, "problems": problems, "next": self.next_actions(state)}

    def approve(self, what, is_declined):
        """Records the user's answer on the invariants or on running the target's code.

        The invariants approval is tied to the file's content, so editing the
        invariants afterwards sends them back to pending.
        """
        state = self.ledger.load_state()
        approval = state["approvals"][what]
        if what == "invariants":
            if is_declined:
                raise ReviewError("Invariants are revised, not declined. Edit invariants.json and ask again.")
            problems = find_invariant_problems(self.ledger.load_invariants())
            if problems:
                raise ReviewError("invariants.json has problems: " + "; ".join(problems))
            approval["hash"] = file_hash(self.ledger.invariants_path)

        approval["state"] = APPROVAL_APPROVED
        if is_declined:
            approval["state"] = APPROVAL_DECLINED
        approval["at"] = now_text()
        self.ledger.save_state(state)
        return {"ok": True, "approval": what, "state": approval["state"], "next": self.next_actions(state)}

    def export(self):
        """Writes the packet a second model reviews from, so its findings can be added back."""
        state = self.ledger.load_state()
        self.require_invariants_approved(state)
        inventory = self.ledger.load_inventory()
        packet = PACKET_TEMPLATE.format(
            review_id=self.review_id,
            remote=self.git.remote_url(),
            commit=state["base_commit"],
            target=state["target"],
            file_table=render_file_table(inventory),
            invariant_table=render_invariant_table(self.ledger.load_invariants()),
            brief=read_role_brief(SEAT_EXTERNAL),
            schema=json.dumps({"covered": ["path", "path::Name"], "invariants_checked": ["I1"], "findings": [FINDING_EXAMPLE]}, indent=2),
            short_fields=", ".join(["title", "severity", "locations", "evidence_class"] + TEXT_FIELDS[1:]),
            severities=", ".join(SEVERITIES),
            evidence=", ".join(DISCOVERY_EVIDENCE),
        )
        self.ledger.packet_path.write_text(packet)
        return {"ok": True, "packet": str(self.ledger.packet_path), "next": [f"give the packet to the second model, save its JSON reply, then: add {self.review_id} <file> --seat external --model <name>"]}

    def add(self, file_name, seat, model):
        """Validates a seat's findings file and adds its findings, all or nothing."""
        state = self.ledger.load_state()
        self.require_invariants_approved(state)
        submission = read_json(pathlib.Path(file_name))
        validator = FindingValidator(self.git, state, self.ledger.load_invariants())
        problems = validator.find_submission_problems(submission)
        if problems:
            return {"ok": False, "problems": problems}

        added = []
        for finding in submission["findings"]:
            record = build_finding_record(state, finding, seat, model)
            state["findings"].append(record)
            added.append(record["id"])

        state.setdefault("coverage", []).append({"seat": seat, "model": model, "covered": submission.get("covered", []), "invariants_checked": submission.get("invariants_checked", []), "cycle": state["cycle"]})
        self.ledger.save_state(state)
        return {"ok": True, "added": added, "next": self.next_actions(state)}

    def merge(self):
        """Suggests groups of findings that look like the same defect. The lead decides with dedupe."""
        state = self.ledger.load_state()
        groups = find_duplicate_groups(active_findings(state))
        state["merge_checked_at"] = len(state["findings"])
        self.ledger.save_state(state)

        suggestions = []
        for group in groups:
            members = []
            for finding in group:
                members.append({"id": finding["id"], "title": finding["title"], "severity": finding["severity"], "sources": source_labels(finding)})
            suggestions.append(members)
        return {"ok": True, "groups": suggestions, "next": self.next_actions(state)}

    def dedupe(self, keep_id, drop_ids):
        """Folds duplicate findings into one, keeping every source and the most severe rating."""
        state = self.ledger.load_state()
        keep = find_active_finding(state, keep_id)
        drops = []
        for drop_id in drop_ids:
            if drop_id == keep_id:
                raise ReviewError(f"{keep_id} cannot be a duplicate of itself.")
            drops.append(find_active_finding(state, drop_id))

        group = [keep] + drops
        keep["severity"] = most_severe(group)
        keep["evidence_class"] = combined_evidence(group)
        for drop in drops:
            add_unique(keep["sources"], drop["sources"])
            add_unique(keep["locations"], drop["locations"])
            keep["history"].extend(drop["history"])
            drop["status"] = STATUS_DUPLICATE
            drop["duplicate_of"] = keep_id

        self.ledger.save_state(state)
        return {"ok": True, "kept": keep_id, "severity": keep["severity"], "evidence_class": keep["evidence_class"], "next": self.next_actions(state)}

    def sandbox(self, name):
        """Creates a throwaway clone of the repository at the reviewed commit."""
        state = self.ledger.load_state()
        self.require_execution_approved(state)
        if not ID_PATTERN.match(name):
            raise ReviewError(f"Sandbox name '{name}' is invalid. Use lowercase letters, digits and hyphens.")

        path = self.sandbox_path(name)
        if path.exists():
            raise ReviewError(f"Sandbox {name} exists at {path}. Use another name; fixtures never share a sandbox.")

        path.parent.mkdir(parents=True, exist_ok=True)
        self.git.run("clone", "--quiet", "--no-checkout", str(self.root), str(path))
        sandbox_git = Git(path)
        sandbox_git.run("fetch", "--quiet", str(self.root), f"{REF_PREFIX}/{self.review_id}")
        sandbox_git.run("checkout", "--quiet", "--detach", state["base_commit"])
        sandbox_git.run("remote", "remove", "origin")

        state["sandboxes"].append(name)
        self.ledger.save_state(state)
        return {"ok": True, "sandbox": name, "path": str(path), "commit": state["base_commit"]}

    def run_command(self, name, command, timeout):
        """Runs a fixture command inside a sandbox, kills everything it started, and records the result."""
        state = self.ledger.load_state()
        self.require_execution_approved(state)
        if name not in state["sandboxes"]:
            raise ReviewError(f"No sandbox '{name}'. Create it with: sandbox {self.review_id} {name}")
        if timeout < 1:
            raise ReviewError("--timeout must be at least 1 second.")

        path = self.sandbox_path(name)
        run_id = f"{name}-{count_runs(state, name) + 1}"
        log_path = self.ledger.log_path(run_id)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        outcome = run_in_process_group(command, path, log_path, timeout)

        record = {
            "id": run_id,
            "sandbox": name,
            "command": command,
            "commit_before": state["base_commit"],
            "head_after": Git(path).head_or_empty(),
            "exit_code": outcome["exit_code"],
            "timed_out": outcome["timed_out"],
            "log": str(log_path),
            "at": now_text(),
        }
        state["runs"].append(record)
        self.ledger.save_state(state)
        return {"ok": True, "run": run_id, "exit_code": outcome["exit_code"], "timed_out": outcome["timed_out"], "log": str(log_path), "tail": read_tail(log_path)}

    def apply_verdicts(self, file_name, seat):
        """Applies a challenge or verification seat's verdicts, all or nothing, under the evidence rules."""
        state = self.ledger.load_state()
        verdicts = read_json(pathlib.Path(file_name))
        problems = VerdictValidator(self.git, state, seat).find_problems(verdicts)
        if problems:
            return {"ok": False, "problems": problems}

        applied = []
        for verdict in verdicts:
            finding = find_active_finding(state, verdict["finding"])
            entry = {
                "by": seat,
                "evidence_class": verdict["evidence_class"],
                "runs": verdict.get("runs", []),
                "code_path": verdict.get("code_path", ""),
                "note": verdict["note"],
                "at": now_text(),
            }
            if verdict.get("severity", ""):
                entry["severity_from"] = finding["severity"]
                finding["severity"] = verdict["severity"]
            finding["evidence_class"] = resolve_evidence(finding["evidence_class"], verdict["evidence_class"])
            finding["history"].append(entry)
            applied.append({"finding": finding["id"], "evidence_class": finding["evidence_class"], "severity": finding["severity"]})

        self.ledger.save_state(state)
        return {"ok": True, "applied": applied, "next": self.next_actions(state)}

    def coverage(self):
        """Compares what the seats covered against the inventory and the invariants."""
        state = self.ledger.load_state()
        result = CoverageAudit(state, self.ledger.load_inventory(), self.ledger.load_invariants()).audit()
        state["coverage_checked_at"] = len(state["findings"])
        self.ledger.save_state(state)
        result["ok"] = True
        result["cycle"] = state["cycle"]
        result["next"] = self.next_actions(state)
        return result

    def next_cycle(self):
        """Starts a targeted discovery cycle, up to the cap."""
        state = self.ledger.load_state()
        if state["cycle"] >= MAX_CYCLES:
            raise ReviewError(f"This review has used all {MAX_CYCLES} cycles. Report the remaining gaps as limitations.")
        state["cycle"] += 1
        self.ledger.save_state(state)
        return {"ok": True, "cycle": state["cycle"], "next": self.next_actions(state)}

    def status(self):
        """Reports where the review stands and what the lead should do next."""
        state = self.ledger.load_state()
        return {
            "ok": True,
            "approvals": approval_states(state),
            "cycle": state["cycle"],
            "findings": tally_findings(active_findings(state)),
            "runs": len(state["runs"]),
            "next": self.next_actions(state),
        }

    def report(self):
        """Checks the completion rules, then writes report.md and findings.json."""
        state = self.ledger.load_state()
        summary = self.ledger.load_summary()
        problems = find_report_problems(state, summary)
        if problems:
            return {"ok": False, "problems": problems}

        invariants = self.ledger.load_invariants()
        audit = CoverageAudit(state, self.ledger.load_inventory(), invariants).audit()
        writer = ReportWriter(state, invariants, audit)
        self.ledger.report_path.write_text(summary.rstrip() + "\n\n" + writer.render())
        self.ledger.findings_path.write_text(json.dumps(writer.findings_export(), indent=2) + "\n")
        return {
            "ok": True,
            "report": str(self.ledger.report_path),
            "findings": str(self.ledger.findings_path),
            "tally": tally_findings(active_findings(state)),
        }

    def triage(self, finding_id, status, note):
        """Records what happened to a finding after the review: fixed, by design, won't fix or open."""
        state = self.ledger.load_state()
        finding = find_active_finding(state, finding_id)
        if not note.strip():
            raise ReviewError("--note needs a reason.")
        finding["status"] = status
        finding["history"].append({"by": "triage", "status": status, "note": note, "at": now_text()})
        self.ledger.save_state(state)
        return {"ok": True, "finding": finding_id, "status": status}

    def clean(self):
        """Removes this review's sandboxes. The ledger and logs stay."""
        state = self.ledger.load_state()
        removed = False
        if self.sandbox_root.exists():
            shutil.rmtree(self.sandbox_root)
            removed = True
        state["sandboxes"] = []
        self.ledger.save_state(state)
        return {"ok": True, "removed": removed, "path": str(self.sandbox_root)}

    def require_invariants_approved(self, state):
        """Stops until the user has approved the current invariants."""
        if invariants_state(state, self.ledger) != APPROVAL_APPROVED:
            raise ReviewError(f"The invariants are not approved. Show them to the user, then: approve {self.review_id} invariants")

    def require_execution_approved(self, state):
        """Stops until the user has approved running the target's code in sandboxes."""
        execution = state["approvals"]["execution"]["state"]
        if execution == APPROVAL_DECLINED:
            raise ReviewError("The user declined execution. This review is static only; record findings as CONFIRMED_STATIC or DESIGN_RISK.")
        if execution != APPROVAL_APPROVED:
            raise ReviewError(f"Execution is not approved. Ask the user once, then: approve {self.review_id} execution")

    def sandbox_path(self, name):
        """Returns where a named sandbox lives."""
        return self.sandbox_root / name

    def next_actions(self, state):
        """Works out the next step for the lead from the ledger alone."""
        review_id = self.review_id
        if not self.ledger.invariants_path.exists():
            return [f"write {self.ledger.relative(self.ledger.invariants_path)} from the target's documented guarantees, then: invariants {review_id}"]
        if invariants_state(state, self.ledger) != APPROVAL_APPROVED:
            return [f"show the invariants to the user; after a yes: approve {review_id} invariants"]
        if state["approvals"]["execution"]["state"] == APPROVAL_PENDING:
            return [f"ask the user once whether fixtures may run the target's code in throwaway clones; then: approve {review_id} execution (add --declined for a static review)"]

        findings = active_findings(state)
        if not findings:
            return [f"export {review_id} for the second model, spawn the discovery seats, then: add {review_id} <file> --seat <seat> for each"]
        if len(state["findings"]) > state["merge_checked_at"]:
            return [f"merge {review_id}, then dedupe the groups that are one defect"]

        unchallenged = list_unchallenged(findings)
        if unchallenged:
            return [f"spawn failure-injection and defense on {', '.join(unchallenged)}; apply each reply with: verdicts {review_id} <file> --by <seat>"]

        is_execution_approved = state["approvals"]["execution"]["state"] == APPROVAL_APPROVED
        if is_execution_approved:
            unverified = list_unverified(findings)
            if unverified:
                return [f"spawn the fact-checker on {', '.join(unverified)}, then: verdicts {review_id} <file> --by fact-checker"]

        if state["coverage_checked_at"] < len(state["findings"]):
            return [f"coverage {review_id}"]
        if not self.ledger.summary_path.exists():
            return [f"write {self.ledger.relative(self.ledger.summary_path)} starting with '{RECOMMENDATION_PREFIX} <one of: {'; '.join(RECOMMENDATIONS)}>', then: report {review_id}"]
        return [f"report {review_id}"]



class Ledger:
    """The review's files under .review/<review-id>/. Seats write their inputs; this script writes the rest."""

    def __init__(self, root, review_id):
        self.root = root
        self.directory = root / REVIEW_DIRECTORY / review_id
        self.state_path = self.directory / "review.json"
        self.inventory_path = self.directory / "inventory.json"
        self.invariants_path = self.directory / "invariants.json"
        self.summary_path = self.directory / "summary.md"
        self.packet_path = self.directory / "packet.md"
        self.report_path = self.directory / "report.md"
        self.findings_path = self.directory / "findings.json"

    def has_review(self):
        """Returns whether the review has been started."""
        return self.state_path.exists()

    def load_state(self):
        """Reads review.json, the source of truth for a started review."""
        if not self.state_path.exists():
            raise ReviewError(f"{self.relative(self.state_path)} does not exist. Run init first.")
        state = read_json(self.state_path)
        if state.get("schema_version", None) != SCHEMA_VERSION:
            raise ReviewError(f"review.json is schema version {state.get('schema_version', None)}. This script reads version {SCHEMA_VERSION}.")
        return state

    def save_state(self, state):
        """Writes review.json through a temporary file, so a crash never leaves it half written."""
        self.directory.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, indent=2) + "\n")
        os.replace(temporary, self.state_path)

    def save_inventory(self, inventory):
        """Writes inventory.json."""
        self.directory.mkdir(parents=True, exist_ok=True)
        self.inventory_path.write_text(json.dumps(inventory, indent=2) + "\n")

    def load_inventory(self):
        """Reads inventory.json."""
        return read_json(self.inventory_path)

    def load_invariants(self):
        """Reads invariants.json, written by the lead."""
        if not self.invariants_path.exists():
            raise ReviewError(f"Write {self.relative(self.invariants_path)} first: a list of {{id, statement, source}}.")
        return read_json(self.invariants_path)

    def load_summary(self):
        """Reads summary.md, written by the lead, or returns an empty string."""
        if not self.summary_path.exists():
            return ""
        return self.summary_path.read_text()

    def log_path(self, run_id):
        """Returns the log path for a run."""
        return self.directory / "logs" / f"{run_id}.log"

    def relative(self, path):
        """Returns a path relative to the repository root, for messages."""
        return str(path.relative_to(self.root))



class Git:
    """The git commands this script needs, run in one working directory."""

    def __init__(self, directory):
        self.directory = directory

    def run(self, *arguments):
        """Runs a git command and returns its output, or raises with git's own message."""
        completed = self.execute(arguments)
        if completed.returncode != 0:
            raise ReviewError(f"git {' '.join(arguments)} failed: {completed.stderr.strip() or completed.stdout.strip()}")
        return completed.stdout.strip()

    def succeeds(self, *arguments):
        """Runs a git command and returns whether it exited cleanly."""
        return self.execute(arguments).returncode == 0

    def execute(self, arguments):
        """Runs git with captured output and unquoted paths."""
        return subprocess.run(["git", "-C", str(self.directory), "-c", "core.quotePath=false", *arguments], capture_output=True, text=True)

    def changed_paths(self, target):
        """Lists uncommitted changes under a path, untracked files included and review ledgers excluded."""
        completed = self.execute(["status", "--porcelain", "--untracked-files=all", "--", target, f":(exclude){REVIEW_DIRECTORY}"])
        paths = []
        for line in completed.stdout.splitlines():
            if len(line) > 3:
                paths.append(line[3:])
        return paths

    def read_blob(self, commit, path):
        """Returns a file's text at a commit, with undecodable bytes replaced."""
        completed = subprocess.run(["git", "-C", str(self.directory), "show", f"{commit}:{path}"], capture_output=True)
        if completed.returncode != 0:
            raise ReviewError(f"{path} does not exist at {commit[:12]}.")
        return completed.stdout.decode("utf-8", errors="replace")

    def has_blob(self, commit, path):
        """Returns whether a file exists at a commit."""
        return self.succeeds("cat-file", "-e", f"{commit}:{path}")

    def remote_url(self):
        """Returns the origin URL, or a note that there is none."""
        completed = self.execute(["remote", "get-url", "origin"])
        if completed.returncode != 0:
            return "(no remote; the files must be attached)"
        return completed.stdout.strip()

    def head_or_empty(self):
        """Returns HEAD's commit, or an empty string if there is none."""
        completed = self.execute(["rev-parse", "HEAD"])
        if completed.returncode != 0:
            return ""
        return completed.stdout.strip()



def run_in_process_group(command, directory, log_path, timeout):
    """Runs a shell command in its own process group and kills the whole group afterwards.

    Killing only the shell on timeout leaves its children running, and a
    child started in the background outlives a shell that exits normally.
    The group is killed in both cases, so a fixture leaves nothing behind.
    """
    environment = dict(os.environ)
    environment["REVIEW_SANDBOX"] = str(directory)
    has_timed_out = False
    with open(log_path, "w") as log_file:
        process = subprocess.Popen(command, shell=True, cwd=directory, env=environment, stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            has_timed_out = True
        kill_process_group(process)

    exit_code = process.returncode
    if has_timed_out:
        with open(log_path, "a") as log_file:
            log_file.write(f"\n[review] timed out after {timeout} seconds; the process group was killed\n")
    return {"exit_code": exit_code, "timed_out": has_timed_out}



def kill_process_group(process):
    """Kills every process in the command's group, ignoring a group that is already gone.

    Windows has no process groups here, so only the shell is killed there.
    """
    if not hasattr(os, "killpg"):
        process.kill()
        process.wait()
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        pass
    process.wait()



def find_repository_root(start_directory):
    """Returns the root of the git repository that contains a directory."""
    completed = subprocess.run(["git", "-C", str(start_directory), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if completed.returncode != 0:
        raise ReviewError(f"{start_directory} is not inside a git repository.")
    return pathlib.Path(completed.stdout.strip())



def normalize_target(root, target):
    """Returns the target as a path relative to the repository root, checking that it exists."""
    absolute = (pathlib.Path.cwd() / target).resolve()
    if not absolute.exists():
        raise ReviewError(f"Target {target} does not exist.")
    try:
        relative = absolute.relative_to(root.resolve())
    except ValueError as error:
        raise ReviewError(f"Target {target} is outside the repository.") from error
    text = str(relative)
    if text == "":
        return "."
    return text



def ensure_exclude_line(git):
    """Keeps review ledgers out of git status without editing the repository's .gitignore."""
    common_directory = pathlib.Path(git.run("rev-parse", "--path-format=absolute", "--git-common-dir"))
    exclude_path = common_directory / "info" / "exclude"
    exclude_path.parent.mkdir(parents=True, exist_ok=True)
    existing = ""
    if exclude_path.exists():
        existing = exclude_path.read_text()
    if EXCLUDE_LINE in existing.splitlines():
        return
    with open(exclude_path, "a") as exclude_file:
        if existing and not existing.endswith("\n"):
            exclude_file.write("\n")
        exclude_file.write(EXCLUDE_LINE + "\n")



if __name__ == "__main__":
    main()
