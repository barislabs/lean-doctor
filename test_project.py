"""Static project checks. Fixtures are data only and never built."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from diagnostics import parse
from lean_doctor import summarise
from project import MANIFEST, imports, inspect, read_project, relative, targets
from workspace import ROOT, analyse, sample

PROJECT = ROOT / "examples/project"
MISSING = ".lake/packages/Atlas/Atlas/Legacy.lean"
BAD = "error: Demo/Map.lean: bad import 'Atlas.Legacy'"


def example():
    data = sample()
    data["project"] = read_project(PROJECT, parse(data["log"]))
    return data


class ProjectTests(unittest.TestCase):
    def test_suffix_hit_does_not_verify_the_module_provider(self):
        log = ("error: Sub/Config.lean:1:15: Unknown identifier 'missing'\n"
               "error: Main.lean: bad import 'Config'\nerror: build failed")
        files = {"Main.lean": "import Config", "Sub/Config.lean": "def a : Nat := missing",
                 "Config.lean": "def b : Nat := 1"}
        for trace in (False, True):
            data = {"log": log, "project": files, "trace": trace}
            model = analyse(data)
            lead = model["leads"][0]
            self.assertEqual(lead["imports"], {2: 1})
            self.assertEqual(lead["project_status"], "Chain unverified")
            self.assertIn("which file", model["first"]["check"])
            for endpoint in ("/report", "/redacted"):
                report = analyse(data, endpoint)
                self.assertIn("Chain unverified", report)
                self.assertNotIn("Matching module paths", report)
                self.assertNotIn("Earlier failure in the imported file", report)
            exact = analyse({**data, "log": log.replace("Sub/Config", "Config")})
            self.assertEqual(exact["leads"][0]["project_status"], "Paths and imports match")
            if trace:
                self.assertFalse(model["isolation"]["trace"]["links"])
                self.assertEqual(exact["isolation"]["trace"]["links"][0]["root"], 1)

    def test_every_import_edge_needs_support_including_package_and_intermediate_paths(self):
        data = example()
        data["project"]["Atlas/Legacy.lean"] = True
        self.assertEqual(analyse(data)["leads"][0]["project_status"], "Chain unverified")
        data = example()
        data["log"] = data["log"].replace("Demo/Map.lean", "Other/Demo/Map.lean")
        data["project"]["Other/Demo/Map.lean"] = data["project"]["Demo/Map.lean"]
        lead = analyse(data)["leads"][0]
        self.assertEqual(lead["imports"], {5: 3, 6: 5})
        self.assertEqual(lead["project_status"], "Chain unverified")

    def test_evidence_supports_chain_and_leaves_other_errors_separate(self):
        result = analyse(example())
        self.assertEqual(result["leads"][0]["project_status"], "Paths and imports match")
        self.assertEqual(result["leads"][0]["imports"], {5: 3, 6: 5})
        self.assertEqual([(c["line"], c["number"]) for c in result["checks"]],
                         [(3, None), (5, 2), (6, 1), (7, 15), (9, 21)])
        root = result["checks"][0]
        self.assertEqual((root["package"], root["dependency"], root["pin"]), ("Atlas", "direct", "2" * 40))

    def test_can_contradict_a_reported_absence_without_claiming_a_fix(self):
        data = example()
        data["project"][MISSING] = True
        result = analyse(data)
        self.assertEqual(result["leads"][0]["project_status"], "Project differs")
        self.assertEqual(result["checks"][0]["status"], "Differs")
        self.assertIn("present now", analyse(data, "/report"))
        self.assertTrue(result["failed"])

    def test_stale_chain_is_demoted_without_losing_links(self):
        data = example()
        data["log"] += "\nerror: lakefile.lean:1:1: unexpected token"
        data["project"]["Demo/Map.lean"] = "import New.Module"
        result = analyse(data)
        self.assertEqual(result["leads"][0]["title"], "Project configuration")
        self.assertEqual(result["leads"][1]["imports"], {5: 3, 6: 5})
        self.assertEqual(result["leads"][1]["project_status"], "Project differs")
        self.assertIn("This import is absent", analyse(data, "/report"))

    def test_no_parent_or_importer_does_not_confirm_absence(self):
        result = analyse({"log": sample()["log"], "project": {}})
        self.assertEqual(result["leads"][0]["project_status"], "Chain unverified")
        self.assertTrue(all(c["status"] == "Unknown" for c in result["checks"]))

    def test_pathless_bad_import_has_a_source_lead_only_when_found(self):
        log = "error: no such file or directory\n" + BAD
        self.assertEqual(analyse({"log": log})["leads"], [])
        data = {"log": log, "project": {"Demo/Map.lean": "module\nimport Atlas.Legacy", "Atlas/": True}}
        result = analyse(data)
        self.assertEqual(result["leads"][0]["line"], 2)
        self.assertEqual(result["leads"][0]["imports"], {})
        self.assertEqual(result["checks"][0]["number"], 2)
        self.assertIn("No file at the conventional", analyse(data, "/report"))
        data["project"]["Atlas/Legacy.lean"] = True
        self.assertIn("A project source exists", analyse(data, "/report"))

    def test_import_parser_ignores_nested_comments_strings_and_prefixes(self):
        source = ("/- import Fake\n/- nested -/\nimport Other -/\nmodule\n-- import Fake\n"
                  "public meta import Atlas.Legacy2\nimport /- annotation -/ Atlas.Legacy -- comment\n"
                  'def x := "import Fake"\nimport Too.Late')
        names, complete = imports(source)
        self.assertTrue(complete)
        self.assertEqual(names, {"Atlas.Legacy2": 6, "Atlas.Legacy": 7})
        for other in ("import Atlas.Legacy2", "-- import Atlas.Legacy", 'def x := "import Atlas.Legacy"'):
            self.assertEqual(inspect(parse(BAD), {"Demo/Map.lean": other})[0].status, "Differs")

    def test_inconclusive_headers_are_unknown(self):
        for source in ("import\n  Atlas.Legacy", "import «Atlas.Legacy»", "/- import Atlas.Legacy",
                       "import A B", None):
            self.assertEqual(inspect(parse(BAD), {"Demo/Map.lean": source})[0].status, "Unknown")

    def test_source_lines_are_scoped_to_occurrences(self):
        log = "A.lean:1:2: error: bad\nA.lean:2:2: error: bad\nA.lean:3:2: error: cut [truncated]"
        rows = inspect(parse(log), {"A.lean": "example : Nat := 1\n"})
        self.assertEqual([(r.line, r.status) for r in rows], [(1, "Matches"), (2, "Differs")])

    def test_missing_compiled_module_checks_only_the_artifact_path(self):
        artifact = ".lake/build/lib/lean/P/Old.olean"
        for separator in (" ", "\n  "):
            text = ("error: X.lean:1:0: object file" + separator + "'" + artifact + "'" +
                    separator + "of module P.Old does not exist")
            log = parse(text)
            self.assertEqual(targets(log)[artifact], "exists")
            self.assertNotIn("X.lean", targets(log))
            self.assertEqual(inspect(log, {"X.lean": "import P.Old"})[0].status, "Unknown")
            self.assertEqual(inspect(log, {artifact: True})[0].status, "Differs")
            self.assertEqual(inspect(log, {".lake/build/lib/lean/P/": True})[0].status, "Matches")
            partial = parse(text.replace(artifact, "…/" + artifact))
            self.assertEqual(inspect(partial, {artifact: True})[0].status, "Unknown")

    def test_selected_package_disagrees_with_snapshot(self):
        data = example()
        data["project"][MANIFEST] = data["project"][MANIFEST].replace("2"*40, "1"*40)
        result = analyse(data)
        self.assertEqual(result["checks"][0]["status"], "Differs")
        self.assertEqual(result["leads"][0]["project_status"], "Project differs")
        self.assertIn("differs from the supplied after snapshot", analyse(data, "/redacted"))
        del data["after"]
        self.assertEqual(analyse(data)["checks"][0]["status"], "Matches")

    def test_manifest_malformed_and_untrusted_urls_are_never_rendered(self):
        data = example()
        data["project"][MANIFEST] = "invalid"
        self.assertEqual(analyse(data)["checks"][0]["package"], "")
        data["project"][MANIFEST] = json.dumps({"version": "1.2.0", "packages": [
            {"name": "Atlas", "type": "git", "rev": "secretpin", "inherited": True,
             "url": "https://credential@private.invalid"}]})
        self.assertIn("inherited", analyse(data, "/report"))
        self.assertNotIn("credential", analyse(data, "/report"))
        self.assertNotIn("credential", json.dumps(analyse(data)))
        report = analyse(data, "/redacted")
        for value in ("secretpin", "Atlas", "Demo", "Legacy", "credential", "Chart"):
            self.assertNotIn(value, report)

    def test_paths_do_not_escape_project_or_name_devices(self):
        for name in ("../x.lean", r"C:\Users\x.lean", "/private/x.lean", r"\\host\x.lean",
                     "x.lean:a.lean", "NUL.lean", "a/../b.lean", "a/.git/c.lean", "a\nx.lean",
                     "AUX/b.lean", "$R/Foo.lean", "x.olean", "x.lean."):
            self.assertEqual(relative(name), "", name)
        self.assertEqual(relative(r".\Demo\./A.lean"), "Demo/A.lean")
        self.assertEqual(targets(parse("error: ../x.lean:1:2: bad")), {MANIFEST: "read"})

    def test_only_requested_paths_read_and_invalid_encoding_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "A.lean").write_bytes(b"\xff")
            (root / "B.lean").write_bytes(b"\xef\xbb\xbfimport Valid")
            (root / "unrelated.lean").write_text("private")
            log = parse("error: A.lean:1:1: bad\nerror: B.lean:1:1: bad")
            data = read_project(root, log)
            self.assertEqual(data, {"A.lean": None, "B.lean": "import Valid"})
            with patch("project.MAX_FILE", 1):
                self.assertIsNone(read_project(root, log)["B.lean"])

    def test_refuses_linked_paths_before_reading(self):
        with patch("project.linked", side_effect=[False, True, True, True, True]):
            data = read_project(PROJECT, parse(BAD))
        self.assertIsNone(data["Demo/Map.lean"])
        self.assertEqual(inspect(parse(BAD), data)[0].status, "Unknown")

    def test_browser_never_uses_client_as_local_path(self):
        with patch.object(Path, "open", side_effect=AssertionError("unexpected file read")):
            with self.assertRaises(ValueError):
                analyse({"log": BAD, "project": "C:/private"})
            result = analyse({"log": BAD, "project": {"Demo/Map.lean": "import Atlas.Legacy"}})
            self.assertEqual(result["checks"][0]["number"], 1)
            self.assertEqual(analyse({"log": BAD}, "/targets")["paths"]["Demo/Map.lean"], "read")

    def test_cli_and_browser_reports_agree_for_combined_inputs(self):
        for redacted in (False, True):
            command = [sys.executable, "-B", "lean_doctor.py", "examples/update.log",
                       "--project", "examples/project", "--baseline", "examples/previous.log",
                       "--before", "examples/before", "--after", "examples/after"]
            if redacted:
                command.append("--redact")
            report = subprocess.check_output(command, cwd=ROOT, encoding="utf8")
            self.assertEqual(report, analyse(example(), "/redacted" if redacted else "/report"))

    def test_bad_project_root_fails_without_private_paths(self):
        result = subprocess.run([sys.executable, "-B", "lean_doctor.py", "example.log",
                                 "--project", "missing-private-project", "--redact"],
                                cwd=ROOT, capture_output=True, encoding="utf8")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("missing-private-project", result.stderr)
        self.assertEqual(result.stdout, "")
