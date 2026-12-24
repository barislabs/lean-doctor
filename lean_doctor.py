"""Summarise errors in a saved Lean build log or update issue body."""
import argparse
from collections import Counter
import re
import sys
from pathlib import Path

from diagnostics import Log, Occurrence
from snapshots import Package, Snapshot, read_snapshot
from reader import Analysis, LogDelta, PackageChange, Update, analyse_log, lead_title, origin, read_log
from project import read_project
from module_evidence import module_report
from causes import expand_project


def literal(value: str) -> str:
    """Keep log text inside a Markdown code span, even with embedded backticks."""
    value = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]", " ", value)
    ticks = "`" * (1 + max(map(len, re.findall(r"`+", value)), default=0))
    return f"{ticks} {value} {ticks}"


def numbers(lines: list[int] | tuple[int, ...]) -> str:
    return ", ".join(map(str, lines))


class Redactor:
    """Replace every user-supplied value before rendering, including snapshot fields."""

    def __init__(self):
        self.ids = {}

    def __call__(self, value: str) -> str:
        index = self.ids.setdefault(value, len(self.ids) + 1)
        return f"`value-{index}`"


def render_group(message: str, occurrences: list[Occurrence], quote) -> list[str]:
    rows = [f"- **{len(occurrences)}** {quote(message or '(empty opening line)')}"]
    samples: dict[tuple[str, str], list[int]] = {}
    limit = 6 if any(item.detail_end for item in occurrences) else 3
    omitted = []
    for item in occurrences:
        key = item.location, item.detail
        if key in samples or len(samples) < limit:
            samples.setdefault(key, []).append(item.line)
        else:
            omitted.append(item.line)
    for (location, detail), lines in samples.items():
        row = f"  - log {numbers(lines)} · {quote(location)}"
        if detail:
            row += f" · {quote(detail)}"
        rows.append(row)
    if omitted:
        rows.append(f"  - {len(omitted)} more at log lines {numbers(omitted)}")
    return rows


def source(package: Package, quote) -> str:
    label = "revision" if package.kind == "git" else "path"
    return f"{label} {quote(package.pin)}"


def describe_change(change: PackageChange, quote) -> str:
    old, new, fields = change.old, change.new, change.fields
    details = []
    if "inherited" in fields:
        details.append(f"{origin(old)} → {origin(new)}")
    else:
        details.append(origin(new))
    if "kind" in fields:
        details.append(f"{source(old, quote)} → {source(new, quote)}")
    elif "pin" in fields:
        details.append(f"{source(old, quote)} → {quote(new.pin)}")
    if "requested" in fields:
        start = quote(old.requested) if old.requested else "unspecified"
        end = quote(new.requested) if new.requested else "unspecified"
        details.append(f"requested {start} → {end}")
    elif new.requested and "pin" in fields:
        details.append(f"requested {quote(new.requested)} on both sides")
    if old.kind == new.kind == "git":
        if "url" in fields:
            # URLs may contain private credentials.
            details.append("URL changed" if old.url and new.url else "URL missing on one side")
        if "subdir" in fields:
            details.append("subdirectory changed")
    if "scope" in fields:
        details.append("scope changed")
    if "copy" in fields:
        details.append("copy setting changed")
    return " · ".join(details)


