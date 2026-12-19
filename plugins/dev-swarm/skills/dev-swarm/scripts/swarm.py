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
import hashlib
import json
import os
import pathlib
import subprocess
import sys

sys.dont_write_bytecode = True

from swarm_core import (
    SCHEMA_VERSION,
    SWARM_DIRECTORY,
    WORKTREE_DIRECTORY,
    INTEGRATION_NAME,
    TRIAL_NAME,
    READ_ONLY_COMMANDS,
    UNSTARTED_COMMANDS,
    EXIT_FAILED,
    EXIT_ERROR,
    DEFAULT_LIMITS,
    STATUS_PENDING,
    STATUS_RUNNING,
    STATUS_GATE_FAILED,
    STATUS_ESCALATED,
    STATUS_REVIEW,
    STATUS_APPROVED,
    STATUS_CHANGES_REQUESTED,
    STATUS_INTEGRATED,
    STATUS_FAILED,
    FINISHED_STATUSES,
    VERDICT_APPROVE,
    VERDICT_CHANGES,
    VERDICT_PASS,
    LIMIT_ATTEMPTS,
    LIMIT_REVIEWS,
    LIMIT_ESCALATIONS,
    LIMIT_RULING,
    SwarmError,
    Integration,
    RunLock,
    PlanValidator,
    Ledger,
    Git,
    find_repository_root,
    ensure_exclude_lines,
    find_ledger_paths,
    find_paths_outside,
    find_task,
    current_wave,
    are_dependencies_integrated,
    group_ids_by_wave,
    merge_flags,
    list_needs_human,
    count_external_changes,
    format_rulings,
    list_not_integrated,
    collect_ids,
    task_id_of,
    add_once,
    read_tail,
    LIMIT_EXTERNAL,
    REVIEW_STANDARD,
    REVIEW_DEEP,
    has_task_external_pass,
    PREFLIGHT_FILE,
    PREFLIGHT_LOG_DIRECTORY,
    BASELINE_PASSING,
    BASELINE_FLAKY,
    BASELINE_RED,
    BASELINE_BUILD_FAILED,
    BASELINE_REUSED,
    BASELINE_RAN,
)

BRIEF_TEMPLATE = """# Task {id}: {title}

You are a worker on swarm run {run_id}.

Work only inside this git worktree: {worktree}
Branch (already checked out there): {branch}

Goal: {goal}

You may change only: {owns}
{reads_line}
If the task needs any other file changed, stop and report "blocked" with the reason.
If the brief and spec.md do not settle a choice you must make, or the plan looks
wrong, commit what you have and report "question" with the question and the
options you see. Do not guess on scope, public APIs or architecture. The lead
answers in a Rulings section of this brief, and you continue from there.

Read {worktree}/.swarm/{run_id}/spec.md first. Decisions in it are final.

{context}

Done means: `{check}` passes when run from the worktree, and every change is
committed on {branch}. Uncommitted work is not delivered and fails the gate.
Do not run the full test suite. The lead runs it once at integration.
If the same approach fails twice, write down why and try one different approach, then report.

Finish with this report:
status: done | question | blocked | failed
question: <only for status question: the question and the options you see>
files changed: <list>
decisions made: <any choice the brief did not dictate, with the reason>
check output: <last 30 lines>
"""


def main():
    """Parses the command line, runs one command and prints its JSON result."""
    arguments = build_parser().parse_args()
    try:
        result = run_command(arguments)
    except SwarmError as error:
        print_json({"ok": False, "error": str(error)})
        sys.exit(EXIT_ERROR)
    except Exception as error:
        print_json({"ok": False, "error": f"Unexpected {type(error).__name__}: {error}. The ledger may be damaged; run status, and stop and ask if it fails."})
        sys.exit(EXIT_ERROR)

    print_json(result)
    if not result["ok"]:
        sys.exit(EXIT_FAILED)


def run_command(arguments):
    """Runs preflight, which has no run yet, or a command on one run."""
    if arguments.command == "preflight":
        return Preflight(pathlib.Path.cwd()).check(arguments.test, arguments.build)
    return SwarmRun(pathlib.Path.cwd(), arguments.run_id).dispatch_locked(arguments)


