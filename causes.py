"""Map recognised CI checkouts and trace explicit project imports in memory."""
from collections import deque
from dataclasses import replace
import re
import stat

from diagnostics import BAD_IMPORT, ERROR, diagnostic_text
from project import MAX_FILE, MAX_PATHS, MAX_TOTAL, MODULE, imports, linked, relative

# Only checkout-relative source names are ever passed to the project reader.
RUNNER = re.compile(r"(/home/runner/work/|/Users/runner/work/|[Dd]:/a/)([^/]+)/([^/]+)/(.*)")
REPOSITORY = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}")
MAX_DEPTH = 5
MAX_NODES = 128
MAX_IMPORTS = 64


def source_name(raw):
    text = diagnostic_text(raw)
    if bad := BAD_IMPORT.match(text):
        return bad[1]
    if loc := ERROR.match(text):
        return loc[1].rsplit(":", 2)[0]
    return ""


def checkout(log, repo=None):
    """Return a separate analysis view. Preserve the saved log, groups and occurrence numbers."""
    if repo is not None and (not isinstance(repo, str) or not REPOSITORY.fullmatch(repo)
                             or repo.endswith(".") or ".." in repo):
        raise ValueError("Use a simple checkout name.")
    paths = {n: source_name(raw) for n, raw in log.errors.items()}
    contexts = {i.line: i.context[1][6:].strip() for i in log.notices
                if i.context and i.context[1].startswith("file: ")}
    paths.update(contexts)
    roots = set()
    matches = {}
    for n, raw in paths.items():
        norm = raw.replace("\\", "/")
        match = RUNNER.fullmatch(norm)
        if not match:
            continue
        prefix, name, second, tail = match.groups()
        if name != second or not REPOSITORY.fullmatch(name) or ".." in name or name.endswith("."):
            return log, {"warning": "Unrecognised checkout layout. CI paths were left unchanged."}
        roots.add((prefix, name))
        if (relative(tail) == tail and not any(part.startswith(".") for part in tail.split("/"))
                and not re.search(r"[%\x7f-\x9f\u202a-\u202e\u2066-\u2069]", tail)
                and (raw == norm or (prefix.endswith(":/a/") and "/" not in raw))):
            matches[n] = tail
    if len(roots) > 1:
        return log, {"warning": "Several CI checkouts appear in this log. Use one checkout per log."}
    if not matches:
        return log, {}
    prefix, name = roots.pop()
    info = {"repo": name, "prefix": prefix + name + "/" + name + "/", "lines": []}
    if name != repo:
        info["warning"] = "Select the matching checkout to map CI paths." if not repo else (
            "Checkout name differs. CI paths were left unchanged.")
        return log, info

    errors = dict(log.errors)
    notices = []
    for item in log.notices:
        if item.line in matches and item.line in contexts:
            item = replace(item, context=(item.context[0], "file: " + matches[item.line]))
        notices.append(item)
    for n, path in matches.items():
        if n not in contexts:
            errors[n] = errors[n].replace(paths[n], path, 1)
    info["lines"] = sorted(matches)
    return replace(log, errors=errors, notices=notices), info


def graph(log, data):
    """Follow exact conventional module paths only. An absent selection proves no absence."""
    from isolate import source_plan
    planned = set(source_plan(log))
    starts = {}
    section = 0
    for n, raw in log.errors.items():
        if n in log.section_starts:
            section = n
        path = relative(source_name(raw))
        if path and path != "lakefile.lean" and not path.startswith("."):
            starts.setdefault(path, []).append((section, n))
    edges, requested = {}, {}
    queue = deque((path, 0) for path in list(starts)[:MAX_NODES])
    seen = {p for p, _ in queue}
    limited = len(starts) > MAX_NODES
    remaining = MAX_TOTAL
    while queue:
        path, depth = queue.popleft()
        text = data.get(path)
        if not isinstance(text, str):
            continue
        size = len(text.encode("utf8"))
        if size > min(remaining, MAX_FILE):
            limited = True
            continue
        remaining -= size
        edges[path] = {}
        names, _ = imports(text.removeprefix("\ufeff"))
        if len(names) > MAX_IMPORTS:
            limited = True
        for module, line in list(names.items())[:MAX_IMPORTS]:
            dest = relative(module.replace(".", "/") + ".lean")
            if not dest or dest == path or dest == "lakefile.lean":
                continue
            if dest not in seen:
                if (depth >= MAX_DEPTH or len(seen) >= MAX_NODES or
                        (dest not in planned and len(planned) >= MAX_PATHS)):
                    limited = True
                    continue
                seen.add(dest)
                planned.add(dest)
                requested[dest] = "read"
                queue.append((dest, depth + 1))
            edges[path][dest] = line
    return starts, edges, requested, limited


