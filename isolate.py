"""Rank likely Lean source sites from a failed snapshot and log, without a proposed fix."""
import argparse
import json
from pathlib import Path
import re
import sys

from diagnostics import BAD_IMPORT, ERROR, diagnostic_text, parse
from project import MAX_FILE, MAX_TOTAL, imports, inspect, relative, source_plan
from triage import investigate, source_check
from lean_evidence import CONFIG, fingerprint


def local_path(raw):
    return relative(raw.replace("\\", "/").removeprefix("/work/"))


def diagnose(files, text):
    """No reference revision, patch or expected outcome may enter this function."""
    log = parse(text)
    sources = {p: data.decode("utf-8-sig") for p, data in files.items()
               if p.endswith(".lean") and p not in CONFIG}
    return rank_sources(sources, log)


def rank_sources(sources, log, leads=None):
    result = {"ranked": [], "baseline": None, "abstention": ""}
    if log.partial:
        result["abstention"] = "Incomplete diagnostic log."
        return result
    lengths = {p: src.count("\n") + int(bool(src) and not src.endswith("\n"))
               for p, src in sources.items()}
    headers = {p: imports(src)[0] for p, src in sources.items()}
    contexts = {item.line: item.context[1] for item in log.notices if item.context}
    if leads is None:
        leads = investigate(log)
    chains = {lead.line: sorted(lead.imports) for lead in leads}
    candidates = {}
    locations = {}

    def add(path, number, n, why, priority):
        if not 1 <= number <= lengths.get(path, 0):
            return
        target = fingerprint(log, n, contexts)
        if not target:
            return
        linked = chains.get(n, [])
        locations.setdefault(path, set()).add(number)
        key = (priority, not linked, n, path, number)
        site = {"file": path, "line": number, "log_line": n, "target": target,
                "kind": "source" if priority == 1 else "import",
                "reason": why, "possible_cascade": linked}
        if path not in candidates or key < candidates[path][0]:
            candidates[path] = key, site

    for n, raw in log.errors.items():
        text = diagnostic_text(raw)
        loc = ERROR.match(text)
        bad = BAD_IMPORT.match(text)
        if loc:
            filename, line, _ = loc[1].rsplit(":", 2)
            if len(line) > 9:
                continue
            path, number = local_path(filename), int(line)
            if result["baseline"] is None and 1 <= number <= lengths.get(path, 0):
                result["baseline"] = {"file": path, "line": number}
            if n in log.object_files:
                # Lean may attach the location to the start of the whole import block.
                match = re.search(r" of module (\S+) does not exist\.?$", loc[2])
                if match and (site := headers.get(path, {}).get(match[1])):
                    add(path, site, n, "This import names the unavailable compiled module. Check the pinned API and build path.", 0)
            elif not bad and loc[2]:
                add(path, number, n, source_check(loc[2]), 1)
        if bad:
            path = local_path(bad[1])
            if number := headers.get(path, {}).get(bad[2]):
                add(path, number, n, "This source imports the failed module. Check its own errors first.", 2)
        detail = contexts.get(n, "")
        if text.startswith("error: no such file or directory") and detail.startswith("file: "):
            missing = local_path(detail[6:].strip())
            if not missing or missing in sources:
                continue
            name = missing.removesuffix(".lean").replace("/", ".")
            for path, names in headers.items():
                if name in names:
                    add(path, names[name], n, "This import names the missing file. Check both the name and the checkout.", 0)

    result["ranked"] = [site for _, site in sorted(candidates.values(), key=lambda pair: pair[0])[:3]]
    for site in result["ranked"]:
        site["source_lines"] = sorted(locations[site["file"]])
    if not result["ranked"]:
        result["abstention"] = "No supported diagnostic could be tied to a line in this snapshot."
    return result


def locate(log, project, checks=None, *, leads=None):
    """Rank the bounded source selection shared by the browser and historical benchmark."""
    if checks is None:
        checks = inspect(log, project)
    sources = {}
    remaining = MAX_TOTAL
    for path, mode in source_plan(log).items():
        text = project.get(path)
        if mode != "read" or not isinstance(text, str) or path in CONFIG:
            continue
        size = len(text.encode("utf-8"))
        if size <= min(remaining, MAX_FILE):
            remaining -= size
            sources[path] = text.removeprefix("\ufeff")
    result = rank_sources(sources, log, leads)
    if any(c.status == "Differs" for c in checks):
        result.update(ranked=[], abstention="The project differs from the log. Check the folder and revision.")
    ranked = result["ranked"]
    if ranked:
        first = ranked[0]
        result["group"] = ("import" if first["kind"] == "import" else
                           "single" if len(ranked) == len(first["source_lines"]) == 1 else "multiple")
    return result


def main():
    if not Path(__file__).with_name("verify_build.py").is_file():
        sys.exit("This copy includes only the reader. Use python -B lean_doctor.py LOG --project DIR --trace.")
    from verify_build import BuildError, read_file, snapshot

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    try:
        files = snapshot(args.project)
        result = diagnose(files, read_file(args.log).decode("utf-8-sig"))
        print(json.dumps(result, indent=2))
        return 0 if result["ranked"] else 1
    except BuildError as exc:
        parser.error(str(exc))
    except (OSError, ValueError, RecursionError):
        parser.error("Check project and log inputs.")


if __name__ == "__main__":
    sys.exit(main())
