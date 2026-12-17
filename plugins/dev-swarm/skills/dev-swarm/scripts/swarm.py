#!/usr/bin/env python3
"""Deterministic orchestrator for the dev-swarm skill.

The lead session makes the judgment calls: routing, planning, worker context,
review and judging. This script does every step that has one right answer:
plan validation, branches and worktrees, gates, integration, resume and the
ledger. Standard library only, Python 3.9 or later.

Run from the repository root:

    python3 swarm.py <command> <run-id> [arguments]

Every command prints one JSON object. Exit code 0 means the step passed,
1 means the step ran and failed (a gate or a suite), 2 means it could not run.
"""

import argparse
import datetime
import fnmatch
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:
    fcntl = None
    import msvcrt

SCHEMA_VERSION = 2
SWARM_DIRECTORY = ".swarm"
WORKTREE_DIRECTORY = "worktrees"
INTEGRATION_NAME = "integration"
TRIAL_NAME = "trial"
RESERVED_TASK_IDS = [INTEGRATION_NAME, TRIAL_NAME]
READ_ONLY_COMMANDS = ["validate", "status"]
UNSTARTED_COMMANDS = ["start"]
LOCK_RETRY_SECONDS = 0.2
WILDCARD_CHARACTERS = "*?["
EXCLUDE_LINES = [".swarm/worktrees/", ".swarm/*/logs/"]
HARD_MAX_CONCURRENT = 5
TAIL_LINE_COUNT = 30
EXIT_FAILED = 1
EXIT_ERROR = 2

DEFAULT_LIMITS = {
    "max_concurrent": 3,
    "max_attempts": 3,
    "max_review_rounds": 2,
    "max_integration_rejections": 2,
    "max_waves": 4,
    "command_timeout_seconds": 1800,
}

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_GATE_FAILED = "gate_failed"
STATUS_REVIEW = "review"
STATUS_APPROVED = "approved"
STATUS_CHANGES_REQUESTED = "changes_requested"
STATUS_INTEGRATED = "integrated"
STATUS_FAILED = "failed"
FINISHED_STATUSES = [STATUS_INTEGRATED, STATUS_FAILED]

VERDICT_APPROVE = "approve"
VERDICT_CHANGES = "changes_requested"

LIMIT_ATTEMPTS = "attempt"
LIMIT_REVIEWS = "review"
LIMIT_INTEGRATION = "integration"
RUN_KEYS = ["status", "base_ref", "commands", "limits", "tested_trees", "tasks"]

BRIEF_TEMPLATE = """# Task {id}: {title}

You are a worker on swarm run {run_id}.

Work only inside this git worktree: {worktree}
Branch (already checked out there): {branch}

Goal: {goal}

You may change only: {owns}
{reads_line}
If the task needs any other file changed, stop and report "blocked" with the reason.

Read {worktree}/.swarm/{run_id}/spec.md first. Decisions in it are final.

{context}

Done means: `{check}` passes when run from the worktree, and every change is
committed on {branch}. Uncommitted work is not delivered and fails the gate.
Do not run the full test suite. The lead runs it once at integration.
If the same approach fails twice, write down why and try one different approach, then report.

Finish with this report:
status: done | blocked | failed
files changed: <list>
decisions made: <any choice the brief did not dictate, with the reason>
check output: <last 30 lines>
"""


def main():
    """Parses the command line, runs one command and prints its JSON result."""
    arguments = build_parser().parse_args()
    try:
        run = SwarmRun(pathlib.Path.cwd(), arguments.run_id)
        result = run.dispatch_locked(arguments)
    except SwarmError as error:
        print_json({"ok": False, "error": str(error)})
        sys.exit(EXIT_ERROR)
    except Exception as error:
        print_json({"ok": False, "error": f"Unexpected {type(error).__name__}: {error}. The ledger may be damaged; run status, and stop and ask if it fails."})
        sys.exit(EXIT_ERROR)

    print_json(result)
    if not result["ok"]:
        sys.exit(EXIT_FAILED)


def build_parser():
    """Builds the argument parser with one subcommand per step of a run."""
    parser = argparse.ArgumentParser(description="Deterministic steps of a dev-swarm run.")
    commands = parser.add_subparsers(dest="command", required=True)

    for name in ["validate", "start", "replan", "fanout", "integrate", "resume", "status"]:
        commands.add_parser(name).add_argument("run_id")

    gate = commands.add_parser("gate")
    gate.add_argument("run_id")
    gate.add_argument("task_id")

    review = commands.add_parser("review")
    review.add_argument("run_id")
    review.add_argument("task_id")
    review.add_argument("verdict", choices=[VERDICT_APPROVE, VERDICT_CHANGES])
    review.add_argument("--needs-human", default="")
    review.add_argument("--findings", default="")

    note = commands.add_parser("note")
    note.add_argument("run_id")
    note.add_argument("text")

    close = commands.add_parser("close")
    close.add_argument("run_id")
    close.add_argument("outcome", choices=["done", "stopped", "handoff"])

    return parser


def print_json(payload):
    """Prints a result object as one line of JSON, to keep the lead's context small."""
    print(json.dumps(payload))


class SwarmError(Exception):
    """A step could not run. The message says what to fix."""