def build_parser():
    """Builds the argument parser with one subcommand per step of a run."""
    parser = argparse.ArgumentParser(description="Deterministic steps of a dev-swarm run.")
    commands = parser.add_subparsers(dest="command", required=True)

    preflight = commands.add_parser("preflight")
    preflight.add_argument("--test", required=True)
    preflight.add_argument("--build", default="")

    for name in ["validate", "start", "replan", "fanout", "integrate", "resume", "status"]:
        commands.add_parser(name).add_argument("run_id")

    escalate = commands.add_parser("escalate")
    escalate.add_argument("run_id")
    escalate.add_argument("task_id")
    escalate.add_argument("question")

    rule = commands.add_parser("rule")
    rule.add_argument("run_id")
    rule.add_argument("task_id")
    rule.add_argument("ruling")
    rule.add_argument("--fail", action="store_true")

    external = commands.add_parser("external-review")
    external.add_argument("run_id")
    external.add_argument("verdict", choices=[VERDICT_PASS, VERDICT_CHANGES])
    external.add_argument("--findings", default="")
    external.add_argument("--task", default="")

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
        if command == "escalate":
            return self.escalate(arguments.task_id, arguments.question)
        if command == "rule":
            return self.rule(arguments.task_id, arguments.ruling, arguments.fail)
        if command == "external-review" and arguments.task:
            return self.task_external_review(arguments.task, arguments.verdict, arguments.findings)
        if command == "external-review":
            return self.external_review(arguments.verdict, arguments.findings)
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
        baseline = self.require_stable_baseline(run)

        ensure_exclude_lines(self.git)
        self.git.run("checkout", "-b", self.integration_branch)
        run["tested_trees"].append(self.code_tree_id())
        self.ledger.save_run(run)
        self.ledger.log(f"started on {self.integration_branch} from {run['base_commit'][:12]}")
        self.commit_ledger("start run")
        return {"ok": True, "integration_branch": self.integration_branch, "baseline": baseline, "next": self.next_actions(run)}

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

        if verdict == VERDICT_APPROVE and task.get("review_depth", REVIEW_STANDARD) == REVIEW_DEEP and not has_task_external_pass(task):
            raise SwarmError(f"{task_id} has review_depth deep. {run['external_review']} has not passed its gated commit {task['gated_commit'][:12]}. Record that with external-review --task {task_id} first.")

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

    def escalate(self, task_id, question):
        """Parks a running task on a worker's question until the lead rules on it.

        Asking does not use a gate attempt. Uncommitted work in the worktree is
        kept as a snapshot commit. A task that keeps asking past
        limits.max_escalations fails, because the plan is what needs fixing.
        """
        run = self.ledger.load_run()
        task = find_task(run, task_id)
        if task["status"] not in [STATUS_RUNNING, STATUS_GATE_FAILED]:
            raise SwarmError(f"{task_id} is {task['status']}. Only running or gate_failed tasks can escalate.")

        recovered = self.recover_task(run, task)
        escalations = task.setdefault("escalations", [])
        if len(escalations) >= run["limits"].get("max_escalations", DEFAULT_LIMITS["max_escalations"]):
            task["status"] = STATUS_FAILED
            task["limit_hit"] = LIMIT_ESCALATIONS
            self.ledger.log(f"{task_id} asked again after {len(escalations)} rulings and failed: {question}")
            self.ledger.save_run(run)
            return {"ok": False, "task": task_id, "status": task["status"], "next": self.next_actions(run)}

        escalations.append({"question": question, "ruling": ""})
        task["status_before_escalation"] = task["status"]
        task["status"] = STATUS_ESCALATED
        self.ledger.log(f"{task_id} asked: {question}")
        self.ledger.save_run(run)
        return {"ok": True, "task": task_id, "work": recovered["action"], "next": self.next_actions(run)}

    def rule(self, task_id, ruling, should_fail):
        """Records the lead's answer to a task's open question and reopens the task.

        The ruling is written into the task's brief, so a new worker started on
        the brief has it too. With should_fail the task fails instead, for the
        lead to split or replan.
        """
        run = self.ledger.load_run()
        task = find_task(run, task_id)
        if task["status"] != STATUS_ESCALATED:
            raise SwarmError(f"{task_id} is {task['status']}. Only an escalated task can receive a ruling.")

        task["escalations"][-1]["ruling"] = ruling
        self.ledger.log(f"{task_id} ruling: {ruling}")
        if should_fail:
            task["status"] = STATUS_FAILED
            task["limit_hit"] = LIMIT_RULING
            self.ledger.save_run(run)
            return {"ok": True, "task": task_id, "status": task["status"], "next": self.next_actions(run)}

        task["status"] = task.pop("status_before_escalation", STATUS_RUNNING)
        brief_path = self.write_brief(run, task, self.worktree_path(task_id))
        self.ledger.save_run(run)
        return {"ok": True, "task": task_id, "status": task["status"], "brief": str(brief_path), "next": self.next_actions(run)}

    def task_external_review(self, task_id, verdict, findings):
        """Records the outside reviewer's verdict on one deep task, pinned to the commit it was gated at.

        A change request sends the task back for rework like a failed review.
        Rework means a new gated commit, which needs its own pass. Past
        limits.max_external_rounds change requests the task fails.
        """
        run = self.ledger.load_run()
        task = find_task(run, task_id)
        reviewer = run.get("external_review", "")
        if task.get("review_depth", REVIEW_STANDARD) != REVIEW_DEEP:
            raise SwarmError(f"{task_id} has review_depth standard. Only deep tasks go to the outside reviewer one by one.")
        if task["status"] != STATUS_REVIEW:
            raise SwarmError(f"{task_id} is {task['status']}. The outside reviewer sees a task after it passes the gate.")

        task.setdefault("external_reviews", []).append({"verdict": verdict, "findings": findings, "commit": task["gated_commit"]})
        self.ledger.log(f"{reviewer} verdict on {task_id} at {task['gated_commit'][:12]}: {verdict}")
        if verdict == VERDICT_CHANGES:
            self.request_external_changes(run, task, reviewer, findings)
        self.ledger.save_run(run)
        return {"ok": task["status"] != STATUS_FAILED, "task": task_id, "status": task["status"], "next": self.next_actions(run)}

    def request_external_changes(self, run, task, reviewer, findings):
        """Sends a deep task back with the outside reviewer's findings, or fails it at the limit."""
        task["external_rounds"] = task.get("external_rounds", 0) + 1
        task["status"] = STATUS_CHANGES_REQUESTED
        task["rework_reason"] = f"{reviewer}: {findings}"
        if task["external_rounds"] >= run["limits"].get("max_external_rounds", DEFAULT_LIMITS["max_external_rounds"]):
            task["status"] = STATUS_FAILED
            task["limit_hit"] = LIMIT_EXTERNAL

    def external_review(self, verdict, findings):
        """Records the external reviewer's verdict on the integration PR.

        The verdict is pinned to the code it reviewed. After a fix wave the code
        changes, so close done needs a fresh pass. Past
        limits.max_external_rounds change requests the run stops for a person.
        """
        run = self.ledger.load_run()
        reviewer = run.get("external_review", "")
        if not reviewer:
            raise SwarmError("The plan has no external_review, so there is nothing to record.")
        not_integrated = list_not_integrated(run)
        if not_integrated:
            raise SwarmError(f"External review covers the whole run. Not integrated yet: {', '.join(not_integrated)}.")

        rounds = run.setdefault("external_reviews", [])
        rounds.append({"verdict": verdict, "findings": findings, "tree": self.code_tree_id()})
        self.ledger.log(f"{reviewer} verdict: {verdict}")
        self.ledger.save_run(run)
        is_capped = verdict == VERDICT_CHANGES and count_external_changes(run) >= run["limits"].get("max_external_rounds", DEFAULT_LIMITS["max_external_rounds"])
        return {"ok": not is_capped, "reviewer": reviewer, "verdict": verdict, "next": self.next_actions(run)}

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
        if outcome == "done" and not self.has_external_pass(run):
            raise SwarmError(f"Cannot close as done. {run['external_review']} has not passed the current code. Record its verdict with external-review, or close as stopped.")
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
            "next": self.close_next_steps(run, outcome),
            "pull_request": {"head": self.integration_branch, "base": run["base_ref"]},
            "not_integrated": not_integrated,
            "needs_human": list_needs_human(run),
            "kept_worktrees_with_uncommitted_work": kept_worktrees,
            "invariants": invariants,
        }

    def close_next_steps(self, run, outcome):
        """Tells the lead what is left after close. The suite has already passed on the final code."""
        if outcome != "done":
            return ["report the result and anything not integrated to the user; there is nothing left to run"]
        commit = self.git.run("rev-parse", "--short=12", "HEAD")
        return [f"open a PR from {self.integration_branch} to {run['base_ref']}. The suite already passed on this code (commit {commit}), so do not run it again"]

    def has_external_pass(self, run):
        """Returns whether the external reviewer passed the code as it stands, or none is configured."""
        if not run.get("external_review", ""):
            return True
        rounds = run.get("external_reviews", [])
        if not rounds:
            return False
        latest = rounds[-1]
        return latest["verdict"] == VERDICT_PASS and latest["tree"] == self.code_tree_id()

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
            "external_review": plan.get("external_review", "").strip(),
            "external_reviews": [],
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
        task["escalations"] = []
        task["review_depth"] = planned.get("review_depth", REVIEW_STANDARD)
        task["external_reviews"] = []
        task["external_rounds"] = 0
        return task

    def require_stable_baseline(self, run):
        """Runs the build once and the tests twice, and refuses to start on a broken, red or flaky baseline.

        The baseline tree is recorded as tested, so it has to pass the same
        build and test that integration runs, not the tests alone. A passing
        preflight on the same code with the same commands already did this
        work, so its result is reused instead of running the suite again.
        """
        if self.has_matching_preflight(run):
            self.ledger.log("baseline reused from preflight")
            return BASELINE_REUSED

        build_command = run["commands"].get("build", "")
        if build_command:
            build = self.run_logged(run, build_command, self.root, "baseline-build")
            if not build["passed"]:
                raise SwarmError(f"Baseline build fails. Fix the build first. Log: {build['log']}")

        first = self.run_logged(run, run["commands"]["test"], self.root, "baseline-1")
        second = self.run_logged(run, run["commands"]["test"], self.root, "baseline-2")
        if first["passed"] and second["passed"]:
            return BASELINE_RAN
        if first["passed"] != second["passed"]:
            raise SwarmError(f"Baseline is flaky: the two runs disagree. Fix or quarantine first. Logs: {first['log']}, {second['log']}")
        raise SwarmError(f"Baseline is red. Fix the tests first. Log: {first['log']}")

    def has_matching_preflight(self, run):
        """Returns whether preflight passed on this exact code with this run's build and test commands."""
        record = read_preflight_record(self.git)
        if record is None:
            return False
        is_same_code = record.get("tree", "") == self.code_tree_id()
        is_same_test = record.get("test", "") == run["commands"]["test"]
        is_same_build = record.get("build", "") == run["commands"].get("build", "")
        return is_same_code and is_same_test and is_same_build and record.get("baseline", "") == BASELINE_PASSING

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
        context += format_rulings(task.get("escalations", []))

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
        return run_command_logged(command, directory, self.ledger.log_path(label), timeout, self.root)

    def code_tree_id(self):
        """Identifies the checked-out code, ignoring the ledger, so identical code is tested once."""
        return code_tree_id_of(self.git)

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
            if not self.has_external_pass(run):
                return self.external_review_actions(run)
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
            if status == STATUS_ESCALATED:
                actions.append(f"answer {task['id']}'s question (stop and ask if it changes scope, an API or the architecture), then: rule {task['id']} \"<ruling>\"")
                has_open_work = True
            if status == STATUS_REVIEW:
                add_once(actions, "spawn the reviewer for tasks in review, then: review <task> <verdict>")
                has_open_work = True
            if status == STATUS_REVIEW and task.get("review_depth", REVIEW_STANDARD) == REVIEW_DEEP and not has_task_external_pass(task):
                actions.append(f"push {task['branch']} and open a draft PR into {self.integration_branch}, wait for {run['external_review']}, then: external-review <run-id> pass|changes_requested --task {task['id']}")
            if status == STATUS_APPROVED:
                has_approved = True
            if status == STATUS_FAILED and task.get("limit_hit", "") == LIMIT_RULING:
                actions.append(f"split or replan {task['id']}, which you failed with a ruling, or stop and ask")
            elif status == STATUS_FAILED:
                actions.append(f"stop and ask: {task['id']} hit the {task.get('limit_hit', LIMIT_ATTEMPTS)} limit")
        if has_approved and not has_open_work:
            actions.append("integrate")
        return actions

    def external_review_actions(self, run):
        """Works out the next step when every task is integrated but the external reviewer has not passed it."""
        reviewer = run["external_review"]
        limit = run["limits"].get("max_external_rounds", DEFAULT_LIMITS["max_external_rounds"])
        rounds = run.get("external_reviews", [])
        latest_tree = ""
        if rounds:
            latest_tree = rounds[-1]["tree"]
        is_reviewed = latest_tree == self.code_tree_id()

        if is_reviewed and rounds[-1]["verdict"] == VERDICT_CHANGES:
            if count_external_changes(run) >= limit:
                return [f"stop and ask: {reviewer} requested changes {limit} times; write report.md, then: close <run-id> stopped"]
            return [f"add tasks for {reviewer}'s findings in a new wave to plan.json, then: replan, then fanout"]
        return [f"push {self.integration_branch} and open or update a draft PR, wait for {reviewer}, then: external-review <run-id> pass|changes_requested --findings \"...\""]