def render_comparison(update: Update, quote) -> list[str]:
    rows = ["## Update comparison", ""]
    before, after = update.tools
    if before and before == after:
        rows.append(f"**Toolchain unchanged** {quote(before)}")
    else:
        left = quote(before) if before else "unavailable"
        right = quote(after) if after else "unavailable"
        rows.append(f"**Toolchain** {left} → {right}")
    rows.append("")
    for problem in update.problems:
        rows.append(f"- **Unavailable** {problem if quote is literal else quote(problem)}")
    if update.problems:
        rows.append("")

    packages = update.packages
    if packages is None:
        rows.append("**Package comparison unavailable.** Check both manifests.")
        return rows
    counts = Counter(c.status for c in packages)
    rows.append(f"**Packages** {counts['Added']} added, {counts['Removed']} removed, "
                f"{counts['Changed']} changed, {update.unchanged} unchanged.")
    if packages:
        rows.append("")
        for status in ("Changed", "Added", "Removed"):
            for change in packages:
                if change.status != status:
                    continue
                name = quote(change.name)
                if status == "Changed":
                    detail = describe_change(change, quote)
                else:
                    package = change.new or change.old
                    detail = f"{origin(package)} · {source(package, quote)}"
                rows.append(f"- **{status}** {name} · {detail}")
    if update.has_paths:
        rows.extend(["", "Local paths are compared as written. Directory contents were not checked."])
    if packages or (before and after and before != after):
        rows.extend(["", "These changes alone cannot establish the cause of a failure."])
    return rows


def render_delta(current: Log, delta: LogDelta, quote) -> list[str]:
    previous, added, removed = delta.previous, delta.added, delta.removed
    rows = ["## Error line comparison", "",
            f"{len(added)} current only · {delta.shared} shared · "
            f"{len(removed)} previous only"]
    if previous.partial or current.partial:
        rows.append("")
    if previous.partial:
        rows.append("The previous log may be incomplete. Differences are provisional.")
    if current.partial:
        rows.append("The current log may be incomplete. Differences are provisional.")
    if added or removed:
        rows.append("")
    if added:
        rows.append(f"- Current log {numbers(added)} · first difference {quote(current.errors[added[0]])}")
    if removed:
        rows.append(f"- Previous log {numbers(removed)} · first difference {quote(previous.errors[removed[0]])}")
    rows.extend(["", "Compared printed error lines including locations. Line shifts can create differences."])
    return rows


def render_conflict(pair, quote):
    def sites(item, title):
        rows = [f"**{title}** · {quote(item['name'])}"]
        for site in item["sites"]:
            keyword = f" · {quote(site['command'])} {quote(site['keyword'])}" if site.get("keyword") else ""
            rows.append(f"- {quote(site['file'])} line {site['line']}{keyword}")
        return rows

    title = "Possible syntax sources" if pair.get("generated") else "Conflicting declarations"
    rows = sites(pair, title)
    for candidate in pair.get("additional", ()):
        rows.extend(sites(candidate, "Another possible conflict from source only"))
    if pair.get("remaining"):
        rows.append(f"{pair['remaining']} more possible syntax conflicts omitted.")
    rows.append("Check both declarations before editing the import block.")
    return rows


