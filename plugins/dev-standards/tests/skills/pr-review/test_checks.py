"""Tests for pr-review's checks.sh against a stub gh. Nothing here reaches GitHub.

The stub answers each `gh pr view --json <fields>` call from a file named
after the fields, and fails when the file is missing. Tests remove a file to
make one call fail. PATH holds only the stub and the few tools the script
uses, so a real gh on the machine is never found.

Run from the repository root:

    python3 plugins/dev-standards/tests/skills/pr-review/test_checks.py
"""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE_SCRIPT_PATH = pathlib.Path(__file__).resolve().parents[3] / "skills" / "pr-review" / "checks.sh"
# The relocation test points this at an installed copy of the skill.
SCRIPT_PATH = pathlib.Path(os.environ.get("PR_CHECKS_SCRIPT_PATH", "") or SOURCE_SCRIPT_PATH)
TOOLS = ["sed", "grep", "cat"]
EXIT_UNKNOWN = 3

STUB_GH = """#!/bin/bash
echo "$*" >> "$STUB_GH_DIR/calls.log"
case "$1 $2" in
  "auth status")
    [ -e "$STUB_GH_DIR/auth-ok" ]
    exit $?
    ;;
  "pr view")
    fields=""
    while [ $# -gt 0 ]; do
      if [ "$1" = "--json" ]; then
        fields="$2"
      fi
      shift
    done
    if [ ! -f "$STUB_GH_DIR/pr-$fields" ]; then
      echo "stub gh: no answer for $fields" >&2
      exit 1
    fi
    cat "$STUB_GH_DIR/pr-$fields"
    ;;
  api\\ *)
    if [ ! -f "$STUB_GH_DIR/api" ]; then
      exit 1
    fi
    cat "$STUB_GH_DIR/api"
    ;;
  *)
    echo "stub gh: unexpected call: $*" >&2
    exit 1
    ;;
esac
"""

ANSWERS = {
    "auth-ok": "",
    "pr-number": "7\n",
    "pr-mergeable": "MERGEABLE\n",
    "pr-baseRefName,headRefOid,url": "main abc123 https://github.com/owner/repo/pull/7\n",
    "api": "0\n",
    "pr-closingIssuesReferences": "12\n",
    "pr-statusCheckRollup": "",
    "pr-files": "src/app.py\n",
    "pr-body": "Closes #12\n",
    "pr-additions,deletions,changedFiles": "10 2 1\n",
}


