import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from lean_doctor import summarise


class ReportTests(unittest.TestCase):
    def test_repeated_errors(self):
        log = "\n".join(f"error: A.lean:{i}:1: Type mismatch" for i in range(5))
        report = summarise(log)
        self.assertIn("Error lines: 5 | Distinct messages: 1", report)
        self.assertIn("2 more", report)

    def test_windows_and_colour(self):
        location = r"C:\My Project\A.lean:12:3"
        self.assertIn(location, summarise(f"\x1b[31merror:\x1b[0m {location}: failed"))

    def test_unknown_failure(self):
        self.assertIn("Check the original log", summarise("error: build failed"))

    def test_build_failure_with_and_without_locations(self):
        for prefix in ("", "error: Sky.lean:4:2: bad term\n"):
            with self.subTest(prefix=prefix):
                report = summarise(prefix + "error: build failed")
                self.assertIn("Build failure", report)
                self.assertIn("build failed", report)
                self.assertIn(f"log {2 if prefix else 1}", report)
                self.assertIn(f"Error lines: {int(bool(prefix))} |", report)

    def test_other_unlocated_errors_are_preserved(self):
        report = summarise("error: package lakefile is missing")
        self.assertIn("package lakefile is missing", report)
        self.assertIn("Error lines: 0", report)
        self.assertNotIn("Incomplete input", report)

    def test_quoted_issue_preserves_lines_and_context(self):
        report = summarise("Quoted output\n> > error: Demo.lean:3:2: Type mismatch\n"
                           "> >   x + y\n> error: dependency missing\n> error: build failed")
        self.assertIn("Error lines: 1 | Distinct messages: 1", report)
        self.assertIn("log 2", report)
        self.assertIn("x + y", report)
        self.assertIn("dependency missing", report)
        self.assertIn("Build failure** (log 5)", report)

    def test_linker_errors_are_not_lean_source_errors(self):
        report = summarise("ld.lld: error: undefined symbol: <method>\n"
                           "ld.lld: error: missing library\nerror: build failed")
        self.assertIn("Error lines: 0", report)
        self.assertIn("Linker error** (log 1)", report)
        self.assertIn("Linker error** (log 2)", report)
        self.assertIn("` ld.lld: error: undefined symbol: <method> `", report)

    def test_diff_examples_and_prose_are_not_errors(self):
        report = summarise("> - error: old\n> + error: new\nexpected error: example")
        self.assertNotIn("(log ", report)

    def test_truncated_sections_and_repeated_location(self):
        log = ("error: Leaf.lean:3:...(truncated)\n```\n## Test Output\n"
               "error: Leaf.lean:3:4: stuck\nerror: Leaf.lean:3:4: stuck\n"
               "trace: stuff...(truncated)\n```")
        report = summarise(log)
        self.assertIn("Incomplete input", report)
        self.assertIn("log lines 1, 6", report)
        self.assertIn("Leaf.lean:3:", report)
        self.assertIn("Error lines: 2 | Distinct messages: 1", report)
        self.assertIn("log 4, 5", report)
        self.assertEqual(report.count("Leaf.lean:3:4"), 1)

    def test_partial_location_at_end_without_marker(self):
        for tail in ("M.lean:28", "M.lean:10:", "M.lean:10:3", "M.lean:", ""):
            with self.subTest(tail=tail):
                report = summarise("trace: start\nerror: " + tail)
                self.assertIn("Possibly incomplete", report)
                self.assertIn("log 2", report)
                self.assertIn("Error lines: 0", report)

    def test_marker_without_error_and_no_false_alarm_for_prose(self):
        self.assertIn("Incomplete input", summarise("trace: x\n[TRUNCATED]\n"))
        report = summarise("error: X.lean:2:0: truncated series")
        self.assertNotIn("Incomplete input", report)
        self.assertNotIn("Possibly incomplete", report)

    def test_complete_location_at_end_with_missing_message(self):
        report = summarise("error: X.lean:2:0:\n")
        self.assertIn("Possibly incomplete message", report)
        self.assertIn("Error lines: 1", report)
        self.assertIn("log 1", report)
        continued = summarise("error: X.lean:2:0:\n  details below")
        self.assertNotIn("Possibly incomplete", continued)
        self.assertIn("details below", continued)

    def test_indented_diagnostic_is_not_an_excerpt(self):
        report = summarise("error: A.lean:1:2: unknown\r\n  error: B.lean:2:2: unexpected")
        self.assertEqual(report.count("B.lean"), 1)
        self.assertIn("log 2", report)

    def test_warnings_or_empty_input_give_no_verdict(self):
        for log in ("", "warning: Sky.lean:3:0: unused variable"):
            report = summarise(log)
            self.assertIn("No source-located Lean errors", report)
            self.assertIn("Check the original log", report)
            self.assertNotIn("success", report.lower())

    def test_multiline_details_and_physical_lines(self):
        log = ("error: North.lean:7:9: Type mismatch\n  red\nhas type\n  Colour\n"
               "error: South.lean:1:4: Type mismatch\n  pi\nhas type\n  Real")
        report = summarise(log)
        self.assertIn("Error lines: 2 | Distinct messages: 1", report)
        self.assertIn("red", report)
        self.assertIn("pi", report)
        self.assertIn("log 1", report)
        self.assertIn("log 5", report)
        self.assertIn("opening", report)

    def test_common_group_first_and_all_overflow_references(self):
        log = "error: Z.lean:1:0: rare\n" + "\n\n".join(
            f"error: File{i}.lean:1:0: frequent" for i in range(5))
        report = summarise(log)
        self.assertIn("**First source error**", report)
        self.assertIn("log 1 · ` Z.lean:1:0 `", report)
        self.assertLess(report.index("- **5**"), report.index("- **1**"))
        self.assertEqual(report.count("File"), 3)
        self.assertIn("2 more at log lines 8, 10", report)

    def test_no_duplicate_overview_when_first_group_is_top(self):
        report = summarise("error: Z.lean:1:0: one\nerror: Y.lean:2:0: two")
        self.assertNotIn("**First source error**", report)

    def test_markdown_is_literal_even_with_backticks(self):
        report = summarise("error: [x](url).lean:1:2: `` <img src=x> ![alt](url) ``\n"
                           "  `detail`\nerror: <b>oops</b>")
        self.assertIn("``` `` <img src=x> ![alt](url) `` ```", report)
        self.assertIn("` [x](url).lean:1:2 `", report)
        self.assertIn("`` `detail` ``", report)
        self.assertIn("` error: <b>oops</b> `", report)

    def test_cli_rejects_utf16_current_and_baseline_without_disclosing_paths(self):
        script = Path(__file__).with_name("lean_doctor.py")
        with tempfile.TemporaryDirectory() as directory:
            good = Path(directory) / "good.log"
            good.write_text("error: Main.lean:2:0: Type mismatch", encoding="utf-8")
            bad = Path(directory) / "PrivateName.log"
            for encoding in ("utf-16-le", "utf-16-be"):
                bad.write_bytes(("\ufeff" + good.read_text(encoding="utf-8")).encode(encoding))
                for label, args in (("current", [bad]), ("baseline", [good, "--baseline", bad])):
                    result = subprocess.run([sys.executable, "-B", script, *args, "--redact"],
                                            capture_output=True, encoding="utf-8")
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertIn(label, result.stderr)
                    self.assertIn("UTF-16", result.stderr)
                    self.assertIn("UTF-8", result.stderr)
                    self.assertNotIn("PrivateName", result.stderr)

    def test_cli_handles_unicode_bom_and_invalid_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.log"
            path.write_bytes("error: λ.lean:1:2: ∀".encode("utf-8-sig") + b"\xff")
            result = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).with_name("lean_doctor.py")), str(path)],
                capture_output=True, check=True)
            report = result.stdout.decode("utf-8")
            self.assertIn("λ.lean:1:2", report)
            self.assertIn("∀\ufffd", report)
