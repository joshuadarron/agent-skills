"""End-to-end tests for swarm.py. Each test drives the CLI against a throwaway git repository.

Run from the repository root:

    python3 plugins/dev-swarm/tests/skills/dev-swarm/scripts/test_swarm.py
"""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

SCRIPT_PATH = pathlib.Path(__file__).resolve().parents[4] / "skills" / "dev-swarm" / "scripts" / "swarm.py"
RUN_ID = "2026-12-16-demo"
INTEGRATION_BRANCH = f"swarm/{RUN_ID}/integration"

SUITE_SCRIPT = """#!/bin/sh
echo run >> "$SUITE_COUNTER"
git rev-parse --verify --quiet "refs/heads/$INTEGRATION_BRANCH" >> "$TIP_LOG"
if [ -e BREAK ]; then
  echo "suite failed: BREAK is present"
  exit 1
fi
echo "suite ok"
"""


class SwarmTestCase(unittest.TestCase):
    """Builds a small repository with a test suite that fails whenever a file named BREAK exists."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = pathlib.Path(self.temporary.name)
        self.repo = base / "repo"
        self.suite_counter = base / "suite-runs.txt"
        self.tip_log = base / "integration-tips.txt"
        self.setup_flag = base / "setup-allowed"
        self.repo.mkdir()

        self.git("init", "--quiet", "--initial-branch", "main")
        self.git("config", "user.email", "swarm@example.com")
        self.git("config", "user.name", "Swarm Test")
        self.write("src/a.txt", "a\n")
        self.write("src/b.txt", "b\n")
        self.write("src/c.txt", "c\n")
        self.write("run_tests.sh", SUITE_SCRIPT)
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "base")

    def git(self, *arguments, directory=None):
        """Runs git in the repository (or a worktree) and returns its output."""
        if directory is None:
            directory = self.repo
        completed = subprocess.run(["git", "-C", str(directory), *arguments], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return completed.stdout.strip()

    def write(self, relative_path, content, directory=None):
        """Writes a file inside the repository or a worktree."""
        if directory is None:
            directory = self.repo
        path = directory / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def environment(self):
        """Returns the environment the swarm CLI and its commands run with."""
        return {
            "SUITE_COUNTER": str(self.suite_counter),
            "TIP_LOG": str(self.tip_log),
            "SETUP_FLAG": str(self.setup_flag),
            "INTEGRATION_BRANCH": INTEGRATION_BRANCH,
            "PATH": "/usr/bin:/bin:/usr/local/bin",
        }

    def swarm(self, *arguments):
        """Runs the swarm CLI and returns its exit code and parsed JSON output."""
        completed = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), *arguments],
            cwd=self.repo,
            capture_output=True,
            text=True,
            env=self.environment(),
        )
        self.assertTrue(completed.stdout, completed.stderr)
        return completed.returncode, json.loads(completed.stdout)

    def start_swarm(self, *arguments):
        """Starts the swarm CLI without waiting, for tests that run two commands at once."""
        return subprocess.Popen(
            [sys.executable, str(SCRIPT_PATH), *arguments],
            cwd=self.repo,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.environment(),
        )

    def task_statuses(self):
        """Returns each task's status from the ledger."""
        code, result = self.swarm("status", RUN_ID)
        self.assertEqual(code, 0, result)
        statuses = {}
        for task in result["tasks"]:
            statuses[task["id"]] = task["status"]
        return statuses

    def suite_run_count(self):
        """Returns how many times the full suite has run."""
        if not self.suite_counter.exists():
            return 0
        return len(self.suite_counter.read_text().splitlines())

    def write_plan(self, tasks, test_command="sh run_tests.sh", setup_command=""):
        """Writes plan.json and spec.md for the run."""
        plan = {"mode": "auto", "commands": {"test": test_command, "setup": setup_command}, "tasks": tasks}
        self.write(f".swarm/{RUN_ID}/plan.json", json.dumps(plan))
        self.write(f".swarm/{RUN_ID}/spec.md", "# Spec\n\nDecision: keep it simple.\n")

    def task(self, task_id, owns, wave=1, depends_on=None):
        """Builds a plan task whose check passes once its first owned file says done."""
        if depends_on is None:
            depends_on = []
        return {
            "id": task_id,
            "title": f"Update {owns[0]}",
            "goal": f"Mark {owns[0]} done.",
            "wave": wave,
            "owns": owns,
            "check": f"grep -q done {owns[0]}",
            "depends_on": depends_on,
        }

    def start_run(self, tasks):
        """Writes the plan, starts the run and opens the first wave."""
        self.write_plan(tasks)
        code, result = self.swarm("start", RUN_ID)
        self.assertEqual(code, 0, result)
        code, result = self.swarm("fanout", RUN_ID)
        self.assertEqual(code, 0, result)
        return result["opened"]

    def worktree(self, task_id):
        """Returns the path of a task's worktree."""
        return self.repo / ".swarm" / "worktrees" / RUN_ID / task_id

    def finish_task(self, task_id, relative_path):
        """Does a task's work in its worktree and commits it, the way a worker should."""
        worktree = self.worktree(task_id)
        self.write(relative_path, f"{task_id} done\n", directory=worktree)
        self.git("add", "--all", directory=worktree)
        self.git("commit", "--quiet", "-m", f"{task_id}: done", directory=worktree)

    def gate_and_approve(self, task_id):
        """Passes a task through the gate and records an approving review."""
        code, result = self.swarm("gate", RUN_ID, task_id)
        self.assertEqual(code, 0, result)
        code, result = self.swarm("review", RUN_ID, task_id, "approve")
        self.assertEqual(code, 0, result)


