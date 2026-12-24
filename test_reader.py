"""Everyday reading contract shared by the browser and the Markdown report."""
from copy import deepcopy
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from diagnostics import parse
from lean_doctor import render_report, summarise
from project import read_project
from reader import analyse_log, read_log
from workspace import ROOT, analyse, browser_view, sample, snapshot


class FirstCheckTests(unittest.TestCase):
    def setUp(self):
        self.log = sample()["log"]
        self.project = read_project(ROOT / "examples/project", parse(self.log))

    def test_import_chain_stays_first_even_when_another_file_can_be_located(self):
        for files, trace in ((None, False), (self.project, False), (self.project, True)):
            with self.subTest(project=bool(files), trace=trace):
                data = {"log": self.log, "project": files, "trace": trace}
                model = analyse(data)
                first = model["first"]
                self.assertEqual((first["line"], first["title"]), (3, "Missing file"))
                lead = model["leads"][0]
                self.assertEqual(first["line"], lead["line"])
                self.assertEqual(lead["path"], ".lake/packages/Atlas/Atlas/Legacy.lean")
                self.assertEqual(lead["evidence"], 4)
                self.assertEqual(lead["imports"], {5: 3, 6: 5})
                self.assertIsNone(first["demoted"])
                self.assertEqual(sorted(o["line"] for item in model["items"]
                                        for o in item["occurrences"]), [3, 5, 6, 7, 9, 11])
                if files:
                    self.assertEqual(model["isolation"]["ranked"][0]["log_line"], 7)
                report = summarise(self.log, project=files, trace=trace)
                self.assertIn("**Check first · Missing file** (log 3 · evidence at log 4). " +
                              first["check"], report)
                self.assertIn("log 3 → 5 · log 5 → 6", report)
                self.assertEqual(report + "\n", analyse(data, "/report"))

    def test_status_only_requests_the_preceding_diagnostic_even_with_a_folder(self):
        for project in (None, self.project):
            data = {"log": "error: build failed", "project": project}
            model = analyse(data)
            self.assertFalse(model["leads"])
            first = model["first"]
            self.assertEqual((first["line"], first["title"]), (1, "Cause unclear"))
            self.assertIn("earlier diagnostic", first["check"])
            self.assertIn(first["check"], analyse(data, "/redacted"))

    def test_folder_contradiction_explains_a_change_of_priority(self):
        data = {"log": self.log.rstrip() + "\nerror: unknown module prefix 'Other'"}
        self.assertEqual(analyse(data)["first"]["line"], 3)
        data["project"] = {"Demo/Map.lean": "import Different"}
        model = analyse(data)
        self.assertEqual(model["first"]["line"], 12)
        self.assertEqual(model["first"]["demoted"], 3)
        self.assertEqual(model["leads"][1]["project_status"], "Project differs")
        self.assertEqual(model["leads"][1]["imports"], {5: 3, 6: 5})
        report = analyse(data, "/report")
        self.assertIn("**Check first · Module not found** (log 12)", report)
        self.assertIn("project differs", report)

    def test_source_location_is_a_starting_point_and_silence_is_inconclusive(self):
        data = {"log": "info: here\nerror: A.lean:3:5: Type mismatch\n[truncated]"}
        model = analyse(data)
        self.assertTrue(model["partial"])
        self.assertEqual(model["first"]["line"], 2)
        self.assertIn("Cause unclear", model["first"]["title"])
        self.assertIn(model["first"]["title"], analyse(data, "/report"))
        for text in ("", "info: building", "warning: unknown"):
            model = analyse({"log": text})
            self.assertIsNone(model["first"]["line"])
            self.assertFalse(model["failed"])
            self.assertIn("No error lines", model["first"]["title"])


