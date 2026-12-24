"""Decisions shared by the local workspace and the Markdown writer."""
from dataclasses import dataclass, replace
import re

from causes import checkout, explain
from diagnostics import ERROR, Log, diagnostic_text, parse, unmatched
from isolate import locate
from module_evidence import module_findings
from name_changes import (CONFLICT, MISSING_ELAB, compare_sources, elaborator_trace,
                          import_conflict, proof_origin)
from declarations import clean
from project import Check, inspect, prioritise, relative
from snapshots import Package, Snapshot
from triage import Lead, investigate


@dataclass(frozen=True)
class FirstCheck:
    line: int | None
    title: str
    check: str
    demoted: int | None = None
    source: dict | None = None
    conflict: dict | None = None
    related_log: int | None = None
    binding: dict | None = None


def lead_title(lead: Lead) -> str:
    if lead.title == "Source error" and not lead.imports:
        return "First source diagnostic. Cause unclear"
    return lead.title


def note_check(note: tuple[int, str]) -> str:
    number, text = note
    if text.startswith("Note: A private declaration ") and "would need to be public to access here" in text:
        return ("Check whether the caller needs to be public before changing the helper’s visibility. "
                f"See the compiler note at log {number}.")
    return f"Read the compiler note at log {number} and check it against the source at this location."


def branch_pair(log, n):
    """Adjacent errors in the same run and file, with a short, forward span."""
    if log.partial or n in log.notes:
        return
    loc = ERROR.match(diagnostic_text(log.errors[n]))
    if not loc or loc[2] != "Missing cases:":
        return
    other = next((k for k in log.errors if k>n), None)
    if not other or other-n>16 or other in log.section_starts or other in log.notes:
        return
    end = ERROR.match(diagnostic_text(log.errors[other]))
    if not end or end[2] != "unexpected token '|'; expected command":
        return
    path,line,col = loc[1].rsplit(":",2)
    file,last,offset = end[1].rsplit(":",2)
    if path!=file or any(len(v)>9 for v in (line,col,last,offset)):
        return
    if 0 < int(line) < int(last) <= int(line)+16:
        return other,relative(path),int(line),int(col),int(last),int(offset)


def branch_site(pair, project, trees, prediction):
    """Promote a misplaced branch only with a contiguous block in one declaration."""
    _,path,line,col,last,offset = pair
    if (not path or not trees or trees[1].limited or prediction.get("declarationWarning")
            or prediction.get("declarations",{}).get("limited")):
        return
    owner = next((d for d in trees[1].files.get(path,()) if d.start<=line<=d.end), None)
    if not owner or owner.end<last-1:
        return
    lines = clean(project[path].removeprefix("\ufeff")).split("\n")[line-1:last]
    if len(lines)!=last-line+1 or any("\t" in s or len(s)>1024 for s in lines):
        return
    if len(lines[0])-len(lines[0].lstrip())!=col:
        return
    if lines[0].lstrip().startswith("match ") and lines[0].rstrip().endswith(" with"):
        lines = lines[1:]
    if len(lines)<2 or not all(re.fullmatch(r" *\| +[^|]+=>.+",s) for s in lines):
        return
    indent = lines[0].index("|")
    if not all(s.index("|")==indent for s in lines[:-1]) or lines[-1].index("|")!=offset or offset>=indent:
        return
    return dict(file=path,line=last,name=owner.name,kind="Misaligned branch")


def starting_point(view: Log, checks: list[Check] | None, project: dict | None) -> tuple[FirstCheck, tuple[Lead, ...]]:
    """A ranked source site answers a different question from where to start reading."""
    leads = investigate(view)
    original = leads[0].line if leads else None
    if checks is not None and project is not None:
        leads = prioritise(leads, checks, project)
    if leads:
        lead = leads[0]
        demoted = original if lead.line != original else None
        title = lead_title(lead)
        if (lead.title == "Source error" and not lead.imports and lead.line in view.notes
                and lead.project_status != "Project differs"):
            title = "First source diagnostic with a compiler note"
            lead.check = note_check(view.notes[lead.line])
        related = None
        loc = ERROR.match(diagnostic_text(view.errors[lead.line]))
        if (lead.title=="Source error" and not lead.imports and lead.line not in view.notes and not view.partial
                and loc and MISSING_ELAB.fullmatch(loc[2]) and lead.project_status!="Project differs"):
            title = "Missing elaborator"
            lead.check = ("Lean recognised the syntax but could not run a handler for it. "
                          "Check that the module registering the handler is imported and targets this parser name.")
        if (lead.title=="Source error" and not lead.imports and not any(c.status=="Differs" for c in checks or ())
                and (pair := branch_pair(view, lead.line))):
            related = pair[0]
            title = "Possible misplaced branch"
            lead.check = (f"Lean also rejected a branch marker at log {pair[0]}. "
                          "Check whether that branch belongs to the incomplete match and compare indentation.")
        first = FirstCheck(lead.line, title, lead.check, demoted, related_log=related)
    elif view.errors:
        first = FirstCheck(next(iter(view.errors)), "Cause unclear", "Check the full log for an earlier diagnostic.")
    else:
        first = FirstCheck(None, "No error lines recognised", "Check the original output for the build result.")
    return first, tuple(leads)