class SwarmRun:
    """One swarm run: its ledger, its branches and the commands that move it forward."""

    def __init__(self, start_directory, run_id):
        self.run_id = run_id
        self.root = find_repository_root(start_directory)
        self.git = Git(self.root)
        self.ledger = Ledger(self.root, run_id)
        self.integration_branch = f"swarm/{run_id}/{INTEGRATION_NAME}"
        self.trial_branch = f"swarm/{run_id}/{TRIAL_NAME}"

    def dispatch_locked(self, arguments):
        """Runs a command, holding the run lock for every command that writes the ledger.

        Two commands started at once (two gates, say) would each load run.json,
        change one task and write the whole file back, and the second write
        would erase the first. The lock makes them take turns.
        """
        if arguments.command in READ_ONLY_COMMANDS:
            return self.dispatch(arguments)
        with RunLock(self.ledger):
            if arguments.command not in UNSTARTED_COMMANDS:
                self.require_open_run()
            return self.dispatch(arguments)

    def require_open_run(self):
        """Stops every command that changes a run once the run has been closed."""
        run = self.ledger.load_run()
        if run["status"] != "running":
            raise SwarmError(f"Run {self.run_id} is closed ({run['status']}). Start a new run id for more work.")

    def dispatch(self, arguments):
        """Runs the command named on the command line and returns its result."""
        command = arguments.command
        if command == "validate":
            return self.validate()
        if command == "start":
            return self.start()
        if command == "replan":
            return self.replan()
        if command == "fanout":
            return self.fanout()
        if command == "gate":
            return self.gate(arguments.task_id)
        if command == "review":
            return self.review(arguments.task_id, arguments.verdict, arguments.needs_human, arguments.findings)
        if command == "integrate":
            return self.integrate()
        if command == "resume":
            return self.resume()
        if command == "status":
            return self.status()
        if command == "note":
            return self.note(arguments.text)
        return self.close(arguments.outcome)

    def validate(self):
        """Checks plan.json without touching the repository."""
        plan = self.ledger.load_plan()
        problems = PlanValidator(plan, self.run_id, self.git).find_problems()
        return {"ok": len(problems) == 0, "problems": problems, "waves": group_ids_by_wave(plan.get("tasks", []))}

    def start(self):
        """Runs preflight, creates the integration branch and commits the ledger."""
        if self.ledger.has_run():
            raise SwarmError(f"Run {self.run_id} already started. Use status or resume.")

        plan = self.ledger.load_plan()
        problems = PlanValidator(plan, self.run_id, self.git).find_problems()
        if problems:
            raise SwarmError("Plan is invalid: " + "; ".join(problems))
        if not self.ledger.spec_path.exists():
            raise SwarmError(f"Write {self.ledger.relative(self.ledger.spec_path)} before starting.")

        self.require_clean_checkout()
        run = self.build_run(plan)
        self.require_stable_baseline(run)

        ensure_exclude_lines(self.git)
        self.git.run("checkout", "-b", self.integration_branch)
        run["tested_trees"].append(self.code_tree_id())
        self.ledger.save_run(run)
        self.ledger.log(f"started on {self.integration_branch} from {run['base_commit'][:12]}")
        self.commit_ledger("start run")
        return {"ok": True, "integration_branch": self.integration_branch, "next": self.next_actions(run)}

    def replan(self):
        """Replaces the tasks nobody has started with the ones in an edited plan.json.

        The new tasks are validated together with the started tasks that stay,
        so a new task can never share a file with work already under way.
        """
        run = self.ledger.load_run()
        plan = self.ledger.load_plan()

        kept_tasks = []
        for task in run["tasks"]:
            if task["status"] != STATUS_PENDING:
                kept_tasks.append(task)
        kept_ids = collect_ids(kept_tasks)

        new_planned = []
        for planned in plan.get("tasks", []):
            if planned.get("id", "") not in kept_ids:
                new_planned.append(planned)

        combined_plan = dict(plan)
        combined_plan["tasks"] = kept_tasks + new_planned
        problems = PlanValidator(combined_plan, self.run_id, self.git).find_problems()
        if problems:
            raise SwarmError("Plan is invalid: " + "; ".join(problems))

        new_tasks = []
        for planned in new_planned:
            new_tasks.append(self.build_task(planned))

        run["tasks"] = kept_tasks + new_tasks
        self.ledger.log(f"replanned: kept {len(kept_tasks)} started tasks, {len(new_tasks)} pending")
        self.ledger.save_run(run)
        return {"ok": True, "kept": kept_ids, "pending": collect_ids(new_tasks), "next": self.next_actions(run)}

    def fanout(self):
        """Opens a worktree and writes a brief for every task that is ready to work on."""
        run = self.ledger.load_run()
        self.require_on_integration_branch()
        self.commit_ledger("update ledger before fan out")

        opened = []
        for task in self.tasks_ready_to_open(run):
            worktree = self.ensure_worktree(run, task)
            brief_path = self.write_brief(run, task, worktree)
            task["status"] = STATUS_RUNNING
            opened.append({"task": task["id"], "worktree": str(worktree), "brief": str(brief_path)})
            self.ledger.log(f"{task['id']} opened in {self.ledger.relative(worktree)}")

        if not opened:
            raise SwarmError("No task is ready to open. Run status to see what is next.")

        self.ledger.save_run(run)
        return {"ok": True, "opened": opened, "next": self.next_actions(run)}

    def gate(self, task_id):
        """Verifies one task at one pinned commit: committed, in scope, check passing and lint clean.

        The commit is read before anything runs and checked again afterwards.
        Only that exact commit is recorded as gated, and integration merges
        that commit and nothing else.
        """
        run = self.ledger.load_run()
        task = find_task(run, task_id)
        if task["status"] not in [STATUS_RUNNING, STATUS_GATE_FAILED]:
            raise SwarmError(f"{task_id} is {task['status']}. Only running or gate_failed tasks can be gated.")

        task["attempts"] += 1
        worktree = self.worktree_path(task_id)
        pinned_commit = ""
        failure = self.find_worktree_problem(task, worktree)
        if failure is None:
            pinned_commit = Git(worktree).run("rev-parse", "HEAD")
            failure = self.find_gate_failure(run, task, worktree, pinned_commit)
        warnings = self.find_main_checkout_leaks()

        if failure is None:
            task["status"] = STATUS_REVIEW
            task["gated_commit"] = pinned_commit
            self.ledger.log(f"{task_id} passed the gate on attempt {task['attempts']} at {pinned_commit[:12]}")
            self.ledger.save_run(run)
            return {"ok": True, "task": task_id, "gated_commit": pinned_commit, "warnings": warnings, "next": self.next_actions(run)}

        task["status"] = STATUS_GATE_FAILED
        if task["attempts"] >= run["limits"]["max_attempts"]:
            task["status"] = STATUS_FAILED
            task["limit_hit"] = LIMIT_ATTEMPTS
        self.ledger.log(f"{task_id} failed the gate on attempt {task['attempts']}: {failure['reason']}")
        self.ledger.save_run(run)
        return {"ok": False, "task": task_id, "status": task["status"], "failure": failure, "warnings": warnings}

    def review(self, task_id, verdict, needs_human, findings):
        """Records the reviewer's verdict for a gated task."""
        run = self.ledger.load_run()
        task = find_task(run, task_id)
        if task["status"] != STATUS_REVIEW:
            raise SwarmError(f"{task_id} is {task['status']}. Only tasks in review can receive a verdict.")

        earlier_flags = task["review"]["needs_human"]
        task["review"] = {"verdict": verdict, "needs_human": merge_flags(earlier_flags, needs_human), "findings": findings}
        task["status"] = STATUS_APPROVED
        if verdict == VERDICT_CHANGES:
            self.request_changes(run, task, findings)
        self.ledger.log(f"{task_id} review verdict: {verdict}")
        self.ledger.save_run(run)
        return {"ok": True, "task": task_id, "status": task["status"], "next": self.next_actions(run)}

    def request_changes(self, run, task, findings):
        """Sends a task back for rework, or fails it once it has used up its review rounds."""
        task["review_rounds"] = task.get("review_rounds", 0) + 1
        task["status"] = STATUS_CHANGES_REQUESTED
        task["rework_reason"] = findings
        if task["review_rounds"] >= run["limits"].get("max_review_rounds", DEFAULT_LIMITS["max_review_rounds"]):
            task["status"] = STATUS_FAILED
            task["limit_hit"] = LIMIT_REVIEWS

    def integrate(self):
        """Merges the approved tasks of the current wave and runs the suite once.

        Merges happen on a trial branch. The integration branch only ever moves
        forward to a commit whose suite passed, so an interrupted or failed
        integration leaves it exactly where it was. If the combined suite
        fails, each task is merged and tested alone, so the passing tasks land
        and the failing one is sent back.
        """
        run = self.ledger.load_run()
        self.require_on_integration_branch()
        self.require_clean_checkout()
        approved = self.approved_tasks_in_merge_order(run)
        if not approved:
            raise SwarmError("No approved task to integrate. Run status to see what is next.")

        self.ledger.save_run(run)
        self.commit_ledger("update ledger before integration")
        outcome = Integration(self, run).merge_tasks(approved)

        for line in outcome["log_lines"]:
            self.ledger.log(line)
        self.ledger.save_run(run)
        self.commit_ledger("record integration")
        return {
            "ok": len(outcome["rejected"]) == 0,
            "integrated": outcome["integrated"],
            "rejected": outcome["rejected"],
            "suite_runs": outcome["suite_runs"],
            "kept_worktrees": outcome["kept_worktrees"],
            "next": self.next_actions(run),
        }

    def resume(self):
        """Makes an interrupted run safe to continue without discarding any work."""
        run = self.ledger.load_run()
        was_integrating = self.recover_interrupted_integration()
        if self.git.current_branch() != self.integration_branch:
            self.require_clean_checkout()
            self.git.run("checkout", self.integration_branch)

        recovered = []
        for task in run["tasks"]:
            if task["status"] in FINISHED_STATUSES or task["status"] == STATUS_PENDING:
                continue
            recovered.append(self.recover_task(run, task))

        self.ledger.log("resumed")
        self.ledger.save_run(run)
        return {"ok": True, "integration_was_interrupted": was_integrating, "recovered": recovered, "next": self.next_actions(run)}

    def recover_interrupted_integration(self):
        """Returns the main checkout to the integration branch after an integration died part way.

        Nothing is lost by this: the ledger was committed before the trial
        branch was created, the task branches are untouched, and the
        integration branch never received the untested merges.
        """
        is_on_trial = self.git.current_branch() == self.trial_branch
        if not is_on_trial and not self.git.has_branch(self.trial_branch):
            return False

        if is_on_trial:
            if self.git.is_merging():
                self.git.run("merge", "--abort")
            self.git.run("reset", "--hard")
            self.git.run("checkout", self.integration_branch)
        self.git.run("branch", "-D", self.trial_branch)
        return True

    def status(self):
        """Reports where the run stands and what the lead should do next."""
        run = self.ledger.load_run()
        tasks = []
        for task in run["tasks"]:
            tasks.append({"id": task["id"], "wave": task["wave"], "status": task["status"], "attempts": task["attempts"]})
        return {"ok": True, "run_status": run["status"], "tasks": tasks, "next": self.next_actions(run)}

    def note(self, text):
        """Appends a line from the lead to progress.md."""
        self.ledger.load_run()
        self.ledger.log(text)
        return {"ok": True}

    def close(self, outcome):
        """Ends the run: removes clean worktrees and commits the final ledger.

        A run can only close as done when every task was integrated. Before
        anything changes, the repository itself is checked against the ledger.
        """
        run = self.ledger.load_run()
        not_integrated = list_not_integrated(run)
        if outcome == "done" and not_integrated:
            raise SwarmError(f"Cannot close as done. Not integrated: {', '.join(not_integrated)}. Finish them, or close as stopped.")
        if outcome != "handoff" and not self.ledger.report_path.exists():
            raise SwarmError(f"Write {self.ledger.relative(self.ledger.report_path)} before closing.")
        invariants = self.check_close_invariants(run)

        kept_worktrees = []
        for task in run["tasks"]:
            worktree = self.worktree_path(task["id"])
            if not worktree.exists():
                continue
            if Git(worktree).is_dirty():
                kept_worktrees.append(str(worktree))
                continue
            if not self.git.succeeds("worktree", "remove", str(worktree)):
                kept_worktrees.append(str(worktree))

        run["status"] = outcome
        self.ledger.log(f"closed as {outcome}")
        self.ledger.save_run(run)
        self.commit_ledger(f"close run as {outcome}")
        return {
            "ok": True,
            "pull_request": {"head": self.integration_branch, "base": run["base_ref"]},
            "not_integrated": not_integrated,
            "needs_human": list_needs_human(run),
            "kept_worktrees_with_uncommitted_work": kept_worktrees,
            "invariants": invariants,
        }

    def check_close_invariants(self, run):
        """Checks that the repository agrees with the ledger, and stops on the first disagreement.

        The ledger is what the lead reads, but the integration branch is what
        a person merges. Close only reports success when both say the same.
        """
        self.require_on_integration_branch()
        self.require_clean_checkout()

        missing = []
        for task in run["tasks"]:
            if task["status"] != STATUS_INTEGRATED:
                continue
            if not self.git.succeeds("merge-base", "--is-ancestor", task["gated_commit"], "HEAD"):
                missing.append(task["id"])
        if missing:
            raise SwarmError(f"The ledger says {', '.join(missing)} integrated, but their gated commits are not on {self.integration_branch}.")

        if self.code_tree_id() not in run["tested_trees"]:
            raise SwarmError(f"The suite has not passed on the final commit of {self.integration_branch}. Something changed the branch outside the swarm.")

        return {
            "on_integration_branch": True,
            "checkout_clean": True,
            "integrated_commits_on_branch": True,
            "suite_passed_on_final_commit": True,
        }

    def build_run(self, plan):
        """Creates the run.json content from a validated plan."""
        limits = dict(DEFAULT_LIMITS)
        limits.update(plan.get("limits", {}))

        tasks = []
        for planned in plan["tasks"]:
            tasks.append(self.build_task(planned))

        return {
            "schema_version": SCHEMA_VERSION,
            "run_id": self.run_id,
            "status": "running",
            "mode": plan.get("mode", "approve"),
            "base_ref": self.git.current_branch_or_commit(),
            "base_commit": self.git.run("rev-parse", "HEAD"),
            "integration_branch": self.integration_branch,
            "commands": plan["commands"],
            "limits": limits,
            "tested_trees": [],
            "tasks": tasks,
        }

    def build_task(self, planned):
        """Creates a pending ledger task from a planned task."""
        task = dict(planned)
        task.setdefault("reads", [])
        task.setdefault("depends_on", [])
        task.setdefault("context", "")
        task["status"] = STATUS_PENDING
        task["branch"] = f"swarm/{self.run_id}/{task['id']}"
        task["attempts"] = 0
        task["review_rounds"] = 0
        task["integration_rejections"] = 0
        task["limit_hit"] = ""
        task["gated_commit"] = ""
        task["rework_reason"] = ""
        task["review"] = {"verdict": "", "needs_human": "", "findings": ""}
        return task

    def require_stable_baseline(self, run):
        """Runs the build once and the tests twice, and refuses to start on a broken, red or flaky baseline.

        The baseline tree is recorded as tested, so it has to pass the same
        build and test that integration runs, not the tests alone.
        """
        build_command = run["commands"].get("build", "")
        if build_command:
            build = self.run_logged(run, build_command, self.root, "baseline-build")
            if not build["passed"]:
                raise SwarmError(f"Baseline build fails. Fix the build first. Log: {build['log']}")

        first = self.run_logged(run, run["commands"]["test"], self.root, "baseline-1")
        second = self.run_logged(run, run["commands"]["test"], self.root, "baseline-2")
        if first["passed"] and second["passed"]:
            return
        if first["passed"] != second["passed"]:
            raise SwarmError(f"Baseline is flaky: the two runs disagree. Fix or quarantine first. Logs: {first['log']}, {second['log']}")
        raise SwarmError(f"Baseline is red. Fix the tests first. Log: {first['log']}")

    def require_clean_checkout(self):
        """Stops when the main checkout has changes outside the swarm ledger."""
        changed = self.git.changed_paths_outside_swarm()
        if changed:
            raise SwarmError("Main checkout has uncommitted changes: " + ", ".join(changed[:10]))

    def require_on_integration_branch(self):
        """Stops when the main checkout is not on this run's integration branch."""
        current = self.git.current_branch()
        if current != self.integration_branch:
            raise SwarmError(f"Main checkout is on {current}. Check out {self.integration_branch} or run resume.")

    def tasks_ready_to_open(self, run):
        """Returns current-wave tasks that need a worker: new ones and ones sent back."""
        wave = current_wave(run)
        ready = []
        for task in run["tasks"]:
            if task["wave"] != wave:
                continue
            if task["status"] not in [STATUS_PENDING, STATUS_CHANGES_REQUESTED]:
                continue
            if not are_dependencies_integrated(run, task):
                continue
            ready.append(task)
        return ready

    def ensure_worktree(self, run, task):
        """Creates or reuses the task's worktree, always containing the integration tip."""
        worktree = self.worktree_path(task["id"])
        if not worktree.exists():
            self.add_worktree(run, task, worktree)

        task_git = Git(worktree)
        if task_git.is_dirty():
            raise SwarmError(f"{task['id']} has uncommitted work in {worktree}. Commit it or run resume first.")
        if not task_git.succeeds("merge", "--no-edit", self.integration_branch):
            if task_git.is_merging():
                task_git.run("merge", "--abort")
            raise SwarmError(f"{task['id']} conflicts with {self.integration_branch}. Replan this task.")
        return worktree

    def add_worktree(self, run, task, worktree):
        """Adds the worktree on the task's branch, creating the branch from integration if needed."""
        worktree.parent.mkdir(parents=True, exist_ok=True)
        self.git.run("worktree", "prune")
        if self.git.has_branch(task["branch"]):
            self.git.run("worktree", "add", str(worktree), task["branch"])
        else:
            self.git.run("worktree", "add", "-b", task["branch"], str(worktree), self.integration_branch)
        self.run_setup(run, task, worktree)

    def run_setup(self, run, task, worktree):
        """Runs the optional setup command in a new worktree (install dependencies, copy ignored files).

        If setup fails, the new worktree is removed so the next attempt creates
        it and runs setup again. A worktree this method was just handed holds
        no work yet, only a checkout of the branch, which stays.
        """
        setup_command = run["commands"].get("setup", "")
        if not setup_command:
            return
        setup = self.run_logged(run, setup_command, worktree, f"{task['id']}-setup")
        if setup["passed"]:
            return
        self.git.run("worktree", "remove", "--force", str(worktree))
        raise SwarmError(f"Setup failed for {task['id']}. Its new worktree was removed, so setup runs again next time. Log: {setup['log']}")

    def write_brief(self, run, task, worktree):
        """Renders the worker brief for a task and returns its path."""
        context = task["context"]
        if task["rework_reason"]:
            context += f"\n\nRework: this task was sent back. Fix this, keeping your earlier commits:\n{task['rework_reason']}"

        reads_line = "You may read anything needed to do the task."
        if task["reads"]:
            reads_line = f"Start by reading: {', '.join(task['reads'])}. You may read anything else you need."

        brief = BRIEF_TEMPLATE.format(
            id=task["id"],
            title=task["title"],
            run_id=run["run_id"],
            worktree=worktree,
            branch=task["branch"],
            goal=task["goal"],
            owns=", ".join(task["owns"]),
            reads_line=reads_line,
            context=context.strip(),
            check=task["check"],
        )
        brief_path = self.ledger.task_path(task["id"])
        brief_path.parent.mkdir(parents=True, exist_ok=True)
        brief_path.write_text(brief)
        return brief_path

    def find_worktree_problem(self, task, worktree):
        """Returns why a worktree cannot be gated, or None when it is ready."""
        if not worktree.exists():
            return {"reason": f"worktree {worktree} does not exist"}

        task_git = Git(worktree)
        current_branch = task_git.current_branch()
        if current_branch != task["branch"]:
            return {"reason": "worktree is not on the task branch", "expected": task["branch"], "found": current_branch}
        if task_git.is_dirty():
            return {"reason": "uncommitted changes in the worktree", "files": task_git.changed_paths()[:20]}
        return None

    def find_gate_failure(self, run, task, worktree, pinned_commit):
        """Returns the first reason the pinned commit fails its gate, or None when it passes."""
        commit_count = int(self.git.run("rev-list", "--count", f"{self.integration_branch}..{pinned_commit}"))
        if commit_count == 0:
            return {"reason": "no commits on the task branch"}

        changed = self.git.run("diff", "--name-only", "--no-renames", f"{self.integration_branch}...{pinned_commit}").splitlines()
        if not changed:
            return {"reason": "no file changes on the task branch"}

        ledger_changes = find_ledger_paths(changed)
        if ledger_changes:
            return {"reason": "changes to the swarm ledger, which only the lead writes", "files": ledger_changes[:20]}

        outside = find_paths_outside(changed, task["owns"])
        if outside:
            return {"reason": "changes outside the task's owned files", "files": outside[:20]}

        attempt = task["attempts"]
        check = self.run_logged(run, task["check"], worktree, f"{task['id']}-{attempt}-check")
        if not check["passed"]:
            return {"reason": "check failed", "log": check["log"], "tail": check["tail"]}

        lint_command = run["commands"].get("lint", "")
        if lint_command:
            lint = self.run_logged(run, lint_command, worktree, f"{task['id']}-{attempt}-lint")
            if not lint["passed"]:
                return {"reason": "lint failed", "log": lint["log"], "tail": lint["tail"]}

        rewritten = Git(worktree).changed_paths()
        if rewritten:
            return {"reason": "the check or lint changed files in the worktree, so the commit was not what passed; commit the result and gate again", "files": rewritten[:20]}

        return self.find_commit_drift(task, worktree, pinned_commit)

    def find_commit_drift(self, task, worktree, pinned_commit):
        """Fails the gate when the commit under test moved while the checks were running."""
        head_now = Git(worktree).run("rev-parse", "HEAD")
        branch_now = self.git.run("rev-parse", task["branch"])
        if head_now == pinned_commit and branch_now == pinned_commit:
            return None
        return {"reason": "the task branch changed while the gate was running; gate it again", "tested": pinned_commit, "now": branch_now}

    def find_main_checkout_leaks(self):
        """Lists changes a worker made in the main checkout instead of its worktree."""
        changed = self.git.changed_paths_outside_swarm()
        if not changed:
            return []
        return ["main checkout has changes outside .swarm/ (a worker wrote outside its worktree): " + ", ".join(changed[:10])]

    def approved_tasks_in_merge_order(self, run):
        """Returns approved current-wave tasks, dependencies first, then by id."""
        wave = current_wave(run)
        approved = []
        for task in run["tasks"]:
            if task["wave"] == wave and task["status"] == STATUS_APPROVED:
                approved.append(task)
        approved.sort(key=task_id_of)
        return approved

    def recover_task(self, run, task):
        """Keeps an interrupted task's work: snapshots uncommitted changes, restores a missing worktree."""
        worktree = self.worktree_path(task["id"])
        if not worktree.exists():
            self.add_worktree(run, task, worktree)
            return {"task": task["id"], "action": "worktree restored from its branch"}

        task_git = Git(worktree)
        if not task_git.is_dirty():
            return {"task": task["id"], "action": "nothing to recover"}

        task_git.run("add", "--all")
        task_git.run("commit", "-m", "swarm: work in progress snapshot before resume")
        return {"task": task["id"], "action": "uncommitted work saved as a snapshot commit"}

    def run_suite(self, run, label):
        """Runs build then test on the main checkout, skipping trees that already passed."""
        tree_id = self.code_tree_id()
        if tree_id in run["tested_trees"]:
            return {"passed": True, "log": "", "tail": "", "was_cached": True}

        build_command = run["commands"].get("build", "")
        if build_command:
            build = self.run_logged(run, build_command, self.root, f"{label}-build")
            if not build["passed"]:
                build["was_cached"] = False
                return build

        result = self.run_logged(run, run["commands"]["test"], self.root, f"{label}-test")
        result["was_cached"] = False
        if result["passed"]:
            run["tested_trees"].append(tree_id)
        return result

    def run_logged(self, run, command, directory, label):
        """Runs a shell command, writes its full output to a log and returns the tail."""
        timeout = run["limits"]["command_timeout_seconds"]
        environment = dict(os.environ)
        environment["SWARM_ROOT"] = str(self.root)
        log_path = self.ledger.log_path(label)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "w") as log_file:
            has_timed_out = False
            return_code = 1
            try:
                completed = subprocess.run(command, shell=True, cwd=directory, env=environment, stdout=log_file, stderr=subprocess.STDOUT, timeout=timeout)
                return_code = completed.returncode
            except subprocess.TimeoutExpired:
                has_timed_out = True

        tail = read_tail(log_path)
        if has_timed_out:
            tail += f"\n[swarm] timed out after {timeout} seconds"
        return {"passed": return_code == 0 and not has_timed_out, "log": str(log_path), "tail": tail}

    def code_tree_id(self):
        """Identifies the checked-out code, ignoring the ledger, so identical code is tested once."""
        kept_entries = []
        for entry in self.git.run("ls-tree", "HEAD").splitlines():
            name = entry.split("\t", 1)[1]
            if name == SWARM_DIRECTORY:
                continue
            kept_entries.append(entry)
        return hashlib.sha256("\n".join(kept_entries).encode()).hexdigest()

    def commit_ledger(self, message):
        """Commits the ledger files on the current branch when they have changed."""
        ledger_directory = self.ledger.relative(self.ledger.directory)
        self.git.run("add", "--", ledger_directory)
        if self.git.succeeds("diff", "--cached", "--quiet", "--", ledger_directory):
            return
        self.git.run("commit", "-m", f"swarm({self.run_id}): {message}", "--", ledger_directory)

    def worktree_path(self, task_id):
        """Returns where a task's worktree lives."""
        return self.root / SWARM_DIRECTORY / WORKTREE_DIRECTORY / self.run_id / task_id

    def next_actions(self, run):
        """Works out the next commands for the lead from the ledger alone."""
        if run["status"] != "running":
            return []
        wave = current_wave(run)
        if wave is None:
            not_integrated = list_not_integrated(run)
            if not_integrated:
                return [f"stop and ask, then write report.md and: close <run-id> stopped (not integrated: {', '.join(not_integrated)})"]
            return ["write report.md, then: close <run-id> done"]

        actions = []
        has_open_work = False
        has_approved = False
        for task in run["tasks"]:
            if task["wave"] != wave:
                continue
            status = task["status"]
            if status == STATUS_PENDING and not are_dependencies_integrated(run, task):
                actions.append(f"stop and ask: {task['id']} depends on a task that was not integrated")
                continue
            if status in [STATUS_PENDING, STATUS_CHANGES_REQUESTED]:
                add_once(actions, "fanout, then spawn one worker per opened task")
                has_open_work = True
            if status == STATUS_RUNNING:
                actions.append(f"when the worker reports: gate {task['id']}")
                has_open_work = True
            if status == STATUS_GATE_FAILED:
                actions.append(f"send the worker for {task['id']} back with the gate failure, then: gate {task['id']}")
                has_open_work = True
            if status == STATUS_REVIEW:
                add_once(actions, "spawn the reviewer for tasks in review, then: review <task> <verdict>")
                has_open_work = True
            if status == STATUS_APPROVED:
                has_approved = True
            if status == STATUS_FAILED:
                actions.append(f"stop and ask: {task['id']} hit the {task.get('limit_hit', LIMIT_ATTEMPTS)} limit")
        if has_approved and not has_open_work:
            actions.append("integrate")
        return actions