class DiagnosticEvidenceTests(unittest.TestCase):
    def test_multiline_proof_evidence_and_redaction(self):
        text = ("error: A.lean:4:5: Type mismatch: After simplification, term\n"
                "  hp\n has type\n  SecretActual\nbut is expected to have type\n  SecretExpected\n"
                "A.lean:8:4: error: unsolved goals\ncase left\nx : Nat\nh : x = 1\n"
                "⊢ (match x with\n    | 0 => false\n    | _ => true) = true\n"
                "warning: Other.lean:2:0: later\n  Unrelated\n"
                "error: A.lean:9:2: Tactic `rewrite` failed\n  p x\nin the target expression\n  q x")
        data = {"log": text}
        model = analyse(data)
        occurrences = [item["occurrences"][0] for item in model["items"]]
        self.assertEqual([o["detail_end"] for o in occurrences], [6, 13, 19])
        report = analyse(data, "/report")
        self.assertIn("hp has type SecretActual but is expected to have type SecretExpected", report)
        self.assertIn("⊢ (match x with | 0 => false | _ => true) = true", report)
        self.assertIn("p x · in the target expression q x", report)
        self.assertNotIn("Unrelated", report)
        redacted = analyse(data, "/redacted")
        for value in ("SecretActual", "SecretExpected", "match x", "q x"):
            self.assertNotIn(value, redacted)

    def test_goal_preview_is_bounded_and_keeps_occurrences_separate(self):
        line = "error: A.lean:4:5: unsolved goals\n"
        for boundary in ("warning: B.lean:1:2: warning", "  B.lean:2:1: error(code): other",
                         "## Other", "trace: next", "[truncated]", "", "unrelated prose"):
            self.assertNotIn("foreign", summarise(line + boundary + "\n⊢ foreign"))
        self.assertNotIn("foreign", summarise(line + "x : Nat\n"*24 + "⊢ foreign"))
        text = "".join(line + "⊢ goal" + str(i) + "\n" for i in range(4))
        for i in range(4):
            self.assertIn("goal" + str(i), summarise(text))
        self.assertIn("…", summarise(line + "⊢ " + "x"*600))
        self.assertIn("`` ⊢ `danger` ``", summarise(line + "⊢ `danger`"))

    def test_wrapped_module_matches_exact_import_but_keeps_original_location(self):
        log = "error: Unit.lean:1:0: object file\n  'lib/Gone.olean'\n  of module Gone does not exist"
        src = "import Std\n-- import Gone\nimport Gone.More\nimport Gone"
        data = dict(log=log, project={"Unit.lean":src}, trace=True)
        model = analyse(data)
        self.assertIn("source line 4", model["first"]["check"])
        self.assertEqual(model["first"]["line"], 1)
        self.assertEqual(model["isolation"]["baseline"]["line"], 1)
        self.assertIn(model["first"]["check"], analyse(data, "/report"))
        self.assertNotIn("Gone", analyse(data, "/redacted"))
        for other in (dict(data, log=log+"\n[truncated]"), dict(data, project={"Unit.lean":src[:-12]}),
                      dict(data, project={"Unit.lean":src, "lib/Gone.olean":True})):
            self.assertNotIn("matching import", analyse(other)["first"]["check"])
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "Unit.lean").write_text(src, encoding="utf8", newline="\n")
            self.assertEqual(read_project(path, parse(log))["Unit.lean"], src)

    def test_short_name_in_active_namespace_with_and_without_an_import(self):
        source = "import Lib\nnamespace Plot\nsection\nnamespace Mark\ndef use := stamp\nend Mark\nend\nend Plot"
        old = "def Plot.stamp := 72"
        log = "Demo.lean:5:11: error(lean.unknownIdentifier): Unknown identifier `stamp`"
        data = dict(log=log, trace=True, prior={"Demo.lean":source, "Lib.lean":old},
                    project={"Demo.lean":source, "Lib.lean":"def Plot.seal := 72"})
        model = analyse(data)
        change, = model["isolation"]["nameChanges"]
        self.assertEqual((change["kind"], change["new"]["name"]), ("Possible rename", "Plot.seal"))
        self.assertIn("current candidate", model["first"]["check"])
        self.assertIn("possible rename", model["first"]["check"])
        self.assertIn(model["first"]["check"], analyse(data, "/report"))
        self.assertNotIn("Plot", analyse(data, "/redacted"))
        lost = dict(data, project={"Demo.lean":source.replace("import Lib","-- removed")})
        self.assertIn("earlier import", analyse(lost)["first"]["check"])
        note = dict(data, log=log+"\nNote: A private declaration stamp exists but would need to be public to access here.")
        self.assertIn("caller", analyse(note)["first"]["check"])
        for stale in (source.replace("Plot", "Page"), source + "\ndef use := stamp",
                      source.replace("section", "/-").replace("end Mark", "-/")):
            case = dict(data, prior={"Demo.lean":stale, "Lib.lean":old})
            self.assertFalse(analyse(case)["isolation"]["nameChanges"])
        for earlier in (old+"\ndef stamp := 99", old+"\ndef Plot.Mark.stamp := 17"):
            case = dict(data, prior={"Demo.lean":source, "Lib.lean":earlier})
            self.assertFalse(analyse(case)["isolation"]["nameChanges"])

    def test_no_short_name_guess_from_stale_or_closed_scope(self):
        for start in ("namespace Index\nend Index", "section\nopen Index\nend",
                      "/- namespace Index -/", "namespace Index\nend Other"):
            text = f"import Lib\n{start}\ndef use := stamp"
            log = f"error: Test.lean:{len(text.splitlines())}:11: Unknown identifier `stamp`"
            data = dict(log=log, trace=True, prior={"Test.lean":text, "Lib.lean":"def Index.stamp := 1"},
                        project={"Test.lean":text, "Lib.lean":"def Index.newStamp := 1"})
            self.assertFalse(analyse(data)["isolation"]["nameChanges"])