@dataclass(frozen=True)
class PackageChange:
    name: str
    old: Package | None
    new: Package | None
    fields: tuple[str, ...]

    @property
    def status(self) -> str:
        return "Added" if not self.old else "Removed" if not self.new else "Changed"


@dataclass(frozen=True)
class Update:
    tools: tuple[str | None, str | None]
    problems: tuple[str, ...]
    packages: tuple[PackageChange, ...] | None
    unchanged: int = 0
    has_paths: bool = False


def origin(package: Package) -> str:
    return {True: "inherited", False: "direct", None: "inheritance unknown"}[package.inherited]


def compare(before: Snapshot, after: Snapshot) -> Update:
    tools = before.toolchain, after.toolchain
    problems = tuple(before.problems + after.problems)
    old, new = before.packages, after.packages
    if old is None or new is None:
        return Update(tools, problems, None)
    changes = []
    unchanged = 0
    for name in sorted(old.keys() | new.keys()):
        left, right = old.get(name), new.get(name)
        if left == right:
            unchanged += 1
            continue
        fields = tuple(k for k in ("kind", "pin", "requested", "url", "scope", "subdir", "copy", "inherited")
                       if left and right and getattr(left, k) != getattr(right, k))
        changes.append(PackageChange(name, left, right, fields))
    has_paths = any(p.kind == "path" for packages in (old, new) for p in packages.values())
    return Update(tools, problems, tuple(changes), unchanged, has_paths)


@dataclass(frozen=True)
class LogDelta:
    previous: Log
    added: tuple[int, ...]
    removed: tuple[int, ...]
    shared: int


@dataclass(frozen=True)
class InputLog:
    original: Log
    view: Log
    mapping: dict


def read_log(text: str, ci_repo=None) -> InputLog:
    """Plan file reads against mapped paths. Keep original occurrences for both outputs."""
    original = parse(text)
    view, mapping = checkout(original, ci_repo)
    return InputLog(original, view, mapping)


@dataclass(frozen=True)
class Analysis:
    """In-memory evidence. Renderers read these records and project only the fields they need."""
    log: Log
    mapping: dict
    first: FirstCheck
    leads: tuple[Lead, ...]
    checks: tuple[Check, ...] | None
    isolation: dict | None
    traced: bool
    modules: tuple[dict, ...]
    update: Update | None
    delta: LogDelta | None


def project_start(first, leads, view, checks, isolation, modules):
    """Refine the selected diagnostic only. Keep source text out of unquoted guidance."""
    if (not leads or view.partial or first.line in view.notes or leads[0].imports
            or any(c.status == "Differs" for c in checks)):
        return first
    if leads[0].title == "Missing compiled module":
        for item in modules:
            if item["log"] == first.line and item["diagnostic"] == "Missing object":
                return replace(first, check=(
                    f"Check the matching import on source line {item['line']} in the reported file. "
                    "Verify the module’s build output and search path before editing the import."))
    if leads[0].title == "Source error":
        loc = ERROR.match(diagnostic_text(view.errors[first.line]))
        if loc and len(loc[2]) <= 1024 and CONFLICT.fullmatch(loc[2]):
            return replace(first, title="Import conflict", check=(
                "Compare the declaration in both named modules. Lean can point to the start of the import block."))
        if loc and loc[2].startswith("Invalid name after `end`:"):
            return replace(first, title="Closing name mismatch",
                           check="Compare this end command with its opening namespace or section. Check which name callers use before changing either.")
        for item in isolation.get("nameChanges", ()):
            if item["log"] != first.line:
                continue
            if item["lost"]:
                action = (f"Check the earlier import on line {item['lost']['line']} shown in Missing names. "
                          "Confirm whether another import still supplies the name.")
            elif item["new"] and item["kind"] != "File changed, name still present":
                action = (f"Compare the earlier declaration and current candidate in Missing names "
                          f"({item['kind'].lower()}). Verify scope and type before changing the caller.")
            else:
                action = "Check the earlier declaration in Missing names. Verify visibility and imports in the current revision."
            return replace(first, title="Missing name with earlier source evidence", check=action)
    return first