def render_leads(analysis: Analysis, quote) -> list[str]:
    first, leads = analysis.first, analysis.leads
    if not leads:
        return [f"**{first.title}.** {first.check}", ""] if first.line else []
    rows = []
    for i, lead in enumerate(leads):
        label = "Check first" if i == 0 else "Also check"
        title = first.title if i == 0 else lead_title(lead)
        evidence = f" · evidence at log {lead.evidence}" if lead.evidence else ""
        rows.append(f"**{label} · {title}** (log {lead.line}{evidence}). {lead.check}")
        if i == 0 and first.source:
            site = first.source
            rows.append(f"**Inspect first** · {quote(site['file'])} line {site['line']} · {quote(site['name'])} · possible origin")
            if site.get("previous"):
                rows.append(f"Earlier · {quote(site.get('old_file',site['file']))} line {site['previous']}")
            if site.get("old_type"):
                rows.append(f"Written result · {quote(site['old_type'])} → {quote(site['new_type'])}")
            if site.get("closing"):
                rows.append(f"Closing name · {quote(site['closing'])}")
            if repair := site.get("repair"):
                rows.append(f"**Possible repair site** · {quote(repair['file'])} line {repair['line']} · unverified")
        if i == 0 and first.binding:
            for key,label in (("parser","Possible syntax source"), ("handler","Visible registration"),
                              ("old_parser","Earlier parser"), ("earlier","Earlier registration"),
                              ("other","Registration for the earlier name")):
                if record := first.binding.get(key):
                    rows.append(f"**{label}** · {quote(record['file'])} line {record['line']} · {quote(record['name'])}")
        if i == 0 and (first.source or first.conflict or first.binding):
            rows.append(f"Compiler diagnostic · {quote(analysis.log.errors[lead.line])}")
        if i == 0 and (other := first.related_log):
            rows.append(f"Related diagnostic · log {other} · {quote(analysis.log.errors[other])}")
        if i == 0 and first.conflict:
            rows.extend(render_conflict(first.conflict, quote))
        if lead.project_status:
            rows.append(f"**{lead.project_status}.**")
        if lead.imports:
            label = "Possible import cascade" if len(lead.imports) > 1 else "Possible import link"
            uncertain = lead.project_status in ("Chain unverified", "Project differs")
            cause = (f"Missing {quote(lead.path)}" if lead.path else
                     "Earlier source error" if uncertain else "Earlier failure in the imported file")
            rows.extend(["", f"**{label}.** {cause}. Related import errors at log {numbers(list(lead.imports))}."])
            children = {}
            for child, parent in lead.imports.items():
                children.setdefault(parent, []).append(child)
            label = "Unverified links" if uncertain else "Matching module paths"
            rows.append(label + " · " + " · ".join(
                f"log {parent} → {numbers(refs)}" for parent, refs in children.items()))
        if lead.exit_line:
            rows.append(f"Possible follow-on at log {lead.exit_line}. The adjacent exit names the same tool.")
        rows.append("")
    if any(lead.imports or lead.exit_line for lead in leads):
        rows.extend(["Links are provisional. Other errors may have separate causes.", ""])
    return rows


def render_project(checks, quote):
    rows = ["## Project checks", "", "Checks describe the selected files now. No build was run.", ""]
    if not checks:
        rows.append("No source paths or imports could be checked.")
    for check in checks:
        parts = [f"- **{check.status}** · log {check.line}"]
        if check.path:
            location = f" · source line {check.number}" if check.number else ""
            parts.append(quote(check.path) + location)
        if check.module:
            parts.append("import " + quote(check.module))
        if check.target:
            parts.append(quote(check.target))
        if check.package:
            parts.append(f"manifest {quote(check.package)} ({check.dependency}) · pin {quote(check.pin)}")
        parts.append(check.reason)
        rows.append(" · ".join(parts))
    return rows + [""]


def summarise(log: str, comparison: tuple[Snapshot, Snapshot] | None = None, *,
              baseline: str | None = None, redact: bool = False, project: dict | None = None,
              ci_repo=None, trace=False, prior=None) -> str:
    inputs = read_log(log, ci_repo)
    analysis = analyse_log(inputs, comparison, baseline=baseline, project=project, trace=trace, prior=prior)
    return render_report(analysis, redact=redact)