class SourceOriginTests(unittest.TestCase):
    helper = "theorem Grove.link (x y : Nat) : x = y ↔ y = x := by exact eq_comm"
    use = ("import Helpers\nnamespace Grove\n"
           "theorem demo (a b : Nat) (h : a = b) : b = a := by\n"
           "  have exchange := (link a b).mp\n  exact exchange h\nend Grove")

    def case(self, before=None, after=None, use=None):
        body = use or self.use
        return dict(log="error: Main.lean:5:17: Application type mismatch: The argument",
                    project={"Main.lean":body,"Helpers.lean":after or self.helper.replace("x = y ↔ y = x","y = x ↔ x = y")},
                    prior={"Main.lean":body,"Helpers.lean":before or self.helper}, trace=True)

    def test_follow_local_binding_to_changed_theorem(self):
        data = self.case()
        model = analyse(data)
        first = model["first"]
        self.assertEqual((first["source"]["file"],first["source"]["line"]),("Helpers.lean",1))
        self.assertIn("switched",first["check"])
        self.assertEqual(model["isolation"]["baseline"],{"file":"Main.lean","line":5})
        report = analyse(data,"/report")
        self.assertIn("**Inspect first** · ` Helpers.lean ` line 1",report)
        self.assertIn("Main.lean:5:17",report)
        self.assertIn("Changed signature or form",report)
        for value in ("Grove", "link", "Helpers.lean","Main.lean"):
            self.assertNotIn(value,analyse(data,"/redacted"))

    def test_multiple_candidates_unrelated_change_and_shadow(self):
        for use in (self.use.replace("  exact exchange h","  exact h"),
                    self.use.replace("demo (a","demo (link : Nat) (a"),
                    self.use.replace("(link a b).mp","h -- link"),
                    self.use.replace("(link a b).mp",'"link"')):
            self.assertIsNone(analyse(self.case(use=use))["first"]["source"])
        data = self.case(use=self.use.replace("exchange h","exchange (other h)"))
        for folder in ("project","prior"):
            src=data[folder]["Helpers.lean"]
            data[folder]["Helpers.lean"] += "\n"+src.replace("link","other")
        self.assertIsNone(analyse(data)["first"]["source"])
        data = self.case()
        data["prior"]["Main.lean"]=self.use.replace("link a b","link b a")
        self.assertIsNone(analyse(data)["first"]["source"])

    def test_no_promotion_on_incomplete_stale_or_proof_only_change(self):
        data = self.case()
        for case in (dict(data,log=data["log"]+"\n[truncated]"),
                     dict(data,log=data["log"]+"\nNote: Another explanation."),
                     dict(data,log=data["log"]+"\nerror: Main.lean:99:2: stale"),
                     self.case(after=self.helper+" -- harmless"),
                     self.case(after=self.helper.replace("exact eq_comm","simp [eq_comm]")),
                     dict(data,prior={"Helpers.lean":self.helper})):
            self.assertIsNone(analyse(case)["first"]["source"])

    def test_open_namespace_multiline_binder_change(self):
        use=self.use.replace("namespace Grove","open Grove").replace("end Grove","")
        old="theorem Grove.link\n  (x y : Nat) : x = y ↔ y = x := by exact eq_comm"
        data=self.case(old,old.replace("x y : Nat","y x : Nat"),use)
        self.assertEqual(analyse(data)["first"]["source"]["line"],2)
        data["prior"]["Main.lean"]=use.replace("open Grove","open Another")
        self.assertIsNone(analyse(data)["first"]["source"])

    def test_changed_local_binding_and_unrelated_earlier_step(self):
        src=("theorem demo (a b : Nat) : a = a := by\n  have t := Eq.refl b\n"
             "  have u := t\n  exact u")
        data=dict(log="error: Demo.lean:4:8: Type mismatch", trace=True,
                  project={"Demo.lean":src},prior={"Demo.lean":src.replace("refl b","refl a")})
        first=analyse(data)["first"]
        self.assertEqual(first["source"]["line"],2)
        for side in ("project","prior"):
            data[side]["Demo.lean"]=data[side]["Demo.lean"].replace("exact u","exact rfl")
        self.assertIsNone(analyse(data)["first"]["source"])

    def test_induction_requires_a_matching_applied_hypothesis(self):
        src=("theorem demo (xs : List Nat) (k : Nat) : k = k := by\n"
             "  induction xs with\n  | nil => rfl\n  | cons x xs hyp =>\n    exact hyp k")
        data=dict(log="error: Demo.lean:5:10: Function expected at\n  hyp",trace=True,
                  project={"Demo.lean":src})
        self.assertEqual(analyse(data)["first"]["source"]["line"],2)
        for log in (data["log"].replace("hyp","other"),data["log"].splitlines()[0]):
            self.assertIsNone(analyse(dict(data,log=log))["first"]["source"])


class OriginAndRepairTests(unittest.TestCase):
    def result(self, use, line, msg="Type mismatch"):
        return dict(log=f"error: Client.lean:{line}:2: {msg}",trace=True,
                    prior={"Client.lean":"import API\n"+use,"API.lean":"def read (n : Nat) : Option Nat := some n"},
                    project={"Client.lean":"import API\n"+use,"API.lean":"def read (n : Nat) : Except Nat Nat := .ok n"})

    def test_return_type_and_unverified_repair_are_separate(self):
        for use,line in (("def run : Option Nat := read 3",2),
                         ("def run := match read 3 with\n  | none => 0\n  | some a => a",3),
                         ("#guard (\n  let r := read 3\n  r.isSome\n)",4),
                         ("#eval (read 3).isNone",2),
                         ("example : Option Nat := by\n  let r := read 3\n  exact r",4)):
            with self.subTest(use=use):
                data=self.result(use,line)
                first=analyse(data)["first"]
                self.assertEqual(first["title"],"Changed return type")
                s=first["source"]
                self.assertEqual((s["file"],s["line"],s["previous"]),("API.lean",1,1))
                self.assertEqual(s["repair"],dict(file="Client.lean",line=line))
                report=analyse(data,"/report")
                self.assertIn("Written result · ` Option Nat ` → ` Except Nat Nat `",report)
                self.assertIn(f"**Possible repair site** · ` Client.lean ` line {line} · unverified",report)
                for word in ("Option","Except","Client.lean","API.lean"):
                    self.assertNotIn(word,analyse(data,"/redacted"))

    def test_result_is_bounded_and_requires_an_unchanged_unambiguous_use(self):
        for use in ("def test (read : Nat → Nat) := read 3",
                    "def test := 0 -- read 3",'#eval "read 3"',
                    "#check read\n#check read"):
            self.assertIsNone(analyse(self.result(use,2))["first"]["source"])
        for src in ("def read (n : Nat) := some n","def read (n : Nat) : Option Nat := none",
                    "def read (n : Bool) : Except Nat Nat := .ok 0",
                    "private def read (n : Nat) : Except Nat Nat := .ok n",
                    "def read (n : Nat) : Option\n  Nat := none"):
            data=self.result("#eval (read 3).isNone",2)
            data["project"]["API.lean"]=src
            self.assertIsNone(analyse(data)["first"]["source"])
        data=self.result("def run := (read 3).isNone",2,"Invalid field `isNone`: The environment does not contain `List.isNone`")
        self.assertIsNone(analyse(data)["first"]["source"])
        data=self.result("def run := read 3",2)
        data["prior"]["Client.lean"]="import API\ndef run := read 4"
        self.assertIsNone(analyse(data)["first"]["source"])
        data=self.result("def run := (read 3, other 4)",2)
        for group in ("prior","project"):
            data[group]["API.lean"]+="\n"+data[group]["API.lean"].replace("read","other")
        self.assertIsNone(analyse(data)["first"]["source"])

    def test_multiline_return_with_displaced_provider(self):
        data=self.result("def run : Option Nat := read 3",2)
        data["project"]["API.lean"]="-- aside\ndef read (n : Nat) :\n  Except Nat Nat := .ok n"
        s=analyse(data)["first"]["source"]
        self.assertEqual((s["line"],s["previous"]),(3,1))

    def test_opening_must_have_changed_alone_and_match_the_diagnostic(self):
        old="namespace Root\nnamespace Long\nsection\nend\nend Long\nend Root"
        new=old.replace("namespace Long","namespace Short")
        msg="Invalid name after `end`: Expected `Short`, but found `Long`"
        data=dict(log="error: Main.lean:5:0: "+msg,trace=True,
                  project={"Main.lean":new},prior={"Main.lean":old})
        s=analyse(data)["first"]["source"]
        self.assertEqual((s["line"],s["repair"]["line"],s["closing"]),(2,5,"Long"))
        self.assertNotIn("Long",analyse(data,"/redacted"))
        self.assertEqual(analyse(dict(data,prior=None))["first"]["title"],"Closing name mismatch")
        for case in (dict(data,log=data["log"].replace("Short","Other")),
                     dict(data,log=data["log"].replace("Long","Other")),
                     dict(data,log=data["log"]+"\n[truncated]"),
                     dict(data,project={"Main.lean":old}),
                     dict(data,prior={"Main.lean":new.replace("end Long","end Short")}),
                     dict(data,prior={"Main.lean":old.replace("section","-- section")}),
                     dict(data,prior={}),dict(data,prior=None)):
            self.assertIsNone(analyse(case)["first"]["source"])
        for group in ("project","prior"):
            data[group]["Main.lean"]=data[group]["Main.lean"].replace("Long","Long.Inner")
        data["log"]="error: Main.lean:5:0: Invalid name after `end`: `Long.Inner` contains too many components"
        self.assertEqual(analyse(data)["first"]["source"]["line"],2)


