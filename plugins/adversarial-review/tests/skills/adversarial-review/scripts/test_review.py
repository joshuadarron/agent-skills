"""End-to-end tests for review.py. Each test drives the CLI against a throwaway git repository.

Run from the repository root:

    python3 plugins/adversarial-review/tests/skills/adversarial-review/scripts/test_review.py
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest

SOURCE_SCRIPT_PATH = pathlib.Path(__file__).resolve().parents[4] / "skills" / "adversarial-review" / "scripts" / "review.py"
# The relocation test points this at an installed copy of the skill.
SCRIPT_PATH = pathlib.Path(os.environ.get("REVIEW_SCRIPT_PATH", "") or SOURCE_SCRIPT_PATH)
REVIEW_ID = "2026-12-16-tool"

APP_SOURCE = """def load(path):
    return open(path).read()


class Store:
    def save(self, key, value):
        self.data[key] = value

    def drop(self, key):
        del self.data[key]
"""

README_SOURCE = """# Tool

## Guarantees

Saves never lose data.

## Usage

Run it.
"""

INVARIANTS = [
    {"id": "I1", "statement": "Saves never lose data", "source": "tool/README.md, Guarantees"},
    {"id": "I2", "statement": "Drops only remove the named key", "source": "tool/app.py docstrings"},
]


class ReviewTestCase(unittest.TestCase):
    """Builds a small repository with a Python module and a README to review."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = pathlib.Path(self.temporary.name)
        self.repo = self.base / "repo"
        self.temp_root = self.base / "tmp"
        self.repo.mkdir()
        self.temp_root.mkdir()

        self.git("init", "--quiet", "--initial-branch", "main")
        self.git("config", "user.email", "review@example.com")
        self.git("config", "user.name", "Review Test")
        self.write("tool/app.py", APP_SOURCE)
        self.write("tool/README.md", README_SOURCE)
        self.write("other/notes.txt", "outside the target\n")
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "base")

    def git(self, *arguments, directory=None):
        """Runs git in the repository and returns its output."""
        if directory is None:
            directory = self.repo
        completed = subprocess.run(["git", "-C", str(directory), *arguments], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return completed.stdout.strip()

    def write(self, relative_path, content):
        """Writes a file inside the repository."""
        path = self.repo / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def ledger(self, name):
        """Returns a path inside the review ledger."""
        return self.repo / ".review" / REVIEW_ID / name

    def review(self, *arguments):
        """Runs the review CLI and returns its exit code and parsed JSON output."""
        environment = {
            "PATH": "/usr/bin:/bin:/usr/local/bin",
            "TMPDIR": str(self.temp_root),
            "HOME": str(self.base),
            "GIT_AUTHOR_NAME": "Review Test",
            "GIT_AUTHOR_EMAIL": "review@example.com",
            "GIT_COMMITTER_NAME": "Review Test",
            "GIT_COMMITTER_EMAIL": "review@example.com",
        }
        completed = subprocess.run([sys.executable, str(SCRIPT_PATH), *arguments], cwd=self.repo, capture_output=True, text=True, env=environment)
        self.assertTrue(completed.stdout, completed.stderr)
        return completed.returncode, json.loads(completed.stdout)

    def ok(self, *arguments):
        """Runs a command that must succeed and returns its result."""
        code, result = self.review(*arguments)
        self.assertEqual(code, 0, result)
        return result

    def state(self):
        """Returns review.json."""
        return json.loads(self.ledger("review.json").read_text())

    def write_json(self, name, payload):
        """Writes a JSON file into the ledger and returns its path."""
        path = self.ledger(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload))
        return str(path)

    def start(self, is_execution_approved=True):
        """Runs init and both approvals."""
        self.ok("init", REVIEW_ID, "--target", "tool")
        self.write_json("invariants.json", INVARIANTS)
        self.ok("approve", REVIEW_ID, "invariants")
        if is_execution_approved:
            self.ok("approve", REVIEW_ID, "execution")
            return
        self.ok("approve", REVIEW_ID, "execution", "--declined")

    def finding(self, **overrides):
        """Builds a valid P2 finding."""
        finding = {
            "title": "Drop raises on a missing key",
            "severity": "P2",
            "category": "errors",
            "locations": [{"path": "tool/app.py", "line": 10}],
            "invariant": "I2",
            "evidence_class": "CONFIRMED_STATIC",
            "summary": "del raises KeyError.",
            "expected": "A missing key is ignored.",
            "actual": "KeyError.",
            "fix": "Use pop with a default.",
        }
        finding.update(overrides)
        return finding

    def serious_finding(self, **overrides):
        """Builds a valid P1 finding with the full evidence record."""
        finding = self.finding(
            title="Save loses data when data is unset",
            severity="P1",
            category="data loss",
            locations=[{"path": "tool/app.py", "line": 7}],
            invariant="I1",
            preconditions="A new Store.",
            reproduction=["Store().save('a', 1)"],
            evidence="Line 7 writes to self.data, which __init__ never sets.",
            impact="Every first save fails.",
            root_cause="No __init__.",
            regression_test="test_first_save_keeps_the_value",
            counterarguments="Callers may set data first.",
            uncertainty="None.",
        )
        finding.update(overrides)
        return finding

    def add(self, seat, findings, covered=None, model="claude-opus", invariants_checked=None):
        """Adds a findings file for a seat and returns the result."""
        if covered is None:
            covered = []
        if invariants_checked is None:
            invariants_checked = []
        path = self.write_json(f"findings/{seat}.json", {"covered": covered, "invariants_checked": invariants_checked, "findings": findings})
        return self.review("add", REVIEW_ID, path, "--seat", seat, "--model", model)

    def verdicts(self, seat, verdicts):
        """Applies a verdicts file for a seat and returns the result."""
        path = self.write_json(f"verdicts/{seat}.json", verdicts)
        return self.review("verdicts", REVIEW_ID, path, "--by", seat)


