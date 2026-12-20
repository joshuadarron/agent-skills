"""Deterministic checks on skill text and on the behavior cases in tests/behavior/cases.json.

Nothing here runs a model. Three things are checked:

- every skill has one representative prompt, expected behavior and at least
  one prompt that belongs to a neighboring skill;
- the ten skills that need no tools declare none and name no commands;
- each workflow's instructions still carry the sentence that tells the model
  what to do when a capability is missing or a write fails.

The last group proves the instruction is present, not that a model follows
it. That needs a live evaluation, which tests/behavior/README.md records as
not run.

Run from the repository root:

    python3 -m unittest discover -s tests/scripts
"""

import json
import pathlib
import sys
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
CASES_PATH = REPO_ROOT / "tests" / "behavior" / "cases.json"

sys.path.insert(0, str(REPO_ROOT / "scripts"))
import validate_skill

TEXT_ONLY_SKILLS = ["code-taste", "rival-test", "failure-forecast", "scorecard", "consultant", "backward-planner", "eighty-twenty-shortcut", "blind-spot-finder", "three-levels", "sharp-edit"]
COMMAND_MARKERS = ["${", "python3 ", "bash ", "gh pr ", "allowed-tools"]

# What each workflow must still say about a missing capability or a failed write.
FALLBACK_CONTRACTS = {
    "dev-swarm": ["return the plan and name the blocker", "Do not imitate workers in one working tree", "do it at tier 0"],
    "adversarial-review": ["Single reviewer: findings were not independently challenged.", "Never write several seats' files yourself", "never run `add --seat external`", "Never work around a block."],
    "pr-review": ["Limited review: no verdict", "Submit nothing", "never as passed"],
    "daily-brief": ["Draft: not saved to Drive", "Proposed tracker changes: not applied", "Never say a doc was created unless step 6 read it back", "no tool for it on this host, access denied, or the call failed", "Convert that window to UTC"],
    "tracker-update": ["Proposed update: not applied", "may still have landed", "Never create a second row with the same Task name", "Do not adapt to a different schema"],
    "research-team": ["Sequential analysis: one agent played every role.", "assumption, not sourced", "If no search or page-fetch tool is available, say so"],
    "roundtable": ["Sequential analysis: one agent wrote every seat", "If no search tool is available, say so"],
    "opinion-essay": ["[unverified]", "use only the evidence the author supplied"],
}


def find_skill_dirs():
    """Returns every skill folder in the repository by skill name."""
    skill_dirs = {}
    for path in sorted(REPO_ROOT.glob("plugins/*/skills/*")):
        if path.is_dir():
            skill_dirs[path.name] = path
    return skill_dirs


class BehaviorCasesTest(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
        self.skill_dirs = find_skill_dirs()

    def test_every_skill_has_exactly_one_case(self):
        self.assertEqual(sorted(case["skill"] for case in self.cases), sorted(self.skill_dirs))

    def test_every_case_has_a_prompt_and_observable_behavior(self):
        for case in self.cases:
            self.assertTrue(case["prompt"].strip(), case["skill"])
            self.assertGreaterEqual(len(case["expect"]), 2, case["skill"])

    def test_every_case_names_a_neighboring_skill_that_should_take_a_different_prompt(self):
        for case in self.cases:
            self.assertTrue(case["not_for"], f"{case['skill']} has no negative trigger example")
            for example in case["not_for"]:
                self.assertTrue(example["prompt"].strip())
                self.assertIn(example["use"], self.skill_dirs)
                self.assertNotEqual(example["use"], case["skill"])


class TextOnlySkillTest(unittest.TestCase):
    def test_the_ten_text_skills_declare_no_requirements_and_name_no_commands(self):
        skill_dirs = find_skill_dirs()
        for name in TEXT_ONLY_SKILLS:
            fields = validate_skill.read_skill_fields(skill_dirs[name])
            self.assertEqual(fields["metadata"], {}, name)
            self.assertNotIn("allowed-tools", fields, name)
            self.assertEqual(sorted(path.name for path in skill_dirs[name].iterdir()), ["SKILL.md"], f"{name} bundles files it should not need")
            text = (skill_dirs[name] / "SKILL.md").read_text(encoding="utf-8")
            for marker in COMMAND_MARKERS:
                self.assertNotIn(marker, text, f"{name} names a command or tool: {marker}")

    def test_every_other_skill_declares_what_it_needs_and_its_fallback(self):
        skill_dirs = find_skill_dirs()
        for name in sorted(set(skill_dirs) - set(TEXT_ONLY_SKILLS)):
            fields = validate_skill.read_skill_fields(skill_dirs[name])
            requirements = [key for key in fields["metadata"] if key.endswith("-requires")]
            self.assertTrue(requirements, f"{name} declares no -requires key")
            self.assertTrue(fields["metadata"].get("fallback"), f"{name} declares no fallback")
            self.assertTrue(fields.get("compatibility"), f"{name} has no compatibility line")
            self.assertIn(name, FALLBACK_CONTRACTS)


class FallbackContractTest(unittest.TestCase):
    def test_each_workflow_still_states_its_fallback_in_the_instruction_body(self):
        skill_dirs = find_skill_dirs()
        for name, sentences in FALLBACK_CONTRACTS.items():
            text = (skill_dirs[name] / "SKILL.md").read_text(encoding="utf-8")
            for sentence in sentences:
                self.assertIn(sentence, text, f"{name} no longer says: {sentence}")


if __name__ == "__main__":
    unittest.main()