class ImportConflictTests(unittest.TestCase):
    def case(self):
        old = {"Box.lean":"import Box.Left\nimport Box.Right\n",
               "Box/Left.lean":"namespace Colours\ndef hue := 1\nend Colours\n",
               "Box/Right.lean":"def Colours.saturation := 2\n"}
        new = old.copy()
        new["Box/Right.lean"] += "def Colours.hue := 9\n"
        return dict(log="error: Box.lean:1:0: import Box.Right failed, environment already contains 'Colours.hue' from Box.Left",
                    project=new,prior=old,trace=True)

    def test_conflict_order_does_not_assign_blame(self):
        for case in ("direct","reverse","nested"):
            data = self.case()
            if case == "reverse":
                data["log"] = data["log"].replace("Right","X").replace("Left","Right").replace("X","Left")
                data["project"]["Box.lean"] = "import Box.Right\nimport Box.Left\n"
            if case == "nested":
                data["project"]["Box.lean"] = "import Box.Left\nimport Box.Layer\n"
                data["project"]["Box/Layer.lean"] = "import Box.Right\n"
            first = analyse(data)["first"]
            self.assertEqual(first["conflict"],dict(name="Colours.hue",sites=[
                dict(file="Box/Left.lean",line=2),dict(file="Box/Right.lean",line=2)]))
            self.assertEqual(first["source"]["file"],"Box/Right.lean")
            self.assertNotIn("repair",first["source"])
            report = analyse(data,"/report")
            self.assertIn(data["log"],report)
            self.assertIn("**Inspect first** · ` Box/Right.lean ` line 2",report)
            self.assertIn("` Box/Left.lean ` line 2",report)
            self.assertNotIn("Possible repair site",report)
            redacted = analyse(data,"/redacted")
            for word in ("Box","Colours","hue","Left","Right"):
                self.assertNotIn(word,redacted)

    def test_show_pair_without_selecting_an_origin(self):
        for case in ("missing","already","unreachable","partial","private","ambiguous"):
            data = self.case()
            old = data["prior"]
            if case == "missing":
                del data["prior"]
            elif case == "already":
                data["prior"] = data["project"].copy()
            elif case == "unreachable":
                old["Box.lean"] = "import Box.Left\n"
            elif case == "partial":
                del old["Box/Right.lean"]
            elif case == "private":
                old["Box/Right.lean"] = "private def Colours.hue := 2"
            else:
                old["Box/Left.lean"] = ""
            first = analyse(data)["first"]
            self.assertTrue(first["conflict"],case)
            self.assertIsNone(first["source"],case)
            report = analyse(data,"/report")
            self.assertNotIn("**Inspect first**",report)
            self.assertIn(data["log"],report)

    def test_reject_stale_private_or_ambiguous_evidence(self):
        for case in ("missing","private","namespace","third","stale","mismatch","spoof","no_trace"):
            data = self.case()
            now = data["project"]
            if case == "missing":
                del now["Box/Left.lean"]
            elif case == "private":
                now["Box/Left.lean"] = "private def Colours.hue := 1"
            elif case == "namespace":
                now["Box/Left.lean"] = "def Other.hue := 1"
            elif case == "third":
                now["Box.lean"] += "import Box.Third\n"
                now["Box/Third.lean"] = "def Colours.hue := 3"
            elif case == "stale":
                now["Box.lean"] = "-- stale location\n"+now["Box.lean"]
            elif case == "mismatch":
                data["log"] = data["log"].replace("Box.Left","Other")
            elif case == "spoof":
                data["log"] = data["log"].replace("import Box.Right","some other text")
            else:
                data["trace"] = False
                del data["prior"]
            first = analyse(data)["first"]
            self.assertFalse(first.get("conflict"),case)
            self.assertIsNone(first.get("source"),case)


