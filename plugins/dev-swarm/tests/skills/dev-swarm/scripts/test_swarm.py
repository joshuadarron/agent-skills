"""End-to-end tests for swarm.py. Each test drives the CLI against a throwaway git repository.

Run from the repository root:

    python3 plugins/dev-swarm/tests/skills/dev-swarm/scripts/test_swarm.py
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

SOURCE_SCRIPT_PATH = pathlib.Path(__file__).resolve().parents[4] / "skills" / "dev-swarm" / "scripts" / "swarm.py"
# The relocation test points this at an installed copy of the skill.
SCRIPT_PATH = pathlib.Path(os.environ.get("SWARM_SCRIPT_PATH", "") or SOURCE_SCRIPT_PATH)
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

    def write_plan(self, tasks, test_command="sh run_tests.sh", setup_command="", extra=None):
        """Writes plan.json and spec.md for the run. extra adds top-level plan keys."""
        plan = {"mode": "auto", "commands": {"test": test_command, "setup": setup_command}, "tasks": tasks}
        if extra is not None:
            plan.update(extra)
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


class AdversarialReviewTest(SwarmTestCase):
    """Regression tests for the findings of the adversarial review that reproduced against 0.2.1."""

    def commit_in_worktree(self, task_id, message, *git_arguments):
        """Runs a git command in a task's worktree, then commits everything."""
        worktree = self.worktree(task_id)
        if git_arguments:
            self.git(*git_arguments, directory=worktree)
        self.git("add", "--all", directory=worktree)
        self.git("commit", "--quiet", "-m", message, directory=worktree)

    def close_ready_run(self):
        """Runs one task to integration and writes the report, ready to close."""
        self.start_run([self.task("a", ["src/a.txt"])])
        self.finish_task("a", "src/a.txt")
        self.gate_and_approve("a")
        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 0, result)
        self.write(f".swarm/{RUN_ID}/report.md", "# Report\n")

    def test_adv_005_a_rename_out_of_an_unowned_file_fails_the_gate(self):
        self.start_run([self.task("a", ["src/a.txt", "src/moved.txt"])])
        self.write("src/a.txt", "a done\n", directory=self.worktree("a"))
        self.commit_in_worktree("a", "a: done and rename b", "mv", "src/b.txt", "src/moved.txt")

        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 1, result)
        self.assertIn("src/b.txt", result["failure"]["files"])

    def test_adv_006_review_rework_loop_ends_at_the_review_limit(self):
        self.start_run([self.task("a", ["src/a.txt"]), self.task("b", ["src/b.txt"])])
        self.finish_task("a", "src/a.txt")
        statuses = []
        for round_number in range(2):
            code, result = self.swarm("gate", RUN_ID, "a")
            self.assertEqual(code, 0, result)
            code, result = self.swarm("review", RUN_ID, "a", "changes_requested", "--findings", "still wrong")
            self.assertEqual(code, 0, result)
            statuses.append(result["status"])
            if result["status"] == "failed":
                break
            self.swarm("fanout", RUN_ID)
            self.write("src/a.txt", f"a done, round {round_number}\n", directory=self.worktree("a"))
            self.commit_in_worktree("a", f"a: rework {round_number}")
        self.assertEqual(statuses, ["changes_requested", "failed"])
        code, result = self.swarm("status", RUN_ID)
        self.assertIn("stop and ask: a hit the review limit", result["next"])

    def test_adv_007_a_folder_and_a_new_file_inside_it_overlap(self):
        self.write_plan([self.task("a", ["src/new/"]), self.task("b", ["src/new/file.txt"])])
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 1, result)
        self.assertIn("both own", result["problems"][0])

    def test_adv_007_disjoint_globs_still_pass(self):
        self.write_plan([self.task("a", ["src/*.ts"]), self.task("b", ["src/*.md"])])
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 0, result)

    def test_adv_010_close_refuses_to_run_off_the_integration_branch(self):
        self.close_ready_run()
        self.git("checkout", "--quiet", "-b", "elsewhere")
        elsewhere_before = self.git("rev-parse", "elsewhere")

        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 2, result)
        self.assertIn(INTEGRATION_BRANCH, result["error"])
        self.assertEqual(self.git("rev-parse", "elsewhere"), elsewhere_before)

    def test_adv_016_a_closed_run_refuses_commands_that_change_it(self):
        self.close_ready_run()
        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 0, result)

        for arguments in [["fanout", RUN_ID], ["gate", RUN_ID, "a"], ["integrate", RUN_ID], ["note", RUN_ID, "late"], ["close", RUN_ID, "stopped"]]:
            code, result = self.swarm(*arguments)
            self.assertEqual(code, 2, (arguments, result))
            self.assertIn("is closed", result["error"])
        code, result = self.swarm("status", RUN_ID)
        self.assertEqual(code, 0, result)

    def test_adv_020_baseline_runs_the_build(self):
        self.write(f".swarm/{RUN_ID}/plan.json", json.dumps({
            "mode": "auto",
            "commands": {"test": "sh run_tests.sh", "build": "echo build broken; exit 1"},
            "tasks": [self.task("a", ["src/a.txt"])],
        }))
        self.write(f".swarm/{RUN_ID}/spec.md", "# Spec\n")
        code, result = self.swarm("start", RUN_ID)
        self.assertEqual(code, 2, result)
        self.assertIn("Baseline build fails", result["error"])
        self.assertEqual(self.git("branch", "--show-current"), "main")

    def test_adv_021_a_broad_pattern_cannot_reach_the_ledger(self):
        self.start_run([self.task("a", ["src/a.txt", "*"])])
        worktree = self.worktree("a")
        self.write("src/a.txt", "a done\n", directory=worktree)
        self.write(f".swarm/{RUN_ID}/run.json", "{}\n", directory=worktree)
        self.commit_in_worktree("a", "a: done and rewrite the ledger")

        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 1, result)
        self.assertIn("ledger", result["failure"]["reason"])
        self.assertEqual(result["failure"]["files"], [f".swarm/{RUN_ID}/run.json"])

    def test_adv_022_an_empty_commit_fails_the_gate(self):
        task = self.task("a", ["src/a.txt"])
        task["check"] = "true"
        self.start_run([task])
        self.git("commit", "--quiet", "--allow-empty", "-m", "a: nothing", directory=self.worktree("a"))

        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 1, result)
        self.assertEqual(result["failure"]["reason"], "no file changes on the task branch")

    def test_adv_026_needs_human_survives_a_second_review(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.finish_task("a", "src/a.txt")
        self.swarm("gate", RUN_ID, "a")
        self.swarm("review", RUN_ID, "a", "changes_requested", "--findings", "rename x", "--needs-human", "touches auth")
        self.swarm("fanout", RUN_ID)
        self.write("src/a.txt", "a done again\n", directory=self.worktree("a"))
        self.commit_in_worktree("a", "a: rework")
        self.gate_and_approve("a")
        self.swarm("integrate", RUN_ID)
        self.write(f".swarm/{RUN_ID}/report.md", "# Report\n")

        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["needs_human"], [{"task": "a", "reason": "touches auth"}])

    def test_adv_034_rejects_a_blank_check_and_owns_given_as_a_string(self):
        blank_check = self.task("a", ["src/a.txt"])
        blank_check["check"] = "   "
        string_owns = self.task("b", ["src/b.txt"])
        string_owns["owns"] = "src/b.txt"
        self.write_plan([blank_check, string_owns])

        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 1, result)
        problems = " ".join(result["problems"])
        self.assertIn("Task a has no check", problems)
        self.assertIn("Task b: owns must be a list", problems)