def routes(start, edges, first_import=None):
    """One shortest observed route per destination, never looping back through a cycle."""
    paths = {start: []}
    queue = deque([start])
    while queue:
        path = queue.popleft()
        if len(paths[path]) >= MAX_DEPTH:
            continue
        for dest, line in edges.get(path, {}).items():
            if dest in paths or dest not in edges:
                continue
            if path == start and first_import and dest != first_import:
                continue
            paths[dest] = paths[path] + [{"file": path, "line": line, "imports": dest}]
            queue.append(dest)
    del paths[start]
    return paths


def expand_project(root, log, project):
    """Extend an already checked CLI selection with reachable regular Lean files only."""
    from isolate import source_plan
    if log.partial:
        return
    remaining = MAX_TOTAL - sum(len(v.encode("utf8")) for v in project.values() if isinstance(v, str))
    visited = set()
    for depth in range(MAX_DEPTH + 1):
        plan = graph(log, project)[2] if depth else source_plan(log)
        added = False
        for name, mode in plan.items():
            if (mode != "read" or name in visited or project.get(name) not in (None, True)
                    or not name or relative(name) != name or name.startswith(".")):
                continue
            visited.add(name)
            path = root
            try:
                for part in name.split("/"):
                    path = path / part
                    info = path.lstat()
                    if linked(info):
                        raise ValueError
                if not stat.S_ISREG(info.st_mode) or info.st_size > min(remaining, MAX_FILE):
                    raise ValueError
                with path.open("rb") as f:
                    raw = f.read(min(remaining, MAX_FILE)+1)
                if len(raw) > min(remaining, MAX_FILE):
                    raise ValueError
                remaining -= len(raw)
                project[name] = raw.decode("utf-8-sig")
                added = True
            except FileNotFoundError:
                continue
            except (ValueError, OSError):
                project[name] = None
        if depth and not added:
            break


def explain(log, data, prediction):
    """Compare direct failures with downstream symptoms and shared imported modules."""
    ranked = prediction["ranked"]
    if not ranked:
        return
    starts, edges, _, limited = graph(log, data)
    sections = {n: section for path in edges for section, n in starts.get(path, [])}
    paths = {path: routes(path, edges) for path in edges if path in starts}
    roots = [s for s in ranked if s["kind"] == "source" and s["file"] in paths]
    # A competing error can fall outside the three displayed files. Do not give
    # the visible candidate a unique link just because the other one is hidden.
    direct_errors = {}
    for p, occurrences in starts.items():
        for section, n in occurrences:
            message = diagnostic_text(log.errors[n])
            if ERROR.match(message) and not BAD_IMPORT.match(message):
                direct_errors.setdefault(section, set()).add(p)
    links, checked = [], 0
    for importer in paths:
        for section, n in starts[importer]:
            bad = BAD_IMPORT.match(diagnostic_text(log.errors[n]))
            if not bad or not re.fullmatch(MODULE, bad[2]):
                continue
            checked += 1
            if checked > MAX_NODES:
                limited = True
                break
            via = bad[2].replace(".", "/") + ".lean"
            route = routes(importer, edges, via)
            if len(direct_errors.get(section, set()).intersection(route)) != 1:
                continue
            candidates = [s for s in roots if s["file"] in route and
                          sections.get(s["log_line"]) == section and importer not in paths[s["file"]]]
            if len(candidates) == 1:
                site = candidates[0]
                links.append({"root": site["log_line"], "symptom": n, "steps": route[site["file"]]})
            if len(links) >= 24:
                limited = True
                break
        if len(links) >= 24 or checked > MAX_NODES:
            break

    shared = []
    # A shared dependency can build successfully yet affect several proofs.
    for dest in edges:
        if dest in starts:
            continue
        groups = {}
        for site in roots:
            p, n = site["file"], site["log_line"]
            if dest in paths[p]:
                groups.setdefault(sections[n], []).append({"log": n, "steps": paths[p][dest]})
        for branches in groups.values():
            if len(branches) > 1:
                shared.append({"file": dest, "branches": branches})
    shared.sort(key=lambda h: (-len(h["branches"]), sum(len(b["steps"]) for b in h["branches"]), h["file"]))
    supported = {link["root"] for link in links}
    # Keep explicit missing-module leads ahead of ordinary source errors.
    direct = [i for i, s in enumerate(ranked) if s["kind"] == "source"]
    ordered = sorted((ranked[i] for i in direct), key=lambda s: s["log_line"] not in supported)
    for i, site in zip(direct, ordered):
        ranked[i] = site
    prediction["trace"] = {"links": links, "shared": shared[:3], "files": len(edges),
                           "limited": limited or len(shared) > 3}