@unittest.skipIf(sys.platform == "win32", "checks.sh needs a POSIX shell")
class ChecksTestCase(unittest.TestCase):
    """Builds a PATH with a stub gh that answers every call successfully."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = pathlib.Path(self.temporary.name)
        self.answers = base / "answers"
        self.bin = base / "bin"
        self.project = base / "project"
        for directory in [self.answers, self.bin, self.project]:
            directory.mkdir()
        for name, content in ANSWERS.items():
            (self.answers / name).write_text(content)
        for tool in TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))
        self.install_gh()

    def install_gh(self):
        """Puts the stub gh on the test PATH."""
        stub = self.bin / "gh"
        stub.write_text(STUB_GH)
        stub.chmod(0o755)

    def run_checks(self, *arguments):
        """Runs checks.sh from the project folder and returns the completed process."""
        environment = {"PATH": str(self.bin), "STUB_GH_DIR": str(self.answers)}
        return subprocess.run([shutil.which("bash"), str(SCRIPT_PATH), *arguments], cwd=self.project, capture_output=True, text=True, env=environment)

    def calls(self):
        """Returns every gh call the script made."""
        log = self.answers / "calls.log"
        if not log.exists():
            return []
        return log.read_text().splitlines()


class DecidedChecksTest(ChecksTestCase):
    def test_a_clean_pull_request_passes_every_check(self):
        completed = self.run_checks("7")
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        for line in ["OK: No merge conflicts.", "OK: Branch is up to date with main.", "OK: Linked issue(s): 12", "OK: No failing CI checks.", "INFO: Size: +10 -2 across 1 files."]:
            self.assertIn(line, completed.stdout)
        self.assertNotIn("UNKNOWN:", completed.stdout)

    def test_a_conflict_is_blocking(self):
        (self.answers / "pr-mergeable").write_text("CONFLICTING\n")
        completed = self.run_checks("7")
        self.assertEqual(completed.returncode, 0, completed.stdout)
        self.assertIn("BLOCKING: Merge conflicts with the base branch.", completed.stdout)

    def test_failing_ci_is_blocking(self):
        (self.answers / "pr-statusCheckRollup").write_text("build\n")
        completed = self.run_checks("7")
        self.assertIn("BLOCKING: CI checks failing: build", completed.stdout)
        self.assertNotIn("OK: No failing CI checks.", completed.stdout)

    def test_ui_files_without_screenshots_are_a_nit(self):
        (self.answers / "pr-files").write_text("src/components/Button.tsx\n")
        completed = self.run_checks("7")
        self.assertIn("NIT: UI files changed with no screenshots", completed.stdout)

    def test_only_read_commands_are_sent_to_gh(self):
        self.run_checks("7")
        for call in self.calls():
            self.assertTrue(call.startswith(("auth status", "pr view", "api repos/")), f"unexpected gh call: {call}")

    def test_a_missing_argument_is_a_usage_error(self):
        completed = self.run_checks()
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(self.calls(), [])


class PrerequisiteTest(ChecksTestCase):
    def assert_nothing_ran(self, completed, reason):
        """Expects exit 3, one UNKNOWN line with the reason, and no check reported as decided."""
        self.assertEqual(completed.returncode, EXIT_UNKNOWN, completed.stdout + completed.stderr)
        self.assertIn(reason, completed.stdout)
        self.assertIn("No check ran.", completed.stdout)
        for prefix in ["OK:", "BLOCKING:", "NIT:"]:
            self.assertNotIn(prefix, completed.stdout)

    def test_a_missing_gh_is_unknown_not_a_pass(self):
        (self.bin / "gh").unlink()
        self.assert_nothing_ran(self.run_checks("7"), "UNKNOWN: The gh CLI is not installed or not on PATH.")

    def test_a_signed_out_gh_is_unknown_not_a_pass(self):
        (self.answers / "auth-ok").unlink()
        self.assert_nothing_ran(self.run_checks("7"), "UNKNOWN: gh is not signed in")

    def test_an_unreadable_pull_request_is_unknown_not_a_pass(self):
        (self.answers / "pr-number").unlink()
        self.assert_nothing_ran(self.run_checks("7"), "UNKNOWN: gh cannot read pull request 7 from this folder")


class FailedCallTest(ChecksTestCase):
    def test_a_failed_mergeable_call_is_never_reported_as_no_conflicts(self):
        (self.answers / "pr-mergeable").unlink()
        completed = self.run_checks("7")
        self.assertEqual(completed.returncode, EXIT_UNKNOWN, completed.stdout)
        self.assertIn("UNKNOWN: Merge conflicts: gh could not read the mergeable state.", completed.stdout)
        self.assertNotIn("OK: No merge conflicts.", completed.stdout)

    def test_mergeability_that_github_has_not_computed_is_unknown(self):
        (self.answers / "pr-mergeable").write_text("UNKNOWN\n")
        completed = self.run_checks("7")
        self.assertEqual(completed.returncode, EXIT_UNKNOWN, completed.stdout)
        self.assertIn("UNKNOWN: GitHub has not computed mergeability yet.", completed.stdout)
        self.assertNotIn("OK: No merge conflicts.", completed.stdout)

    def test_a_failed_ci_call_is_never_reported_as_no_failures(self):
        (self.answers / "pr-statusCheckRollup").unlink()
        completed = self.run_checks("7")
        self.assertEqual(completed.returncode, EXIT_UNKNOWN, completed.stdout)
        self.assertIn("UNKNOWN: CI status: gh could not read the checks.", completed.stdout)
        self.assertNotIn("OK: No failing CI checks.", completed.stdout)

    def test_a_failed_issue_call_is_unknown_but_does_not_block_the_verdict(self):
        (self.answers / "pr-closingIssuesReferences").unlink()
        completed = self.run_checks("7")
        self.assertEqual(completed.returncode, 0, completed.stdout)
        self.assertIn("UNKNOWN: Linked issue: gh could not read the closing references.", completed.stdout)
        self.assertNotIn("NIT: No linked issue.", completed.stdout)

    def test_the_remaining_checks_still_run_after_one_fails(self):
        (self.answers / "pr-mergeable").unlink()
        completed = self.run_checks("7")
        self.assertIn("OK: No failing CI checks.", completed.stdout)
        self.assertIn("INFO: Size: +10 -2 across 1 files.", completed.stdout)


if __name__ == "__main__":
    unittest.main()