class Integration:
    """Merges approved task commits on a trial branch and moves integration only to tested commits.

    The integration branch is the rollback point, and it lives in git, not in
    this process. Whatever happens here, the integration branch holds only
    commits whose suite passed.
    """

    def __init__(self, swarm_run, run):
        self.swarm = swarm_run
        self.git = swarm_run.git
        self.run = run
        self.integration_branch = swarm_run.integration_branch
        self.trial_branch = swarm_run.trial_branch
        self.suite_runs = 0
        self.last_log = ""
        self.failed_trees = []
        self.integrated = []
        self.rejected = []
        self.kept_worktrees = []
        self.log_lines = []

    def merge_tasks(self, tasks):
        """Tries all tasks together with one suite run, then one at a time if that fails."""
        mergeable = self.keep_tasks_that_are_still_gated(tasks)
        self.git.run("checkout", "-B", self.trial_branch, self.integration_branch)
        self.merge_on_trial(mergeable)
        self.git.run("checkout", self.integration_branch)
        self.git.run("branch", "-D", self.trial_branch)
        return self.outcome()

    def merge_on_trial(self, tasks):
        """Does the merging and testing while the trial branch is checked out."""
        merged = self.merge_all(tasks)
        if not merged:
            return
        if self.is_suite_passing("wave"):
            self.accept(merged)
            return

        self.reset_trial()
        if len(merged) == 1:
            self.send_back(merged[0], "suite failed with this task merged", self.last_log)
            return
        for task in merged:
            self.merge_alone(task)

    def keep_tasks_that_are_still_gated(self, tasks):
        """Sends back tasks whose branch moved after the gate, since that code was never checked."""
        still_gated = []
        for task in tasks:
            head = self.git.run("rev-parse", task["branch"])
            if head == task["gated_commit"]:
                still_gated.append(task)
                continue
            self.reject(task, "branch changed after the gate; gate it again", "")
            task["status"] = STATUS_RUNNING
        return still_gated

    def merge_all(self, tasks):
        """Merges every task that merges cleanly and returns those tasks."""
        merged = []
        for task in tasks:
            if self.is_merge_clean(task):
                merged.append(task)
        return merged

    def merge_alone(self, task):
        """Merges one task on top of what has been accepted and keeps it only if the suite passes."""
        if not self.is_merge_clean(task):
            return
        if self.is_suite_passing(task["id"]):
            self.accept([task])
            return
        self.reset_trial()
        self.send_back(task, "suite failed with this task merged", self.last_log)

    def is_merge_clean(self, task):
        """Merges the exact commit that passed the gate, or sends the task back on a conflict."""
        message = f"swarm({self.run['run_id']}): integrate {task['id']}: {task['title']}"
        if self.git.succeeds("merge", "--no-ff", "-m", message, task["gated_commit"]):
            return True
        if self.git.is_merging():
            self.git.run("merge", "--abort")
        self.send_back(task, "merge conflict with the integration branch", "")
        return False

    def is_suite_passing(self, label):
        """Runs the suite on the current merge result, never twice on the same code."""
        tree_id = self.swarm.code_tree_id()
        if tree_id in self.failed_trees:
            return False

        result = self.swarm.run_suite(self.run, f"integrate-{label}")
        if not result["was_cached"]:
            self.suite_runs += 1
        if not result["passed"]:
            self.failed_trees.append(tree_id)
            self.last_log = result["log"]
        return result["passed"]

    def reset_trial(self):
        """Drops untested merges by returning the trial branch to the integration branch."""
        self.git.run("reset", "--hard", self.integration_branch)

    def accept(self, tasks):
        """Moves the integration branch forward to the tested commit and marks the tasks integrated."""
        self.git.run("branch", "--force", self.integration_branch, "HEAD")
        for task in tasks:
            task["status"] = STATUS_INTEGRATED
            task["rework_reason"] = ""
            self.integrated.append(task["id"])
            self.log_lines.append(f"{task['id']} integrated at {task['gated_commit'][:12]}")
            self.remove_worktree(task)

    def remove_worktree(self, task):
        """Removes an integrated task's worktree, leaving it in place if git finds anything uncommitted."""
        worktree = self.swarm.worktree_path(task["id"])
        if not worktree.exists():
            return
        if not self.git.succeeds("worktree", "remove", str(worktree)):
            self.kept_worktrees.append(str(worktree))

    def send_back(self, task, reason, log):
        """Rejects a task for its own code (a conflict or a failing suite) and fails it at the limit."""
        self.reject(task, reason, log)
        task["integration_rejections"] = task.get("integration_rejections", 0) + 1
        limit = self.run["limits"].get("max_integration_rejections", DEFAULT_LIMITS["max_integration_rejections"])
        if task["integration_rejections"] >= limit:
            task["status"] = STATUS_FAILED
            task["limit_hit"] = LIMIT_INTEGRATION

    def reject(self, task, reason, log):
        """Sends a task back for rework with the reason it could not be integrated."""
        task["status"] = STATUS_CHANGES_REQUESTED
        task["rework_reason"] = reason
        if log:
            task["rework_reason"] += f" (full output: {log})"
        self.rejected.append({"task": task["id"], "reason": reason, "log": log})
        self.log_lines.append(f"{task['id']} not integrated: {reason}")

    def outcome(self):
        """Returns what was integrated, what was sent back and how many suite runs it took."""
        return {
            "integrated": self.integrated,
            "rejected": self.rejected,
            "suite_runs": self.suite_runs,
            "kept_worktrees": self.kept_worktrees,
            "log_lines": self.log_lines,
        }


