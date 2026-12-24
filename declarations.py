"""Conservative declaration spans and explicit source references. No Lean execution."""
from collections import defaultdict, deque
from dataclasses import dataclass
import re

from causes import graph, routes
from project import MODULE, relative

HEADER = re.compile(rf"(?:@\[[^\]]+\]\s+)*(?:(?:noncomputable|protected|private|partial|unsafe)\s+)*"
                    rf"(?:(def|abbrev|lemma|theorem|opaque)\s+({MODULE})(?=\s|:|\(|\{{|\[|$)|(example)\b)")
TOKEN = re.compile(rf"(?<![\w'.]){MODULE}(?![\w'.])")
SCOPE = re.compile(rf"(namespace|section|end)(?:\s+({MODULE}))?\s*")
KINDS = {"theorem","lemma","example"}
MAX_DECLS = 4096
MAX_STEPS = 8


@dataclass(frozen=True)
class Declaration:
    file: str
    name: str
    kind: str
    namespace: str
    start: int
    end: int
    code: str

    def site(self):
        return dict(file=self.file, name=self.name, kind=self.kind, line=self.start)

    def header_end(self):
        # Only compare the explicit conventional type, including its binder names.
        depth = 0
        for i, c in enumerate(self.code):
            if c in "({[⦃":
                depth += 1
            elif c in ")}]⦄":
                depth -= 1
            elif not depth and self.code.startswith(":=", i):
                return i
            if depth < 0:
                break
        return None

    def signature(self):
        end = self.header_end()
        return self.code[:end].strip() if end is not None else None


def clean(text):
    """Mask comments and literals without changing line or character offsets."""
    out = list(text)
    depth = 0
    string = False
    i = 0
    while i < len(text):
        if text[i] == "\n":
            i += 1
            continue
        length = 1
        if string:
            if text[i] == "\\":
                length = 2
            elif text[i] == '"':
                string = False
        elif text.startswith("/-", i):
            depth += 1
            length = 2
        elif depth:
            if text.startswith("-/", i):
                depth -= 1
                length = 2
        elif text.startswith("--", i):
            end = text.find("\n", i)
            length = (len(text) if end < 0 else end) - i
        elif text[i] == '"':
            string = True
        elif text[i] == "'" and (i == 0 or not text[i-1].isalnum()):
            char = re.match(r"'(?:\\.|[^'\n])'", text[i:i+5])
            if char:
                length = len(char[0])
            else:
                i += 1
                continue
        else:
            i += 1
            continue
        for j in range(i, min(len(text), i+length)):
            if text[j] != "\n":
                out[j] = " "
        i += length
    return "" if depth or string else "".join(out)


def scan(path, source):
    """Recognise top-level conventional commands. Unrecognised commands close a span."""
    lines = clean(source.removeprefix("\ufeff")).split("\n")
    starts, scopes = [], []
    namespace = ""
    for i, line in enumerate(lines, 1):
        if not line.strip() or line[0].isspace() or line.startswith(("|",":=")):
            continue
        starts.append((i, None))
        if scope := SCOPE.fullmatch(line):
            command, name = scope.groups()
            if command == "end":
                if not scopes:
                    return []
                namespace = scopes.pop()
            else:
                scopes.append(namespace)
                if command == "namespace" and name:
                    namespace = ".".join(filter(None, (namespace, name)))
            continue
        if match := HEADER.match(line):
            kind, name, example = match.groups()
            if example:
                kind, name = "example", f"example@{i}"
            if name.startswith("_root_."):
                name = name[7:]
            elif namespace:
                name = namespace+"."+name
            starts[-1] = (i, (name, kind, namespace))
    starts.append((len(lines)+1, None))
    result = []
    for (start, info), (stop, _) in zip(starts, starts[1:]):
        if not info:
            continue
        while stop > start+1 and not lines[stop-2].strip():
            stop -= 1
        result.append(Declaration(path, *info, start, stop-1, "\n".join(lines[start-1:stop-1])))
    return result


def index(sources):
    """An empty index is valid. None means the entire index was discarded."""
    by_name = defaultdict(list)
    by_file = {}
    count = 0
    for path, text in sources.items():
        ds = scan(path, text)
        count += len(ds)
        if count > MAX_DECLS:
            return None
        by_file[path] = ds
        for d in ds:
            by_name[d.name].append(d)
    return by_file, by_name


class DeclarationTree:
    """One bounded index per snapshot, shared by tracing and missing-name checks."""
    def __init__(self, log, data):
        _, self.edges, _, self.limited = graph(log, data)
        result = index({p: data[p] for p in self.edges})
        self.overflow = result is None
        self.files, self.names = result if result is not None else ({}, {})