def explain_binding(first, trace):
    if not trace:
        return first
    if trace.get("handler") or trace.get("multiple"):
        check = ("A matching registration appears in the selected sources. Check whether it was loaded "
                 "in this build and whether it handles this syntax.")
    elif trace.get("old_parser"):
        check = ("The same syntax had a different parser name before. Compare its earlier registration "
                 "with the name Lean reports now.")
        if trace.get("other"):
            check += " The earlier name still has a registration."
    elif trace.get("earlier"):
        check = ("A matching registration was visible in the earlier sources. "
                 "Check the handler and its import path in this build.")
    else:
        check = ("Check which module implements this syntax and whether it is imported. "
                 "No matching explicit registration was found in the inspected sources.")
    return replace(first,binding=trace,check=check)


def analyse_log(inputs: InputLog, comparison: tuple[Snapshot, Snapshot] | None = None, *,
                baseline: str | None = None, project: dict | None = None, trace=False, prior=None) -> Analysis:
    original, view = inputs.original, inputs.view
    checks = inspect(view, project, comparison[1] if comparison else None) if project is not None else None
    first, leads = starting_point(view, checks, project)
    isolation = trees = None
    if checks is not None:
        isolation = locate(view, project, checks, leads=leads)
        if trace:
            explain(view, project, isolation)
            trees = compare_sources(view, project, isolation, prior)
    modules = tuple(module_findings(view, project, prior, comparison)) if project else ()
    if isolation is not None:
        first = project_start(first, leads, view, checks, isolation, modules)
        if (trees and leads and leads[0].title == "Source error" and not leads[0].imports
                and not any(c.status == "Differs" for c in checks)):
            conflict = import_conflict(view, project, prior, isolation, trees, first.line)
            if conflict:
                origin_site = conflict.pop("origin", None)
                reason = ("Only one module appears to have gained this name since the earlier snapshot. " if origin_site
                          else "The selected sources do not establish which declaration came first. ")
                if conflict.get("generated"):
                    first = replace(first, title="Possible generated name conflict", conflict=conflict,
                                    source=origin_site, check=reason+"Compare both syntax commands and their uses. "
                                    "The link to the generated name is inferred.")
                else:
                    first = replace(first, title="Conflicting declarations", conflict=conflict, source=origin_site,
                                    check=reason+"Check which declaration should own the name and which callers use it.")
            elif first.title=="Missing elaborator":
                try:
                    trace_info = elaborator_trace(view,first.line,isolation,trees,project,prior)
                except ValueError:
                    trace_info = None
                first = explain_binding(first,trace_info)
            elif pair := branch_pair(view, first.line):
                if branch := branch_site(pair, project, trees, isolation):
                    first = replace(first, title="Misaligned branch", source=branch,
                                    check=f"Lean rejected a less-indented branch at log {pair[0]}. "
                                    "Check its alignment with the preceding branches before adding cases.")
            elif first.title != "Import conflict" and (hint := proof_origin(view, project, prior, isolation, trees, first.line)):
                # The build identifies a symptom. The source comparison may
                # suggest an earlier cause, but cannot verify an edit.
                hit = next(s for s in isolation["ranked"] if s["log_line"]==first.line and s["kind"]=="source")
                if (hint["file"],hint["line"]) != (hit["file"],hit["line"]):
                    hint["repair"] = {"file":hit["file"],"line":hit["line"]}
                first = replace(first, title=hint["kind"], check=hint.get("check",first.check), source=hint)
        if (not isolation["ranked"] and any(m["log"] in view.wrapped_objects for m in modules)
                and not any(c.status == "Differs" for c in checks)):
            isolation["abstention"] = "See Import evidence. The wrapped diagnostic cannot be ranked from its opening line alone."
        if leads:
            leads[0].check = first.check
    delta = None
    if baseline is not None:
        previous = parse(baseline)
        added = tuple(unmatched(original, previous))
        delta = LogDelta(previous, added, tuple(unmatched(previous, original)), len(original.errors) - len(added))
    return Analysis(original, inputs.mapping, first, leads, tuple(checks) if checks is not None else None,
                    isolation, trace, modules, compare(*comparison) if comparison else None, delta)
