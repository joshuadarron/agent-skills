"""Tests for scripts/release-plugins.sh. A stub gh records what would be published; nothing is.

Each test copies the scripts, manifests and plugins into a temporary root and
runs the release script there, the way the workflow does from a checkout.

Run from the repository root:

    python3 -m unittest discover -s tests/scripts
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

STUB_GH = """#!/bin/bash
echo "$*" >> "$STUB_GH_DIR/calls.log"
if [ "$1 $2" = "release view" ]; then
  grep -qx "$3" "$STUB_GH_DIR/existing-tags"
  exit $?
fi
if [ "$1 $2" = "release create" ]; then
  exit 0
fi
echo "stub gh: unexpected call: $*" >&2
exit 1
"""


@unittest.skipIf(sys.platform == "win32", "release-plugins.sh needs a POSIX shell")
class ReleaseTestCase(unittest.TestCase):
    """Copies the repository's release inputs into a root that a test can break."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = pathlib.Path(self.temporary.name)
        self.root = base / "repo"
        self.stage = base / "stage"
        self.stub_dir = base / "stub"
        self.bin = base / "bin"
        self.stub_dir.mkdir()
        self.bin.mkdir()
        (self.stub_dir / "existing-tags").write_text("")
        stub = self.bin / "gh"
        stub.write_text(STUB_GH)
        stub.chmod(0o755)

        shutil.copytree(REPO_ROOT / ".claude-plugin", self.root / ".claude-plugin")
        shutil.copytree(REPO_ROOT / "scripts", self.root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO_ROOT / "plugins", self.root / "plugins", ignore=shutil.ignore_patterns("tests", "evals", "__pycache__"))

    def release(self, *arguments):
        """Runs release-plugins.sh from the fixture root with the stub gh first on PATH."""
        environment = dict(os.environ)
        environment["PATH"] = f"{self.bin}{os.pathsep}{environment['PATH']}"
        environment["STUB_GH_DIR"] = str(self.stub_dir)
        environment["RELEASE_TARGET"] = "abc123"
        return subprocess.run(["bash", "scripts/release-plugins.sh", *arguments], cwd=self.root, capture_output=True, text=True, env=environment)

    def version(self, plugin):
        """Returns a plugin's version from its manifest."""
        return json.loads((self.root / "plugins" / plugin / ".claude-plugin" / "plugin.json").read_text())["version"]

    def gh_calls(self, prefix):
        """Returns the recorded gh calls that start with a prefix."""
        log = self.stub_dir / "calls.log"
        if not log.exists():
            return []
        return [call for call in log.read_text().splitlines() if call.startswith(prefix)]

    def break_skill(self, collection, name):
        """Adds a link to a missing file to one skill."""
        with open(self.root / "plugins" / collection / "skills" / name / "SKILL.md", "a", encoding="utf-8") as handle:
            handle.write("\nSee [the missing file](references/gone.md).\n")


class DryRunTest(ReleaseTestCase):
    def test_dry_run_stages_every_archive_and_never_calls_gh(self):
        completed = self.release("--dry-run", str(self.stage), "daily-brief", "dev-swarm")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn(f"dry-run: would publish daily-brief-v{self.version('daily-brief')} with daily-brief.zip tracker-update.zip", completed.stdout)
        self.assertIn(f"dry-run: would publish dev-swarm-v{self.version('dev-swarm')} with dev-swarm.zip", completed.stdout)
        self.assertTrue((self.stage / "daily-brief" / "tracker-update.zip").is_file())
        self.assertIn("## Install", (self.stage / "dev-swarm.notes.md").read_text())
        self.assertEqual(self.gh_calls(""), [])

    def test_a_folder_that_is_not_a_plugin_is_skipped(self):
        completed = self.release("--dry-run", str(self.stage), "no-such-plugin")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("Skipping no-such-plugin", completed.stdout)
        self.assertIn("Nothing to release", completed.stdout)


class PublishTest(ReleaseTestCase):
    def test_publishes_one_release_per_plugin_under_the_existing_tag_scheme(self):
        completed = self.release(str(self.stage), "daily-brief", "dev-swarm")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        created = self.gh_calls("release create")
        self.assertEqual(len(created), 2)
        tag = f"daily-brief-v{self.version('daily-brief')}"
        self.assertTrue(created[0].startswith(f"release create {tag} "), created[0])
        self.assertIn("daily-brief/daily-brief.zip", created[0])
        self.assertIn("daily-brief/tracker-update.zip", created[0])
        self.assertIn(f"--title daily-brief v{self.version('daily-brief')}", created[0])
        self.assertIn("--target abc123", created[0])

    def test_a_version_that_already_has_a_release_is_not_published_again(self):
        (self.stub_dir / "existing-tags").write_text(f"dev-swarm-v{self.version('dev-swarm')}\n")
        completed = self.release(str(self.stage), "daily-brief", "dev-swarm")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("already exists, skipping", completed.stdout)
        created = self.gh_calls("release create")
        self.assertEqual(len(created), 1)
        self.assertIn("daily-brief-v", created[0])


class BlockedReleaseTest(ReleaseTestCase):
    def test_a_broken_skill_in_a_pending_plugin_publishes_nothing(self):
        self.break_skill("dev-swarm", "dev-swarm")
        completed = self.release(str(self.stage), "daily-brief", "dev-swarm")
        self.assertNotEqual(completed.returncode, 0, completed.stdout)
        self.assertIn("nothing was published", completed.stderr)
        self.assertEqual(self.gh_calls("release create"), [])

    def test_a_broken_skill_in_another_plugin_publishes_nothing(self):
        self.break_skill("gtm-writing", "opinion-essay")
        completed = self.release(str(self.stage), "daily-brief")
        self.assertNotEqual(completed.returncode, 0, completed.stdout)
        self.assertIn("references/gone.md", completed.stderr)
        self.assertEqual(self.gh_calls("release create"), [])

    def test_an_unparseable_description_publishes_nothing(self):
        skill_file = self.root / "plugins" / "daily-brief" / "skills" / "tracker-update" / "SKILL.md"
        text = skill_file.read_text(encoding="utf-8")
        skill_file.write_text(text.replace("description: Apply work changes", "description: Apply work: changes", 1), encoding="utf-8")
        completed = self.release(str(self.stage), "daily-brief")
        self.assertNotEqual(completed.returncode, 0, completed.stdout)
        self.assertIn("not valid YAML", completed.stderr)
        self.assertEqual(self.gh_calls("release create"), [])


if __name__ == "__main__":
    unittest.main()
