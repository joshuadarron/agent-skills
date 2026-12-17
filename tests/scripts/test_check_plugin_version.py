"""Tests for scripts/check_plugin_version.py, the PR version check for a changed plugin.

Each test builds a throwaway git repository with a base commit and a head commit.

Run from the repository root:

    python3 -m unittest discover -s tests/scripts
"""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_plugin_version.py"
PLUGIN = "demo"
MANIFEST = f"plugins/{PLUGIN}/.claude-plugin/plugin.json"


class VersionCheckTestCase(unittest.TestCase):
    """Builds a repository whose base commit has the demo plugin at 1.1.0."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = pathlib.Path(self.temporary.name)
        self.git("init", "--quiet", "--initial-branch", "main")
        self.git("config", "user.email", "ci@example.com")
        self.git("config", "user.name", "CI Test")
        self.write_manifest({"name": PLUGIN, "version": "1.1.0"})
        self.write(f"plugins/{PLUGIN}/skills/alpha/SKILL.md", "---\nname: alpha\ndescription: x\n---\n")
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "base")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *arguments):
        """Runs git in the test repository and returns its output."""
        completed = subprocess.run(["git", "-C", str(self.repo), *arguments], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return completed.stdout.strip()

    def write(self, relative_path, text):
        """Writes a file in the test repository."""
        path = self.repo / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def write_manifest(self, manifest):
        """Writes the demo plugin's manifest."""
        self.write(MANIFEST, json.dumps(manifest))

    def check(self):
        """Commits the working tree as head and runs the version check against the base."""
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "-m", "head")
        return subprocess.run([sys.executable, str(CHECK_SCRIPT), PLUGIN, self.base], cwd=self.repo, capture_output=True, text=True)

    def assert_refused(self, expected_message):
        """Expects the check to fail with a message."""
        completed = self.check()
        self.assertEqual(completed.returncode, 1, completed.stdout)
        self.assertIn(expected_message, completed.stdout)

    def assert_accepted(self, expected_message):
        """Expects the check to pass with a message."""
        completed = self.check()
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn(expected_message, completed.stdout)


class VersionCheckTest(VersionCheckTestCase):
    def test_accepts_a_higher_version(self):
        self.write_manifest({"name": PLUGIN, "version": "1.1.1"})
        self.assert_accepted("1.1.0 -> 1.1.1")

    def test_refuses_an_unchanged_version(self):
        self.assert_refused("still 1.1.0")

    def test_refuses_a_downgrade(self):
        self.write_manifest({"name": PLUGIN, "version": "1.0.0"})
        self.assert_refused("must be higher than 1.1.0")

    def test_refuses_a_missing_version(self):
        self.write_manifest({"name": PLUGIN})
        self.assert_refused("not a version")

    def test_refuses_a_version_that_is_not_semver(self):
        self.write_manifest({"name": PLUGIN, "version": "1.2"})
        self.assert_refused("not a version")

    def test_compares_numerically_not_as_text(self):
        self.write_manifest({"name": PLUGIN, "version": "1.10.0"})
        self.assert_accepted("1.1.0 -> 1.10.0")

    def test_refuses_a_missing_manifest_when_the_plugin_folder_remains(self):
        (self.repo / MANIFEST).unlink()
        self.assert_refused("has no .claude-plugin/plugin.json")

    def test_accepts_a_removed_plugin(self):
        self.git("rm", "-r", "--quiet", f"plugins/{PLUGIN}")
        self.assert_accepted("removed")

    def test_accepts_a_new_plugin(self):
        self.write("plugins/fresh/.claude-plugin/plugin.json", json.dumps({"name": "fresh", "version": "0.1.0"}))
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "head")
        completed = subprocess.run([sys.executable, str(CHECK_SCRIPT), "fresh", self.base], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stdout)
        self.assertIn("new at 0.1.0", completed.stdout)


if __name__ == "__main__":
    unittest.main()
