"""Exercise the public command with independent, local before and after files."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GIT = {"name": "Lib", "type": "git", "rev": "abc", "inputRev": "main",
       "url": "https://example.invalid/lib", "inherited": False}
LOCAL = {"name": "Tools", "type": "path", "dir": "../tools", "inherited": True}


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "lean_doctor.py"), str(ROOT / "example.log"), *args],
        capture_output=True, encoding="utf-8")


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.before = Path(temp.name) / "old version"
        self.after = Path(temp.name) / "new version"
        for folder in (self.before, self.after):
            folder.mkdir()
            (folder / "lean-toolchain").write_text("v1\n", encoding="utf-8-sig")
            self.manifest(folder, [GIT, LOCAL])

    def manifest(self, folder, packages, version="1.2.0"):
        data = {"version": version, "packages": packages}
        (folder / "lake-manifest.json").write_text(json.dumps(data), encoding="utf-8-sig")

    def report(self):
        result = run_cli("--before", self.before, "--after", self.after)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Demo/First.lean:12:4", result.stdout)
        self.assertIn("Build failure", result.stdout)
        return result.stdout

    def test_example_has_full_comparison(self):
        self.before, self.after = ROOT / "examples/before", ROOT / "examples/after"
        report = self.report()
        self.assertLess(report.index("Demo/First.lean:12:4"), report.index("## Update comparison"))
        for value in ("v4.23.0", "v4.24.0", "Atlas", "1" * 40, "2" * 40, "main",
                      "OldNotes", "NewNotes", "../tools", "inherited", "1 added",
                      "1 removed", "2 changed", "cause"):
            self.assertIn(value, report)

    def test_reordering_does_not_change_output(self):
        report = self.report()
        self.manifest(self.after, [LOCAL, GIT], "1.3.0")
        self.assertEqual(report, self.report())
        self.assertIn("Toolchain unchanged", report)
        self.assertIn("2 unchanged", report)
        self.assertIn("contents", report)

    def test_toolchain_only(self):
        (self.after / "lean-toolchain").write_text("v2\n", encoding="utf-8")
        report = self.report()
        self.assertIn("` v1 ` → ` v2 `", report)
        self.assertIn("2 unchanged", report)

    def test_inherited_revision_and_same_prefix(self):
        old = dict(GIT, inherited=True, rev="123456789abc00")
        self.manifest(self.before, [old])
        self.manifest(self.after, [dict(old, rev="123456789abc01")])
        report = self.report()
        self.assertIn("123456789abc00", report)
        self.assertIn("123456789abc01", report)
        self.assertIn("inherited", report)
        self.assertIn("1 changed", report)

    def test_requested_ref_and_inheritance_only(self):
        self.manifest(self.after, [dict(GIT, inputRev="stable", inherited=True), LOCAL])
        report = self.report()
        self.assertIn("direct → inherited", report)
        self.assertIn("` main ` → ` stable `", report)
        self.assertIn("1 changed", report)
        self.assertNotIn("` abc ` → ` abc `", report)

    def test_source_switch_and_url_privacy(self):
        self.manifest(self.after, [dict(GIT, url="https://token@example.invalid/other"),
                                   dict(GIT, name="Tools")])
        report = self.report()
        self.assertIn("URL changed", report)
        self.assertNotIn("token", report)
        self.assertIn("../tools", report)
        self.assertIn("abc", report)
        self.assertIn("2 changed", report)

    def test_no_manifest_does_not_mean_removed(self):
        (self.after / "lake-manifest.json").unlink()
        report = self.report()
        self.assertIn("after/lake-manifest.json", report)
        self.assertIn("missing", report)
        self.assertIn("Toolchain unchanged", report)
        self.assertNotIn("removed", report)

    def test_bad_manifest_cannot_manufacture_package_deltas(self):
        for packages, version, reason in (
            ([GIT], "2.0.0", "unsupported"),
            ([GIT], None, "version"),
            ([GIT, GIT], "1.2.0", "duplicate"),
            ([dict(GIT, rev=None)], "1.2.0", "rev"),
            ([dict(LOCAL, dir="")], "1.2.0", "dir"),
            ([dict(GIT, inherited="false")], "1.2.0", "inherited"),
            ([dict(GIT, type="unknown")], "1.2.0", "type"),
            ({}, "1.2.0", "packages"),
        ):
            with self.subTest(reason=reason):
                self.manifest(self.before, packages, version)
                report = self.report()
                self.assertIn("before/lake-manifest.json", report)
                self.assertIn(reason, report)
                self.assertNotIn(" added", report)

    def test_malformed_json_and_bad_encoding(self):
        for data in (b'{"packages": [', b'\xff', b'{"version":"1.2.0","packages":[],"packages":[]}'):
            with self.subTest(data=data):
                (self.after / "lake-manifest.json").write_bytes(data)
                report = self.report()
                self.assertIn("after/lake-manifest.json", report)
                self.assertIn("Package comparison unavailable", report)
                self.assertNotIn("removed", report)

    def test_bad_toolchains_do_not_hide_manifest_changes(self):
        (self.before / "lean-toolchain").unlink()
        (self.after / "lean-toolchain").write_text("  ", encoding="utf-8")
        self.manifest(self.after, [])
        report = self.report()
        self.assertIn("before/lean-toolchain", report)
        self.assertIn("after/lean-toolchain", report)
        self.assertIn("2 removed", report)

    def test_snapshot_directory_missing(self):
        self.after = self.after / "absent"
        report = self.report()
        self.assertIn("` v1 ` → unavailable", report)
        self.assertIn("after/lean-toolchain (missing)", report)
        self.assertIn("after/lake-manifest.json (missing)", report)
        self.assertNotIn("removed", report)

    def test_path_copy_and_git_subdirectory_metadata(self):
        self.manifest(self.after, [dict(LOCAL, copy=True), dict(GIT, subDir="lean")], "1.3.0")
        report = self.report()
        self.assertIn("copy setting changed", report)
        self.assertIn("subdirectory changed", report)
        self.assertIn("2 changed", report)

    def test_no_source_location_with_comparison(self):
        from lean_doctor import summarise
        from snapshots import read_snapshot
        comparison = read_snapshot(self.before, "before"), read_snapshot(self.after, "after")
        report = summarise("error: X.lean:2:...(truncated)", comparison)
        self.assertTrue(report.startswith("# Lean build report\n\n**Incomplete input.**"))
        self.assertIn("2 unchanged", report)
        self.assertIn("Check the original log", report)
        self.assertNotIn("Most frequent", report)

    def test_untrusted_metadata(self):
        self.manifest(self.after, [dict(LOCAL, name="`<b>`", dir="x\n![x](url)")])
        report = self.report()
        self.assertIn("`` `<b>` ``", report)
        self.assertIn("` x ![x](url) `", report)

    def test_both_flags_required_and_log_only_preserved(self):
        for flag in ("--before", "--after"):
            result = run_cli(flag, self.before)
            self.assertEqual(result.returncode, 2)
            self.assertIn("--before and --after", result.stderr)
        self.assertNotIn("Toolchain", run_cli().stdout)