def bound_names(code):
    """Distinguish a binder (f : T) from a call (f x) in a proof."""
    bound = set(re.findall(r"\b(?:let|have|fun|intro|obtain|suffices)\s+([\w']+)", code))
    for group in re.findall(r"[(\[{⦃]([\w'\s]+):(?!=)", code):
        bound.update(group.split())
    return bound


def references(decl, by_name, visible):
    """Only exact spellings in this namespace, enclosing namespaces or at the root."""
    code = decl.code
    match = HEADER.match(code)
    scope = decl.namespace.split(".") if decl.namespace else []
    bound = bound_names(code)
    seen = set()
    for token in TOKEN.finditer(code, match.end()):
        word = token[0]
        if word in seen or len(word)>512:
            continue
        seen.add(word)
        if len(seen)>512:
            break
        if word.partition(".")[0] in bound:
            continue
        prefixes = [".".join(scope[:i]) for i in range(len(scope),-1,-1)]
        names = [p+"."+word if p else word for p in prefixes]
        options = [x for name in names for x in by_name.get(name, ())
                   if (x.file == decl.file and x.start < decl.start) or x.file in visible]
        if not options and word.endswith((".mp", ".mpr", ".symm")):
            options = [x for name in names for x in by_name.get(name.rpartition(".")[0], ())
                       if (x.file == decl.file and x.start < decl.start) or x.file in visible]
        if len(options) == 1:
            yield options[0]


def matching_declarations(current, earlier, prior):
    """Include matching paths outside the earlier imports without adding names to scope."""
    count = sum(map(len, earlier.files.values()))
    previous = {}
    for p in current.files:
        if not isinstance(prior.get(p), str):
            continue
        ds = earlier.files.get(p)
        if ds is None:
            ds = scan(p, prior[p])
            count += len(ds)
            if count > MAX_DECLS:
                return None
        for d in ds:
            previous.setdefault((p,d.name),[]).append(d)
    return previous


def analyse_declarations(log, data, prediction, prior=None):
    """Attach bounded shortest paths and return the indexes for name comparison."""
    if not prediction["ranked"]:
        return
    current = DeclarationTree(log, data)
    earlier = DeclarationTree(log, prior) if prior is not None else None
    previous = {}
    if earlier and not earlier.overflow and not current.overflow:
        previous = matching_declarations(current, earlier, prior)
    if current.overflow or (earlier and earlier.overflow) or previous is None:
        if current.overflow:
            side = "current and earlier folders exceed" if earlier and earlier.overflow else "current folder exceeds"
            skipped = ("Declaration tracing and name comparisons were skipped." if earlier
                       else "Declaration tracing was skipped.")
        else:
            side = "earlier folder exceeds"
            skipped = "Declaration and name comparisons were skipped."
        prediction["declarationWarning"] = (
            f"The {side} the limit of {MAX_DECLS:,} declarations. {skipped} Check the relevant source files directly.")
        prior, previous = None, {}
    if not current.files:
        return
    edges, limited = current.edges, current.limited
    files, names = current.files, current.names

    visible, downstream, records = {}, {}, []
    for site in prediction["ranked"]:
        owner = next((d for d in files.get(site["file"],[]) if d.start <= site["line"] <= d.end),None)
        if not owner or site["kind"]!="source":
            continue
        paths = {owner:[owner]}
        todo = deque([owner])
        while todo:
            d = todo.popleft()
            if len(paths[d]) > MAX_STEPS or len(paths) >= 64:
                limited = True
                break
            if d.file not in visible:
                visible[d.file] = routes(d.file,edges)
            for ref in references(d,names,visible[d.file]):
                if ref not in paths:
                    paths[ref] = paths[d]+[ref]
                    todo.append(ref)
                    if len(paths) >= 64:
                        break
        for dep, chain in paths.items():
            item = downstream.setdefault(dep, [])
            item.append({"log":site["log_line"],"chain":[node.name for node in chain]})
        records.append(dict(owner.site(),log=site["log_line"]))
    leads = []
    for dep, paths in downstream.items():
        change = ""
        prev = previous.get((dep.file,dep.name),[])
        if prior is not None and len(prev)==1 and dep.kind!="example" and len(names[dep.name])==1:
            old = prev[0]
            old_lines = prior[dep.file].split("\n")[old.start-1:old.end]
            new_lines = data[dep.file].split("\n")[dep.start-1:dep.end]
            if old_lines != new_lines:
                change = ("signature or form" if not dep.signature() or old.signature()!=dep.signature()
                          else "proof" if dep.kind in KINDS else "body")
        if change or any(len(p["chain"])>1 for p in paths):
            leads.append(dict(dep.site(),paths=paths,change=change))
    leads.sort(key=lambda x:(not x["change"],-len(x["paths"]),len(x["paths"][0]["chain"]),x["name"]))
    prediction["declarations"] = {"owners":records,"dependencies":leads[:12],
                                  "limited":limited or len(leads)>12,"compared":prior is not None}
    return (earlier if prior is not None else None), current