class RunLock:
    """An exclusive lock on one run, so two commands never rewrite run.json at the same time."""

    def __init__(self, ledger):
        self.path = ledger.log_path("run").with_suffix(".lock")
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "w")
        lock_file(self.handle)
        return self

    def __exit__(self, exception_type, exception, traceback):
        unlock_file(self.handle)
        self.handle.close()
        return False


class PlanValidator:
    """Checks a plan for the mistakes that make parallel work collide or stall."""

    ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")

    def __init__(self, plan, run_id, git):
        self.plan = plan
        self.run_id = run_id
        self.git = git
        self.problems = []

    def find_problems(self):
        """Returns every problem found, as sentences the lead can act on."""
        self.check_run_id()
        self.check_commands()
        self.check_limits()
        tasks = self.plan.get("tasks", [])
        if not tasks:
            self.problems.append("The plan has no tasks.")
            return self.problems

        self.check_task_fields(tasks)
        if self.problems:
            return self.problems

        self.check_waves(tasks)
        self.check_dependencies(tasks)
        self.check_ownership(tasks)
        return self.problems

    def check_run_id(self):
        """The run id becomes part of branch names, so git must accept it."""
        if not self.ID_PATTERN.match(self.run_id):
            self.problems.append(f"Run id '{self.run_id}' is invalid. Use lowercase letters, digits and hyphens.")
        if self.run_id == WORKTREE_DIRECTORY:
            self.problems.append(f"The run id cannot be '{WORKTREE_DIRECTORY}'.")
        branch = f"swarm/{self.run_id}/{INTEGRATION_NAME}"
        if not self.git.succeeds("check-ref-format", "--branch", branch):
            self.problems.append(f"Run id '{self.run_id}' does not make a valid branch name.")

    def check_limits(self):
        """Every limit is a known name with a whole number of 1 or more."""
        limits = self.plan.get("limits", {})
        if not isinstance(limits, dict):
            self.problems.append("limits must be an object.")
            return
        for name in limits:
            value = limits[name]
            if name not in DEFAULT_LIMITS:
                self.problems.append(f"limits.{name} is not a known limit. Known: {', '.join(DEFAULT_LIMITS)}.")
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                self.problems.append(f"limits.{name} must be a whole number of 1 or more.")

    def valid_limits(self):
        """Returns the defaults overlaid with only the limits that passed check_limits."""
        limits = dict(DEFAULT_LIMITS)
        plan_limits = self.plan.get("limits", {})
        if not isinstance(plan_limits, dict):
            return limits
        for name in plan_limits:
            value = plan_limits[name]
            if name in DEFAULT_LIMITS and isinstance(value, int) and not isinstance(value, bool) and value >= 1:
                limits[name] = value
        return limits

    def check_commands(self):
        """A run cannot be verified without a test command."""
        commands = self.plan.get("commands", {})
        if not commands.get("test", ""):
            self.problems.append("commands.test is missing. Without a test command there is no swarm; write the tests first.")

    def check_task_fields(self, tasks):
        """Every task needs an id, a goal, owned files, a runnable check and a wave."""
        seen_ids = []
        for task in tasks:
            task_id = task.get("id", "")
            if not self.ID_PATTERN.match(task_id) or task_id in RESERVED_TASK_IDS:
                self.problems.append(f"Task id '{task_id}' is invalid. Use lowercase letters, digits and hyphens, and not {' or '.join(RESERVED_TASK_IDS)}.")
                continue
            if task_id in seen_ids:
                self.problems.append(f"Task id '{task_id}' is used twice.")
            seen_ids.append(task_id)

            self.check_text_fields(task_id, task)
            self.check_list_fields(task_id, task)
            wave = task.get("wave", None)
            if isinstance(wave, bool) or not isinstance(wave, int) or wave < 1:
                self.problems.append(f"Task {task_id} needs a wave number of 1 or more.")

    def check_text_fields(self, task_id, task):
        """Title, goal and check must be text with something in it besides spaces."""
        for field in ["title", "goal", "check"]:
            value = task.get(field, "")
            if not isinstance(value, str) or not value.strip():
                self.problems.append(f"Task {task_id} has no {field}.")
        context = task.get("context", "")
        if not isinstance(context, str):
            self.problems.append(f"Task {task_id}: context must be text.")

    def check_list_fields(self, task_id, task):
        """owns, reads and depends_on must be lists of non-blank strings, and owns cannot be empty."""
        for field in ["owns", "reads", "depends_on"]:
            if not is_list_of_text(task.get(field, [])):
                self.problems.append(f"Task {task_id}: {field} must be a list of non-blank strings.")

        owns = task.get("owns", [])
        if not is_list_of_text(owns):
            return
        if not owns:
            self.problems.append(f"Task {task_id} owns no files.")
        for pattern in owns:
            if pattern.startswith(SWARM_DIRECTORY):
                self.problems.append(f"Task {task_id} cannot own files under {SWARM_DIRECTORY}/.")

    def check_waves(self, tasks):
        """Waves stay within the concurrency and wave-count limits."""
        limits = self.valid_limits()
        if limits["max_concurrent"] > HARD_MAX_CONCURRENT:
            self.problems.append(f"max_concurrent is {limits['max_concurrent']}. The ceiling is {HARD_MAX_CONCURRENT}.")

        waves = group_ids_by_wave(tasks)
        if len(waves) > limits["max_waves"]:
            self.problems.append(f"The plan has {len(waves)} waves. The limit is {limits['max_waves']}.")
        for wave, ids in waves.items():
            if len(ids) > limits["max_concurrent"]:
                self.problems.append(f"Wave {wave} has {len(ids)} tasks. The limit is {limits['max_concurrent']}.")

    def check_dependencies(self, tasks):
        """Dependencies must exist and sit in an earlier wave."""
        wave_by_id = {}
        for task in tasks:
            wave_by_id[task["id"]] = task["wave"]

        for task in tasks:
            for dependency in task.get("depends_on", []):
                if dependency not in wave_by_id:
                    self.problems.append(f"Task {task['id']} depends on unknown task '{dependency}'.")
                    continue
                if wave_by_id[dependency] >= task["wave"]:
                    self.problems.append(f"Task {task['id']} depends on {dependency}, which is not in an earlier wave.")

    def check_ownership(self, tasks):
        """No file may belong to two tasks in the same wave."""
        tracked_files = self.git.run("ls-files").splitlines()
        for index, first in enumerate(tasks):
            for second in tasks[index + 1:]:
                if first["wave"] != second["wave"]:
                    continue
                shared = find_shared_ownership(first["owns"], second["owns"], tracked_files)
                if shared:
                    self.problems.append(f"Tasks {first['id']} and {second['id']} both own {shared} in wave {first['wave']}.")


