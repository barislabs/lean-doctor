"""Open the offline Lean Doctor workspace in your browser."""
import argparse
import json
import webbrowser
from copy import deepcopy
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from diagnostics import classify, diagnostic_text, parse
from lean_doctor import render_report
from snapshots import Package, load_snapshot
from reader import Analysis, Update, analyse_log, note_check, origin, read_log
from triage import source_check
from project import MANIFEST, MAX_FILE, MAX_TOTAL, read_project
from isolate import source_plan
from causes import MAX_DEPTH, graph

ROOT = Path(__file__).resolve().parent
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/verification.js": ("verification.js", "text/javascript"),
          "/press.svg": ("press.svg", "image/svg+xml"),
          "/style.css": ("style.css", "text/css"), "/mark.svg": ("mark.svg", "image/svg+xml")}
LIMIT = 32 * 1024 * 1024
SNAPSHOT_FILES = ("lean-toolchain", "lake-manifest.json")
SAVED_RESULTS = {
    "/restored.json": "examples/mathlib/restored.json",
    "/rejected.json": "examples/mathlib/rejected.json",
    "/history.json": "validation/phase10.json",
    "/competition.json": "validation/phase12.json",
    "/declarations.json": "validation/phase13.json",
    "/scopeCheck.json": "validation/phase15-scope.json",
    "/withdrawnCheck.json": "validation/phase15-withdrawn.json",
}
COMPARISONS = {
    "/scope": ("Main.lean", "Rules.lean"),
    "/withdrawn": ("Example.lean", MANIFEST),
    "/meter": ("Meter.lean", "Meter/Settings.lean", "Meter/Compute.lean"),
    "/names": ("Main.lean", "Library.lean", "Values.lean"),
}


def sample():
    folder = ROOT / "examples"
    return {"log": (folder / "update.log").read_text(encoding="utf8"),
            "baseline": (folder / "previous.log").read_text(encoding="utf8"),
            **{side: {name: (folder / side / name).read_text(encoding="utf8")
                      for name in SNAPSHOT_FILES} for side in ("before", "after")}}


def optional_data(route):
    """Only fixed examples and aggregate studies. No reads until explicitly requested."""
    if route == "/options":
        folder = ROOT / "examples"
        logs = {"example": "update.log", "fork": "fork/ci.txt",
                **{route[1:]: route[1:] + "/failure.txt" for route in COMPARISONS}}
        return {"viewer": (ROOT / "ui/verification.js").is_file(),
                "examples": [key for key, path in logs.items() if (folder / path).is_file()]}
    if route in SAVED_RESULTS:
        return json.loads((ROOT / SAVED_RESULTS[route]).read_bytes())
    if route == "/reliability.json":
        folder = ROOT / "benchmark/phase16/results"
        return {key: json.loads((folder / (key + ".json")).read_bytes())
                for key in ("summary", "calibration")}
    if route == "/localisation.json":
        study = json.loads((ROOT / "benchmark/phase11/summary.json").read_bytes())
        return {group: {split: {k: study[split]["by_group"][group][k] for k in ("hits", "n", "projects")}
                        for split in ("calibration", "test")}
                for group in ("single", "multiple", "import")}
    if route == "/example":
        data = sample()
        data["project"] = read_project(ROOT / "examples/project", parse(data["log"]))
        return data
    if route in COMPARISONS:
        folder = ROOT / "examples" / route[1:]
        def sources(side):
            return {p: (folder / side / p).read_text(encoding="utf8") for p in COMPARISONS[route]}
        return {"log": (folder / "failure.txt").read_text(encoding="utf8"),
                "trace": True, "project": sources("broken"), "prior": sources("previous")}
    if route == "/fork":
        folder = ROOT / "examples/fork"
        names = ("Left", "Right", "LeftInput", "RightInput", "Seed")
        files = {f"Fork/{name}.lean": (folder / "shared/Fork" / (name+".lean")).read_text(encoding="utf8")
                 for name in names}
        return {"log": (folder / "ci.txt").read_text(encoding="utf8"),
                "ciRepo": "shared", "trace": True, "project": files}
    return None