def proof_dependencies(owner, line):
    """Walk backwards from a failed step through simple local bindings only."""
    if line-owner.start >= 256 or len(owner.code) > 65536:
        return {}
    steps = owner.code.split("\n")[:line-owner.start+1]
    if not steps or not steps[-1].strip():
        return {}
    needed = {t[0].partition(".")[0] for t in TOKEN.finditer(steps[-1])}
    used = {line: steps[-1]}
    for index in range(len(steps)-2, -1, -1):
        step = steps[index]
        binding = re.match(r"\s*(?:have|let|suffices)\s+([\w']+)\b", step)
        if binding and binding[1] in needed:
            needed.remove(binding[1])
            used[owner.start+index] = step
            needed.update(t[0].partition(".")[0] for t in TOKEN.finditer(step[binding.end():]))
    return used


def induction_source(owner, steps, term):
    """An applied branch hypothesis is a value. Check the generating induction."""
    if not re.fullmatch(r"[\w']+",term) or not re.search(
            rf"(?<![\w'.]){re.escape(term)}\s+\S", next(iter(steps.values()))):
        return
    body = owner.code.split("\n")[:max(steps)-owner.start]
    inductions = [i for i,s in enumerate(body) if re.match(r"\s*induction\s+",s)]
    if len(inductions) != 1:
        return
    start = inductions[0]
    branches = [s for s in body[start+1:] if s.lstrip().startswith("|")]
    if not branches or "=>" not in branches[-1] or branches[-1].split("=>")[0].split()[-1:] != [term]:
        return
    if any(re.search(rf"\b(?:have|let|intro)\s+{re.escape(term)}\b",s) for s in body[start+1:]):
        return
    return owner.start+start


def changed_step(owner, earlier, line, steps, message):
    """Require one changed, relevant step before an otherwise unchanged failure."""
    if not owner.signature() or earlier.signature() != owner.signature():
        return
    before, after = earlier.code.split("\n"), owner.code.split("\n")
    if len(before) != len(after):
        return
    diffs = [i for i,(a,b) in enumerate(zip(before,after)) if a.split()!=b.split()]
    if len(diffs)!=1:
        return
    index = diffs[0]
    number = owner.start+index
    if number >= line or index < owner.signature().count("\n"):
        return
    step = after[index].strip()
    # A solver uses the local context implicitly. Do not follow a change
    # buried in another branch, or a step after the reported failure.
    intervening = after[index+1:line-owner.start+1]
    if step.startswith("induction ") and message.startswith("function expected"):
        return number
    if any(s.lstrip().startswith(("|","·","case ")) for s in intervening):
        return
    if number in steps:
        return number
    if re.match(r"(?:induction|cases|rw|simp|simp_all|apply|refine|unfold|generalize|revert|intro)\b",step):
        return number
    if message.startswith(("omega ", "linarith ", "grind ", "unsolved goals")) and re.match(r"have\s+",step):
        return number


def changes(before, after):
    """Split a reference into complete named commands only, rejecting any uncovered change."""
    units = {}
    for path in sorted(before.keys() | after.keys()):
        if before.get(path) == after.get(path):
            continue
        if (relative(path)!=path or path=="lakefile.lean" or path not in before or path not in after
                or "." in path[:-5] or not re.fullmatch(MODULE,path[:-5].replace("/","."))):
            raise ValueError("Expected modifications to existing Lean modules only.")
        old, new = before[path], after[path]
        a, b = (scan(path, raw.decode("utf8")) for raw in (old,new))
        if [(d.name,d.kind) for d in a] != [(d.name,d.kind) for d in b]:
            raise ValueError("Declaration names, order or kinds differ.")
        for d, other in zip(a,b):
            left, right = (b"\n".join(raw.split(b"\n")[node.start-1:node.end])
                           for raw,node in ((old,d),(new,other)))
            if left == right:
                continue
            if (d.kind=="example" or not d.signature() or d.signature()!=other.signature()
                    or left.decode("utf8")[:d.header_end()] != right.decode("utf8")[:other.header_end()]
                    or d.name in units or sum(x.name==d.name for x in a)!=1):
                raise ValueError("Only uniquely named declarations with unchanged explicit headers are supported.")
            units[d.name]=(d,right)
    if not 1<=len(units)<=3 or substitute(before,units,units)!=after:
        raise ValueError("Expected one to three complete declaration changes and identical surrounding text.")
    return units


def substitute(before, units, selected):
    files = before.copy()
    for name in sorted(selected,key=lambda name:units[name][0].start,reverse=True):
        d, new = units[name]
        lines = files[d.file].split(b"\n")
        lines[d.start-1:d.end] = [new]
        files[d.file] = b"\n".join(lines)
    return files