def render_report(analysis: Analysis, *, redact=False) -> str:
    result, comparison = analysis.log, analysis.update
    groups, markers = result.groups, result.markers
    quote = Redactor() if redact else literal
    count = sum(map(len, groups.values()))
    rows = ["# Lean build report", ""]
    if redact:
        rows.extend(["**Redacted.** Repeated values share a label within this report.", ""])
    if markers:
        where = "log line" if len(markers) == 1 else "log lines"
        rows.append(f"**Incomplete input.** Truncation marked at {where} {numbers(markers)}. "
                    "Check the full build log.")
        rows.append("")
    overview = f"**Total error lines: {len(result.errors)}**"
    if result.categories:
        overview += " · " + " · ".join(f"{k} ({v})" for k, v in result.categories.items())
    rows.extend([overview, "",
                 f"Error lines: {count} | Distinct messages: {len(groups)} (source locations only)", ""])
    if result.empty_final:
        rows.extend(["**Possibly incomplete message.** Check the final source location.", ""])
    if analysis.isolation and (warning := analysis.isolation.get("declarationWarning")):
        rows.extend([warning, ""])
    mapping, checks = analysis.mapping, analysis.checks
    rows.extend(render_leads(analysis, quote))
    if result.codes or result.notes:
        rows.extend(["## Compiler evidence", ""])
        for line in sorted(result.codes.keys() | result.notes.keys()):
            rows.append(f"- **Diagnostic** (log {line}) {quote(result.errors[line])}")
            if note := result.notes.get(line):
                rows.append(f"  - **Compiler note** (log {note[0]}) {quote(note[1])}")
        rows.append("")
    if checks is not None:
        if mapping.get("lines"):
            rows.extend([f"Mapped {quote(mapping['prefix'])} to the selected root at log "
                         f"{numbers(mapping['lines'])}. The checkout revision is unverified.", ""])
        elif mapping:
            rows.extend([mapping["warning"], ""])
        rows.extend(render_project(checks, quote))
        rows.extend(module_report(analysis.modules, quote))
        if analysis.traced:
            prediction = analysis.isolation
            rows.extend(["## Source hypotheses", "", "These are leads from selected imports. No build was run.", ""])
            if prediction["abstention"]:
                rows.append(prediction["abstention"])
            if first := prediction.get("baseline"):
                rows.append(f"First compiler location · {quote(first['file'])} line {first['line']}")
            for site in prediction["ranked"]:
                rows.append(f"- {quote(site['file'])} · source line {site['line']} · log {site['log_line']}")
            if prediction.get("nameChanges"):
                rows.extend(["", "## Missing names", "",
                             "Earlier and current import trees only. Confirm the revision and scope before editing.", ""])
                def place(d):
                    return f"{quote(d['name'])} · {quote(d['file'])} line {d['line']}"
                for item in prediction["nameChanges"]:
                    rows.append(f"- Log {item['log']} · {item['kind']} · earlier {place(item['old'])}")
                    if item["new"]:
                        rows.append("  - Current candidate · " + place(item["new"]))
                    if lost := item["lost"]:
                        rows.append(f"  - Earlier import · {quote(lost['file'])} line {lost['line']} "
                                    f"→ {quote(lost['imports'])}")
            evidence = prediction.get("trace", {})
            def chain(steps):
                return " → ".join([f"{quote(h['file'])} line {h['line']}" for h in steps]
                                  + [quote(steps[-1]["imports"])])
            for link in evidence.get("links", []):
                rows.append(f"- Possible follow-on at log {link['symptom']} from log {link['root']} · "
                            + chain(link["steps"]))
            for shared in evidence.get("shared", []):
                rows.append(f"- Shared dependency to check · {quote(shared['file'])}")
                for branch in shared["branches"]:
                    rows.append(f"  - Log {branch['log']} · " + chain(branch["steps"]))
            if evidence.get("limited"):
                rows.append("Trace limits reached. Some paths were omitted.")
            info = prediction.get("declarations")
            if info and info["owners"]:
                rows.extend(["", "## Declaration trace", "",
                             "Explicit source names only. A changed declaration may be unrelated.", ""])
                for owner in info["owners"]:
                    rows.append(f"- Log {owner['log']} in {quote(owner['name'])} · "
                                f"{quote(owner['file'])} line {owner['line']}")
                for dep in info["dependencies"]:
                    label = "Changed " + dep["change"] if dep["change"] else "Reference"
                    for path in dep["paths"]:
                        names = " → ".join(map(quote, path["chain"]))
                        rows.append(f"- {label} · {names} · {quote(dep['file'])} line {dep['line']}")
                if info["compared"]:
                    rows.append("Comparison covers the available imports. Other changes may be missed.")
                if info["limited"]:
                    rows.append("Declaration trace truncated.")
            rows.append("")
    if checks is not None or result.codes or result.notes:
        rows.extend(["## Log evidence", ""])
    ranked = sorted(groups, key=lambda key: len(groups[key]), reverse=True)
    opening = next(iter(groups), None)
    if ranked and ranked[0] != opening:
        first = groups[opening][0]
        rows.append(f"**First source error** {quote(opening or '(empty opening line)')} · "
                    f"log {first.line} · {quote(first.location)}")
        rows.append("")
    if comparison and ranked:
        opening = ranked[0]
        first = groups[opening][0]
        rows.append(f"**Most frequent ({len(groups[opening])})** "
                    f"{quote(opening or '(empty opening line)')} · "
                    f"log {first.line} · {quote(first.location)}")
        rows.append("")
    if analysis.delta:
        rows.extend([*render_delta(result, analysis.delta, quote), ""])
    for item in result.notices:
        rows.append(f"- **{item.label}** (log {item.line}) {quote(item.text)}")
        if item.context:
            number, text = item.context
            rows.append(f"  - Adjacent evidence (log {number}) {quote(text)}")
    if result.notices:
        rows.append("")
    if comparison:
        rows.extend([*render_comparison(comparison, quote), "", "## Log diagnostics", ""])
    if not groups:
        rows.append("No source-located Lean errors recognised. Check the original log for build status.")
    else:
        rows.extend(["Grouped by opening line. Counts include repeats. Causes may differ.", ""])
        for message in ranked:
            rows.extend(render_group(message, groups[message], quote))
    if result.hints:
        rows.extend(["", "## Lean suggestions", "",
                     "Reported replacements only. Check the surrounding code before use.", ""])
        for (old, new), refs in result.hints.items():
            locations = f"log {numbers(refs)}"
            if old.startswith("import "):
                locations = ", ".join(f"log {n}" for n in sorted(set(refs)))
            rows.append(f"- {quote(old)} → {quote(new)} ({locations})")
    return "\n".join(rows)