class GeneratedNameTests(unittest.TestCase):
    def case(self, parser='syntax "lift_tint " term : tactic', name="tacticLift_tint_"):
        main="import Ink.A\nimport Ink.B\n"
        new={"Ink.lean":main,"Ink/A.lean":parser,"Ink/B.lean":"def count := 3\n"+parser}
        old={**new,"Ink/B.lean":"def count := 3\n"}
        return dict(project=new,prior=old,trace=True,
                    log=f"error: Ink.lean:1:0: import Ink.A failed, environment already contains '{name}' from Ink.B")

    def test_named_sources_and_additional_inference(self):
        data=self.case('syntax "lift_tint " term : tactic\nsyntax "pale " ident : tactic')
        first=analyse(data)["first"]
        self.assertEqual((first["source"]["file"],first["source"]["line"]),("Ink/B.lean",2))
        conflict=first["conflict"]
        self.assertTrue(conflict["generated"])
        self.assertEqual([s["line"] for s in conflict["sites"]],[1,2])
        extra,=conflict["additional"]
        self.assertEqual(extra["name"],"tacticPale_")
        self.assertEqual([s["line"] for s in extra["sites"]],[2,3])
        self.assertIn("Another possible conflict from source only",analyse(data,"/report"))
        self.assertIn(data["log"],analyse(data,"/report"))
        self.assertEqual(len(analyse(data)["items"]),1)
        redacted=analyse(data,"/redacted")
        for text in ("Ink","lift_tint","Pale","pale","Lift_tint"):
            self.assertNotIn(text,redacted)

    def test_supported_parser_forms(self):
        for code,name in [('namespace Pigment\nsyntax "mix" : tactic\nend Pigment','Pigment.tacticMix'),
                          ('syntax "mix " term ident : term','termMix__'),
                          ('syntax "mix " ident : command','commandMix_'),
                          ('macro "mix " t:term : tactic => `(tactic| exact $t)','tacticMix_'),
                          ('elab "mix " t:term : tactic => pure ()','tacticMix_')]:
            with self.subTest(code=code):
                data=self.case(code,name)
                del data["prior"]
                first=analyse(data)["first"]
                self.assertEqual(first["conflict"]["name"],name)
                self.assertIsNone(first["source"])

    def test_reject_nonmatching_generated_evidence(self):
        for code in ['syntax (name := custom) "lift_tint " term : tactic',
                     'namespace Other\nsyntax "lift_tint " term : tactic\nend Other',
                     'syntax "lift_tint " term : term','syntax "lift_tint " term ident : tactic',
                     '/-\nsyntax "lift_tint " term : tactic\n-/',
                     'syntax "lift_tint " term : tactic\nsyntax "lift_tint " ident : tactic',
                     'syntax "lift_tint " term : tactic\ndef tacticLift_tint_ := 1',
                     'syntax "lift_tint " term : tactic\n/-']:
            data=self.case()
            data["project"]["Ink/A.lean"]=code
            self.assertIsNone(analyse(data)["first"]["conflict"],code)

    def test_limit_and_prior_disagreement(self):
        data=self.case()
        data["prior"]["Ink/B.lean"]='syntax (name := old) "lift_tint " term : tactic'
        self.assertIsNone(analyse(data)["first"]["source"])
        with patch("name_changes.MAX_PARSERS",1):
            self.assertIsNone(analyse(data)["first"]["conflict"])
        data=self.case('syntax "lift_tint " term : tactic\n' +
                       "\n".join(f'syntax "part{i} " ident : tactic' for i in range(5)))
        pair=analyse(data)["first"]["conflict"]
        self.assertEqual((len(pair["additional"]),pair["remaining"]),(3,2))


class RelatedDiagnosticTests(unittest.TestCase):
    opening="error: Patch.lean:2:2: Missing cases:"
    closing="error: Patch.lean:4:0: unexpected token '|'; expected command"
    source="def hue : Nat → Nat\n  | 0 => 7\n  | 1 => 8\n| _ => 9"

    def case(self, src=None, log=None):
        return dict(project={"Patch.lean":src or self.source},trace=True,
                    log=log or self.opening+"\n_\n"+self.closing)

    def test_link_retains_both_diagnostics(self):
        for code in (self.source, "def hue (n : Nat) : Nat :=\n  match n with\n    | 0 => 7\n| _ => 9"):
            data=self.case(code)
            first=analyse(data)["first"]
            self.assertEqual(first["line"],1)
            self.assertEqual(first["source"]["line"],4)
            self.assertEqual(first["related_log"],3)
            report=analyse(data,"/report")
            for text in (self.opening,self.closing,"Related diagnostic · log 3","` Patch.lean ` line 4"):
                self.assertIn(text,report)
            self.assertNotIn("Patch",analyse(data,"/redacted"))
        self.assertIn("log 3",analyse({"log":self.case()["log"]})["first"]["check"])

    def test_unrelated_messages_and_build_boundaries(self):
        for between,end in [("error: build failed",self.closing),("error: Patch.lean:3:1: other",self.closing),
                            ("_",self.closing.replace("Patch","Other")),("_",self.closing.replace(":4:",":2:")),
                            ("[truncated]",self.closing),("Note: other evidence",self.closing),
                            ("\n"*18,self.closing),("_",self.closing.replace("'|'","'else'"))]:
            log=self.opening+"\n"+between+"\n"+end
            first=analyse(self.case(log=log))["first"]
            self.assertNotIn("branch",first["title"].lower())
            self.assertIsNone(first["source"])

    def test_no_redirection_without_source_alignment(self):
        for src in (self.source.replace("\n|","\n  |"),self.source.replace("  | 1","def other"),
                    self.source.replace("| _","-- | _"),self.source.replace("  | 0","\t| 0")):
            self.assertIsNone(analyse(self.case(src))["first"]["source"])
        data=self.case()
        data["trace"]=False
        self.assertIsNone(analyse(data)["first"]["source"])