def snapshot(files, side):
    if not isinstance(files, dict) or any(not isinstance(v, str) for v in files.values()):
        raise ValueError("Invalid snapshot")

    def read(name):
        if name not in files:
            raise FileNotFoundError
        return files[name].removeprefix("\ufeff")

    return load_snapshot(read, side)


def package_view(p: Package | None):
    if p is None:
        return None
    return {"kind": p.kind, "pin": p.pin, "origin": origin(p), "requested": p.requested}


def changes(update: Update):
    # A source URL can contain credentials. Send field names and selected values only.
    rows = None if update.packages is None else [
        {"name": c.name, "old": package_view(c.old), "new": package_view(c.new),
         "status": c.status, "fields": list(c.fields)} for c in update.packages]
    return {"tools": list(update.tools), "problems": list(update.problems), "packages": rows}


def analyse(data, action="/analyse"):
    if not isinstance(data, dict) or not isinstance(data.get("log"), str):
        raise ValueError("Expected a log")
    log = data["log"]
    repo, trace = data.get("ciRepo"), data.get("trace", False)
    if not isinstance(trace, bool):
        raise ValueError("Invalid trace setting")
    inputs = read_log(log, repo)
    view = inputs.view
    project = data.get("project")
    if project is not None and not isinstance(project, dict):
        raise ValueError("Invalid project")
    prior = data.get("prior")
    if prior is not None:
        if not trace or not project or not isinstance(prior, dict):
            raise ValueError("Expected a previous project for a trace")
        remaining = MAX_TOTAL
        for path, source in prior.items():
            if (not path.endswith(".lean") and path != MANIFEST) or not isinstance(source, str):
                raise ValueError("Expected earlier Lean sources")
            size = len(source.encode())
            if size > min(remaining, MAX_FILE):
                raise ValueError("Earlier sources exceed the selection limits")
            remaining -= size
        if any(not isinstance(project.get(p),str) for p in prior.keys() - graph(view,prior)[1].keys() - {MANIFEST}):
            raise ValueError("Earlier sources must belong to the selected import tree")
    if action == "/targets":
        paths = source_plan(view)
        if trace and project and not view.partial:
            paths.update(graph(view, project)[2])
        return {"paths": paths, "perFile": MAX_FILE, "total": MAX_TOTAL, "depth": MAX_DEPTH if trace else 0}
    baseline = data.get("baseline")
    if baseline is not None and not isinstance(baseline, str):
        raise ValueError("Invalid baseline")
    pair = None
    if "before" in data or "after" in data:
        pair = tuple(snapshot(data.get(side, {}), side) for side in ("before", "after"))
    analysis = analyse_log(inputs, pair, baseline=baseline, project=project, trace=trace, prior=prior)
    if action in ("/report", "/redacted"):
        return render_report(analysis, redact=action == "/redacted") + "\n"
    return browser_view(analysis)