class SwarmReviewTest(SwarmTestCase):
    """Regression tests for the R-numbered findings of the swarm review that were still open in 0.2.2."""

    def write_raw_plan(self, plan, run_id=RUN_ID):
        """Writes plan.json exactly as given, plus a spec."""
        self.write(f".swarm/{run_id}/plan.json", json.dumps(plan))
        self.write(f".swarm/{run_id}/spec.md", "# Spec\n")

    def test_r06_integration_rejections_are_capped(self):
        self.start_run([self.task("b", ["src/b.txt", "BREAK"])])
        worktree = self.worktree("b")
        self.write("BREAK", "", directory=worktree)
        self.finish_task("b", "src/b.txt")
        self.gate_and_approve("b")
        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 1, result)
        self.assertEqual(self.task_statuses(), {"b": "changes_requested"})

        self.swarm("fanout", RUN_ID)
        self.write("src/b.txt", "b done, still breaking\n", directory=worktree)
        self.git("commit", "--quiet", "--all", "-m", "b: rework", directory=worktree)
        self.gate_and_approve("b")
        self.swarm("integrate", RUN_ID)
        self.assertEqual(self.task_statuses(), {"b": "failed"})

    def test_r20_bracket_and_non_ascii_paths_pass_the_gate(self):
        task = self.task("a", ["app/[slug]/page.tsx", "src/café.txt"])
        task["check"] = "grep -q done 'app/[slug]/page.tsx'"
        self.start_run([task])
        worktree = self.worktree("a")
        self.write("app/[slug]/page.tsx", "done\n", directory=worktree)
        self.write("src/café.txt", "done\n", directory=worktree)
        self.git("add", "--all", directory=worktree)
        self.git("commit", "--quiet", "-m", "a: done", directory=worktree)

        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 0, result)

    def test_r04_lint_that_rewrites_files_fails_the_gate(self):
        self.write_raw_plan({
            "mode": "auto",
            "commands": {"test": "sh run_tests.sh", "lint": "echo fixed >> src/a.txt"},
            "tasks": [self.task("a", ["src/a.txt"])],
        })
        self.swarm("start", RUN_ID)
        self.swarm("fanout", RUN_ID)
        self.finish_task("a", "src/a.txt")

        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 1, result)
        self.assertIn("changed files", result["failure"]["reason"])

    def test_r26_rejects_limits_that_are_not_positive_integers(self):
        self.write_raw_plan({
            "commands": {"test": "sh run_tests.sh"},
            "limits": {"max_attempts": None, "command_timeout_seconds": "60"},
            "tasks": [self.task("a", ["src/a.txt"])],
        })
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 1, result)
        problems = " ".join(result["problems"])
        self.assertIn("limits.max_attempts", problems)
        self.assertIn("limits.command_timeout_seconds", problems)

    def test_r42_rejects_a_run_id_with_a_slash(self):
        nested_id = "2026-12-16/demo"
        self.write_raw_plan({"commands": {"test": "sh run_tests.sh"}, "tasks": [self.task("a", ["src/a.txt"])]}, run_id=nested_id)
        code, result = self.swarm("validate", nested_id)
        self.assertEqual(code, 1, result)
        self.assertIn("Run id", result["problems"][0])

    def test_r41_a_malformed_ledger_still_answers_in_json(self):
        self.write(f".swarm/{RUN_ID}/run.json", json.dumps({"schema_version": 2}))
        code, result = self.swarm("status", RUN_ID)
        self.assertEqual(code, 2, result)
        self.assertIn("run.json", result["error"])