class TypeChangeTests(unittest.TestCase):
    def case(self, extra="  | late : Nat → Mode\n"):
        api = "namespace Port\ninductive Mode where\n  | idle\n"
        use = "import API\nopen Port\ndef cost : Mode → Nat\n  | .idle => 0\n"
        return dict(trace=True, log="error: Client.lean:4:2: Missing cases:\n(Mode.late _)",
                    project={"API.lean":api+extra+"end Port\n","Client.lean":use},
                    prior={"API.lean":api+"end Port\n","Client.lean":use})

    def test_exact_new_constructor(self):
        data = self.case()
        source = analyse(data)["first"]["source"]
        self.assertEqual((source["name"],source["file"],source["line"]),("Port.Mode.late","API.lean",4))
        report = analyse(data,"/report")
        self.assertIn("Added constructor",report)
        self.assertIn("Client.lean:4:2",report)
        self.assertNotIn("Mode",analyse(data,"/redacted"))

    def test_repeated_constructor_with_other_arguments_and_alignment(self):
        data = self.case()
        data["project"]["API.lean"] = data["project"]["API.lean"].replace("| idle","|    idle")
        data["log"] += ", true\n" + "(Mode.late _), false\n"*190
        self.assertEqual(analyse(data)["first"]["source"]["name"],"Port.Mode.late")
        data["log"] += "Mode.idle, true"
        self.assertFalse(analyse(data)["first"]["source"])

    def test_no_inference_from_partial_agreement(self):
        for reason in ("other","caller","stale","multiple","prior","renamed","scope","unimported","ambiguous"):
            with self.subTest(reason=reason):
                data = self.case()
                project = data["project"]
                if reason=="other":
                    data["log"] = data["log"].replace("late","soon")
                if reason=="caller":
                    project["Client.lean"] = project["Client.lean"].replace("0","1")
                if reason=="stale":
                    data["log"] = data["log"].replace(":4:",":44:")
                if reason=="multiple":
                    data["log"] += "\nMode.idle"
                if reason=="prior":
                    del data["prior"]
                if reason=="renamed":
                    data["prior"]["API.lean"] = data["prior"]["API.lean"].replace("idle","ready")
                if reason in ("scope","unimported","ambiguous"):
                    for snapshot in (data["project"],data["prior"]):
                        if reason=="ambiguous":
                            snapshot["API.lean"] += "inductive Mode where\n  | idle\n"
                        else:
                            token = "open Port" if reason=="scope" else "import API"
                            snapshot["Client.lean"] = snapshot["Client.lean"].replace(token,"")
                self.assertFalse(analyse(data)["first"]["source"])
        for extra in ("  | late\n  | soon\n","  | late | soon\n","  -- | late\n"):
            self.assertFalse(analyse(self.case(extra))["first"]["source"])

    def test_required_field_and_irrelevant_binder(self):
        api = "structure Handle where\n  key : Nat\n"
        for target,field,expect in (("Handle","rate : Nat",True),("Handle","rate : Nat := 0",False),
                                    ("Other","rate : Nat",False)):
            use = "import API\ndef x (h : Handle) : "+target+" := { key := 3 }\n"
            data = dict(trace=True,log="error: Client.lean:2:31: Fields missing: `rate`",
                        project={"API.lean":api+"  "+field+"\n","Client.lean":use},
                        prior={"API.lean":api,"Client.lean":use})
            source = analyse(data)["first"]["source"]
            self.assertEqual(bool(source),expect)
            if expect:
                self.assertEqual((source["name"],source["line"]),("Handle.rate",3))


class ElaboratorTests(unittest.TestCase):
    syntax = 'syntax (name := markCmd) "mark " ident : command\n'
    handler = "@[command_elab markCmd] def onMark := f\n"

    def case(self, current=None):
        def snapshot(api):
            return {"Main.lean":"import API\nmark demo\n","API.lean":"namespace Port\n"+api+"end Port\n"}
        return dict(trace=True,log="error: Main.lean:2:0: elaboration function for `Port.markCmd` has not been implemented",
                    project=snapshot(self.syntax if current is None else current),prior=snapshot(self.syntax+self.handler))

    def test_prior_registration_and_changed_name(self):
        data = self.case()
        first = analyse(data)["first"]
        self.assertEqual(first["title"],"Missing elaborator")
        self.assertEqual(first["binding"]["earlier"]["line"],3)
        self.assertNotIn("handler",first["binding"])
        data["project"]["API.lean"] = self.case(self.syntax.replace("markCmd","freshCmd")+self.handler)["project"]["API.lean"]
        data["log"] = data["log"].replace("markCmd","freshCmd")
        binding = analyse(data)["first"]["binding"]
        self.assertEqual(binding["parser"]["name"],"Port.freshCmd")
        self.assertEqual(binding["old_parser"]["name"],"Port.markCmd")
        self.assertEqual(binding["other"],binding["earlier"])
        self.assertIn("Earlier registration",analyse(data,"/report"))
        for word in ("Port","markCmd","freshCmd","API.lean"):
            self.assertNotIn(word,analyse(data,"/redacted"))

    def test_visible_handler_is_counterevidence(self):
        data = self.case(self.syntax+self.handler)
        first = analyse(data)["first"]
        self.assertEqual(first["binding"]["handler"]["line"],3)
        self.assertIn("loaded",first["check"])
        self.assertNotIn("earlier",first["binding"])
        self.assertTrue(analyse(self.case(self.syntax+self.handler*2))["first"]["binding"]["multiple"])

    def test_generated_name_and_category(self):
        for category,name in (("command","commandMark_"),("term","termMark_"),("tactic","tacticMark_")):
            data = self.case('syntax "mark " ident : '+category+'\n')
            data["log"] = data["log"].replace("markCmd",name)
            if category=="tactic":
                data["log"] = data["log"].replace("elaboration function for","Tactic")
            self.assertEqual(analyse(data)["first"]["binding"]["parser"]["name"],"Port."+name)

    def test_no_guess_when_evidence_is_weak(self):
        for syntax in (self.syntax*2, "-- "+self.syntax, self.syntax.replace("mark ","other "),self.syntax.replace("ident","(ident)?")):
            self.assertFalse(analyse(self.case(syntax))["first"]["binding"])
        data = self.case()
        data["log"] = data["log"].replace(":2:0",":2:2")
        self.assertFalse(analyse(data)["first"]["binding"])
        data = self.case()
        data["prior"]["Main.lean"] += "mark demo\n"
        self.assertNotIn("earlier",analyse(data)["first"]["binding"])
        self.assertEqual(analyse({"log":data["log"]})["first"]["title"],"Missing elaborator")