def read_saved_log(path: Path, role: str) -> str:
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError(f"The {role} log has a UTF-16 byte order mark. "
                         "Save a copy as UTF-8 and try again. See ADVANCED.md for PowerShell instructions.")
    return raw.decode("utf-8-sig", errors="replace")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--before", type=Path, metavar="DIR", help="pre-update snapshot directory")
    parser.add_argument("--after", type=Path, metavar="DIR", help="post-update snapshot directory")
    parser.add_argument("--baseline", type=Path, metavar="LOG", help="compare with a previous saved log")
    parser.add_argument("--project", type=Path, metavar="DIR", help="check evidence against a local project root")
    parser.add_argument("--ci-repo", metavar="NAME", help="map one matching GitHub Actions checkout to --project")
    parser.add_argument("--trace", action="store_true", help="follow bounded local Lean imports without building")
    parser.add_argument("--prior", type=Path, metavar="DIR", help="compare declarations with an earlier project using --trace")
    parser.add_argument("--redact", action="store_true", help="replace input values with report-local labels")
    args = parser.parse_args()
    if (args.ci_repo is not None or args.trace) and args.project is None:
        parser.error("--ci-repo and --trace require --project")
    if args.prior is not None and not args.trace:
        parser.error("--prior requires --project and --trace")
    if (args.before is None) != (args.after is None):
        parser.error("supply --before and --after together")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        log = read_saved_log(args.log, "current")
        baseline = read_saved_log(args.baseline, "baseline") if args.baseline else None
    except ValueError as exc:
        parser.error(str(exc))
    except OSError as exc:
        parser.error("cannot read log or baseline" if args.redact else str(exc))
    comparison = None
    if args.before is not None:
        comparison = read_snapshot(args.before, "before"), read_snapshot(args.after, "after")
    try:
        inputs = read_log(log, args.ci_repo)
        view = inputs.view
        project = read_project(args.project, view) if args.project is not None else None
        if args.trace:
            expand_project(args.project, view, project)
        prior = read_project(args.prior, view) if args.prior is not None else None
        if prior is not None:
            expand_project(args.prior, view, prior)
    except ValueError as exc:
        parser.error(str(exc))
    analysis = analyse_log(inputs, comparison, baseline=baseline, project=project, trace=args.trace, prior=prior)
    print(render_report(analysis, redact=args.redact))