class CloseInvariantTest(SwarmTestCase):
    """close checks the repository itself, not only the ledger, before it reports a result."""

    def ready_to_close(self):
        """Runs one task to integration and writes the report."""
        self.start_run([self.task("a", ["src/a.txt"])])
        self.finish_task("a", "src/a.txt")
        self.gate_and_approve("a")
        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 0, result)
        self.write(f".swarm/{RUN_ID}/report.md", "# Report\n")

    def test_reports_the_invariants_it_checked(self):
        self.ready_to_close()
        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["invariants"], {
            "on_integration_branch": True,
            "checkout_clean": True,
            "integrated_commits_on_branch": True,
            "suite_passed_on_final_commit": True,
        })

    def test_refuses_a_dirty_checkout(self):
        self.ready_to_close()
        self.write("src/c.txt", "stray edit\n")
        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 2, result)
        self.assertIn("uncommitted changes", result["error"])

    def test_refuses_an_untested_commit_on_the_integration_branch(self):
        self.ready_to_close()
        self.write("src/c.txt", "committed by hand\n")
        self.git("commit", "--quiet", "--all", "-m", "hand edit on integration")
        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 2, result)
        self.assertIn("suite has not passed on the final commit", result["error"])

    def test_refuses_when_an_integrated_task_is_missing_from_the_branch(self):
        self.ready_to_close()
        self.git("reset", "--quiet", "--hard", "HEAD~2")
        self.git("checkout", "ORIG_HEAD", "--", ".swarm")
        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 2, result)
        self.assertIn("not on", result["error"])