class DeclarationCoverageTests(unittest.TestCase):
    log = "error: Main.lean:2:23: Unknown identifier `A.old`"

    @staticmethod
    def tree(count, earlier=False):
        name = "old" if earlier else "new"
        filler = "\n".join(f"def pad{i} := {i}" for i in range(count - 3))
        return {"Main.lean": "import A\ndef use := A.helper + A.old",
                "A.lean": f"def A.helper := {int(earlier)}\ndef A.{name} : Nat := 99\n{filler}"}

    def test_boundary_preserves_errors_and_distinguishes_each_snapshot(self):
        for current, earlier in ((4095, 4095), (4096, 4096), (4097, 4096),
                                 (4096, 4097), (4097, 4097), (4097, None)):
            with self.subTest(current=current, earlier=earlier):
                result = analyse_log(read_log(self.log), project=self.tree(current), trace=True,
                                     prior=self.tree(earlier, True) if earlier else None)
                self.assertEqual(result.log.errors, {1: self.log})
                self.assertEqual(result.first.line, 1)
                iso = browser_view(result)["isolation"]
                self.assertEqual(iso["trace"]["files"], 2)
                self.assertFalse(iso["trace"]["limited"])
                warning = iso.get("declarationWarning", "")
                self.assertEqual("current" in warning, current > 4096)
                self.assertEqual("earlier" in warning, earlier == 4097)
                if current > 4096:
                    self.assertNotIn("declarations", iso)
                else:
                    trace = iso["declarations"]
                    self.assertEqual(trace["owners"][0]["name"], "use")
                    helper = next(d for d in trace["dependencies"] if d["name"] == "A.helper")
                    self.assertEqual(helper["change"], "" if earlier == 4097 else "body")
                    self.assertEqual(trace["compared"], earlier != 4097)
                if current <= 4096 and earlier <= 4096:
                    self.assertNotIn("declarationWarning", iso)
                    self.assertEqual([d["kind"] for d in iso["nameChanges"]], ["Possible rename"])
                    continue
                self.assertFalse(iso.get("nameChanges"))
                self.assertIn("4,096", warning)
                for redact in (False, True):
                    report = render_report(result, redact=redact)
                    self.assertEqual(report.count(warning), 1)
                    self.assertIn("Total error lines: 1", report)
                    self.assertIn("Check first", report)
                    self.assertNotIn("Possible rename", report)
                    if redact:
                        self.assertNotIn("A.old", report)
                        self.assertNotIn("Main.lean", report)

    def test_no_warning_for_empty_or_unrequested_index(self):
        data = dict(log=self.log, project={"Main.lean": "import A\n#check A.old", "A.lean": ""})
        self.assertNotIn("declarationWarning", analyse(dict(data, trace=True))["isolation"])
        self.assertNotIn("declarationWarning", analyse(dict(data, project=self.tree(4097)))["isolation"])

    def test_earlier_only_imports_and_matching_paths_count_without_expanding_scope(self):
        current = self.tree(3)
        earlier = self.tree(3, True)
        earlier["Main.lean"] = earlier["Main.lean"].replace("import A", "import B")
        earlier["B.lean"] = "def other := 0"
        case = dict(log=self.log, project=current, prior=earlier, trace=True)
        with patch("declarations.MAX_DECLS", 4):
            iso = analyse(case)["isolation"]
            self.assertFalse(iso["nameChanges"])  # A.old was not imported.
            self.assertEqual(iso["declarations"]["dependencies"][0]["change"], "body")
        with patch("declarations.MAX_DECLS", 3):
            iso = analyse(case)["isolation"]
            self.assertIn("earlier folder", iso["declarationWarning"])
            self.assertFalse(iso["declarations"]["compared"])
            self.assertFalse(iso["nameChanges"])

    def test_cli_limit_warning_and_redaction(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "failure.log").write_text(self.log, encoding="utf8")
            for side, data in (("now", self.tree(3)), ("then", self.tree(4097, True))):
                (path / side).mkdir()
                for name, text in data.items():
                    (path / side / name).write_text(text, encoding="utf8")
            args = [sys.executable, "-E", "-B", "-S", ROOT / "lean_doctor.py", "failure.log",
                    "--project", "now", "--trace", "--prior", "then"]
            for extra in ([], ["--redact"]):
                report = subprocess.check_output(args + extra, cwd=folder, encoding="utf8", timeout=20)
                self.assertIn("earlier folder exceeds the limit of 4,096", report)
                self.assertIn("Declaration trace", report)
                self.assertNotIn("Changed body", report)
                self.assertEqual("A.helper" in report, not extra)
                self.assertEqual("A.old" in report, not extra)