class InitTest(ReviewTestCase):
    def test_builds_an_inventory_of_files_and_symbols_under_the_target(self):
        result = self.ok("init", REVIEW_ID, "--target", "tool")
        inventory = json.loads(self.ledger("inventory.json").read_text())
        paths = [file["path"] for file in inventory["files"]]
        names = [symbol["name"] for symbol in inventory["symbols"]]
        self.assertEqual(sorted(paths), ["tool/README.md", "tool/app.py"])
        self.assertIn("Store.drop", names)
        self.assertIn("load", names)
        self.assertIn("Guarantees", names)
        self.assertEqual(result["files"], 2)

    def test_keeps_the_ledger_out_of_git_status(self):
        self.ok("init", REVIEW_ID, "--target", "tool")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_refuses_uncommitted_changes_in_the_target(self):
        self.write("tool/app.py", APP_SOURCE + "# edit\n")
        code, result = self.review("init", REVIEW_ID, "--target", "tool")
        self.assertEqual(code, 2, result)
        self.assertIn("uncommitted", result["error"])

    def test_refuses_an_invalid_review_id(self):
        code, result = self.review("init", "Bad/Id", "--target", "tool")
        self.assertEqual(code, 2, result)
        self.assertIn("invalid", result["error"])


class ApprovalTest(ReviewTestCase):
    def test_invariants_need_statements_and_sources(self):
        self.ok("init", REVIEW_ID, "--target", "tool")
        self.write_json("invariants.json", [{"id": "I1", "statement": " ", "source": ""}])
        code, result = self.review("invariants", REVIEW_ID)
        self.assertEqual(code, 1, result)
        self.assertEqual(len(result["problems"]), 2)

    def test_editing_approved_invariants_sends_them_back_to_pending(self):
        self.start()
        self.write_json("invariants.json", INVARIANTS + [{"id": "I3", "statement": "New", "source": "README"}])
        result = self.ok("status", REVIEW_ID)
        self.assertIn("approve 2026-12-16-tool invariants", result["next"][0])
        code, result = self.add("state", [self.finding()])
        self.assertEqual(code, 2, result)

    def test_status_walks_the_lead_through_the_stops(self):
        result = self.ok("init", REVIEW_ID, "--target", "tool")
        self.assertIn("invariants.json", result["next"][0])
        self.write_json("invariants.json", INVARIANTS)
        result = self.ok("approve", REVIEW_ID, "invariants")
        self.assertIn("approve 2026-12-16-tool execution", result["next"][0])
        result = self.ok("approve", REVIEW_ID, "execution")
        self.assertIn("spawn the discovery seats", result["next"][0])