class EscalationTest(SwarmTestCase):
    """A worker can stop mid-task with a question and continue on the lead's ruling."""

    def test_escalate_records_the_question_without_using_an_attempt(self):
        self.start_run([self.task("a", ["src/a.txt"])])

        code, result = self.swarm("escalate", RUN_ID, "a", "Should a.txt keep its trailing newline?")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.task_statuses()["a"], "escalated")
        code, result = self.swarm("status", RUN_ID)
        self.assertEqual(result["tasks"][0]["attempts"], 0)
        self.assertIn("rule a", " ".join(result["next"]))

        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 2, result)

    def test_a_ruling_reaches_the_brief_and_reopens_the_task(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.swarm("escalate", RUN_ID, "a", "Should a.txt keep its trailing newline?")

        code, result = self.swarm("rule", RUN_ID, "a", "Keep the trailing newline.")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.task_statuses()["a"], "running")
        brief = (self.repo / ".swarm" / RUN_ID / "tasks" / "a.md").read_text()
        self.assertIn("Should a.txt keep its trailing newline?", brief)
        self.assertIn("Keep the trailing newline.", brief)

        self.finish_task("a", "src/a.txt")
        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 0, result)

    def test_escalating_keeps_uncommitted_work(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.write("src/a.txt", "half done\n", directory=self.worktree("a"))

        code, result = self.swarm("escalate", RUN_ID, "a", "Which format?")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.git("status", "--porcelain", directory=self.worktree("a")), "")
        self.assertEqual(self.git("show", "HEAD:src/a.txt", directory=self.worktree("a")), "half done")

    def test_escalations_are_capped(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        for number in range(2):
            self.swarm("escalate", RUN_ID, "a", f"Question {number}?")
            self.swarm("rule", RUN_ID, "a", f"Ruling {number}.")

        code, result = self.swarm("escalate", RUN_ID, "a", "Question 3?")
        self.assertEqual(code, 1, result)
        self.assertEqual(self.task_statuses()["a"], "failed")
        code, result = self.swarm("status", RUN_ID)
        self.assertIn("stop and ask", " ".join(result["next"]))
        self.assertIn("escalation", (self.repo / ".swarm" / RUN_ID / "run.json").read_text())

    def test_a_ruling_can_fail_the_task_for_the_lead_to_split(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.swarm("escalate", RUN_ID, "a", "This also needs src/b.txt. Can I change it?")

        code, result = self.swarm("rule", RUN_ID, "a", "Out of scope for this task.", "--fail")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.task_statuses()["a"], "failed")

    def test_rule_is_refused_for_a_task_without_an_open_question(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        code, result = self.swarm("rule", RUN_ID, "a", "Nothing was asked.")
        self.assertEqual(code, 2, result)


class ExternalReviewTest(SwarmTestCase):
    """An optional external reviewer (CodeRabbit, say) must pass the integration PR before close done."""

    def run_to_integration(self, tasks, extra):
        """Runs every task of the first wave to integration and writes the report."""
        self.write_plan(tasks, extra=extra)
        self.swarm("start", RUN_ID)
        self.swarm("fanout", RUN_ID)
        for task in tasks:
            self.finish_task(task["id"], task["owns"][0])
            self.gate_and_approve(task["id"])
        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 0, result)
        self.write(f".swarm/{RUN_ID}/report.md", "# Report\n")

    def test_close_done_waits_for_a_passing_external_review(self):
        self.run_to_integration([self.task("a", ["src/a.txt"])], {"external_review": "coderabbit"})

        code, result = self.swarm("status", RUN_ID)
        self.assertIn("external-review", " ".join(result["next"]))
        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 2, result)
        self.assertIn("coderabbit", result["error"])

        code, result = self.swarm("external-review", RUN_ID, "pass")
        self.assertEqual(code, 0, result)
        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 0, result)

    def test_external_changes_need_a_fix_wave_and_a_fresh_review(self):
        self.run_to_integration([self.task("a", ["src/a.txt"])], {"external_review": "coderabbit"})

        code, result = self.swarm("external-review", RUN_ID, "changes_requested", "--findings", "b.txt is stale")
        self.assertEqual(code, 0, result)
        self.assertIn("replan", " ".join(result["next"]))

        self.write_plan([self.task("a", ["src/a.txt"]), self.task("b", ["src/b.txt"], wave=2)], extra={"external_review": "coderabbit"})
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "plan the fix wave")
        self.swarm("replan", RUN_ID)
        self.swarm("fanout", RUN_ID)
        self.finish_task("b", "src/b.txt")
        self.gate_and_approve("b")
        code, result = self.swarm("integrate", RUN_ID)
        self.assertEqual(code, 0, result)

        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 2, result)
        self.swarm("external-review", RUN_ID, "pass")
        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 0, result)

    def test_external_rounds_are_capped(self):
        self.run_to_integration([self.task("a", ["src/a.txt"])], {"external_review": "coderabbit", "limits": {"max_external_rounds": 1}})

        code, result = self.swarm("external-review", RUN_ID, "changes_requested", "--findings", "still wrong")
        self.assertEqual(code, 1, result)
        self.assertIn("stop and ask", " ".join(result["next"]))
        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 2, result)
        code, result = self.swarm("close", RUN_ID, "stopped")
        self.assertEqual(code, 0, result)

    def test_external_review_waits_until_every_task_is_integrated(self):
        self.write_plan([self.task("a", ["src/a.txt"])], extra={"external_review": "coderabbit"})
        self.swarm("start", RUN_ID)
        self.swarm("fanout", RUN_ID)
        code, result = self.swarm("external-review", RUN_ID, "pass")
        self.assertEqual(code, 2, result)

    def test_external_review_is_refused_when_the_plan_has_none(self):
        self.run_to_integration([self.task("a", ["src/a.txt"])], {})
        code, result = self.swarm("external-review", RUN_ID, "pass")
        self.assertEqual(code, 2, result)
        self.assertIn("external_review", result["error"])

    def test_rejects_a_blank_external_reviewer(self):
        self.write_plan([self.task("a", ["src/a.txt"])], extra={"external_review": " "})
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 1, result)
        self.assertIn("external_review", " ".join(result["problems"]))


