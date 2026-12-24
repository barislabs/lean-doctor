"""Static checks against an explicitly selected project. No Lean or Lake execution."""
from dataclasses import dataclass
from pathlib import Path
import re
import stat

from diagnostics import BAD_IMPORT, ERROR, TRUNCATED, Log, diagnostic_text
from snapshots import Snapshot, parse_manifest
from triage import Lead

MANIFEST = "lake-manifest.json"
MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 16 * 1024 * 1024
MAX_PATHS = 2048
MODULE = r"(?:[^\W\d]|_)[\w']*(?:\.(?:[^\W\d]|_)[\w']*)*"
IMPORT = re.compile(rf"(?:(?:public|meta)\s+)*import\s+(?:all\s+)?({MODULE})")


@dataclass
class Check:
    line: int
    status: str
    reason: str
    path: str = ""
    number: int | None = None
    module: str = ""
    target: str = ""
    package: str = ""
    dependency: str = ""
    pin: str = ""


def relative(path: str, suffix: str = ".lean") -> str:
    """Only use portable, relative Lean paths. Never expand log variables."""
    path = path.replace("\\", "/")
    if not path.endswith(suffix) or path.startswith(("/", "~", "$")) or len(path) > 2048:
        return ""
    parts = [p for p in path.split("/") if p != "."]
    for part in parts:
        if (not part or part in ("…", "...") or part.endswith((" ", ".")) or part.casefold() == ".git"
                or re.search(r'[:*?"<>|\x00-\x1f\ud800-\udfff]', part)
                or re.fullmatch(r"(?i:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?:\..*)?", part)):
            return ""
    return "/".join(parts)


def targets(log: Log) -> dict[str, str]:
    """The same small read plan drives the CLI and browser folder selection."""
    plan = {MANIFEST: "read"}

    def add(path, mode):
        key = relative(path, ".olean" if mode == "exists" and path.endswith(".olean") else ".lean")
        if key:
            if mode == "read" or key not in plan:
                plan[key] = mode
            if mode == "exists" and "/" in key:
                plan[key.rpartition("/")[0] + "/"] = "directory"

    for item in log.notices:
        if item.context and item.context[1].startswith("file: "):
            add(item.context[1][6:].strip(), "exists")
    for n, raw in log.errors.items():
        text = diagnostic_text(raw)
        if n in log.object_files:
            add(log.object_files[n], "exists")
        elif bad := BAD_IMPORT.match(text):
            add(bad[1], "read")
            if re.fullmatch(MODULE, bad[2]):
                add(bad[2].replace(".", "/") + ".lean", "exists")
        elif located := ERROR.match(text):
            add(located[1].rsplit(":", 2)[0], "read")
    return dict(list(plan.items())[:MAX_PATHS])


def source_plan(log: Log) -> dict[str, str]:
    """Read the importer too when matching a missing object to a source import."""
    plan = targets(log)
    for n in log.object_files:
        loc = ERROR.match(diagnostic_text(log.errors[n]))
        if loc and (path := relative(loc[1].rsplit(":", 2)[0])):
            plan[path] = "read"
    return dict(list(plan.items())[:MAX_PATHS])