class Ledger:
    """The run's files under .swarm/<run-id>/. Only the lead and this script write here."""

    def __init__(self, root, run_id):
        self.root = root
        self.directory = root / SWARM_DIRECTORY / run_id
        self.plan_path = self.directory / "plan.json"
        self.run_path = self.directory / "run.json"
        self.spec_path = self.directory / "spec.md"
        self.progress_path = self.directory / "progress.md"
        self.report_path = self.directory / "report.md"

    def has_run(self):
        """Returns whether the run has been started."""
        return self.run_path.exists()

    def load_plan(self):
        """Reads plan.json, written by the lead."""
        if not self.plan_path.exists():
            raise SwarmError(f"{self.relative(self.plan_path)} does not exist. Write the plan first.")
        return read_json(self.plan_path)

    def load_run(self):
        """Reads run.json, the source of truth for a started run."""
        if not self.run_path.exists():
            raise SwarmError(f"{self.relative(self.run_path)} does not exist. Start the run first.")
        run = read_json(self.run_path)
        if run.get("schema_version", None) != SCHEMA_VERSION:
            raise SwarmError(f"run.json is schema version {run.get('schema_version', None)}. This script reads version {SCHEMA_VERSION}.")
        missing = []
        for key in RUN_KEYS:
            if key not in run:
                missing.append(key)
        if missing:
            raise SwarmError(f"run.json is missing {', '.join(missing)}. The ledger is damaged; restore it from git (git log -- {self.relative(self.run_path)}).")
        return run

    def save_run(self, run):
        """Writes run.json."""
        self.directory.mkdir(parents=True, exist_ok=True)
        self.run_path.write_text(json.dumps(run, indent=2) + "\n")

    def log(self, text):
        """Appends a timestamped line to progress.md."""
        timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        with open(self.progress_path, "a") as progress_file:
            progress_file.write(f"- {timestamp}: {text}\n")

    def task_path(self, task_id):
        """Returns the path of a task's brief."""
        return self.directory / "tasks" / f"{task_id}.md"

    def log_path(self, label):
        """Returns the path of a command log. Logs are not committed."""
        return self.directory / "logs" / f"{label}.log"

    def relative(self, path):
        """Returns a path relative to the repository root, for messages and git."""
        return str(path.relative_to(self.root))