class DeepReviewTest(SwarmTestCase):
    """A task marked review_depth deep needs the outside reviewer's pass on its exact gated commit."""

    def start_deep_run(self, limits=None):
        """Starts a run with deep task a and standard task b in one wave."""
        deep = self.task("a", ["src/a.txt"])
        deep["review_depth"] = "deep"
        extra = {"external_review": "coderabbit"}
        if limits is not None:
            extra["limits"] = limits
        self.write_plan([deep, self.task("b", ["src/b.txt"])], extra=extra)
        code, result = self.swarm("start", RUN_ID)
        self.assertEqual(code, 0, result)
        self.swarm("fanout", RUN_ID)

    def rework_and_gate(self, text):
        """Reopens task a, commits new work and gates it again."""
        self.swarm("fanout", RUN_ID)
        worktree = self.worktree("a")
        self.write("src/a.txt", text, directory=worktree)
        self.git("commit", "--quiet", "--all", "-m", "a: rework", directory=worktree)
        code, result = self.swarm("gate", RUN_ID, "a")
        self.assertEqual(code, 0, result)

    def test_approval_waits_for_the_outside_reviewer(self):
        self.start_deep_run()
        self.finish_task("a", "src/a.txt")
        self.swarm("gate", RUN_ID, "a")

        code, result = self.swarm("status", RUN_ID)
        self.assertIn("external-review <run-id> pass|changes_requested --task a", " ".join(result["next"]))
        code, result = self.swarm("review", RUN_ID, "a", "approve")
        self.assertEqual(code, 2, result)
        self.assertIn("coderabbit", result["error"])

        code, result = self.swarm("external-review", RUN_ID, "pass", "--task", "a")
        self.assertEqual(code, 0, result)
        code, result = self.swarm("review", RUN_ID, "a", "approve")
        self.assertEqual(code, 0, result)

    def test_standard_tasks_skip_the_outside_reviewer(self):
        self.start_deep_run()
        self.finish_task("b", "src/b.txt")
        self.gate_and_approve("b")

        code, result = self.swarm("external-review", RUN_ID, "pass", "--task", "b")
        self.assertEqual(code, 2, result)
        self.assertIn("review_depth", result["error"])

    def test_outside_changes_send_the_task_back_and_a_pass_only_counts_for_its_commit(self):
        self.start_deep_run()
        self.finish_task("a", "src/a.txt")
        self.swarm("gate", RUN_ID, "a")

        code, result = self.swarm("external-review", RUN_ID, "changes_requested", "--task", "a", "--findings", "token is logged")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.task_statuses()["a"], "changes_requested")

        self.rework_and_gate("a done, token redacted\n")
        brief = (self.repo / ".swarm" / RUN_ID / "tasks" / "a.md").read_text()
        self.assertIn("token is logged", brief)
        code, result = self.swarm("review", RUN_ID, "a", "approve")
        self.assertEqual(code, 2, result)

        self.swarm("external-review", RUN_ID, "pass", "--task", "a")
        code, result = self.swarm("review", RUN_ID, "a", "approve")
        self.assertEqual(code, 0, result)

    def test_outside_rounds_on_a_task_are_capped(self):
        self.start_deep_run(limits={"max_external_rounds": 1})
        self.finish_task("a", "src/a.txt")
        self.swarm("gate", RUN_ID, "a")

        code, result = self.swarm("external-review", RUN_ID, "changes_requested", "--task", "a", "--findings", "still leaks")
        self.assertEqual(code, 1, result)
        self.assertEqual(self.task_statuses()["a"], "failed")
        self.assertIn("external review", (self.repo / ".swarm" / RUN_ID / "run.json").read_text())

    def test_task_review_is_refused_before_the_gate(self):
        self.start_deep_run()
        code, result = self.swarm("external-review", RUN_ID, "pass", "--task", "a")
        self.assertEqual(code, 2, result)

    def test_rejects_an_unknown_review_depth(self):
        task = self.task("a", ["src/a.txt"])
        task["review_depth"] = "thorough"
        self.write_plan([task], extra={"external_review": "coderabbit"})
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 1, result)
        self.assertIn("review_depth", " ".join(result["problems"]))

    def test_rejects_a_deep_task_without_an_outside_reviewer(self):
        task = self.task("a", ["src/a.txt"])
        task["review_depth"] = "deep"
        self.write_plan([task])
        code, result = self.swarm("validate", RUN_ID)
        self.assertEqual(code, 1, result)
        self.assertIn("external_review", " ".join(result["problems"]))