class SandboxTest(ReviewTestCase):
    def test_sandbox_and_run_wait_for_execution_approval(self):
        self.start(is_execution_approved=False)
        code, result = self.review("sandbox", REVIEW_ID, "one")
        self.assertEqual(code, 2, result)
        self.assertIn("declined", result["error"])

    def test_sandbox_is_a_separate_clone_at_the_reviewed_commit(self):
        self.start()
        base_commit = self.git("rev-parse", "HEAD")
        result = self.ok("sandbox", REVIEW_ID, "one")
        sandbox = pathlib.Path(result["path"])
        self.assertTrue(str(sandbox).startswith(str(self.temp_root)))
        self.assertEqual(self.git("rev-parse", "HEAD", directory=sandbox), base_commit)

        self.ok("run", REVIEW_ID, "one", "--command", "git checkout --quiet -b made-in-sandbox && echo x > tool/app.py")
        self.assertNotIn("made-in-sandbox", self.git("branch", "--format=%(refname:short)"))
        self.assertEqual((self.repo / "tool" / "app.py").read_text(), APP_SOURCE)

    def test_run_records_exit_code_and_log(self):
        self.start()
        self.ok("sandbox", REVIEW_ID, "one")
        result = self.ok("run", REVIEW_ID, "one", "--command", "echo hello; exit 3")
        self.assertEqual(result["run"], "one-1")
        self.assertEqual(result["exit_code"], 3)
        self.assertIn("hello", result["tail"])
        self.assertEqual(self.state()["runs"][0]["exit_code"], 3)

    def test_timeout_kills_the_whole_process_group(self):
        self.start()
        sandbox = pathlib.Path(self.ok("sandbox", REVIEW_ID, "one")["path"])
        result = self.ok("run", REVIEW_ID, "one", "--timeout", "1", "--command", "sleep 30 & echo $! > child.pid; wait")
        self.assertTrue(result["timed_out"])
        self.assertFalse(is_alive(int((sandbox / "child.pid").read_text())))

    def test_a_background_child_does_not_outlive_a_normal_exit(self):
        self.start()
        sandbox = pathlib.Path(self.ok("sandbox", REVIEW_ID, "one")["path"])
        result = self.ok("run", REVIEW_ID, "one", "--command", "sleep 30 & echo $! > child.pid")
        self.assertFalse(result["timed_out"])
        self.assertFalse(is_alive(int((sandbox / "child.pid").read_text())))

    def test_sandboxes_are_never_shared_and_clean_removes_them(self):
        self.start()
        sandbox = pathlib.Path(self.ok("sandbox", REVIEW_ID, "one")["path"])
        code, result = self.review("sandbox", REVIEW_ID, "one")
        self.assertEqual(code, 2, result)
        self.ok("clean", REVIEW_ID)
        self.assertFalse(sandbox.exists())


class AddTest(ReviewTestCase):
    def test_adds_valid_findings_with_ids_and_sources(self):
        self.start()
        code, result = self.add("state", [self.finding(source_id="ADV-007"), self.serious_finding()], model="gpt-5")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["added"], ["F-001", "F-002"])
        finding = self.state()["findings"][0]
        self.assertEqual(finding["sources"], [{"seat": "state", "model": "gpt-5", "source_id": "ADV-007"}])
        self.assertNotIn("source_id", finding)

    def test_rejects_the_whole_file_when_any_finding_is_invalid(self):
        self.start()
        broken = [
            self.finding(),
            self.serious_finding(impact=""),
            self.finding(locations=[{"path": "tool/missing.py", "line": 1}]),
            self.finding(locations=[{"path": "tool/app.py", "line": 99}]),
            self.finding(invariant="I9"),
            self.finding(evidence_class="REPRODUCED"),
            self.finding(evidence_class="DISPROVEN"),
            self.finding(severity="high"),
        ]
        code, result = self.add("state", broken)
        self.assertEqual(code, 1, result)
        problems = " ".join(result["problems"])
        self.assertIn("impact is required for P1", problems)
        self.assertIn("tool/missing.py does not exist", problems)
        self.assertIn("has 10 lines, not 99", problems)
        self.assertIn("invariant 'I9'", problems)
        self.assertIn("REPRODUCED needs the run ids", problems)
        self.assertIn("evidence_class must be one of", problems)
        self.assertIn("severity must be one of", problems)
        self.assertEqual(self.state()["findings"], [])

    def test_reproduced_findings_cite_real_runs(self):
        self.start()
        self.ok("sandbox", REVIEW_ID, "one")
        self.ok("run", REVIEW_ID, "one", "--command", "true")
        code, result = self.add("failure-injection", [self.finding(evidence_class="REPRODUCED", runs=["one-1"])])
        self.assertEqual(code, 0, result)
        code, result = self.add("state", [self.finding(evidence_class="REPRODUCED", runs=["one-9"])])
        self.assertEqual(code, 1, result)

    def test_unknown_seats_are_refused(self):
        self.start()
        path = self.write_json("findings/x.json", {"covered": [], "invariants_checked": [], "findings": []})
        code, result = self.review("add", REVIEW_ID, path, "--seat", "lead")
        self.assertEqual(code, 2, result)
        self.assertIn("invalid choice: 'lead'", result["error"])