class PlanValidationTest(SwarmTestCase):
    def test_rejects_two_tasks_owning_the_same_file_in_one_wave(self):
        self.write_plan([self.task("a", ["src/a.txt"]), self.task("b", ["src/*.txt"])])
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 1)
        self.assertIn("both own", result["problems"][0])

    def test_rejects_a_task_without_a_check(self):
        task = self.task("a", ["src/a.txt"])
        task["check"] = ""
        self.write_plan([task])
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 1)
        self.assertIn("no check", result["problems"][0])

    def test_rejects_a_dependency_in_the_same_wave(self):
        self.write_plan([self.task("a", ["src/a.txt"]), self.task("b", ["src/b.txt"], depends_on=["a"])])
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 1)
        self.assertIn("not in an earlier wave", result["problems"][0])

    def test_rejects_a_wave_over_the_concurrency_limit(self):
        tasks = []
        for name in ["a", "b", "c", "d"]:
            self.write(f"src/{name}.txt", name)
            tasks.append(self.task(name, [f"src/{name}.txt"]))
        self.write_plan(tasks)
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 1)
        self.assertIn("The limit is 3", result["problems"][0])

    def test_accepts_a_sound_plan(self):
        self.write_plan([self.task("a", ["src/a.txt"]), self.task("c", ["src/c.txt"], wave=2, depends_on=["a"])])
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 0, result)