class PreflightTest(SwarmTestCase):
    """preflight checks the baseline before routing, so a flaky or red suite never reaches tier 2."""

    FLAKY_COMMAND = 'count=$(cat "$SUITE_COUNTER" 2>/dev/null | wc -l); echo run >> "$SUITE_COUNTER"; [ "$count" -eq 0 ]'

    def test_a_passing_baseline_opens_tier_2_and_writes_nothing_in_the_work_tree(self):
        code, result = self.swarm("preflight", "--test", "sh run_tests.sh")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["baseline"], "passing")
        self.assertIn("start", " ".join(result["next"]))
        self.assertEqual(self.suite_run_count(), 2)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")

    def test_a_flaky_baseline_sends_the_lead_to_tier_0(self):
        code, result = self.swarm("preflight", "--test", self.FLAKY_COMMAND)
        self.assertEqual(code, 1, result)
        self.assertEqual(result["baseline"], "flaky")
        next_steps = " ".join(result["next"])
        self.assertIn("tier 0", next_steps)
        self.assertIn("name the flaky test", next_steps)
        self.assertIn("leave .swarm/ alone", next_steps)
        self.assertFalse((self.repo / ".swarm").exists())

    def test_a_red_baseline_closes_tier_2(self):
        self.write("BREAK", "")
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "break the suite")
        code, result = self.swarm("preflight", "--test", "sh run_tests.sh")
        self.assertEqual(code, 1, result)
        self.assertEqual(result["baseline"], "red")
        self.assertIn("tier 0", " ".join(result["next"]))

    def test_a_failing_build_closes_tier_2(self):
        code, result = self.swarm("preflight", "--test", "sh run_tests.sh", "--build", "exit 1")
        self.assertEqual(code, 1, result)
        self.assertEqual(result["baseline"], "build_failed")

    def test_refuses_a_dirty_checkout(self):
        self.write("src/a.txt", "edited\n")
        code, result = self.swarm("preflight", "--test", "sh run_tests.sh")
        self.assertEqual(code, 2, result)
        self.assertIn("uncommitted changes", result["error"])

    def test_start_reuses_a_passing_preflight(self):
        self.swarm("preflight", "--test", "sh run_tests.sh")
        self.write_plan([self.task("a", ["src/a.txt"])])

        code, result = self.swarm("start", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["baseline"], "reused from preflight")
        self.assertEqual(self.suite_run_count(), 2)

    def test_start_runs_the_baseline_again_when_the_code_changed(self):
        self.swarm("preflight", "--test", "sh run_tests.sh")
        self.write("src/c.txt", "changed after preflight\n")
        self.git("commit", "--quiet", "--all", "-m", "change after preflight")
        self.write_plan([self.task("a", ["src/a.txt"])])

        code, result = self.swarm("start", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["baseline"], "ran twice")
        self.assertEqual(self.suite_run_count(), 4)

    def test_start_runs_the_baseline_again_when_the_commands_differ(self):
        self.swarm("preflight", "--test", "sh ./run_tests.sh")
        self.write_plan([self.task("a", ["src/a.txt"])])

        code, result = self.swarm("start", RUN_ID)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.suite_run_count(), 4)


class CloseNextStepTest(SwarmTestCase):
    """close done tells the lead the suite already passed, so it opens the PR instead of testing again."""

    def test_close_done_names_the_tested_commit_and_the_pull_request(self):
        self.start_run([self.task("a", ["src/a.txt"])])
        self.finish_task("a", "src/a.txt")
        self.gate_and_approve("a")
        self.swarm("integrate", RUN_ID)
        self.write(f".swarm/{RUN_ID}/report.md", "# Report\n")

        code, result = self.swarm("close", RUN_ID, "done")
        self.assertEqual(code, 0, result)
        next_steps = " ".join(result["next"])
        self.assertIn(f"open a PR from {INTEGRATION_BRANCH} to main", next_steps)
        self.assertIn(self.git("rev-parse", "--short=12", "HEAD"), next_steps)
        self.assertIn("do not run it again", next_steps)


if __name__ == "__main__":
    unittest.main()