def linked(info):
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def read_project(root: Path, log: Log) -> dict:
    """Snapshot just the requested files. Missing, unavailable and present are distinct."""
    try:
        info = root.lstat()
        if linked(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("Select a project directory, not a link.")
    except OSError as exc:
        raise ValueError("Cannot open the project directory.") from exc
    data = {}
    remaining = MAX_TOTAL
    for name, mode in source_plan(log).items():
        path = root
        try:
            for part in name.rstrip("/").split("/"):
                path = path / part
                info = path.lstat()
                if linked(info):
                    raise ValueError
            if mode == "directory":
                data[name] = True if stat.S_ISDIR(info.st_mode) else None
            elif not stat.S_ISREG(info.st_mode):
                data[name] = None
            elif mode == "exists":
                data[name] = True
            elif info.st_size > min(MAX_FILE, remaining):
                data[name] = None
            else:
                with path.open("rb") as f:
                    raw = f.read(min(MAX_FILE, remaining) + 1)
                if len(raw) > min(MAX_FILE, remaining):
                    raise ValueError
                remaining -= len(raw)
                data[name] = raw.decode("utf-8-sig")
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            data[name] = None
    return data


def imports(source: str) -> tuple[dict[str, int], bool]:
    """Read simple header imports only. Stop before strings, examples and declarations."""
    found = {}
    depth = 0
    for number, line in enumerate(source.split("\n"), 1):
        i = 0
        code = []
        while i < len(line):
            if line.startswith("/-", i):
                depth += 1
                code.append(" ")
                i += 2
            elif depth:
                if line.startswith("-/", i):
                    depth -= 1
                    i += 2
                else:
                    i += 1
            elif line.startswith("--", i):
                break
            else:
                code.append(line[i])
                i += 1
        text = "".join(code).strip()
        if not text or text in ("module", "prelude"):
            continue
        if match := IMPORT.fullmatch(text):
            found.setdefault(match[1], number)
        else:
            # A non-standard header, split import or malformed input cannot
            # establish that an import has disappeared.
            complete = bool(re.match(r"(?:def|theorem|example|namespace|open|section|inductive|structure|class|abbrev)\b", text))
            return found, complete
    return found, not depth


def inspect(log: Log, data: dict, after: Snapshot | None = None) -> list[Check]:
    """Compare claims to selected text. Never use keys from a request as filesystem paths."""
    if not isinstance(data, dict) or any(
            not (v is True or v is None or isinstance(v, str)) for v in data.values()):
        raise ValueError("Invalid project selection")
    plan = targets(log)
    packages = {}
    if isinstance(data.get(MANIFEST), str):
        try:
            packages = parse_manifest(data[MANIFEST])
        except (ValueError, RecursionError):
            pass
    headers = {}
    lengths = {}
    missing = {item.line: item.context[1][6:].strip() for item in log.notices
               if item.context and item.context[1].startswith("file: ")}
    missing.update(log.object_files)
    checks = []
    for n, raw in log.errors.items():
        text = diagnostic_text(raw)
        if TRUNCATED.search(text):
            continue
        bad = BAD_IMPORT.match(text)
        loc = ERROR.match(text)
        if n in missing:
            if not missing[n].endswith((".lean", ".olean")):
                continue
            path = relative(missing[n], ".olean" if missing[n].endswith(".olean") else ".lean")
        elif bad:
            path = relative(bad[1])
        elif loc:
            path = relative(loc[1].rsplit(":", 2)[0])
        else:
            continue
        row = Check(n, "Unknown", "Path outside the supported project layout.", path)
        checks.append(row)
        if not path or path not in plan:
            if path:
                row.reason = "Project check limit reached."
            continue
        parts = path.split("/")
        if parts[:2] == [".lake", "packages"] and len(parts) > 3:
            pkg = packages.get(parts[2])
            if pkg:
                row.package = parts[2]
                row.dependency = {True: "inherited", False: "direct", None: "unspecified"}[pkg.inherited]
                row.pin = pkg.pin
        value = data.get(path)
        if n in missing:
            parent = path.rpartition("/")[0] + "/"
            if value is not None:
                row.status, row.reason = "Differs", "The reported missing file is present now. Check the log revision."
            elif path in data:
                row.reason = "Could not safely check this file."
            elif "/" in path and data.get(parent) is not True:
                row.reason = "Parent folder unavailable. Check the checkout and selected root."
            elif "/" not in path and not data:
                row.reason = "No project files matched the log."
            else:
                row.status, row.reason = "Matches", "The reported path is absent from the selected files."
            continue
        if not isinstance(value, str):
            row.reason = "Source unavailable. Check the selected root, file size and encoding."
            continue
        if bad:
            row.module = bad[2]
            if path not in headers:
                headers[path] = imports(value)
            names, complete = headers[path]
            if row.module in names:
                row.number = names[row.module]
                row.status, row.reason = "Matches", "The source imports this module."
                target = relative(row.module.replace(".", "/") + ".lean")
                if target and target in plan:
                    row.target = target
                    parent = target.rpartition("/")[0] + "/"
                    if data.get(target) is not None:
                        row.reason += " A project source exists at the conventional path."
                    elif target not in data and ("/" not in target or data.get(parent) is True):
                        row.reason += " No file at the conventional project path. Check dependencies and generated sources."
                    else:
                        row.target = ""
            elif complete and re.fullmatch(MODULE, row.module):
                row.status, row.reason = "Differs", "This import is absent from the current source header."
            else:
                row.reason = "Could not fully interpret this import header."
        elif loc:
            if path not in lengths:
                lengths[path] = value.count("\n") + int(bool(value) and not value.endswith("\n"))
            number = loc[1].rsplit(":", 2)[1]
            if len(number) > 9 or int(number) == 0:
                row.reason = "Unsupported source line number."
            elif int(number) > lengths[path]:
                row.status, row.reason = "Differs", "The reported line is past the end of the current file."
            else:
                row.number = int(number)
                row.status, row.reason = "Matches", "Source line exists. The diagnostic itself requires Lean."
    if after and after.packages is not None:
        for row in checks:
            if not row.package:
                continue
            expected = after.packages.get(row.package)
            actual = packages[row.package]
            if not expected or (actual.kind, actual.pin) != (expected.kind, expected.pin):
                row.status = "Differs"
                row.reason += " The project package record differs from the supplied after snapshot."
            else:
                row.reason += " The package pin matches the after snapshot."
    return checks


def import_path_matches(importer: Check, provider: Check, project: dict) -> bool:
    """A suffix alone cannot distinguish Sub/Config.lean from Config.lean."""
    expected = importer.module.replace(".", "/") + ".lean"
    if provider.path == expected:
        return True
    # Accept the conventional package layout only with a manifest entry
    # and no competing (even unreadable) file in the project root.
    return (bool(provider.package) and expected not in project
            and provider.path == f".lake/packages/{provider.package}/{expected}")


def prioritise(leads: list[Lead], checks: list[Check], project: dict) -> list[Lead]:
    """Preserve the logged links but put conflicting evidence behind other leads."""
    by_line = {c.line: c for c in checks}
    linked = {n for lead in leads for n in lead.imports}
    for check in checks:
        if check.module and check.number and check.status == "Matches" and check.line not in linked:
            leads.append(Lead(check.line, "Import found in source",
                              "Check this module’s location and build output. The log gives no unique upstream cause."))
    for lead in leads:
        results = {by_line[n].status if n in by_line else "Unknown" for n in (lead.line, *lead.imports)}
        if "Differs" in results:
            lead.project_status = "Project differs"
            lead.check = "The project differs from this log. Check the revision and project root before following this lead."
        elif lead.imports:
            if results == {"Matches"} and all(
                    import_path_matches(by_line[child], by_line[parent], project)
                    for child, parent in lead.imports.items()):
                lead.project_status = "Paths and imports match"
            else:
                lead.project_status = "Chain unverified"
                lead.check = ("Confirm which file supplies each imported module in the build's source roots. "
                              "The selected files do not establish this chain.")
    return sorted(leads, key=lambda lead: lead.project_status == "Project differs")