class StartTest(SwarmTestCase):
    def test_creates_branch_names_git_accepts(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        branches = self.git("branch", "--format=%(refname:short)").splitlines()
        self.assertIn(INTEGRATION_BRANCH, branches)
        self.assertIn(f"swarm/{RUN_ID}/a", branches)
        self.assertEqual(self.git("branch", "--show-current"), INTEGRATION_BRANCH)

    def test_commits_the_ledger_and_runs_the_baseline_twice(self):
        self.write_plan([self.task("a", ["src/a.txt"])])
        self.swarm("start", RUN_ID)
        committed = self.git("ls-tree", "-r", "--name-only", "HEAD").splitlines()
        self.assertIn(f".swarm/{RUN_ID}/run.json", committed)
        self.assertIn(f".swarm/{RUN_ID}/spec.md", committed)
        self.assertEqual(self.suite_run_count(), 2)

    def test_refuses_a_red_baseline(self):
        self.write("BREAK", "")
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "break the suite")
        self.write_plan([self.task("a", ["src/a.txt"])])
        code, result = self.swarm("start", RUN_ID)
        self.assertEqual(code, 2)
        self.assertIn("Baseline is red", result["error"])
        self.assertEqual(self.git("branch", "--show-current"), "main")

    def test_refuses_a_flaky_baseline(self):
        flaky_command = 'count=$(cat "$SUITE_COUNTER" 2>/dev/null | wc -l); echo run >> "$SUITE_COUNTER"; [ "$count" -eq 0 ]'
        self.write_plan([self.task("a", ["src/a.txt"])], test_command=flaky_command)
        code, result = self.swarm("start", RUN_ID)
        self.assertEqual(code, 2)
        self.assertIn("Baseline is flaky", result["error"])

    def test_refuses_uncommitted_changes(self):
        self.write("src/a.txt", "edited\n")
        self.write_plan([self.task("a", ["src/a.txt"])])
        code, result = self.swarm("start", RUN_ID)
        self.assertEqual(code, 2)
        self.assertIn("uncommitted changes", result["error"])


class FanoutTest(SwarmTestCase):
    def test_worktree_starts_from_the_integration_tip_with_the_spec(self):
        opened = self.start_run([self.task("a", ["src/a.txt"])])
        worktree = pathlib.Path(opened[0]["worktree"])
        self.assertTrue((worktree / ".swarm" / RUN_ID / "spec.md").exists())
        self.assertEqual(self.git("rev-parse", "HEAD", directory=worktree), self.git("rev-parse", INTEGRATION_BRANCH))
        brief = pathlib.Path(opened[0]["brief"]).read_text()
        self.assertIn(str(worktree), brief)
        self.assertIn("grep -q done src/a.txt", brief)

    def test_setup_command_prepares_each_new_worktree(self):
        self.write(".gitignore", "local.env\n")
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "ignore local.env")
        self.write("local.env", "SECRET=1\n")
        self.write_plan([self.task("a", ["src/a.txt"])], setup_command='cp "$SWARM_ROOT/local.env" .')
        self.swarm("start", RUN_ID)
        code, result = self.swarm("fanout", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual((self.worktree("a") / "local.env").read_text(), "SECRET=1\n")

        self.finish_task("a", "src/a.txt")
        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 0, result)

    def test_second_wave_worktree_contains_first_wave_work(self):
        self.start_run([self.task("a", ["src/a.txt"]), self.task("c", ["src/c.txt"], wave=2, depends_on=["a"])])
        self.finish_task("a", "src/a.txt")
        self.gate_and_approve("a")
        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 0, result)

        code, result = self.swarm("fanout", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["opened"][0]["task"], "c")
        self.assertEqual((self.worktree("c") / "src" / "a.txt").read_text(), "a done\n")


