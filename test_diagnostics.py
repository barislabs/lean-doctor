import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lean_doctor import summarise


class EvidenceTests(unittest.TestCase):
    def test_native_compiler_status_and_diagnostic_are_distinct(self):
        report = summarise("cc: error: unsupported option\nerror: external command 'cc' exited with code 1")
        self.assertIn("Total error lines: 2", report)
        self.assertIn("Native compiler error** (log 1)", report)
        self.assertIn("unsupported option", report)
        self.assertIn("log 2", report)

    def test_git_context_only_from_adjacent_checkout(self):
        error = "error: external command 'git' exited with code 128"
        checkout = "info: Widgets: checking out revision 'ab1234'"
        report = summarise(checkout + "\n" + error)
        self.assertIn("Dependency", report)
        self.assertIn("Widgets", report)
        self.assertIn("ab1234", report)
        self.assertIn("log 1", report)
        self.assertNotIn("Widgets", summarise(checkout + "\n## Test\n" + error))

    def test_download_status_and_unrelated_trace(self):
        report = summarise("> error: could not download file from 'example'\n"
                           "> info: caused by: http request returned an unsuccessful status code: 504")
        self.assertIn("Infrastructure", report)
        self.assertIn("504", report)
        self.assertIn("log 2", report)
        self.assertNotIn("unrelated", summarise("error: build failed\ninfo: unrelated"))

    def test_explicit_replacements_only(self):
        report = summarise("warning: A.lean:3:1: `old` has been deprecated: Use `new` instead\n"
                           "warning: B.lean:4:2: `old` has been deprecated: Use `new` instead\n"
                           "warning: P.lean:1:1: 'Old.Api' has been deprecated: "
                           "please replace this import by\n\nimport New.Api\nerror: build failed")
        self.assertIn("Lean suggestions", report)
        self.assertIn("` old ` → ` new `", report)
        self.assertIn("log 1, 2", report)
        self.assertIn("New.Api", report)
        self.assertIn("log 3", report)
        self.assertIn("log 5", report)
        self.assertIn("Error lines: 0", report)
        self.assertNotIn("Lean suggestions", summarise("warning: old is deprecated"))

    def test_compiler_and_config_can_coexist(self):
        report = summarise("error: src/Calc.lean:1:0: Type mismatch\n"
                           "error: lakefile.lean:2:0: unknown identifier\nerror: build failed")
        self.assertIn("Compiler", report)
        self.assertIn("Configuration", report)
        self.assertIn("Error lines: 2", report)

    def test_missing_module_chain_with_unrelated_import(self):
        log = ("error: no such file or directory (error code: 2)\n"
               "  file: ./.lake/packages/demo/Demo/Old.lean\n"
               "error: Root/A.lean: bad import 'Demo.Old'\n"
               "error: Root/B.lean: bad import 'Root.A'\n"
               "error: Root/C.lean: bad import 'Elsewhere.A'")
        report = summarise(log)
        self.assertIn("Possible import cascade", report)
        self.assertIn("Demo/Old.lean", report)
        self.assertIn("log 2", report)
        self.assertIn("log 3, 4", report)
        self.assertNotIn("log 3, 4, 5", report)
        self.assertIn("Elsewhere.A", report)
        self.assertNotIn("Possible import cascade", summarise(log.replace(
            "Root.A'", "Other.A'")))
        self.assertNotIn("Possible import cascade", summarise(log.replace(
            "error: Root/B", "## Test Output\nerror: Root/B")))

    def test_unmatched_error_keeps_original_evidence(self):
        report = summarise("error: something mysterious\ninfo: caused by: guess")
        self.assertIn("something mysterious", report)
        self.assertNotIn("guess", report)
        self.assertNotIn("Dependency", report)

    def test_ambiguous_path_suffix_does_not_link_two_missing_files(self):
        log = ("error: no such file or directory\n  file: Foo/Old.lean\n"
               "error: no such file or directory\n  file: Bar/Old.lean\n"
               "error: B.lean: bad import 'Old'\nerror: C.lean: bad import 'B'")
        self.assertNotIn("Possible import cascade", summarise(log))

    def test_error_hint_keeps_severity_and_repeated_values(self):
        log = ("error: Main.lean:5:2: `alpha` has been deprecated: Use `beta` instead\n"
               "warning: Main.lean:6:2: `alpha` has been deprecated: Use `gamma` instead")
        self.assertIn("Error lines: 1", summarise(log))
        report = summarise(log, redact=True)
        self.assertEqual(report, summarise(log, redact=True))
        self.assertNotIn("alpha", report)
        suggestions = [line for line in report.splitlines() if " → " in line]
        self.assertEqual(len(suggestions), 2)
        self.assertEqual(suggestions[0].split(" → ")[0], suggestions[1].split(" → ")[0])


