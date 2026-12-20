"""Runs the script-backed skills from an installed portable copy instead of the source tree.

The catalog is built, and the three script-backed skills are copied to a
folder with spaces in its path, outside any project. Selected end-to-end tests
of each skill then run against that copy with every CLAUDE_ variable removed
from the environment. Those tests create their own throwaway git repositories
and assert that the ledgers land there. Afterwards the installed copy must be
byte-for-byte what it was: a skill never writes into its own installation.

This is a relocation test. It shows the files work after being moved; it does
not show that any particular host finds or loads them.

Run from the repository root:

    python3 -m unittest discover -s tests/scripts
"""

import hashlib
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_skills.py"
INSTALL_FOLDER = "Agent Skills (installed copy)"
HOST_VARIABLE_PREFIX = "CLAUDE"

SWARM_TESTS = REPO_ROOT / "plugins" / "dev-swarm" / "tests" / "skills" / "dev-swarm" / "scripts" / "test_swarm.py"
REVIEW_TESTS = REPO_ROOT / "plugins" / "adversarial-review" / "tests" / "skills" / "adversarial-review" / "scripts" / "test_review.py"
CHECKS_TESTS = REPO_ROOT / "plugins" / "dev-standards" / "tests" / "skills" / "pr-review" / "test_checks.py"

# An interrupted run and its resume, a failed gate, and a merge that must not land untested.
SWARM_SELECTION = ["PreflightTest", "GateTest", "ResumeTest", "UntestedMergeTest"]
# Fixtures refused without approval, the packet built from bundled role files,
# a report refused without an independent challenge, and the missing second model.
REVIEW_SELECTION = ["SandboxTest.test_sandbox_and_run_wait_for_execution_approval", "ExportTest", "ReportTest.test_refuses_an_unchallenged_serious_finding", "ParticipationTest"]


def hash_tree(directory):
    """Returns the SHA-256 of every file under a folder, by relative path."""
    hashes = {}
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            hashes[path.relative_to(directory).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


@unittest.skipIf(sys.platform == "win32", "the skills' scripts and tests need a POSIX shell")
class RelocationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        base = pathlib.Path(cls.temporary.name)
        out = base / "dist"
        completed = subprocess.run([sys.executable, str(BUILD_SCRIPT), "build", str(out)], capture_output=True, text=True)
        if completed.returncode != 0:
            raise AssertionError(f"the repository does not build:\n{completed.stderr}")
        cls.install = base / INSTALL_FOLDER / "skills"
        shutil.copytree(out / "skills", cls.install)
        shutil.rmtree(out)
        cls.before = hash_tree(cls.install)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def run_suite(self, test_file, variable, script, selection):
        """Runs part of a skill's own test suite against the installed script, with no Claude variables set."""
        environment = {}
        for name, value in os.environ.items():
            if not name.startswith(HOST_VARIABLE_PREFIX):
                environment[name] = value
        environment[variable] = str(self.install / script)
        completed = subprocess.run([sys.executable, str(test_file), *selection], capture_output=True, text=True, env=environment)
        self.assertEqual(completed.returncode, 0, completed.stderr[-3000:])
        self.assertNotIn("Ran 0 tests", completed.stderr)

    def assert_install_untouched(self):
        """Expects the installed skills to hold exactly the files they started with."""
        self.assertEqual(hash_tree(self.install), self.before, "a script wrote into the skill installation")

    def test_the_install_path_has_spaces_and_sits_outside_the_repository(self):
        self.assertIn(" ", str(self.install))
        self.assertNotIn(REPO_ROOT, self.install.parents)

    def test_swarm_runs_resumes_and_gates_from_the_installed_copy(self):
        self.run_suite(SWARM_TESTS, "SWARM_SCRIPT_PATH", "dev-swarm/scripts/swarm.py", SWARM_SELECTION)
        self.assert_install_untouched()

    def test_review_runs_and_reads_its_role_files_from_the_installed_copy(self):
        self.run_suite(REVIEW_TESTS, "REVIEW_SCRIPT_PATH", "adversarial-review/scripts/review.py", REVIEW_SELECTION)
        self.assert_install_untouched()

    def test_pr_checks_run_against_a_stub_gh_from_the_installed_copy(self):
        self.run_suite(CHECKS_TESTS, "PR_CHECKS_SCRIPT_PATH", "pr-review/checks.sh", [])
        self.assert_install_untouched()

    def test_a_script_started_from_another_folder_uses_that_folder_as_the_project(self):
        with tempfile.TemporaryDirectory() as project:
            subprocess.run(["git", "init", "--quiet", project], check=True)
            environment = {"PATH": os.environ["PATH"], "HOME": project}
            completed = subprocess.run([sys.executable, str(self.install / "dev-swarm" / "scripts" / "swarm.py"), "status", "2026-12-19-none"], cwd=project, capture_output=True, text=True, env=environment)
            self.assertTrue(completed.stdout.startswith("{"), completed.stderr)
            self.assertNotIn(str(self.install), completed.stdout)
        self.assert_install_untouched()


if __name__ == "__main__":
    unittest.main()
