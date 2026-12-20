"""Tests for the YAML frontmatter parsing in scripts/validate_skill.py.

Each test writes a throwaway skill folder and runs the real validator on it.
The two fixtures in tests/fixtures/frontmatter are the frontmatter blocks that
shipped in dev-swarm 0.3.2 and daily-brief 1.0.0: the old line matcher
accepted them and a YAML parser does not. They stay as negative examples.

Run from the repository root:

    python3 -m unittest discover -s tests/scripts
"""

import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
VALIDATE_SCRIPT = REPO_ROOT / "scripts" / "validate_skill.py"
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "frontmatter"
BODY = "\n# Skill\n\nBody text.\n"


class ValidatorTestCase(unittest.TestCase):
    """Writes skill folders under a temporary plugin and validates them."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = pathlib.Path(self.temporary.name)

    def write_skill(self, folder, frontmatter, parent="skills"):
        """Writes a SKILL.md made of the given frontmatter lines and a fixed body."""
        skill_dir = self.base / parent / folder
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text("---\n" + frontmatter + "---\n" + BODY, encoding="utf-8")
        return skill_dir

    def validate(self, *skill_dirs):
        """Runs the validator and returns the completed process."""
        return subprocess.run([sys.executable, str(VALIDATE_SCRIPT), *(str(path) for path in skill_dirs)], capture_output=True, text=True)

    def assert_accepted(self, frontmatter):
        """Expects a skill named beta with this frontmatter to pass."""
        completed = self.validate(self.write_skill("beta", frontmatter))
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def assert_rejected(self, frontmatter, *expected_messages):
        """Expects a skill named beta with this frontmatter to fail with every message."""
        completed = self.validate(self.write_skill("beta", frontmatter))
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        for message in expected_messages:
            self.assertIn(message, completed.stderr)
        return completed.stderr


class OriginalFailureTest(ValidatorTestCase):
    def assert_fixture_rejected(self, fixture_name, folder):
        """Validates a skill whose SKILL.md is a shipped frontmatter block and expects a YAML error on line 3."""
        skill_dir = self.base / "skills" / folder
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text((FIXTURES / fixture_name).read_text(encoding="utf-8") + BODY, encoding="utf-8")
        completed = self.validate(skill_dir)
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        self.assertIn("line 3", completed.stderr)
        self.assertIn("not valid YAML", completed.stderr)
        self.assertIn("quoted or folded", completed.stderr)

    def test_rejects_the_dev_swarm_description_with_an_unquoted_colon(self):
        self.assert_fixture_rejected("dev-swarm-0.3.2.md", "dev-swarm")

    def test_rejects_the_daily_brief_description_with_an_unquoted_colon(self):
        self.assert_fixture_rejected("daily-brief-1.0.0.md", "daily-brief")


class AcceptedFrontmatterTest(ValidatorTestCase):
    def test_accepts_a_double_quoted_description_with_a_colon(self):
        self.assert_accepted('name: beta\ndescription: "Past day: gather, then write."\n')

    def test_accepts_a_single_quoted_description_with_a_colon(self):
        self.assert_accepted("name: beta\ndescription: 'Past day: gather, then write.'\n")

    def test_accepts_a_folded_description_with_a_colon(self):
        self.assert_accepted("name: beta\ndescription: >-\n  Use when work might split: decides\n  whether to fan out.\n")

    def test_accepts_every_allowed_key_with_string_metadata(self):
        self.assert_accepted(
            'name: beta\ndescription: Does a thing.\nlicense: MIT\ncompatibility: "Needs a shell."\n'
            'allowed-tools: Bash(python3 *)\nmetadata:\n  parallel-requires: "shell,git"\n  fallback: "single-agent"\n  author: "someone"\n'
        )


class StructureTest(ValidatorTestCase):
    def test_rejects_a_duplicate_key(self):
        self.assert_rejected("name: beta\ndescription: One.\ndescription: Two.\n", "line 4", "sets 'description' twice")

    def test_rejects_a_duplicate_metadata_key(self):
        self.assert_rejected('name: beta\ndescription: One.\nmetadata:\n  a: "1"\n  a: "2"\n', "line 6", "metadata", "sets 'a' twice")

    def test_rejects_an_explicit_tag(self):
        self.assert_rejected("name: beta\ndescription: !!python/object/apply:os.system ['true']\n", "explicit tag")

    def test_rejects_a_custom_tag(self):
        self.assert_rejected("name: beta\ndescription: !secret hidden\n", "line 3", "explicit tag")

    def test_rejects_anchors_and_aliases(self):
        self.assert_rejected("name: &n beta\ndescription: *n\n", "an anchor", "an alias")

    def test_rejects_frontmatter_that_is_a_list(self):
        self.assert_rejected("- name: beta\n- description: One.\n", "must be a mapping")

    def test_rejects_a_key_that_is_not_allowed_and_names_its_line(self):
        self.assert_rejected("name: beta\ndescription: One.\nversion: \"1\"\n", "line 4", "version", "not an allowed frontmatter key")


class NameTest(ValidatorTestCase):
    def assert_name_rejected(self, name):
        """Expects a skill whose folder and name are both this value to fail the naming rule."""
        completed = self.validate(self.write_skill(name, f"name: {name}\ndescription: One.\n"))
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        self.assertIn("name must be lowercase letters, digits and single hyphens", completed.stderr)

    def test_rejects_uppercase(self):
        self.assert_name_rejected("Beta")

    def test_rejects_consecutive_hyphens(self):
        self.assert_name_rejected("be--ta")

    def test_rejects_a_trailing_hyphen(self):
        self.assert_name_rejected("beta-")

    def test_rejects_an_underscore(self):
        self.assert_name_rejected("be_ta")

    def test_rejects_a_name_over_64_characters(self):
        self.assert_name_rejected("a" * 65)

    def test_rejects_a_missing_name(self):
        self.assert_rejected("description: One.\n", "has no name")

    def test_rejects_a_name_that_differs_from_the_folder(self):
        self.assert_rejected("name: gamma\ndescription: One.\n", "line 2", "name", "folder is 'beta'")


class FieldTypeTest(ValidatorTestCase):
    def test_rejects_a_missing_description(self):
        self.assert_rejected("name: beta\n", "description", "has no description")

    def test_rejects_an_empty_description(self):
        self.assert_rejected('name: beta\ndescription: ""\n', "line 3", "has no description")

    def test_rejects_a_numeric_name(self):
        self.assert_rejected("name: 123\ndescription: One.\n", "line 2", "name", "must be a string, found int")

    def test_rejects_a_boolean_description(self):
        self.assert_rejected("name: beta\ndescription: yes\n", "description", "must be a string, found bool")

    def test_rejects_a_list_description(self):
        self.assert_rejected("name: beta\ndescription:\n  - one\n  - two\n", "description", "must be a string, found a list or a mapping")

    def test_rejects_a_description_over_1024_characters(self):
        self.assert_rejected(f"name: beta\ndescription: {'a' * 1025}\n", "the limit is 1024")

    def test_rejects_a_compatibility_over_500_characters(self):
        self.assert_rejected(f"name: beta\ndescription: One.\ncompatibility: {'a' * 501}\n", "compatibility", "the limit is 500")

    def test_rejects_metadata_that_is_not_a_mapping(self):
        self.assert_rejected("name: beta\ndescription: One.\nmetadata: plain\n", "metadata", "must be a mapping")

    def test_rejects_a_metadata_value_that_is_not_a_string(self):
        self.assert_rejected("name: beta\ndescription: One.\nmetadata:\n  retries: 3\n", "line 5", "metadata.retries", "must be a string, found int")

    def test_rejects_nested_metadata(self):
        self.assert_rejected("name: beta\ndescription: One.\nmetadata:\n  deep:\n    key: value\n", "metadata.deep", "must be a string")


class CapabilityTest(ValidatorTestCase):
    def test_rejects_an_unknown_capability(self):
        self.assert_rejected('name: beta\ndescription: One.\nmetadata:\n  full-requires: "shell,telepathy"\n  fallback: "none"\n', "metadata.full-requires", "'telepathy' is not a known capability")

    def test_rejects_requirements_without_a_fallback(self):
        self.assert_rejected('name: beta\ndescription: One.\nmetadata:\n  full-requires: "shell"\n', "no fallback")


class CatalogTest(ValidatorTestCase):
    def test_rejects_one_name_used_by_two_folders(self):
        first = self.write_skill("beta", "name: beta\ndescription: One.\n", parent="first/skills")
        second = self.write_skill("beta", "name: beta\ndescription: Two.\n", parent="second/skills")
        completed = self.validate(first, second)
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertIn("skill name 'beta' is used by more than one folder", completed.stderr)

    def test_reports_every_problem_across_skills_in_one_run(self):
        first = self.write_skill("beta", "name: beta\n")
        second = self.write_skill("gamma", "name: gamma\ndescription: One.\ndescription: Two.\n")
        completed = self.validate(first, second)
        self.assertIn("has no description", completed.stderr)
        self.assertIn("sets 'description' twice", completed.stderr)


class ResourceTest(ValidatorTestCase):
    def write_body(self, body):
        """Writes a valid skill named beta with the given body and returns its folder."""
        skill_dir = self.write_skill("beta", "name: beta\ndescription: One.\n")
        (skill_dir / "SKILL.md").write_text("---\nname: beta\ndescription: One.\n---\n\n" + body, encoding="utf-8")
        return skill_dir

    def test_accepts_a_link_to_a_bundled_file(self):
        skill_dir = self.write_body("See [the steps](references/steps.md).\n")
        (skill_dir / "references").mkdir()
        (skill_dir / "references" / "steps.md").write_text("Steps.\n")
        self.assertEqual(self.validate(skill_dir).returncode, 0)

    def test_rejects_a_link_to_a_missing_file(self):
        completed = self.validate(self.write_body("See [the steps](references/steps.md).\n"))
        self.assertEqual(completed.returncode, 1)
        self.assertIn("line 6", completed.stderr)
        self.assertIn("does not exist in the skill folder", completed.stderr)

    def test_rejects_a_link_that_leaves_the_skill_folder(self):
        skill_dir = self.write_body("See [the other skill](../gamma/SKILL.md).\n")
        self.write_skill("gamma", "name: gamma\ndescription: One.\n")
        completed = self.validate(skill_dir)
        self.assertEqual(completed.returncode, 1)
        self.assertIn("is outside the skill folder", completed.stderr)

    def test_ignores_web_links_anchors_and_links_inside_code_fences(self):
        completed = self.validate(self.write_body("[site](https://example.com) and [top](#skill).\n\n```\n[not a link](missing.md)\n```\n"))
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_rejects_a_script_path_that_is_not_bundled(self):
        completed = self.validate(self.write_body('```\npython3 "${CLAUDE_SKILL_DIR}/scripts/run.py" go\n```\n'))
        self.assertEqual(completed.returncode, 1)
        self.assertIn("${CLAUDE_SKILL_DIR}/scripts/run.py", completed.stderr)
        self.assertIn("does not exist", completed.stderr)

    def test_rejects_the_skill_folder_variable_in_a_reference_file(self):
        skill_dir = self.write_body("See [the steps](references/steps.md).\n")
        (skill_dir / "references").mkdir()
        (skill_dir / "scripts").mkdir()
        (skill_dir / "scripts" / "run.py").write_text("print('ok')\n")
        (skill_dir / "references" / "steps.md").write_text('Run python3 "${CLAUDE_SKILL_DIR}/scripts/run.py".\n')
        completed = self.validate(skill_dir)
        self.assertEqual(completed.returncode, 1)
        self.assertIn("only substituted in SKILL.md", completed.stderr)

    @unittest.skipIf(sys.platform == "win32", "symlinks need a POSIX filesystem")
    def test_rejects_a_symlink_that_points_outside_the_skill(self):
        skill_dir = self.write_body("Body.\n")
        outside = self.base / "secret.txt"
        outside.write_text("outside\n")
        (skill_dir / "notes.txt").symlink_to(outside)
        completed = self.validate(skill_dir)
        self.assertEqual(completed.returncode, 1)
        self.assertIn("points outside the skill folder", completed.stderr)


if __name__ == "__main__":
    unittest.main()
