"""Shared parts of the dev-swarm orchestrator: constants, the ledger, git, locking,
plan validation, integration and small helpers.

swarm.py is the entry point; this module has no command line of its own.
It is split out only to keep each file a size that tools can move in one piece.
"""

import datetime
import fnmatch
import json
import pathlib
import re
import subprocess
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
    "max_escalations": 2,
    "max_external_rounds": 2,
    "command_timeout_seconds": 1800,
}

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_GATE_FAILED = "gate_failed"
STATUS_ESCALATED = "escalated"
STATUS_REVIEW = "review"
STATUS_APPROVED = "approved"
STATUS_CHANGES_REQUESTED = "changes_requested"
STATUS_INTEGRATED = "integrated"
STATUS_FAILED = "failed"
FINISHED_STATUSES = [STATUS_INTEGRATED, STATUS_FAILED]

VERDICT_APPROVE = "approve"
VERDICT_CHANGES = "changes_requested"
VERDICT_PASS = "pass"

LIMIT_ATTEMPTS = "attempt"
LIMIT_REVIEWS = "review"
LIMIT_INTEGRATION = "integration"
LIMIT_ESCALATIONS = "escalation"
LIMIT_RULING = "ruling"
LIMIT_EXTERNAL = "external review"

REVIEW_STANDARD = "standard"
REVIEW_DEEP = "deep"
REVIEW_DEPTHS = [REVIEW_STANDARD, REVIEW_DEEP]

PREFLIGHT_FILE = "swarm-preflight.json"
PREFLIGHT_LOG_DIRECTORY = "swarm-preflight"
BASELINE_PASSING = "passing"
BASELINE_FLAKY = "flaky"
BASELINE_RED = "red"
BASELINE_BUILD_FAILED = "build_failed"
BASELINE_REUSED = "reused from preflight"
BASELINE_RAN = "ran twice"
RUN_KEYS = ["status", "base_ref", "commands", "limits", "tested_trees", "tasks"]


class SwarmError(Exception):
    """A step could not run. The message says what to fix."""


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
        self.check_external_review()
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

    def check_external_review(self):
        """external_review is optional, and when set it names the reviewer."""
        if "external_review" not in self.plan:
            return
        reviewer = self.plan["external_review"]
        if not isinstance(reviewer, str) or not reviewer.strip():
            self.problems.append("external_review must name the reviewer, for example \"coderabbit\".")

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
            self.check_review_depth(task_id, task)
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

    def check_review_depth(self, task_id, task):
        """review_depth is standard or deep, and deep needs an outside reviewer to send the task to."""
        depth = task.get("review_depth", REVIEW_STANDARD)
        if depth not in REVIEW_DEPTHS:
            self.problems.append(f"Task {task_id}: review_depth must be one of {', '.join(REVIEW_DEPTHS)}.")
            return
        if depth == REVIEW_DEEP and not str(self.plan.get("external_review", "")).strip():
            self.problems.append(f"Task {task_id} has review_depth deep, so the plan needs external_review to name the outside reviewer.")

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


def count_external_changes(run):
    """Returns how many times the external reviewer has requested changes."""
    count = 0
    for review in run.get("external_reviews", []):
        if review["verdict"] == VERDICT_CHANGES:
            count += 1
    return count


def has_task_external_pass(task):
    """Returns whether the outside reviewer passed the exact commit this task was gated at."""
    for review in reversed(task.get("external_reviews", [])):
        if review["commit"] == task["gated_commit"]:
            return review["verdict"] == VERDICT_PASS
    return False


def format_rulings(escalations):
    """Renders the lead's answered questions as a Rulings section for the brief."""
    answered = []
    for escalation in escalations:
        if escalation["ruling"]:
            answered.append(f"- Q: {escalation['question']}\n  Ruling: {escalation['ruling']}")
    if not answered:
        return ""
    return "\n\nRulings from the lead (final, like spec.md):\n" + "\n".join(answered)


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