class Preflight:
    """Checks the baseline before the lead picks a tier: the build once and the tests twice.

    It runs on the committed code and writes only inside the git directory, so
    a lead that goes on to work at tier 0 has nothing of the swarm's to clean
    up. start reuses a passing result for the same code and commands.
    """

    def __init__(self, start_directory):
        self.root = find_repository_root(start_directory)
        self.git = Git(self.root)
        self.log_directory = git_common_directory(self.git) / PREFLIGHT_LOG_DIRECTORY

    def check(self, test_command, build_command):
        """Runs the baseline, records the result for start and says which tiers are open."""
        changed = self.git.changed_paths_outside_swarm()
        if changed:
            raise SwarmError("Main checkout has uncommitted changes: " + ", ".join(changed[:10]) + ". Commit or stash them; start needs a clean checkout too.")

        baseline, logs = self.run_baseline(test_command, build_command)
        record = {"tree": code_tree_id_of(self.git), "test": test_command, "build": build_command, "baseline": baseline, "logs": logs}
        preflight_path(self.git).write_text(json.dumps(record, indent=2) + "\n")
        return {"ok": baseline == BASELINE_PASSING, "baseline": baseline, "logs": logs, "next": preflight_next_steps(baseline)}

    def run_baseline(self, test_command, build_command):
        """Returns the baseline verdict and the logs behind it."""
        timeout = DEFAULT_LIMITS["command_timeout_seconds"]
        logs = []
        if build_command:
            build = run_command_logged(build_command, self.root, self.log_directory / "build.log", timeout, self.root)
            logs.append(build["log"])
            if not build["passed"]:
                return BASELINE_BUILD_FAILED, logs

        first = run_command_logged(test_command, self.root, self.log_directory / "test-1.log", timeout, self.root)
        second = run_command_logged(test_command, self.root, self.log_directory / "test-2.log", timeout, self.root)
        logs.extend([first["log"], second["log"]])
        if first["passed"] and second["passed"]:
            return BASELINE_PASSING, logs
        if first["passed"] != second["passed"]:
            return BASELINE_FLAKY, logs
        return BASELINE_RED, logs