class VerdictTest(ReviewTestCase):
    def setUp(self):
        super().setUp()
        self.start()
        self.add("state", [self.serious_finding()])
        self.ok("sandbox", REVIEW_ID, "one")
        self.ok("run", REVIEW_ID, "one", "--command", "true")

    def test_disproven_needs_a_run_or_a_code_path(self):
        code, result = self.verdicts("defense", [{"finding": "F-001", "evidence_class": "DISPROVEN", "note": "I read it differently."}])
        self.assertEqual(code, 1, result)
        self.assertIn("Otherwise use DISPUTED", result["problems"][0])

        code, result = self.verdicts("defense", [{"finding": "F-001", "evidence_class": "DISPROVEN", "code_path": "tool/app.py:7", "note": "Guarded."}])
        self.assertEqual(code, 0, result)

    def test_code_path_must_point_into_the_reviewed_commit(self):
        code, result = self.verdicts("defense", [{"finding": "F-001", "evidence_class": "DISPROVEN", "code_path": "tool/app.py:400", "note": "Guarded."}])
        self.assertEqual(code, 1, result)
        self.assertIn("has 10 lines", result["problems"][0])

    def test_a_seat_cannot_settle_its_own_finding(self):
        code, result = self.verdicts("state", [{"finding": "F-001", "evidence_class": "REPRODUCED", "runs": ["one-1"], "note": "Mine."}])
        self.assertEqual(code, 1, result)
        self.assertIn("cannot settle it", result["problems"][0])

    def test_fact_checker_reproduces_and_can_change_severity(self):
        result = self.ok("verdicts", REVIEW_ID, self.write_json("verdicts/fact-checker.json", [
            {"finding": "F-001", "evidence_class": "REPRODUCED", "runs": ["one-1"], "severity": "P0", "note": "Loses every first write."},
        ]), "--by", "fact-checker")
        self.assertEqual(result["applied"], [{"finding": "F-001", "evidence_class": "REPRODUCED", "severity": "P0"}])
        history = self.state()["findings"][0]["history"]
        self.assertEqual(history[0]["severity_from"], "P1")


class SupportingVerdictTest(ReviewTestCase):
    def test_agreeing_with_a_reproduced_finding_does_not_weaken_its_evidence(self):
        self.start()
        self.ok("sandbox", REVIEW_ID, "one")
        self.ok("run", REVIEW_ID, "one", "--command", "true")
        self.add("failure-injection", [self.serious_finding(evidence_class="REPRODUCED", runs=["one-1"])])
        result = self.ok("verdicts", REVIEW_ID, self.write_json("verdicts/defense.json", [
            {"finding": "F-001", "evidence_class": "CONFIRMED_STATIC", "note": "Holds."},
        ]), "--by", "defense")
        self.assertEqual(result["applied"][0]["evidence_class"], "REPRODUCED")

        result = self.ok("verdicts", REVIEW_ID, self.write_json("verdicts/fact-checker.json", [
            {"finding": "F-001", "evidence_class": "DISPUTED", "note": "Only fails with a stale cache."},
        ]), "--by", "fact-checker")
        self.assertEqual(result["applied"][0]["evidence_class"], "DISPUTED")


class MergeTest(ReviewTestCase):
    def test_suggests_nearby_findings_on_one_invariant_and_dedupe_folds_them(self):
        self.start()
        self.add("state", [self.finding(severity="P3")], model="claude-opus")
        self.add("external", [self.finding(severity="P2", locations=[{"path": "tool/app.py", "line": 9}], source_id="ADV-022")], model="gpt-5")
        self.add("architecture", [self.finding(category="naming", invariant="", locations=[{"path": "tool/README.md", "line": 1}])], model="claude-sonnet")

        result = self.ok("merge", REVIEW_ID)
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual([member["id"] for member in result["groups"][0]], ["F-001", "F-002"])

        result = self.ok("dedupe", REVIEW_ID, "F-001", "F-002")
        self.assertEqual(result["severity"], "P2")
        kept = self.state()["findings"][0]
        self.assertEqual(len(kept["sources"]), 2)
        self.assertEqual(self.state()["findings"][1]["duplicate_of"], "F-001")

        code, result = self.review("triage", REVIEW_ID, "F-002", "fixed", "--note", "done")
        self.assertEqual(code, 2, result)
        self.assertIn("duplicate of F-001", result["error"])

    def test_a_disproof_folded_into_a_claim_becomes_disputed(self):
        self.start()
        self.add("state", [self.finding()])
        self.add("domain", [self.finding(category="other", invariant="")])
        self.verdicts("defense", [{"finding": "F-001", "evidence_class": "DISPROVEN", "code_path": "tool/app.py:10", "note": "Guarded."}])
        result = self.ok("dedupe", REVIEW_ID, "F-002", "F-001")
        self.assertEqual(result["evidence_class"], "DISPUTED")