class SharedAnalysisTests(unittest.TestCase):
    def test_projection_order_preserves_original_and_private_evidence(self):
        path = "/home/runner/work/App/App/File.lean"
        text = f"{path}:1:0: error: Unknown identifier 'privateName'"
        files = {"File.lean": "def localSecret := privateName -- neverEchoThisComment"}
        inputs = read_log(text, "App")
        analysis = analyse_log(inputs, project=files, trace=True, baseline=text)
        self.assertEqual(analysis.log.errors[1], text)
        self.assertNotIn(path, inputs.view.errors[1])
        self.assertIsNot(analysis.log, inputs.view)
        with self.assertRaises(FrozenInstanceError):
            analysis.first = None
        before = deepcopy(analysis)
        private = render_report(analysis)
        model = browser_view(analysis)
        redacted = render_report(analysis, redact=True)
        self.assertEqual(private, render_report(analysis))
        self.assertEqual(model, browser_view(analysis))
        self.assertEqual(analysis, before)
        self.assertIn(path, private)
        self.assertEqual(analysis.delta.shared, 1)
        self.assertIn("target", analysis.isolation["ranked"][0])
        self.assertNotIn("target", model["isolation"]["ranked"][0])
        self.assertEqual(model["isolation"]["declarations"]["owners"][0]["name"], "localSecret")
        self.assertNotIn("neverEchoThisComment", json.dumps(model))
        for secret in ("privateName", "File.lean", "runner", "App", "localSecret", "neverEchoThisComment"):
            self.assertNotIn(secret, redacted)
        model["mapping"]["lines"].clear()
        model["categories"].clear()
        model["leads"][0]["check"] = "Changed by a view"
        model["isolation"]["declarations"]["owners"].clear()
        self.assertEqual(analysis, before)
        self.assertEqual(render_report(analysis), private)

    def test_each_renderer_consumes_the_same_comparison_and_delta(self):
        data = sample()
        manifest = "lake-manifest.json"
        data["after"][manifest] = data["after"][manifest].replace("example.invalid", "secret@example.invalid")
        pair = tuple(snapshot(data[side], side) for side in ("before", "after"))
        analysis = analyse_log(read_log(data["log"]), pair, baseline=data["baseline"])
        rows = analysis.update.packages
        self.assertTrue(any("url" in row.fields for row in rows))
        model = browser_view(analysis)
        self.assertEqual([(row["name"], row["status"], row["fields"]) for row in model["changes"]["packages"]],
                         [(row.name, row.status, list(row.fields)) for row in rows])
        for report in (render_report(analysis), render_report(analysis, redact=True), json.dumps(model)):
            self.assertNotIn("secret@", report)
        self.assertEqual(model["delta"]["current"], list(analysis.delta.added))
        self.assertEqual(model["delta"]["previous"], list(analysis.delta.removed))

    def test_one_parse_per_log_and_one_investigation_per_request(self):
        import reader
        data = sample()
        data.update(project=read_project(ROOT / "examples/project", parse(data["log"])), trace=True)
        for endpoint in ("/analyse", "/report", "/redacted"):
            with patch("reader.parse", wraps=reader.parse) as parser, \
                    patch("reader.investigate", wraps=reader.investigate) as investigate, \
                    patch("isolate.investigate", side_effect=AssertionError("duplicate investigation")):
                analyse(data, endpoint)
                self.assertEqual(parser.call_count, 2)
                self.assertEqual(investigate.call_count, 1)


CORE = ("workspace.py", "lean_doctor.py", "reader.py", "diagnostics.py", "triage.py", "project.py",
        "snapshots.py", "isolate.py", "lean_evidence.py", "module_evidence.py", "causes.py",
        "declarations.py", "name_changes.py", "ui/index.html", "ui/mark.svg", "ui/press.svg",
        "ui/style.css", "ui/app.js")


def copy_reader(folder):
    (folder / "ui").mkdir()
    for name in CORE:
        copyfile(ROOT / name, folder / name)


class StandaloneTests(unittest.TestCase):
    def test_reader_without_studies_examples_tools_viewer_or_site_packages(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            copy_reader(folder)
            log = "error: App.lean:1:0: Type mismatch\nerror: build failed"
            (folder / "test.log").write_text(log, encoding="utf8")
            (folder / "App.lean").write_text("def sample := false", encoding="utf8")

            def run(*args):
                p = subprocess.run([sys.executable, "-E", "-B", "-S", *args], cwd=folder, timeout=20,
                                   capture_output=True, encoding="utf8")
                self.assertEqual(p.returncode, 0, p.stderr)
                return p.stdout

            report = run("lean_doctor.py", "test.log", "--redact", "--project", ".", "--trace")
            self.assertIn("Check first", report)
            self.assertNotIn("App.lean", report)
            result = run("-c", """
import json, sys, workspace as w
data = {"log": w.Path("test.log").read_text(), "trace": True, "project": {"App.lean": "def sample := false"}}
print(json.dumps([w.analyse(data), w.analyse(data, "/redacted"), sorted(sys.modules)]))
""")
            model, browser_report, loaded = json.loads(result)
            self.assertEqual(model["first"]["line"], 1)
            self.assertEqual(browser_report, report)
            self.assertFalse(set(loaded) & {"verify_build", "lean_container", "dependencies", "build_report",
                                            "compiler_check", "replay", "benchmark", "prepare_dependencies"})
            self.assertFalse(list(folder.rglob("*.pyc")))
