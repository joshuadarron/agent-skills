"""Tests for scripts/build_skills.py: inventory, portable output, archives and the catalog.

The repository's own skills are built once for the whole module. Tests that
need a broken repository copy the manifests and plugins into a temporary root
and build from there with --root.

Run from the repository root:

    python3 -m unittest discover -s tests/scripts
"""

import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_skills.py"
VALIDATE_SCRIPT = REPO_ROOT / "scripts" / "validate_skill.py"
PACKAGE_SCRIPT = REPO_ROOT / "scripts" / "package-skills.sh"
MARKETPLACE_NAME = "joshuadarron-agent-skills"
SKILL_DIR_VARIABLE = "${CLAUDE_SKILL_DIR}"

# The skills and their collections at the reviewed baseline (984c655). A skill
# may be added on purpose by adding it here; one that disappears fails the build.
BASELINE = {
    "code-taste": "dev-standards",
    "pr-review": "dev-standards",
    "daily-brief": "daily-brief",
    "tracker-update": "daily-brief",
    "dev-swarm": "dev-swarm",
    "adversarial-review": "adversarial-review",
    "opinion-essay": "gtm-writing",
    "rival-test": "prompt-patterns",
    "failure-forecast": "prompt-patterns",
    "roundtable": "prompt-patterns",
    "scorecard": "prompt-patterns",
    "consultant": "prompt-patterns",
    "research-team": "prompt-patterns",
    "backward-planner": "prompt-patterns",
    "eighty-twenty-shortcut": "prompt-patterns",
    "blind-spot-finder": "prompt-patterns",
    "three-levels": "prompt-patterns",
    "sharp-edit": "prompt-patterns",
}
SCRIPT_BACKED = {
    "dev-swarm": "scripts/swarm.py",
    "adversarial-review": "scripts/review.py",
    "pr-review": "checks.sh",
}

shared = {}


def setUpModule():
    """Builds the repository's catalog once for every read-only test."""
    shared["temporary"] = tempfile.TemporaryDirectory()
    shared["out"] = pathlib.Path(shared["temporary"].name) / "dist"
    completed = run_build(shared["out"])
    if completed.returncode != 0:
        raise AssertionError(f"the repository does not build:\n{completed.stderr}")
    shared["catalog"] = json.loads((shared["out"] / "catalog.json").read_text(encoding="utf-8"))


def tearDownModule():
    shared["temporary"].cleanup()


def run_build(out_dir, *arguments):
    """Runs build_skills.py build and returns the completed process."""
    return subprocess.run([sys.executable, str(BUILD_SCRIPT), "build", str(out_dir), *arguments], capture_output=True, text=True)