def preflight_next_steps(baseline):
    """Turns a baseline verdict into the lead's next step. Only a passing baseline opens tier 2."""
    if baseline == BASELINE_PASSING:
        return ["tier 2 is open: write spec.md and plan.json with these same commands, then: start <run-id>, which reuses this baseline"]
    if baseline == BASELINE_FLAKY:
        return ["tier 2 is closed: the suite is flaky. Do the work yourself at tier 0, name the flaky test in your report (see the logs), leave .swarm/ alone, and do not fix or quarantine the test unless the user asks"]
    if baseline == BASELINE_RED:
        return ["tier 2 is closed: the suite fails before any change. Do the work at tier 0, name the failing tests in your report (see the logs), and offer a tier 0 pass to fix the tests first"]
    return ["tier 2 is closed: the build fails before any change. Do the work at tier 0 and report the build failure (see the log)"]


def git_common_directory(git):
    """Returns the repository's shared git directory, which every worktree sees."""
    return pathlib.Path(git.run("rev-parse", "--path-format=absolute", "--git-common-dir"))


def preflight_path(git):
    """Returns where preflight records its result, inside the git directory."""
    return git_common_directory(git) / PREFLIGHT_FILE


def read_preflight_record(git):
    """Returns the last preflight result, or None when there is none or it cannot be read."""
    path = preflight_path(git)
    if not path.exists():
        return None
    try:
        record = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    if not isinstance(record, dict):
        return None
    return record


def code_tree_id_of(git):
    """Identifies the committed code, ignoring the swarm ledger, so identical code is tested once."""
    kept_entries = []
    for entry in git.run("ls-tree", "HEAD").splitlines():
        name = entry.split("\t", 1)[1]
        if name == SWARM_DIRECTORY:
            continue
        kept_entries.append(entry)
    return hashlib.sha256("\n".join(kept_entries).encode()).hexdigest()


def run_command_logged(command, directory, log_path, timeout, root):
    """Runs a shell command, writes its full output to a log and returns the tail."""
    environment = dict(os.environ)
    environment["SWARM_ROOT"] = str(root)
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

if __name__ == "__main__":
    main()