class CoverageTest(ReviewTestCase):
    def test_reports_unread_files_symbols_and_untested_invariants(self):
        self.start()
        self.add("state", [self.finding()], covered=["tool/app.py::load"], invariants_checked=[])
        result = self.ok("coverage", REVIEW_ID)
        self.assertIn("tool/app.py", result["files"]["unreviewed"])
        self.assertNotIn("tool/app.py::load", result["symbols"]["unreviewed"])
        self.assertNotIn("tool/app.py::Store.drop", result["symbols"]["unreviewed"], "a finding at line 10 covers Store.drop")
        self.assertIn("tool/app.py::Store.save", result["symbols"]["unreviewed"])
        self.assertEqual(result["invariants_untested"], ["I1"])

    def test_cycles_stop_at_three(self):
        self.start()
        self.ok("cycle", REVIEW_ID)
        self.ok("cycle", REVIEW_ID)
        code, result = self.review("cycle", REVIEW_ID)
        self.assertEqual(code, 2, result)
        self.assertIn("all 3 cycles", result["error"])


class ExportTest(ReviewTestCase):
    def test_packet_carries_files_invariants_brief_and_schema(self):
        self.ok("init", REVIEW_ID, "--target", "tool")
        self.write_json("invariants.json", INVARIANTS)
        code, result = self.review("export", REVIEW_ID)
        self.assertEqual(code, 2, result)

        self.ok("approve", REVIEW_ID, "invariants")
        result = self.ok("export", REVIEW_ID)
        packet = pathlib.Path(result["packet"]).read_text()
        self.assertIn("`tool/app.py`", packet)
        self.assertIn("Saves never lose data", packet)
        self.assertIn("independent reviewers", packet)
        self.assertIn('"invariants_checked"', packet)
        self.assertIn(self.git("rev-parse", "HEAD"), packet)


