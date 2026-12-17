"""Tests for scripts/package-skills.sh and scripts/validate_skill.py.

Each test builds a throwaway plugin folder and runs the real script on it.

Run from the repository root:

    python3 -m unittest discover -s tests/scripts
"""

import pathlib
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
PACKAGE_SCRIPT = REPO_ROOT / "scripts" / "package-skills.sh"
VALIDATE_SCRIPT = REPO_ROOT / "scripts" / "validate_skill.py"

GOOD_SKILL = """---
name: {name}
description: Does one thing. Use when asked to do that thing.
---

# {name}

Body text.
"""


class PackagingTestCase(unittest.TestCase):
    """Builds a plugin folder with one valid skill and an output folder."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = pathlib.Path(self.temporary.name)
        self.plugin = base / "plugin"
        self.out = base / "dist"
        self.write_skill("alpha", GOOD_SKILL.format(name="alpha"))

    def write_skill(self, folder, text):
        """Writes a SKILL.md into a skill folder of the plugin."""
        skill_dir = self.plugin / "skills" / folder
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(text)
        return skill_dir

    def package(self):
        """Runs package-skills.sh and returns the completed process."""
        return subprocess.run(["bash", str(PACKAGE_SCRIPT), str(self.plugin), str(self.out)], capture_output=True, text=True)

    def zips(self):
        """Returns the archive names in the output folder."""
        if not self.out.exists():
            return []
        names = []
        for path in sorted(self.out.glob("*.zip")):
            names.append(path.name)
        return names

    def assert_rejected(self, text, expected_message):
        """Packages a plugin whose second skill has the given SKILL.md and expects a refusal and no archives."""
        self.write_skill("beta", text)
        completed = self.package()
        self.assertNotEqual(completed.returncode, 0, completed.stdout)
        self.assertIn(expected_message, completed.stderr)
        self.assertEqual(self.zips(), [])


class ValidSkillTest(PackagingTestCase):
    def test_packages_a_valid_skill_with_the_folder_as_archive_root(self):
        completed = self.package()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        with zipfile.ZipFile(self.out / "alpha.zip") as archive:
            self.assertIn("alpha/SKILL.md", archive.namelist())

    def test_accepts_quoted_values_and_allowed_keys(self):
        self.write_skill("beta", '---\nname: "beta"\ndescription: \'Quoted, with a colon: fine.\'\nallowed-tools: Bash(python3 *)\nlicense: MIT\n---\n\nBody.\n')
        completed = self.package()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.zips(), ["alpha.zip", "beta.zip"])

    def test_every_skill_in_the_repository_passes(self):
        completed = subprocess.run([sys.executable, str(VALIDATE_SCRIPT), *sorted(str(path) for path in REPO_ROOT.glob("plugins/*/skills/*"))], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)


class InvalidSkillTest(PackagingTestCase):
    def test_rejects_a_description_that_is_only_in_the_body(self):
        self.assert_rejected("---\nname: beta\n---\n\ndescription: not frontmatter\n", "no description")

    def test_rejects_an_empty_description(self):
        self.assert_rejected("---\nname: beta\ndescription:\n---\n\nBody.\n", "no description")

    def test_rejects_frontmatter_that_is_never_closed(self):
        self.assert_rejected("---\nname: beta\ndescription: Does a thing.\n\nBody without a closing line.\n", "never closed")

    def test_rejects_a_line_that_is_not_key_value(self):
        self.assert_rejected("---\nname: beta\ndescription: Does a thing.\nthis is not yaml\n---\n\nBody.\n", "not a key: value line")

    def test_rejects_a_key_the_app_does_not_accept(self):
        self.assert_rejected("---\nname: beta\ndescription: Does a thing.\nversion: 1\n---\n\nBody.\n", "'version' is not an allowed frontmatter key")

    def test_rejects_a_name_that_does_not_match_its_folder(self):
        self.assert_rejected("---\nname: gamma\ndescription: Does a thing.\n---\n\nBody.\n", "folder is 'beta'")

    def test_rejects_an_em_dash_in_skill_text(self):
        self.assert_rejected("---\nname: beta\ndescription: Does a thing.\n---\n\nBody \u2014 with a dash.\n", "em-dash")

    def test_rejects_a_missing_skill_file(self):
        (self.plugin / "skills" / "beta").mkdir(parents=True)
        completed = self.package()
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("no SKILL.md", completed.stderr)
        self.assertEqual(self.zips(), [])


class OutputFolderTest(PackagingTestCase):
    def test_a_rerun_removes_archives_of_skills_that_no_longer_exist(self):
        self.write_skill("beta", GOOD_SKILL.format(name="beta"))
        self.package()
        self.assertEqual(self.zips(), ["alpha.zip", "beta.zip"])

        (self.plugin / "skills" / "beta" / "SKILL.md").unlink()
        (self.plugin / "skills" / "beta").rmdir()
        completed = self.package()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.zips(), ["alpha.zip"])

    def test_files_other_than_archives_are_left_alone(self):
        self.out.mkdir()
        (self.out / "notes.txt").write_text("keep me\n")
        self.package()
        self.assertTrue((self.out / "notes.txt").exists())


if __name__ == "__main__":
    unittest.main()