def browser_view(analysis: Analysis):
    result, checks, leads = analysis.log, analysis.checks, analysis.leads
    isolation = analysis.isolation
    if isolation and isolation["ranked"]:
        # Fingerprints may contain private log content. Keep them in the local reader.
        sites = [{k: v for k, v in site.items() if k != "target"} for site in isolation["ranked"]]
        isolation = {**isolation, "ranked": sites}
    def occurrence_view(row):
        n = row["line"]
        if n in result.codes:
            row["code"] = result.codes[n]
        if n in result.notes:
            row["note"] = result.notes[n]
            row["noteCheck"] = note_check(result.notes[n])
        return row

    items = []
    for message, occurrences in result.groups.items():
        # A lakefile and a Lean source can print identical messages. Keep
        # category filters consistent with the chart in that case.
        by_category = {}
        for occurrence in occurrences:
            category = classify(diagnostic_text(result.errors[occurrence.line]), True)
            by_category.setdefault(category, []).append(occurrence_view(asdict(occurrence)))
        for category, group in by_category.items():
            items.append({"title": message or "(empty opening line)", "category": category,
                          "occurrences": group})
            if category == "Compiler" and message:
                items[-1]["check"] = source_check(message)
    for item in result.notices:
        title = item.text.removeprefix("error:").strip()
        items.append({"title": title or item.label, "category": classify(item.text, False),
                      "occurrences": [occurrence_view({"line": item.line, "location": "", "detail": ""})],
                      "context": item.context, "label": item.label})
    items.sort(key=lambda i: (-len(i["occurrences"]), i["occurrences"][0]["line"]))
    delta = None
    if change := analysis.delta:
        delta = {"current": list(change.added), "previous": list(change.removed), "shared": change.shared,
                 "partial": change.previous.partial or result.partial, "previousPartial": change.previous.partial}
    return {"categories": dict(result.categories), "items": items, "partial": result.partial,
            "mapping": deepcopy(analysis.mapping), "markers": list(result.markers),
            "failed": any(n.label == "Build failure" for n in result.notices),
            "hints": [{"old": old, "new": new, "lines": list(refs)} for (old, new), refs in result.hints.items()],
            "first": asdict(analysis.first), "leads": [asdict(lead) for lead in leads], "isolation": deepcopy(isolation),
            "checks": [asdict(c) for c in checks] if checks is not None else None,
            "moduleFindings": deepcopy(list(analysis.modules)),
            "cascades": [{"line": lead.evidence or lead.line, "path": lead.path,
                          "lines": list(lead.imports)} for lead in leads if len(lead.imports) > 1],
            "changes": changes(analysis.update) if analysis.update else None, "delta": delta}


class Handler(BaseHTTPRequestHandler):
    """Only serve bundled assets. No request can name a local path."""
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def reply(self, body, mime="application/json", status=200):
        if mime == "application/json":
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; "
                         "frame-ancestors 'none'; object-src 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def permitted(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.permitted():
            return self.reply("Forbidden", status=403)
        try:
            if self.path in ASSETS:
                name, mime = ASSETS[self.path]
                content = (ROOT / "ui" / name).read_bytes()
                if name == "index.html" and not (ROOT / "ui/verification.js").is_file():
                    content = content.replace(b"<body>", b"<body data-reader-only>", 1)
                return self.reply(content, mime)
            data = optional_data(self.path)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return self.reply("Local resource unavailable", status=404)
        if data is None:
            return self.reply("Unknown page", status=404)
        self.reply(data)

    def do_POST(self):
        def reject(message, status):
            # Closing a socket with a pending request body can discard the
            # rejection on Windows. Discard at most one small buffer, never
            # parsing untrusted input or waiting for a claimed oversized body.
            self.connection.settimeout(0.1)
            try:
                self.rfile.read1(65536)
            except OSError:
                pass
            finally:
                self.connection.settimeout(20)
            return self.reply(message, status=status)

        if not self.permitted() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
            return reject("Forbidden", 403)
        if self.path not in ("/analyse", "/report", "/redacted", "/stop", "/targets"):
            return reject("Unknown action", 404)
        if self.headers.get_content_type() != "application/json":
            return reject("Expected JSON", 415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= LIMIT:
                return reject("The combined request must fit within 32 MiB.", 413)
            payload = json.loads(self.rfile.read(size))
            if self.path == "/stop":
                if payload != {"stop": True}:
                    return self.reply("Confirmation required", status=400)
                self.reply("Stopped")
                self.server.shutdown()
                return
            result = analyse(payload, self.path)
        except (ValueError, RecursionError):
            return self.reply("Check the selected input files.", status=400)
        self.reply(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-open", action="store_true", help="print the local address without opening a tab")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Lean Doctor   {url}\nKeep this window open. Press Ctrl+C to stop.", flush=True)
        if not args.no_open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