class ComparisonTests(unittest.TestCase):
    def test_changes_in_order_do_not_look_like_a_regression(self):
        lines = ["error: A.lean:3:1: bad", "error: B.lean:2:0: bad", "error: build failed"]
        report = summarise("\n".join(lines), baseline="\n".join(reversed(lines)))
        self.assertIn("0 current only · 3 shared · 0 previous only", report)

    def test_unreadable_baseline_reports_failure_without_path(self):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, "-B", root / "lean_doctor.py", root / "example.log",
                 "--baseline", Path(tmp) / "secret.log", "--redact"],
                capture_output=True, encoding="utf8")
            self.assertEqual(result.returncode, 2)
            self.assertNotIn("secret", result.stderr)
            self.assertEqual(result.stdout, "")
    def test_duplicates_match_once_and_keep_line_references(self):
        a = "error: A.lean:4:2: mismatch"
        b = "error: B.lean:3:2: mismatch"
        report = summarise(f"{a}\n{a}\n{b}", baseline=f"{a}\nerror: build failed")
        self.assertIn("2 current only", report)
        self.assertIn("1 shared", report)
        self.assertIn("1 previous only", report)
        self.assertIn("Current log 2, 3", report)
        self.assertIn("Previous log 2", report)
        self.assertIn("Error lines: 3", report)

    def test_missing_evidence_is_not_success(self):
        report = summarise("error: build failed", baseline="warning: x\n...(truncated)")
        self.assertIn("previous log may be incomplete", report)
        self.assertNotIn("success", report.lower())
        self.assertNotIn("resolved", report.lower())

    def test_previous_clean_run_and_identical_run(self):
        log = "error: C.lean:2:1: bad"
        self.assertIn("1 current only", summarise(log, baseline="Build completed successfully"))
        self.assertIn("0 current only", summarise(log, baseline="> " + log))

    def test_cli_redacts_all_free_text_including_snapshots(self):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private.log"
            path.write_text("error: C:\\Users\\Alice\\Private.lean:2:1: token=abcsecret\n"
                            "  user@example.org\nwarning: X.lean:1:2: `foo` has been deprecated: "
                            "Use `bar` instead\nerror: could not download file from 'private-site'\n"
                            "info: caused by: PRIVATE_REASON", encoding="utf8")
            result = subprocess.run(
                [sys.executable, "-B", root / "lean_doctor.py", path, "--redact",
                 "--baseline", root / "example.log", "--before", root / "examples/before",
                 "--after", root / "examples/after"], capture_output=True, encoding="utf8", check=True)
            for text in ("Alice", "Private", "abcsecret", "example.org", "foo", "bar",
                         "private-site", "PRIVATE_REASON", "Atlas", "111111", "Demo/", "v4.23"):
                self.assertNotIn(text, result.stdout)
            self.assertIn("Redacted", result.stdout)
            self.assertIn("log 1", result.stdout)
            self.assertIn("2 changed", result.stdout)
            self.assertIn("previous only", result.stdout)