class GateTest(SwarmTestCase):
    def test_fails_work_that_was_never_committed(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.write("src/a.txt", "a done\n", directory=self.worktree("a"))
        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 1)
        self.assertEqual(result["failure"]["reason"], "uncommitted changes in the worktree")

    def test_fails_a_branch_with_no_commits(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 1)
        self.assertEqual(result["failure"]["reason"], "no commits on the task branch")

    def test_fails_changes_outside_the_owned_files(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.write("src/b.txt", "not mine\n", directory=self.worktree("a"))
        self.finish_task("a", "src/a.txt")
        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 1)
        self.assertEqual(result["failure"]["files"], ["src/b.txt"])

    def test_fails_when_the_check_fails_and_stops_at_the_attempt_limit(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        worktree = self.worktree("a")
        self.write("src/a.txt", "wrong\n", directory=worktree)
        self.git("add", "--all", directory=worktree)
        self.git("commit", "--quiet", "-m", "a: wrong", directory=worktree)

        statuses = []
        for _ in range(3):
            code, result = self.swarm("gate", RUN_ID, "a")
            self.assertEqual(code, 1)
            self.assertEqual(result["failure"]["reason"], "check failed")
            statuses.append(result["status"])
        self.assertEqual(statuses, ["gate_failed", "gate_failed", "failed"])

    def test_passes_committed_in_scope_work_without_running_the_full_suite(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        runs_before = self.suite_run_count()
        self.finish_task("a", "src/a.txt")
        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.suite_run_count(), runs_before)


class IntegrateTest(SwarmTestCase):
    def test_merges_a_whole_wave_with_one_suite_run(self):
        self.start_run([self.task("a", ["src/a.txt"]), self.task("b", ["src/b.txt"])])
        self.finish_task("a", "src/a.txt")
        self.finish_task("b", "src/b.txt")
        self.gate_and_approve("a")
        self.gate_and_approve("b")

        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["integrated"], ["a", "b"])
        self.assertEqual(result["suite_runs"], 1)
        self.assertEqual(self.suite_run_count(), 3)
        self.assertEqual((self.repo / "src" / "a.txt").read_text(), "a done\n")
        self.assertEqual((self.repo / "src" / "b.txt").read_text(), "b done\n")
        self.assertFalse(self.worktree("a").exists())

    def test_keeps_good_tasks_and_a_reworked_task_lands_with_all_of_its_commits(self):
        self.start_run([self.task("a", ["src/a.txt"]), self.task("b", ["src/b.txt", "BREAK"])])
        self.finish_task("a", "src/a.txt")
        self.write("BREAK", "", directory=self.worktree("b"))
        self.finish_task("b", "src/b.txt")
        self.gate_and_approve("a")
        self.gate_and_approve("b")

        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 1)
        self.assertEqual(result["integrated"], ["a"])
        self.assertEqual(result["rejected"][0]["task"], "b")
        self.assertEqual(result["suite_runs"], 2)
        self.assertEqual((self.repo / "src" / "b.txt").read_text(), "b\n")

        code, result = self.swarm("fanout", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertIn("suite failed", pathlib.Path(result["opened"][0]["brief"]).read_text())
        worktree = self.worktree("b")
        self.assertEqual((worktree / "src" / "a.txt").read_text(), "a done\n")
        self.git("rm", "--quiet", "BREAK", directory=worktree)
        self.git("commit", "--quiet", "-m", "b: stop breaking the suite", directory=worktree)
        self.gate_and_approve("b")

        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["integrated"], ["b"])
        self.assertEqual((self.repo / "src" / "b.txt").read_text(), "b done\n")
        self.assertFalse((self.repo / "BREAK").exists())

    def test_refuses_a_branch_that_changed_after_its_gate(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.finish_task("a", "src/a.txt")
        self.gate_and_approve("a")
        worktree = self.worktree("a")
        self.write("src/a.txt", "a done, then changed\n", directory=worktree)
        self.git("commit", "--quiet", "--all", "-m", "a: ungated change", directory=worktree)

        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 1)
        self.assertIn("gate it again", result["rejected"][0]["reason"])
        self.assertEqual((self.repo / "src" / "a.txt").read_text(), "a\n")

    def test_progress_log_survives_a_rejected_integration(self):
        self.start_run([self.task("a", ["src/a.txt"]), self.task("b", ["src/b.txt", "BREAK"])])
        self.finish_task("a", "src/a.txt")
        self.write("BREAK", "", directory=self.worktree("b"))
        self.finish_task("b", "src/b.txt")
        self.gate_and_approve("a")
        self.gate_and_approve("b")
        self.swarm("integrate", RUN_ID)
        progress = (self.repo / ".swarm" / RUN_ID / "progress.md").read_text()
        self.assertIn("a integrated", progress)
        self.assertIn("b not integrated", progress)
        self.assertIn("b passed the gate", progress)