def hash_tree(directory):
    """Returns the SHA-256 of every file under a folder, by relative path."""
    hashes = {}
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            hashes[path.relative_to(directory).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def catalog_entry(name):
    """Returns one skill's record from the shared catalog."""
    for entry in shared["catalog"]["skills"]:
        if entry["name"] == name:
            return entry
    raise AssertionError(f"{name} is not in the catalog")


class FixtureRepositoryTestCase(unittest.TestCase):
    """Copies the manifests and skills into a temporary root that a test can break."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = pathlib.Path(self.temporary.name)
        self.root = self.base / "repo"
        self.out = self.base / "dist"
        shutil.copytree(REPO_ROOT / ".claude-plugin", self.root / ".claude-plugin")
        shutil.copytree(REPO_ROOT / "plugins", self.root / "plugins", ignore=shutil.ignore_patterns("tests", "evals", "__pycache__"))

    def build(self, *arguments):
        """Builds the fixture repository into the output folder."""
        return run_build(self.out, "--root", str(self.root), *arguments)

    def skill(self, collection, name):
        """Returns a skill folder of the fixture repository."""
        return self.root / "plugins" / collection / "skills" / name

    def append(self, path, text):
        """Appends text to a fixture file."""
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text)


class InventoryTest(unittest.TestCase):
    def test_catalog_holds_exactly_the_baseline_skills_in_their_collections(self):
        found = {}
        for entry in shared["catalog"]["skills"]:
            self.assertNotIn(entry["name"], found, "a skill was discovered twice")
            found[entry["name"]] = entry["collection"]
        self.assertEqual(found, BASELINE)
        self.assertEqual(len(found), 18)
        self.assertEqual(len(set(found.values())), 6)

    def test_marketplace_lists_the_same_six_collections_under_the_same_name(self):
        marketplace = json.loads((REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(marketplace["name"], MARKETPLACE_NAME)
        self.assertEqual(shared["catalog"]["marketplace"], MARKETPLACE_NAME)
        self.assertEqual(sorted(plugin["name"] for plugin in marketplace["plugins"]), sorted(set(BASELINE.values())))
        for plugin in marketplace["plugins"]:
            manifest = json.loads((REPO_ROOT / plugin["source"] / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["name"], plugin["name"])

    def test_every_skill_has_one_archive_and_one_portable_folder(self):
        self.assertEqual(sorted(path.stem for path in (shared["out"] / "archives").glob("*.zip")), sorted(BASELINE))
        self.assertEqual(sorted(path.name for path in (shared["out"] / "skills").iterdir()), sorted(BASELINE))

    def test_catalog_records_version_path_capabilities_and_fallback(self):
        for entry in shared["catalog"]["skills"]:
            manifest = json.loads((REPO_ROOT / "plugins" / entry["collection"] / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
            self.assertEqual(entry["version"], manifest["version"])
            self.assertEqual(entry["path"], f"skills/{entry['name']}")
            self.assertTrue((shared["out"] / entry["path"] / "SKILL.md").is_file())
            self.assertTrue(entry["description"])
            self.assertTrue(entry["capabilities"])
            self.assertEqual(entry["hosts"]["claude-code"]["install"], f"{entry['collection']}@{MARKETPLACE_NAME}")

        swarm = catalog_entry("dev-swarm")
        self.assertEqual(swarm["capabilities"], {"parallel": ["shell", "python3", "git", "worktrees", "subagents"]})
        self.assertEqual(swarm["fallback"], "single-agent")
        self.assertEqual(catalog_entry("rival-test")["capabilities"], {"text": []})
        self.assertEqual(catalog_entry("rival-test")["fallback"], "")

    def test_inventory_command_counts_the_skills(self):
        completed = subprocess.run([sys.executable, str(BUILD_SCRIPT), "inventory"], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn(f"18 skills in 6 collections ({MARKETPLACE_NAME})", completed.stdout)


class OmissionTest(FixtureRepositoryTestCase):
    def test_a_collection_missing_from_the_marketplace_fails_the_build(self):
        marketplace_path = self.root / ".claude-plugin" / "marketplace.json"
        marketplace = json.loads(marketplace_path.read_text(encoding="utf-8"))
        marketplace["plugins"] = [plugin for plugin in marketplace["plugins"] if plugin["name"] != "gtm-writing"]
        marketplace_path.write_text(json.dumps(marketplace), encoding="utf-8")

        completed = self.build()
        self.assertEqual(completed.returncode, 1, completed.stdout)
        self.assertIn("gtm-writing", completed.stderr)
        self.assertIn("left out", completed.stderr)
        self.assertFalse((self.out / "catalog.json").exists())

    def test_a_marketplace_entry_without_a_manifest_fails_the_build(self):
        (self.root / "plugins" / "gtm-writing" / ".claude-plugin" / "plugin.json").unlink()
        completed = self.build()
        self.assertEqual(completed.returncode, 1, completed.stdout)
        self.assertIn("gtm-writing", completed.stderr)

    def test_one_skill_name_in_two_collections_fails_the_build(self):
        shutil.copytree(self.skill("prompt-patterns", "rival-test"), self.skill("gtm-writing", "rival-test"))
        completed = self.build()
        self.assertEqual(completed.returncode, 1, completed.stdout)
        self.assertIn("skill name 'rival-test' is used by more than one folder", completed.stderr)
        self.assertFalse((self.out / "archives").exists())


class ArchiveTest(unittest.TestCase):
    def test_every_archive_extracts_to_a_valid_skill_equal_to_the_portable_folder(self):
        with tempfile.TemporaryDirectory() as clean:
            clean_dir = pathlib.Path(clean)
            for name in sorted(BASELINE):
                with zipfile.ZipFile(shared["out"] / "archives" / f"{name}.zip") as archive:
                    for member in archive.namelist():
                        self.assertTrue(member.startswith(f"{name}/"), f"{member} is not under the skill folder")
                    archive.extractall(clean_dir)
                self.assertEqual(hash_tree(clean_dir / name), hash_tree(shared["out"] / "skills" / name))

            extracted = sorted(str(path) for path in clean_dir.iterdir())
            completed = subprocess.run([sys.executable, str(VALIDATE_SCRIPT), *extracted], capture_output=True, text=True)
            self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_bundled_files_match_the_source_byte_for_byte(self):
        for name, collection in BASELINE.items():
            source = REPO_ROOT / "plugins" / collection / "skills" / name
            portable = shared["out"] / "skills" / name
            for path in sorted(source.rglob("*")):
                relative = path.relative_to(source).as_posix()
                if not path.is_file() or "__pycache__" in relative or relative == "SKILL.md":
                    continue
                self.assertEqual((portable / relative).read_bytes(), path.read_bytes().replace(b"\r\n", b"\n"), f"{name}/{relative} changed in packaging")

    def test_archive_modes_match_the_catalog(self):
        for entry in shared["catalog"]["skills"]:
            modes = {record["path"]: record["mode"] for record in entry["files"]}
            with zipfile.ZipFile(shared["out"] / entry["archive"]) as archive:
                for info in archive.infolist():
                    relative = info.filename[len(entry["name"]) + 1 :]
                    self.assertEqual(format((info.external_attr >> 16) & 0o777, "04o"), modes[relative])

    def test_catalog_hash_matches_the_archive(self):
        for entry in shared["catalog"]["skills"]:
            self.assertEqual(hashlib.sha256((shared["out"] / entry["archive"]).read_bytes()).hexdigest(), entry["sha256"])

    def test_two_builds_produce_identical_files_and_hashes(self):
        with tempfile.TemporaryDirectory() as second:
            second_out = pathlib.Path(second) / "dist"
            completed = run_build(second_out)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(hash_tree(second_out), hash_tree(shared["out"]))


@unittest.skipIf(sys.platform == "win32", "file modes need a POSIX filesystem")
class ExecutableModeTest(FixtureRepositoryTestCase):
    def test_an_executable_source_file_stays_executable_in_the_archive(self):
        (self.skill("dev-standards", "pr-review") / "checks.sh").chmod(0o755)
        completed = self.build("--skill", "pr-review")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        with zipfile.ZipFile(self.out / "archives" / "pr-review.zip") as archive:
            modes = {info.filename: (info.external_attr >> 16) & 0o777 for info in archive.infolist()}
        self.assertEqual(modes["pr-review/checks.sh"], 0o755)
        self.assertEqual(modes["pr-review/SKILL.md"], 0o644)
        self.assertEqual((self.out / "skills" / "pr-review" / "checks.sh").stat().st_mode & 0o777, 0o755)


class BrokenReferenceTest(FixtureRepositoryTestCase):
    def test_a_broken_reference_produces_no_release(self):
        self.append(self.skill("dev-swarm", "dev-swarm") / "SKILL.md", "\nSee [the missing file](references/gone.md).\n")
        completed = self.build()
        self.assertEqual(completed.returncode, 1, completed.stdout)
        self.assertIn("references/gone.md", completed.stderr)
        self.assertIn("nothing was packaged", completed.stderr)
        self.assertEqual(sorted(path.name for path in self.out.rglob("*")), [])
        self.assertEqual(sorted(path.name for path in self.base.glob(".staging-*")), [], "the staging folder was left behind")

    def test_a_failed_build_leaves_the_previous_output_untouched(self):
        self.assertEqual(self.build().returncode, 0)
        before = hash_tree(self.out)
        self.append(self.skill("dev-swarm", "dev-swarm") / "SKILL.md", "\nSee [the missing file](references/gone.md).\n")
        self.assertEqual(self.build().returncode, 1)
        self.assertEqual(hash_tree(self.out), before)

    def test_a_broken_skill_blocks_a_build_of_another_collection(self):
        self.append(self.skill("dev-swarm", "dev-swarm") / "SKILL.md", "\nSee [the missing file](references/gone.md).\n")
        completed = self.build("--collection", "gtm-writing")
        self.assertEqual(completed.returncode, 1, completed.stdout)

    def test_a_link_into_another_skill_is_rejected(self):
        self.append(self.skill("dev-standards", "pr-review") / "SKILL.md", "\nSee [code taste](../code-taste/SKILL.md).\n")
        completed = self.build()
        self.assertEqual(completed.returncode, 1, completed.stdout)
        self.assertIn("is outside the skill folder", completed.stderr)

    def test_a_removed_skill_leaves_no_stale_archive(self):
        self.assertEqual(self.build().returncode, 0)
        shutil.rmtree(self.skill("prompt-patterns", "three-levels"))
        self.assertEqual(self.build().returncode, 0)
        self.assertFalse((self.out / "archives" / "three-levels.zip").exists())
        self.assertFalse((self.out / "skills" / "three-levels").exists())


class FilterTest(FixtureRepositoryTestCase):
    def test_builds_one_collection(self):
        completed = self.build("--collection", "daily-brief")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(sorted(path.stem for path in (self.out / "archives").glob("*.zip")), ["daily-brief", "tracker-update"])

    def test_builds_one_skill(self):
        completed = self.build("--skill", "rival-test")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        catalog = json.loads((self.out / "catalog.json").read_text(encoding="utf-8"))
        self.assertEqual([entry["name"] for entry in catalog["skills"]], ["rival-test"])

    def test_refuses_a_name_that_does_not_exist(self):
        completed = self.build("--skill", "no-such-skill")
        self.assertEqual(completed.returncode, 1, completed.stdout)
        self.assertIn("no skill named 'no-such-skill'", completed.stderr)


class PortableOutputTest(unittest.TestCase):
    def test_portable_output_names_no_claude_variable(self):
        for path in sorted((shared["out"] / "skills").rglob("*")):
            if path.is_file():
                self.assertNotIn(b"CLAUDE_", path.read_bytes(), f"{path} still depends on a Claude variable")

    def test_script_paths_are_quoted_and_resolved_from_the_skill_folder(self):
        for name, script in SCRIPT_BACKED.items():
            text = (shared["out"] / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn(f'"<skill-dir>/{script}"', text)
            self.assertIn("## Skill files", text)
            self.assertIn("report the exact path you tried", text)
            self.assertTrue((shared["out"] / "skills" / name / script).is_file())

    def test_text_only_skills_get_no_path_section(self):
        for name in BASELINE:
            if name in SCRIPT_BACKED:
                continue
            text = (shared["out"] / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertNotIn("<skill-dir>", text)

    def test_tool_grants_stay_in_the_claude_source_and_the_catalog(self):
        for name, script in SCRIPT_BACKED.items():
            source = (REPO_ROOT / "plugins" / BASELINE[name] / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            portable = (shared["out"] / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("allowed-tools: Bash(", source)
            self.assertIn(f'"{SKILL_DIR_VARIABLE}/{script}"', source)
            self.assertNotIn("allowed-tools", portable)
            self.assertIn(script, catalog_entry(name)["hosts"]["claude-code"]["allowed-tools"])
        self.assertNotIn("allowed-tools", catalog_entry("rival-test")["hosts"]["claude-code"])

    def test_descriptions_survive_the_rewrite_word_for_word(self):
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import validate_skill

        for name, collection in BASELINE.items():
            source = validate_skill.read_skill_fields(REPO_ROOT / "plugins" / collection / "skills" / name)
            portable = validate_skill.read_skill_fields(shared["out"] / "skills" / name)
            self.assertEqual(portable["description"], source["description"])
            self.assertEqual(portable["metadata"], source["metadata"])
            self.assertEqual(catalog_entry(name)["description"], source["description"])

    def test_the_two_once_malformed_descriptions_keep_their_colon(self):
        self.assertIn("parallel agents: decides", catalog_entry("dev-swarm")["description"])
        self.assertIn("past day: gather", catalog_entry("daily-brief")["description"])


class LegacyPackagingTest(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "package-skills.sh needs a POSIX shell")
    def test_the_per_plugin_command_writes_the_same_archives_as_the_full_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            for collection in sorted(set(BASELINE.values())):
                out_dir = pathlib.Path(temporary) / collection
                completed = subprocess.run(["bash", str(PACKAGE_SCRIPT), str(REPO_ROOT / "plugins" / collection), str(out_dir)], capture_output=True, text=True)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                expected = sorted(name for name in BASELINE if BASELINE[name] == collection)
                self.assertEqual(sorted(path.stem for path in out_dir.glob("*.zip")), expected)
                for name in expected:
                    self.assertEqual((out_dir / f"{name}.zip").read_bytes(), (shared["out"] / "archives" / f"{name}.zip").read_bytes())


class ReleaseNotesTest(unittest.TestCase):
    def test_notes_list_the_skills_their_needs_and_the_untested_hosts(self):
        completed = subprocess.run([sys.executable, str(BUILD_SCRIPT), "release-notes", "dev-swarm", "--repository", "owner/repo"], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("| `dev-swarm` | parallel: shell, python3, git, worktrees, subagents | single-agent |", completed.stdout)
        self.assertIn("/plugin install dev-swarm@joshuadarron-agent-skills", completed.stdout)
        self.assertIn("not tested by this project", completed.stdout)
        self.assertIn("It grants no tools", completed.stdout)
        self.assertNotIn("\u2014", completed.stdout)


if __name__ == "__main__":
    unittest.main()