class Git:
    """The git commands this script needs, run in one working directory."""

    def __init__(self, directory):
        self.directory = directory

    def run(self, *arguments):
        """Runs a git command and returns its output, or raises with git's own message."""
        completed = self.execute(arguments)
        if completed.returncode != 0:
            raise SwarmError(f"git {' '.join(arguments)} failed: {completed.stderr.strip() or completed.stdout.strip()}")
        return completed.stdout.strip()

    def succeeds(self, *arguments):
        """Runs a git command and returns whether it exited cleanly."""
        return self.execute(arguments).returncode == 0

    def read_lines(self, *arguments):
        """Runs a git command and returns its output lines untouched, leading spaces included."""
        completed = self.execute(arguments)
        if completed.returncode != 0:
            raise SwarmError(f"git {' '.join(arguments)} failed: {completed.stderr.strip()}")
        return completed.stdout.splitlines()

    def execute(self, arguments):
        """Runs git with captured output."""
        return subprocess.run(["git", "-C", str(self.directory), "-c", "core.quotePath=false", *arguments], capture_output=True, text=True)

    def current_branch(self):
        """Returns the checked-out branch name, or an empty string on a detached HEAD."""
        return self.run("branch", "--show-current")

    def current_branch_or_commit(self):
        """Returns the branch name, or the commit when HEAD is detached."""
        branch = self.current_branch()
        if branch:
            return branch
        return self.run("rev-parse", "HEAD")

    def has_branch(self, branch):
        """Returns whether a local branch exists."""
        return self.succeeds("show-ref", "--verify", "--quiet", f"refs/heads/{branch}")

    def is_dirty(self):
        """Returns whether the working directory has any uncommitted change."""
        return len(self.changed_paths()) > 0

    def is_merging(self):
        """Returns whether a merge was left unfinished."""
        return self.succeeds("rev-parse", "--verify", "--quiet", "MERGE_HEAD")

    def changed_paths(self):
        """Lists paths with uncommitted changes, untracked files included."""
        return parse_status_paths(self.read_lines("status", "--porcelain", "--untracked-files=all"))

    def changed_paths_outside_swarm(self):
        """Lists uncommitted changes, ignoring the swarm ledger and worktrees."""
        lines = self.read_lines("status", "--porcelain", "--untracked-files=all", "--", ".", f":(exclude){SWARM_DIRECTORY}")
        return parse_status_paths(lines)