class ReportTest(ReviewTestCase):
    def challenged_run(self):
        """Builds a review with one reproduced P1 from two models and one disputed P2."""
        self.start()
        self.add("state", [self.serious_finding()], model="claude-opus", covered=["tool/app.py", "tool/README.md"], invariants_checked=["I1", "I2"])
        self.add("external", [self.serious_finding(source_id="ADV-001"), self.finding()], model="gpt-5")
        self.ok("merge", REVIEW_ID)
        self.ok("dedupe", REVIEW_ID, "F-001", "F-002")
        self.ok("sandbox", REVIEW_ID, "one")
        self.ok("run", REVIEW_ID, "one", "--command", "true")
        self.verdicts("defense", [
            {"finding": "F-001", "evidence_class": "CONFIRMED_STATIC", "note": "Holds."},
            {"finding": "F-003", "evidence_class": "DISPUTED", "note": "Callers check first."},
        ])
        self.verdicts("fact-checker", [{"finding": "F-001", "evidence_class": "REPRODUCED", "runs": ["one-1"], "note": "Reproduced."}])
        self.ok("coverage", REVIEW_ID)

    def test_refuses_without_a_valid_summary(self):
        self.challenged_run()
        code, result = self.review("report", REVIEW_ID)
        self.assertEqual(code, 1, result)
        self.assertIn("Write summary.md first", result["problems"][0])

        self.ledger("summary.md").write_text("Recommendation: Looks fine\n")
        code, result = self.review("report", REVIEW_ID)
        self.assertIn("must start with", result["problems"][0])

    def test_refuses_an_unchallenged_serious_finding(self):
        self.start()
        self.add("state", [self.serious_finding()])
        self.ledger("summary.md").write_text("Recommendation: Requires remediation\n")
        code, result = self.review("report", REVIEW_ID)
        self.assertEqual(code, 1, result)
        problems = " ".join(result["problems"])
        self.assertIn("No independent seat has challenged: F-001", problems)
        self.assertIn("fact-checker has not ruled on: F-001", problems)

    def test_ready_for_production_cannot_contradict_a_standing_p1(self):
        self.challenged_run()
        self.ledger("summary.md").write_text("Recommendation: Ready for production\n")
        code, result = self.review("report", REVIEW_ID)
        self.assertEqual(code, 1, result)
        self.assertIn("contradicts", result["problems"][0])

        self.ok("triage", REVIEW_ID, "F-001", "fixed", "--note", "Added __init__ in abc123")
        self.ok("report", REVIEW_ID)

    def test_writes_the_report_and_findings_export(self):
        self.challenged_run()
        self.ledger("summary.md").write_text("Recommendation: Requires remediation\n\nThe store loses its first write.\n")
        result = self.ok("report", REVIEW_ID)
        report = pathlib.Path(result["report"]).read_text()
        self.assertTrue(report.startswith("Recommendation: Requires remediation"))
        self.assertIn("| F-001 | P1 | Save loses data when data is unset |", report)
        self.assertIn("| More than one model | 1 | |", report)
        self.assertIn("F-003 (DISPUTED)", report)
        self.assertIn("Files reviewed: 2 of 2", report)
        self.assertIn("1 recorded runs", report)

        export = json.loads(pathlib.Path(result["findings"]).read_text())
        self.assertEqual([finding["id"] for finding in export["findings"]], ["F-001", "F-003"])
        self.assertEqual(export["duplicates"][0]["duplicate_of"], "F-001")

    def test_a_static_review_says_nothing_ran_and_skips_the_fact_check(self):
        self.start(is_execution_approved=False)
        self.add("state", [self.serious_finding()])
        self.ok("merge", REVIEW_ID)
        self.verdicts("defense", [{"finding": "F-001", "evidence_class": "CONFIRMED_STATIC", "note": "Holds."}])
        self.ledger("summary.md").write_text("Recommendation: Requires remediation\n")
        result = self.ok("report", REVIEW_ID)
        self.assertIn("Not executed.", pathlib.Path(result["report"]).read_text())


class ParticipationTest(ReviewTestCase):
    def write_report(self):
        """Writes a summary, runs report and returns the report text."""
        self.ok("merge", REVIEW_ID)
        self.ledger("summary.md").write_text("Recommendation: Requires remediation\n")
        result = self.ok("report", REVIEW_ID)
        return pathlib.Path(result["report"]).read_text()

    def test_a_lone_seat_is_reported_as_a_single_reviewer_with_no_external_review(self):
        self.start(is_execution_approved=False)
        self.add("state", [self.finding(severity="P3")])
        report = self.write_report()
        self.assertIn("Single reviewer: only the state seat submitted findings", report)
        self.assertIn("Second model: no reply was added, so this report holds no external review.", report)

    def test_an_external_review_is_reported_only_after_its_reply_is_added(self):
        self.start(is_execution_approved=False)
        self.add("state", [self.finding(severity="P3")])
        self.add("architecture", [])
        self.add("external", [], model="other-model")
        report = self.write_report()
        self.assertIn("Seats that submitted findings: state, architecture.", report)
        self.assertIn("Second model: its reply was added under the external seat.", report)

    def test_the_external_seat_cannot_be_added_without_a_reply_file(self):
        self.start(is_execution_approved=False)
        code, result = self.review("add", REVIEW_ID, str(self.ledger("findings/never-written.json")), "--seat", "external", "--model", "other-model")
        self.assertNotEqual(code, 0, result)
        self.assertEqual(self.state().get("coverage", []), [])


class RobustnessTest(ReviewTestCase):
    def test_a_damaged_ledger_still_answers_in_json(self):
        self.start()
        self.ledger("review.json").write_text('{"schema_version": 1}')
        code, result = self.review("status", REVIEW_ID)
        self.assertEqual(code, 2, result)
        self.assertIn("Unexpected KeyError", result["error"])


def is_alive(pid):
    """Returns whether a process is still running, giving a killed one a moment to go."""
    for _ in range(20):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        if is_zombie(pid):
            return False
        time.sleep(0.05)
    return True


def is_zombie(pid):
    """Returns whether a process has exited but not been reaped (Linux only; False elsewhere)."""
    status_path = pathlib.Path(f"/proc/{pid}/status")
    if not status_path.exists():
        return False
    for line in status_path.read_text().splitlines():
        if line.startswith("State:"):
            return "Z" in line
    return False


if __name__ == "__main__":
    unittest.main()
