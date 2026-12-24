"""Connect Lake diagnostics to exact imports and optional, validated manifests."""
import re

from lean_evidence import ROOTS
from diagnostics import BAD_IMPORT, ERROR, diagnostic_text
from project import MANIFEST, MAX_FILE, MODULE, imports, relative
from snapshots import parse_manifest

PREFIX = re.compile(rf"(?i:unknown module prefix) ['`]({MODULE})['`]")
OBJECT = re.compile(rf"of module ({MODULE}) does not exist\.?$")
LIMIT = 12


def manifest(data):
    text = (data or {}).get(MANIFEST)
    if not isinstance(text,str) or len(text)>MAX_FILE:
        return None
    try:
        return parse_manifest(text)
    except (ValueError,RecursionError):
        return None


def package_loss(module, old, current):
    if old is None or current is None:
        return None
    root = module.split(".")[0]
    matches = [p for p in old if ROOTS.get(p,p).casefold()==root.casefold()]
    if len(matches)!=1 or any(ROOTS.get(p,p).casefold()==root.casefold() for p in current):
        return None
    name = matches[0]
    pkg = old[name]
    return {"name":name, "inherited":pkg.inherited,
            "revision":pkg.pin if pkg.kind=="git" and re.fullmatch("[a-f0-9]{40}",pkg.pin) else ""}


def module_findings(log, data, prior=None, pair=None):
    """No access to the filesystem. Absence from a folder selection is inconclusive."""
    if log.partial:
        return []
    current, old = manifest(data), manifest(prior)
    if pair:
        # Do not mix a stale selected checkout with unrelated snapshot pins.
        if ((MANIFEST in data and current!=pair[1].packages) or
                (prior and MANIFEST in prior and old!=pair[0].packages)):
            old = current = None
        else:
            old,current = (s.packages for s in pair)
    cache, results, seen = {}, [], set()
    for n, raw in log.errors.items():
        if len(results)>=LIMIT:
            break
        text = diagnostic_text(raw)
        loc, bad = ERROR.match(text), BAD_IMPORT.match(text)
        if bad:
            file, module, prefix = relative(bad[1]),bad[2],False
        elif loc:
            file = relative(loc[1].rsplit(":",2)[0])
            if m := PREFIX.match(loc[2]):
                module, prefix = m[1],True
            elif n in log.wrapped_objects:
                module, prefix = log.wrapped_objects[n],False
            elif n in log.object_files and (m := OBJECT.search(loc[2])):
                module, prefix = m[1],False
            else:
                continue
        else:
            continue
        if (not file or not isinstance(data.get(file),str) or len(data[file])>MAX_FILE
                or not re.fullmatch(MODULE,module)):
            continue
        if file not in cache:
            cache[file] = imports(data[file].removeprefix("\ufeff"))[0]
        for name, line in cache[file].items():
            if len(results)>=LIMIT:
                break
            if name!=module and not (prefix and name.startswith(module+".")):
                continue
            path = relative(name.replace(".","/")+".lean")
            if not path or (file,name) in seen:
                continue
            seen.add((file,name))
            def presence(selection):
                return isinstance((selection or {}).get(path),str) or (selection or {}).get(path) is True
            results.append(dict(log=n,file=file,line=line,module=name,path=path,
                                diagnostic="Unknown prefix" if prefix else "Bad import" if bad else "Missing object",
                                previousSource=presence(prior),currentSource=presence(data),
                                package=package_loss(name,old,current)))
    return results


def module_report(items, quote):
    if not items:
        return []
    rows=["## Import evidence",""]
    for item in items:
        rows.append(f"- Log {item['log']} · {item['diagnostic']} · {quote(item['module'])} "
                    f"in {quote(item['file'])} line {item['line']}")
        if item["currentSource"]:
            rows.append(f"  - Current source present at {quote(item['path'])}. Check its own build.")
        elif item["previousSource"]:
            rows.append(f"  - Earlier source at {quote(item['path'])}. Current selection has no readable copy.")
        if pkg:=item["package"]:
            rev = " · "+quote(pkg["revision"]) if pkg["revision"] else ""
            rows.append(f"  - Removed manifest entry · {quote(pkg['name'])}{rev}. "
                        "The module prefix suggests a link. Confirm which package supplied it.")
    rows.extend(["An import can fail because another module failed earlier. No compiler was run here.",""])
    return rows