def lock_file(handle):
    """Blocks until this process holds the file exclusively, on POSIX or Windows."""
    if fcntl is not None:
        fcntl.flock(handle, fcntl.LOCK_EX)
        return
    while True:
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            time.sleep(LOCK_RETRY_SECONDS)


def unlock_file(handle):
    """Releases a lock taken by lock_file."""
    if fcntl is not None:
        fcntl.flock(handle, fcntl.LOCK_UN)
        return
    handle.seek(0)
    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def find_repository_root(start_directory):
    """Returns the root of the git repository that contains a directory."""
    completed = subprocess.run(["git", "-C", str(start_directory), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if completed.returncode != 0:
        raise SwarmError(f"{start_directory} is not inside a git repository.")
    return pathlib.Path(completed.stdout.strip())


def ensure_exclude_lines(git):
    """Keeps worktrees and logs out of git status without editing the repository's .gitignore."""
    common_directory = pathlib.Path(git.run("rev-parse", "--path-format=absolute", "--git-common-dir"))
    exclude_path = common_directory / "info" / "exclude"
    exclude_path.parent.mkdir(parents=True, exist_ok=True)

    existing_lines = []
    if exclude_path.exists():
        existing_lines = exclude_path.read_text().splitlines()

    with open(exclude_path, "a") as exclude_file:
        for line in EXCLUDE_LINES:
            if line not in existing_lines:
                exclude_file.write(line + "\n")


def find_shared_ownership(first_patterns, second_patterns, tracked_files):
    """Returns a file or pattern two tasks both own, or an empty string."""
    for first in first_patterns:
        for second in second_patterns:
            if could_patterns_overlap(first, second):
                return first

    for path in tracked_files:
        if is_path_owned(path, first_patterns) and is_path_owned(path, second_patterns):
            return path
    return ""


def could_patterns_overlap(first, second):
    """Returns whether some path, existing or not yet created, could match both patterns.

    A folder pattern stands for everything under it. A plain path is matched
    against the other pattern directly. For two wildcard patterns the check
    compares their fixed start and fixed end: when neither start is a prefix
    of the other, or neither end is a suffix of the other, no path can match
    both. Otherwise they are treated as overlapping, which can refuse a safe
    plan but never passes an unsafe one.
    """
    if first == second:
        return True
    first_glob = as_glob(first)
    second_glob = as_glob(second)
    if not has_wildcard(first_glob):
        return fnmatch.fnmatchcase(first_glob, second_glob)
    if not has_wildcard(second_glob):
        return fnmatch.fnmatchcase(second_glob, first_glob)

    first_start = fixed_start(first_glob)
    second_start = fixed_start(second_glob)
    if not first_start.startswith(second_start) and not second_start.startswith(first_start):
        return False

    first_end = fixed_end(first_glob)
    second_end = fixed_end(second_glob)
    if not first_end.endswith(second_end) and not second_end.endswith(first_end):
        return False
    return True


def as_glob(pattern):
    """Turns a folder pattern (trailing slash) into the glob for everything under it."""
    if pattern.endswith("/"):
        return pattern + "*"
    return pattern


def has_wildcard(pattern):
    """Returns whether a pattern contains an fnmatch wildcard."""
    for character in pattern:
        if character in WILDCARD_CHARACTERS:
            return True
    return False


def fixed_start(pattern):
    """Returns the literal text before a pattern's first wildcard."""
    for index, character in enumerate(pattern):
        if character in WILDCARD_CHARACTERS:
            return pattern[:index]
    return pattern


def fixed_end(pattern):
    """Returns the literal text after a pattern's last wildcard (after the closing bracket of a set)."""
    for index in range(len(pattern) - 1, -1, -1):
        character = pattern[index]
        if character in "*?]":
            return pattern[index + 1:]
    return pattern


def find_ledger_paths(paths):
    """Returns the paths under .swarm/, which no task may change whatever it owns."""
    ledger_paths = []
    for path in paths:
        if path.startswith(SWARM_DIRECTORY + "/"):
            ledger_paths.append(path)
    return ledger_paths


def find_paths_outside(paths, patterns):
    """Returns the paths that no ownership pattern covers."""
    outside = []
    for path in paths:
        if not is_path_owned(path, patterns):
            outside.append(path)
    return outside


def is_path_owned(path, patterns):
    """Returns whether a path matches any ownership pattern. A trailing slash owns the folder."""
    for pattern in patterns:
        if path == pattern:
            return True
        if pattern.endswith("/") and path.startswith(pattern):
            return True
        if fnmatch.fnmatchcase(path, pattern):
            return True
    return False


def find_task(run, task_id):
    """Returns the task with an id, or raises naming the valid ids."""
    for task in run["tasks"]:
        if task["id"] == task_id:
            return task
    raise SwarmError(f"No task '{task_id}'. Tasks: {', '.join(collect_ids(run['tasks']))}")


def current_wave(run):
    """Returns the lowest wave that still has unfinished tasks, or None when all are finished."""
    unfinished_waves = []
    for task in run["tasks"]:
        if task["status"] not in FINISHED_STATUSES:
            unfinished_waves.append(task["wave"])
    if not unfinished_waves:
        return None
    return min(unfinished_waves)


def are_dependencies_integrated(run, task):
    """Returns whether every task this one depends on has been integrated."""
    for dependency in task["depends_on"]:
        if find_task(run, dependency)["status"] != STATUS_INTEGRATED:
            return False
    return True


def group_ids_by_wave(tasks):
    """Returns task ids grouped by wave number, for the plan table."""
    waves = {}
    for task in tasks:
        waves.setdefault(task.get("wave", 0), []).append(task.get("id", ""))
    return waves


def is_list_of_text(values):
    """Returns whether a value is a list whose items are all non-blank strings."""
    if not isinstance(values, list):
        return False
    for value in values:
        if not isinstance(value, str) or not value.strip():
            return False
    return True


def merge_flags(earlier, latest):
    """Keeps every needs_human reason a task has collected across reviews, each once."""
    if not earlier:
        return latest
    if not latest or latest in earlier.split("; "):
        return earlier
    return f"{earlier}; {latest}"


def list_needs_human(run):
    """Collects the review flags that a person must look at before merging."""
    flagged = []
    for task in run["tasks"]:
        reason = task["review"]["needs_human"]
        if reason:
            flagged.append({"task": task["id"], "reason": reason})
    return flagged


def list_not_integrated(run):
    """Returns the ids of tasks that did not make it onto the integration branch."""
    not_integrated = []
    for task in run["tasks"]:
        if task["status"] != STATUS_INTEGRATED:
            not_integrated.append(task["id"])
    return not_integrated


def collect_ids(tasks):
    """Returns the ids of a list of tasks."""
    ids = []
    for task in tasks:
        ids.append(task["id"])
    return ids


def task_id_of(task):
    """Sort key: a task's id."""
    return task["id"]


def add_once(items, item):
    """Appends an item unless the list already has it."""
    if item not in items:
        items.append(item)


def parse_status_paths(porcelain_lines):
    """Extracts paths from `git status --porcelain` lines."""
    paths = []
    for line in porcelain_lines:
        if len(line) > 3:
            paths.append(line[3:])
    return paths


def read_json(path):
    """Reads a JSON file, raising a clear error when it does not parse."""
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise SwarmError(f"{path} is not valid JSON: {error}") from error


def read_tail(log_path):
    """Returns the last lines of a log, enough to see why a command failed."""
    lines = log_path.read_text(errors="replace").splitlines()
    return "\n".join(lines[-TAIL_LINE_COUNT:])


if __name__ == "__main__":
    main()