class ResumeTest(SwarmTestCase):
    def test_keeps_uncommitted_work_as_a_snapshot_commit(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        worktree = self.worktree("a")
        self.write("src/a.txt", "half finished\n", directory=worktree)

        code, result = self.swarm("resume", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["recovered"][0]["action"], "uncommitted work saved as a snapshot commit")
        self.assertEqual((worktree / "src" / "a.txt").read_text(), "half finished\n")
        self.assertEqual(self.git("status", "--porcelain", directory=worktree), "")
        self.assertEqual(self.git("rev-list", "--count", f"{INTEGRATION_BRANCH}..swarm/{RUN_ID}/a"), "1")

    def test_restores_a_missing_worktree_from_its_branch(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.finish_task("a", "src/a.txt")
        self.git("worktree", "remove", str(self.worktree("a")))

        code, result = self.swarm("resume", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual((self.worktree("a") / "src" / "a.txt").read_text(), "a done\n")


class ReplanTest(SwarmTestCase):
    def test_swaps_pending_tasks_and_keeps_started_ones(self):
        first = self.task("a", ["src/a.txt"])
        self.start_run([first, self.task("c", ["src/c.txt"], wave=2, depends_on=["a"])])
        self.write_plan([first, self.task("b", ["src/b.txt"], wave=2, depends_on=["a"])])

        code, result = self.swarm("replan", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["kept"], ["a"])
        self.assertEqual(result["pending"], ["b"])


class CloseTest(SwarmTestCase):
    def test_reports_the_pull_request_branches_and_needs_human_flags(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.finish_task("a", "src/a.txt")
        self.swarm("gate", RUN_ID, "a")
        self.swarm("review", RUN_ID, "a", "approve", "--needs-human", "touches auth")
        self.swarm("integrate", RUN_ID)
        self.write(f".swarm/{RUN_ID}/report.md", "# Report\n")

        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["pull_request"], {"head": INTEGRATION_BRANCH, "base": "main"})
        self.assertEqual(result["needs_human"], [{"task": "a", "reason": "touches auth"}])
        self.assertEqual(self.git("status", "--porcelain"), "")


class ConcurrencyTest(SwarmTestCase):
    def test_two_gates_at_once_both_record_their_result(self):
        first = self.task("a", ["src/a.txt"])
        second = self.task("b", ["src/b.txt"])
        first["check"] = "sleep 1 && grep -q done src/a.txt"
        second["check"] = "sleep 1 && grep -q done src/b.txt"
        self.start_run([first, second])
        self.finish_task("a", "src/a.txt")
        self.finish_task("b", "src/b.txt")

        gates = [self.start_swarm("gate", RUN_ID, "a"), self.start_swarm("gate", RUN_ID, "b")]
        for gate in gates:
            gate.communicate()
        self.assertEqual(self.task_statuses(), {"a": "review", "b": "review"})


class GatePinningTest(SwarmTestCase):
    def test_fails_when_the_branch_moves_while_the_check_runs(self):
        task = self.task("a", ["src/a.txt"])
        task["check"] = 'grep -q done src/a.txt && echo more >> src/a.txt && git commit --quiet --all -m "moved during the check"'
        self.start_run([task])
        self.finish_task("a", "src/a.txt")

        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 1, result)
        self.assertIn("changed while the gate was running", result["failure"]["reason"])

    def test_fails_a_worktree_that_is_on_another_branch(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.finish_task("a", "src/a.txt")
        self.git("checkout", "--quiet", "-b", "somewhere-else", directory=self.worktree("a"))

        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 1, result)
        self.assertIn("not on the task branch", result["failure"]["reason"])

    def test_integration_merges_the_exact_commit_that_was_gated(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.finish_task("a", "src/a.txt")
        self.gate_and_approve("a")
        gated_commit = self.git("rev-parse", f"swarm/{RUN_ID}/a")

        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 0, result)
        merged_parents = self.git("log", "--merges", "-1", "--format=%P").split()
        self.assertEqual(merged_parents[1], gated_commit)


class UntestedMergeTest(SwarmTestCase):
    def test_integration_branch_does_not_move_until_the_suite_has_passed(self):
        self.start_run([self.task("a", ["src/a.txt"]), self.task("b", ["src/b.txt", "BREAK"])])
        self.finish_task("a", "src/a.txt")
        self.write("BREAK", "", directory=self.worktree("b"))
        self.finish_task("b", "src/b.txt")
        self.gate_and_approve("a")
        self.gate_and_approve("b")
        self.swarm("note", RUN_ID, "about to integrate")
        self.tip_log.write_text("")

        self.swarm("integrate", RUN_ID)
        tips_seen_by_the_suite = self.tip_log.read_text().split()
        rejected_commit = self.git("rev-parse", f"swarm/{RUN_ID}/b")
        for tip in tips_seen_by_the_suite:
            contains_rejected = subprocess.run(["git", "-C", str(self.repo), "merge-base", "--is-ancestor", rejected_commit, tip])
            self.assertNotEqual(contains_rejected.returncode, 0, "the integration branch held an untested merge")

    def test_resume_after_a_crash_mid_integration_leaves_integration_untouched(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.finish_task("a", "src/a.txt")
        self.gate_and_approve("a")
        tip_before = self.git("rev-parse", INTEGRATION_BRANCH)
        trial_branch = f"swarm/{RUN_ID}/trial"
        self.git("checkout", "--quiet", "-B", trial_branch, INTEGRATION_BRANCH)
        self.git("merge", "--quiet", "--no-ff", "-m", "merge that was never tested", f"swarm/{RUN_ID}/a")

        code, result = self.swarm("resume", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.git("branch", "--show-current"), INTEGRATION_BRANCH)
        self.assertEqual(self.git("rev-parse", INTEGRATION_BRANCH), tip_before)
        self.assertNotIn(trial_branch, self.git("branch", "--format=%(refname:short)").splitlines())

        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["integrated"], ["a"])


class CloseRulesTest(SwarmTestCase):
    def test_done_is_refused_while_any_task_is_not_integrated(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        worktree = self.worktree("a")
        self.write("src/a.txt", "wrong\n", directory=worktree)
        self.git("commit", "--quiet", "--all", "-m", "a: wrong", directory=worktree)
        for _ in range(3):
            self.swarm("gate", RUN_ID, "a")
        self.write(f".swarm/{RUN_ID}/report.md", "# Report\n")

        code, result = self.swarm("status", RUN_ID)
        self.assertNotIn("done", " ".join(result["next"]))
        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 2, result)
        self.assertIn("Not integrated: a", result["error"])
        code, result = self.swarm("close", RUN_ID, "stopped")
        self.assertEqual(code, 0, result)


class ReplanOwnershipTest(SwarmTestCase):
    def test_rejects_a_new_task_that_overlaps_a_started_task(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.write_plan([self.task("b", ["src/*.txt"])])

        code, result = self.swarm("replan", RUN_ID)
        self.assertEqual(code, 2, result)
        self.assertIn("both own", result["error"])


class SetupFailureTest(SwarmTestCase):
    def test_failed_setup_removes_the_worktree_so_setup_runs_again(self):
        self.write(".gitignore", "local.env\n")
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "ignore local.env")
        self.write("local.env", "SECRET=1\n")
        setup = 'test -e "$SETUP_FLAG" && cp "$SWARM_ROOT/local.env" .'
        self.write_plan([self.task("a", ["src/a.txt"])], setup_command=setup)
        self.swarm("start", RUN_ID)

        code, result = self.swarm("fanout", RUN_ID)
        self.assertEqual(code, 2, result)
        self.assertFalse(self.worktree("a").exists())

        self.setup_flag.write_text("")
        code, result = self.swarm("fanout", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertTrue((self.worktree("a") / "local.env").exists())


if __name__ == "__main__":
    unittest.main()
