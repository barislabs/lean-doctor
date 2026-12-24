"""Compare explicit missing names in two bounded local import trees, without running Lean."""
import re

from causes import routes
from declarations import (HEADER, KINDS, SCOPE, TOKEN, Declaration, DeclarationTree, analyse_declarations,
                          bound_names, changed_step, clean, induction_source, proof_dependencies, scan)
from diagnostics import ERROR, diagnostic_text
from project import MODULE, imports, relative

UNKNOWN = re.compile(rf"(?i:unknown (?:identifier|constant))\s+([`'])({MODULE})\1(?:[.\s]|$)")
MAX_ERRORS = 32
MAX_FINDINGS = 8
CACHE_BYTES = 4 * 1024 * 1024  # Additional text per snapshot, at most four bytes per character.
OPEN = re.compile(rf"open\s+({MODULE})(?:\s+\(([\w'\s]+)\))?\s*$")


def original_text(d, lines):
    return "\n".join(lines[d.start-1:d.end])


def check_headers(info, current, prior):
    # Phase 13 masks strings for tokenisation. Equal-length literals can
    # differ in the statement even if the masked signatures are identical.
    cache = {}
    for dep in info["dependencies"]:
        if dep["change"] not in ("proof","body"):
            continue
        path = dep["file"]
        headers = []
        for side, data in enumerate((current, prior)):
            if (side,path) not in cache:
                text = data[path].removeprefix("\ufeff")
                lines = text.split("\n")
                cache[side,path] = {
                    d.name:original_text(d,lines)[:d.header_end()] for d in scan(path,text)
                    if d.header_end() is not None
                }
            headers.append(cache[side,path].get(dep["name"]))
        if None in headers or headers[0] != headers[1]:
            dep["change"] = "signature or form"


def missing(log):
    for n, raw in log.errors.items():
        loc = ERROR.match(diagnostic_text(raw))
        if not loc or not (m := UNKNOWN.match(loc[2])):
            continue
        path, line, _ = loc[1].rsplit(":",2)
        path = relative(path)
        if path and len(line) <= 9 and len(m[2]) <= 256:
            yield n, path, int(line), m[2]


class Selection:
    def __init__(self, tree, data):
        self.edges, self.files, self.names = tree.edges, tree.files, tree.names
        files = {p:data[p].removeprefix("\ufeff") for p in self.edges}
        self.lines = {p:s.split("\n") for p,s in files.items()}
        self.text = files
        self.paths = {}
        # Keys come only from this snapshot's bounded file and declaration indexes.
        # Never keep source text across requests or share it between revisions.
        self._masked, self._shapes = {}, {}
        self._remaining = CACHE_BYTES

    def masked(self, path):
        if path in self._masked:
            return self._masked[path]
        value = clean(self.text[path])
        size = 4 * len(value)
        if size <= self._remaining:
            self._remaining -= size
            self._masked[path] = value
        return value

    def visible(self, path):
        if path not in self.paths:
            self.paths[path] = {path:[], **routes(path,self.edges)}
        return self.paths[path]

    def shape(self, d):
        if d in self._shapes:
            return self._shapes[d]
        # Require unchanged raw command bytes apart from the declared name
        # for ordinary renames. Do not match just on a common type.
        match = HEADER.match(d.code)
        if not match or not match[2] or d.header_end() is None:
            self._shapes[d] = None
            return None
        text = original_text(d,self.lines[d.file])
        value = text[:match.start(2)], text[match.end(2):]
        size = 4 * len(text)
        if size <= self._remaining:
            self._remaining -= size
            self._shapes[d] = value
        return value


def public(d):
    return d.kind != "example" and not re.search(r"\bprivate\b",HEADER.match(d.code)[0])


def spellings(lines, line, name):
    """Resolve only simple active scopes. Do not guess from a suffix alone."""
    scopes, opened, namespace = [], [], ""
    for s in lines[:line-1]:
        s = s.strip()
        if scope := SCOPE.fullmatch(s):
            command, label = scope.groups()
            if command == "end":
                if not scopes:
                    return None
                previous, count, old_label = scopes.pop()
                if label and label != old_label:
                    return None
                namespace = previous
                del opened[count:]
            else:
                if len(scopes) >= 32 or (command == "namespace" and not label):
                    return None
                scopes.append((namespace, len(opened), label))
                if command == "namespace":
                    namespace = ".".join(filter(None, (namespace, label)))
                    if len(namespace) > 256:
                        return None
            continue
        if s.startswith(("namespace ", "section ", "end ")):
            return None
        match = OPEN.fullmatch(s)
        if match and (not match[2] or name in match[2].split()):
            opened.append(match[1]+"."+name)
    names = {name, *opened}
    prefix = namespace
    while prefix:
        names.add(prefix+"."+name)
        prefix = prefix.rpartition(".")[0]
    return namespace, names


def compare_name(before, now, source, line, name):
    if source not in before.files or source not in now.files:
        return
    lines = now.lines[source]
    if not 0 < line <= len(lines):
        return
    # Require the use itself in both versions. A new typo has no historical
    # resolution. Never infer a spelling change from edit distance alone.
    use = lines[line-1].strip()
    token = rf"(?<![\w'.]){re.escape(name)}(?![\w'.])"
    # String interpolation can contain a real use hidden by literal masking.
    literal_use = re.search(r's!"[^"\n]*\{\s*'+re.escape(name)+r'\s*\}',use.split("--")[0])
    earlier = [i for i,s in enumerate(before.lines[source],1) if s.strip()==use]
    if len(earlier) != 1:
        return
    previous = before.masked(source).split("\n")
    current_text = now.masked(source).split("\n")
    for text, number in ((previous, earlier[0]), (current_text, line)):
        if number > len(text):
            return
        masked_use = text[number-1]
        if not re.search(token, masked_use) and not (literal_use and "s!" in masked_use):
            return
    visible = before.visible(source)
    current = now.visible(source)
    previous_scope = spellings(previous, earlier[0], name)
    current_scope = spellings(current_text, line, name)
    if not previous_scope or not current_scope or previous_scope[0] != current_scope[0]:
        return
    names = previous_scope[1]
    matches = [d for key in names for d in before.names.get(key,[]) if d.file in visible]
    if len(matches)!=1 or not public(matches[0]):
        return
    old = matches[0]
    if old.file == source and old.start >= earlier[0]:
        return
    names.update(current_scope[1])
    name = old.name
    old_shape = before.shape(old)
    present = [d for key in names for d in now.names.get(key,[]) if d.file in current]
    if present:
        d = present[0]
        if (len(present)==1 and d.name==name and d.file!=old.file and public(d)
                and old_shape and now.shape(d)==old_shape):
            return dict(old=old.site(), consumer=source, line=line, new=d.site(), lost=None,
                        kind="File changed, name still present")
        return
    old_ns, _, old_leaf = name.rpartition(".")
    candidates = []
    for new_name, decls in now.names.items():
        if new_name in before.names:
            continue
        if len(decls)!=1:
            if new_name.split(".")[-1].casefold()==old_leaf.casefold():
                return
            continue
        d = decls[0]
        if d.file not in current or d.kind != old.kind or not public(d):
            continue
        ns, _, leaf = d.name.rpartition(".")
        if ns == old_ns and leaf.casefold() == old_leaf.casefold():
            kind = "Possible case change"
        elif old_shape and old_shape == now.shape(d):
            kind = "Possible rename" if old.file==d.file and ns==old_ns else "Possible relocation"
        else:
            continue
        candidates.append((kind,d))

    result = dict(old=old.site(), consumer=source, line=line, new=None, lost=None)
    for step in visible[old.file]:
        p = step["file"]
        if (old.file not in current and p in current and step["imports"] not in now.edges[p]
                and imports(now.text[p])[1]):
            result["lost"] = step
            break
    if old.file not in current and not result["lost"]:
        return  # missing, unreadable or unselected source
    if len(candidates)>1:
        return
    if candidates:
        result["kind"], replacement = candidates[0]
        if result["kind"] != "Possible case change" and any(
            other != old and other.file in visible and other.kind == old.kind and before.shape(other)==old_shape
            for decls in before.names.values() for other in decls
        ):
            return
        result["new"] = replacement.site()
    elif result["lost"]:
        result["kind"] = "Import removed"
    else:
        # Avoid diagnosing a deletion when the parser lost the command.
        text = now.text[old.file]
        masked = now.masked(old.file)
        if (text and not masked) or re.search(rf"(?<![\w']){re.escape(old_leaf)}(?![\w'])",masked):
            return
        result["kind"] = "Name removed from module"
    return result


def name_evidence(log, project, prior, *, trees=None):
    if log.partial or not prior:
        return []
    before = now = None
    found, seen = [], set()
    for i,(n,source,line,name) in enumerate(missing(log)):
        if i >= MAX_ERRORS or len(found)>=MAX_FINDINGS:
            break
        if (source,name) in seen:
            continue
        if before is None:
            earlier, current = trees or (DeclarationTree(log, prior), DeclarationTree(log, project))
            if earlier.limited or current.limited or not earlier.files or not current.files:
                return []
            before, now = Selection(earlier, prior), Selection(current, project)
        if item := compare_name(before,now,source,line,name):
            found.append(dict(item,log=n))
            seen.add((source,name))
    return found


def signature_change(old, new):
    """Compare explicit written statements. Never claim semantic incompatibility."""
    a, b = old.signature(), new.signature()
    if not a or not b or a.split() == b.split() or old.kind != new.kind:
        return
    # Attributes, visibility and command modifiers are not theorem statements.
    left = a[HEADER.match(a).end():].strip()
    right = b[HEADER.match(b).end():].strip()
    if left.split() == right.split():
        return
    reason = "The written theorem statement changed. Compare its arguments, assumptions and conclusion at this call."
    if left.count("↔") == right.count("↔") == 1:
        def sides(text):
            return [s.strip().split() for s in text.rsplit(":",1)[-1].split("↔")]
        if sides(left) == sides(right)[::-1] and len(sides(left)) == 2:
            reason = "The two sides of the equivalence switched. Check which direction the proof uses."
    old_lines, new_lines = a.splitlines(), b.splitlines()
    i = next((i for i,(x,y) in enumerate(zip(old_lines,new_lines)) if x.split()!=y.split()),
             min(len(old_lines),len(new_lines))-1)
    return dict(file=new.file, line=new.start+i, name=new.name, kind="Changed theorem statement",
                check=reason, previous=old.start+i)


def result_type(decl):
    """Split a conventional definition at the explicit outer result colon."""
    header = decl.signature()
    if not header or len(header) > 4096:
        return
    depth = 0
    for i, char in enumerate(header):
        if char in "({[⦃":
            depth += 1
        elif char in ")}]⦄":
            depth -= 1
        elif char == ":" and not depth:
            value = header[i+1:].strip()
            if value and len(value) <= 256:
                pos = header.index(value,i+1)
                return header[:i].split(), value, decl.start + header.count("\n",0,pos)
            return


def return_change(old, new):
    if old.kind != new.kind or new.kind not in ("def","abbrev"):
        return
    a, b = result_type(old), result_type(new)
    if not a or not b or a[0] != b[0] or a[1].split() == b[1].split():
        return
    # A multi-line type may change below its first line. Point at the
    # first differing token, even when the caller and provider moved.
    def first_difference(text, other):
        words = other.split()
        for i, token in enumerate(re.finditer(r"\S+",text)):
            if i >= len(words) or token[0] != words[i]:
                return text.count("\n",0,token.start())
        return text.count("\n")
    return dict(file=new.file, line=b[2]+first_difference(b[1],a[1]), name=new.name,
                previous=a[2]+first_difference(a[1],b[1]), kind="Changed return type",
                old_type=" ".join(a[1].split()), new_type=" ".join(b[1].split()),
                check="Check the result expected by the caller. If the new type is intentional, adapt the caller and rebuild.")


def namespace_origin(path, line, message, data, prior):
    """Credit a changed opening only when the old pair and unchanged closing agree."""
    match = re.match(r"Invalid name after `end`:\s*(?:Expected `([^`]+)`, but found )?`([^`]+)`",message)
    if not match or not isinstance(prior.get(path),str):
        return
    def commands(text):
        rows = []
        if len(text) > 262144:
            return []
        for n,s in enumerate(clean(text.removeprefix("\ufeff")).split("\n"),1):
            if scope := SCOPE.fullmatch(s.strip()):
                rows.append((*scope.groups(),n))
            elif re.match(r"\s*(?:namespace|section|end|noncomputable section)\b",s):
                return []
        return rows
    a,b = commands(prior[path]), commands(data[path])
    if not a or len(a)!=len(b):
        return
    stack = []
    changes = []
    for old,new in zip(a,b):
        cmd,label,number = new
        if cmd != old[0]:
            return
        if old[1]!=label:
            changes.append(number)
        if cmd != "end":
            if len(stack)>=32:
                return
            stack.append((old,new))
            continue
        if not stack:
            return
        before,now = stack.pop()
        if old[1] and old[1]!=before[1]:
            return
        if number == line:
            if (label==match[2]==old[1] and now[0]=="namespace" and now[1]
                    and match[1] in (None,now[1]) and now[1]!=label and changes==[now[2]]):
                return dict(file=path,line=now[2],previous=before[2],name=now[1],
                            kind="Changed namespace opening",closing=label,
                            check="The closing name still matches the earlier opening. If the rename was intended, align the end command and check qualified uses.")
            return
        if label and label != now[1]:
            return


def command_pair(path, line, data, prior):
    """Locate a unique unchanged top-level check, including an indented continuation."""
    def blocks(text):
        if len(text)>262144:
            return
        raw = text.removeprefix("\ufeff").split("\n")
        lines = clean(text.removeprefix("\ufeff")).split("\n")
        for i,s in enumerate(lines):
            if not re.match(r"#(?:guard|eval|check)\b",s):
                continue
            j = i+1
            while j<len(lines) and j-i<256 and (not lines[j].strip() or lines[j][0].isspace()):
                j += 1
            if j-i==256:
                continue
            while j>i+1 and not lines[j-1].strip():
                j -= 1
            yield Declaration(path,s.split()[0],"command","",i+1,j,"\n".join(lines[i:j])), raw[i:j]
    if not isinstance(prior.get(path),str):
        return
    current = list(blocks(data[path]))
    for d,raw in current:
        if d.start<=line<=d.end and sum(other==raw for _,other in current)==1:
            old = [p for p,other in blocks(prior[path]) if other==raw]
            if len(old)==1:
                return d,old[0]


def changed_calls(owner, old_owner, steps, earlier, current, data, prior):
    """Only direct calls in the failed step or a binding used by it can displace the symptom."""
    now = routes(owner.file, current.edges)
    then = routes(owner.file, earlier.edges)
    bound = bound_names(owner.code)
    names = {t[0] for s in steps.values() for t in TOKEN.finditer(s)
             if t[0].partition(".")[0] not in bound and len(t[0]) <= 256}
    if len(names) > 128:
        return []
    # Read scope once per file. Cap the work even for very long generated files.
    consumer = data[owner.file].removeprefix("\ufeff")
    previous = prior[owner.file].removeprefix("\ufeff")
    if max(len(consumer),len(previous)) > 262144:
        return []
    current_lines = clean(consumer).split("\n")
    prior_lines = clean(previous).split("\n")
    if max(owner.start,old_owner.start)*len(names)>65536:
        return []
    candidates = {}
    for word in sorted(names):
        if word.endswith((".mp",".mpr",".symm")) and word not in current.names:
            word = word.rpartition(".")[0]
        scope = spellings(current_lines,owner.start,word)
        if not scope or scope != spellings(prior_lines,old_owner.start,word):
            continue
        keys = scope[1]
        matches = [d for k in keys for d in current.names.get(k,())
                   if d.file in now or (d.file==owner.file and d.start < owner.start)]
        if len(matches)!=1:
            continue
        dep = matches[0]
        if dep.kind not in ("lemma","theorem","def","abbrev") or not public(dep):
            continue
        old = [d for k in keys for d in earlier.names.get(k,())
               if d.file in then or (d.file==owner.file and d.start < old_owner.start)]
        if len(old)!=1 or old[0].name!=dep.name or old[0].file!=dep.file or not public(old[0]):
            continue
        compare = signature_change if dep.kind in KINDS else return_change
        if hint := compare(old[0],dep):
            candidates[dep.name] = hint
    return list(candidates.values())


CONFLICT = re.compile(
    rf"import ({MODULE}) failed, environment already contains '({MODULE})' from ({MODULE})\.?")


# Support the conventional single keyword form only. The compiler supplies
# the full name to look for. Never treat the spelling as macro expansion.
PARSER = re.compile(
    r'(syntax|macro|elab)[ \t]+"([A-Za-z][A-Za-z0-9_]*) *"'
    r'((?:[ \t]+(?:[a-zA-Z]\w*:)?(?:term|ident)){0,4})[ \t]*:[ \t]*'
    r'(tactic|term|command)[ \t]*(=>.*)?')
MAX_PARSERS = 256


def parser_sites(data, files):
    """Index a small, unambiguous subset of unnamed syntax parsers."""
    found = {}
    count = 0
    for path in sorted(files):
        raw = data[path].removeprefix("\ufeff")
        if not any(word in raw for word in ("syntax", "macro", "elab")):
            continue
        masked = clean(raw)
        if not masked:
            return
        namespace, scopes = "", []
        for i,(line,code) in enumerate(zip(raw.split("\n"),masked.split("\n")),1):
            if len(code)>2048 and code.startswith(("namespace","section","syntax","elab","macro")):
                return
            if scope := SCOPE.fullmatch(code):
                command,part = scope.groups()
                if command == "end":
                    if not scopes:
                        return
                    namespace = scopes.pop()
                else:
                    if len(scopes)>=64 or len(namespace)>1024:
                        return
                    scopes.append(namespace)
                    if command == "namespace" and part:
                        namespace += part+"."
            elif code.startswith(("syntax","macro","elab")):
                if not (m := PARSER.fullmatch(line.rstrip("\r"))):
                    continue
                command,word,args,category,body = m.groups()
                if (command=="syntax") != (body is None):
                    continue
                generated = namespace+category+word[0].upper()+word[1:]+"_"*len(args.split())
                count += 1
                if count > MAX_PARSERS:
                    return
                found.setdefault(generated,[]).append(dict(file=path,line=i,keyword=word,command=command))
    return found


def parser_conflict(name, providers, visible, current, data, earlier, prior, root):
    if not re.fullmatch(r"(?:[\w']+\.)*(?:tactic|term|command)[A-Z][A-Za-z0-9_]*",name):
        return
    sites = parser_sites(data,visible)
    if not sites:
        return

    def pair(key):
        hits = sites.get(key,[])
        if (len(hits)==2 and {h["file"] for h in hits}==providers
                and not any(d.file in visible for d in current.names.get(key,()))):
            return hits

    matches = pair(name)
    if not matches:
        return
    result = dict(name=name,sites=matches,generated=True)
    # A second possible collision is source evidence only. Never count it
    # as a compiler diagnostic or select an origin based on import order.
    others = [dict(name=k,sites=hits) for k in sorted(sites) if k!=name and (hits:=pair(k))]
    result["additional"] = others[:3]
    result["remaining"] = len(others)-len(result["additional"])
    if not earlier or earlier.limited or root not in earlier.edges:
        return result
    old_paths = routes(root,earlier.edges)
    if not providers.issubset(old_paths) or any(d.file in old_paths for d in earlier.names.get(name,())):
        return result
    old = parser_sites(prior,old_paths)
    if old is None or len(old.get(name,()))!=1 or old[name][0]["file"] not in providers:
        return result
    added = next(s for s in matches if s["file"]!=old[name][0]["file"])
    before = prior[added["file"]]
    if added["keyword"] in before or name.rsplit(".",1)[-1] in before:
        return result
    result["origin"] = dict(**added,name=name,kind="Generated parser name")
    return result


def import_conflict(log, data, prior, prediction, trees, n):
    """Match both providers in the selected import tree, independent of import order."""
    if (log.partial or n in log.notes or not trees or prediction.get("declarationWarning")
            or prediction.get("declarations",{}).get("limited")):
        return
    loc = ERROR.match(diagnostic_text(log.errors[n]))
    if not loc or len(loc[2])>1024 or not (match := CONFLICT.fullmatch(loc[2])):
        return
    left,name,right = match.groups()
    path,number,_ = loc[1].rsplit(":",2)
    root = relative(path)
    earlier,current = trees
    if not root or current.limited or root not in current.edges or len(number)>9:
        return
    # Lean points to the import block, often its first line.
    if int(number) not in current.edges[root].values():
        return
    providers = {relative(m.replace(".","/")+".lean") for m in (left,right)}
    visible = routes(root,current.edges)
    if len(providers)!=2 or not providers.issubset(visible):
        return
    ds = [d for d in current.names.get(name,()) if d.file in visible and public(d)]
    if not ds:
        return parser_conflict(name, providers, visible, current, data, earlier, prior, root)
    if len(ds)!=2 or {d.file for d in ds}!=providers:
        return
    pair = sorted(ds,key=lambda d:d.file)
    result = dict(name=name,sites=[dict(file=d.file,line=d.start) for d in pair])
    if not earlier or earlier.limited or root not in earlier.edges:
        return result
    old_paths = routes(root,earlier.edges)
    if not providers.issubset(old_paths):
        return result
    old = [d for d in earlier.names.get(name,()) if d.file in old_paths and public(d)]
    if len(old)!=1 or old[0].file not in providers:
        return result
    # A previous definition hidden from the simple scanner, a visibility
    # change or an existing use of the same name is competing evidence.
    added = next(d for d in pair if d.file!=old[0].file)
    before = prior[added.file].removeprefix("\ufeff")
    masked = clean(before)
    leaf = name.rsplit(".",1)[-1]
    if ((before and not masked) or re.search(rf"(?<![\w']){re.escape(leaf)}(?![\w'])",masked)):
        return result
    result["origin"] = dict(file=added.file,line=added.start,name=name,kind="Conflicting declarations")
    return result


TYPE_HEADER = re.compile(rf"(inductive|structure)\s+({MODULE})\s+(?:\S.*? )?where\s*$")
CTOR = re.compile(r"\s*\|\s*([^\W\d]\w*'*)(?=\s|:|$)[^|]*")
FIELD = re.compile(r"\s+([^\W\d]\w*'*)\s*:\s*.+")
MISSING_FIELD = re.compile(r"Fields missing: `([\w']+)`")
MISSING_ELAB = re.compile(rf"(?:elaboration function for|Tactic) [`']({MODULE})[`'] has not been implemented\.?")


def scoped_lines(raw):
    """Yield masked lines with a bounded namespace. Unsupported scopes stop the scan."""
    masked = clean(raw)
    if raw and not masked:
        raise ValueError("incomplete source")
    namespace, scopes = "", []
    for i,code in enumerate(masked.split("\n"),1):
        if not code.strip():
            continue
        if len(code)>4096:
            raise ValueError("long command")
        if scope := SCOPE.fullmatch(code):
            command,part = scope.groups()
            if command=="end":
                if not scopes:
                    raise ValueError("unmatched end")
                namespace,label = scopes.pop()
                if part and part!=label:
                    raise ValueError("mismatched end")
            else:
                if len(scopes)>=64 or len(namespace)>1024:
                    raise ValueError("deep scope")
                scopes.append((namespace,part))
                if command=="namespace" and part:
                    namespace += part+"."
        elif code.lstrip().startswith(("namespace ", "section ", "end ")):
            raise ValueError("unsupported scope")
        yield i,namespace,code


def type_shapes(data, paths, kind, candidates):
    """Keep the header and ordered members of simple explicit types."""
    shapes = {}
    for path in sorted(paths):
        text = data[path].removeprefix("\ufeff")
        if kind not in text:
            continue
        current = None
        raw_lines = text.split("\n")
        for i,ns,code in scoped_lines(text):
            if not code[0].isspace() and not code.startswith("|"):
                current = None
                header = TYPE_HEADER.fullmatch(code)
                if header and header[1]==kind and ns+header[2] in candidates:
                    key = ns+header[2]
                    if key in shapes:
                        return {}
                    current = {}
                    shapes[key] = path, raw_lines[i-1].strip(), current
            elif current is not None:
                if code.lstrip().startswith("deriving "):
                    current = None
                    continue
                member = (CTOR if kind=="inductive" else FIELD).fullmatch(code)
                if not member or member[1] in current or len(current)>=256:
                    return {}
                raw = raw_lines[i-1].strip()
                # Aligned constructor columns often shift together when a
                # longer name is added. Keep literal contents significant.
                current[member[1]] = i, raw if '"' in raw else " ".join(raw.split())
    return shapes


def type_origin(log, n, message, path, line, current, earlier, data, prior):
    """Require agreement between Lean, an unchanged consumer and one added member."""
    if not earlier or path not in earlier.edges:
        return
    owner = next((d for d in current.files.get(path,()) if d.start<=line<=d.end),None)
    if not owner or len(current.names[owner.name])!=1 or len(earlier.names.get(owner.name,()))!=1:
        return
    old = earlier.names[owner.name][0]
    if old.file!=path or old.kind!=owner.kind:
        return
    now = data[path].removeprefix("\ufeff")
    before = prior[path].removeprefix("\ufeff")
    if original_text(owner,now.split("\n"))!=original_text(old,before.split("\n")):
        return
    if field := MISSING_FIELD.fullmatch(message):
        kind,member = "structure",field[1]
        if owner.code.count("{")!=1:
            return
        wanted = None
    else:
        detail = next((o.detail for o in log.groups[message] if o.line==n),"")
        head = re.match(rf"\(*({MODULE})(?=[\s),]|$)",detail)
        if not head or "." not in head[1] or "|" not in owner.code or "\n" in detail:
            return
        wanted,member = head[1].rsplit(".",1)
        kind = "inductive"
    # Consider only type references in the declaration itself. A printed
    # short name must resolve in the caller's actual lexical scope.
    if wanted:
        words = {m[0] for m in TOKEN.finditer(owner.code) if m[0].split(".")[-1]==wanted.split(".")[-1]}
    else:
        words = set(re.findall(rf":\s*({MODULE})\s*:=\s*\{{",owner.code))
    if not words or len(words)>8:
        return
    candidates = set()
    lines,old_lines = clean(now).split("\n"),clean(before).split("\n")
    for word in words:
        resolved = spellings(lines,owner.start,word)
        if not resolved or resolved!=spellings(old_lines,old.start,word) or len(resolved[1])>64:
            return
        candidates.update(resolved[1])
    if wanted:
        candidates = {s for s in candidates if s==wanted or s.endswith("."+wanted)}
    left = type_shapes(prior,{path,*routes(path,earlier.edges)},kind,candidates)
    right = type_shapes(data,{path,*routes(path,current.edges)},kind,candidates)
    if len(left)!=1 or len(right)!=1:
        return
    matches = [key for key in right if member in right[key][2]]
    if len(matches)!=1 or matches[0] not in left:
        return
    key = matches[0]
    file,header,new = right[key]
    prev,old_header,original = left[key]
    if file!=prev or header!=old_header or not original or member in original:
        return
    if [(k,v[1]) for k,v in original.items()]!=[(k,v[1]) for k,v in new.items() if k!=member]:
        return
    if kind=="structure" and ":=" in new[member][1]:
        return
    if file==path and new[member][0]>=owner.start:
        return
    label = "constructor" if kind=="inductive" else "field"
    return dict(file=file,line=new[member][0],name=key+"."+member,kind="Added "+label,
                check=f"Lean names the new {label} in an unchanged declaration. Check how the caller should handle it before changing the type.")


SYNTAX = re.compile(rf'syntax\s+(?:\(name\s*:=\s*({MODULE})\)\s+)?(.+?)\s*:\s*(command|term|tactic)\s*')
ATOM = re.compile(r'" *([a-zA-Z][a-zA-Z0-9_]*) *"|(?:[a-zA-Z]\w*)\*?')
REGISTER = re.compile(rf'(?:@\[|,\s*)(command|term|tactic)_elab\s+({MODULE})(?=\s*[,\]])')


def syntax_record(line, ns):
    """Match literal words and simple argument slots, without executing notation."""
    m = SYNTAX.fullmatch(line)
    if not m:
        return
    declared,body,category = m.groups()
    pieces = []
    rest = body
    while rest and len(pieces)<12:
        token = ATOM.match(rest)
        if not token:
            return
        pieces.append(token[1])
        rest = rest[token.end():].lstrip()
    if rest or not pieces or not pieces[0]:
        return
    generated = category+"".join(word[0].upper()+word[1:] if word else "_" for word in pieces)
    return ns+(declared or generated), category, pieces[0], body


def bindings(data, tree, path, limit):
    syntax, handlers = [], []
    for file in sorted({path,*routes(path,tree.edges)}):
        raw = data[file].removeprefix("\ufeff")
        if "syntax" not in raw and "_elab" not in raw:
            continue
        lines = raw.split("\n")
        for i,ns,code in scoped_lines(raw):
            if file==path and i>=limit:
                break
            if code.startswith("syntax "):
                if record := syntax_record(lines[i-1],ns):
                    name,category,keyword,body = record
                    syntax.append(dict(file=file,line=i,name=name,category=category,keyword=keyword,body=body))
            elif code.startswith("@["):
                for m in REGISTER.finditer(code):
                    handlers.append(dict(file=file,line=i,name=ns+m[2] if "." not in m[2] else m[2],category=m[1]))
            if len(syntax)+len(handlers)>MAX_PARSERS:
                raise ValueError("too many syntax commands")
    return syntax,handlers


def matching_handler(record, handlers):
    return [h for h in handlers if h["category"]==record["category"] and h["name"]==record["name"]]


def elaborator_trace(log, n, prediction, trees, data, prior):
    """Trace a syntax identity through its registration, including changes of parser name."""
    loc = ERROR.match(diagnostic_text(log.errors[n]))
    if not loc or not (match := MISSING_ELAB.fullmatch(loc[2])):
        return
    earlier,current = trees
    if (log.partial or n in log.notes or current.limited or prediction.get("declarationWarning")
            or prediction.get("declarations",{}).get("limited")):
        return
    raw,line,col = loc[1].rsplit(":",2)
    path = relative(raw)
    if path not in current.edges or len(line)>9 or len(col)>9:
        return
    line,col = int(line),int(col)
    text = data[path].removeprefix("\ufeff")
    lines = clean(text).split("\n")
    if not 1<=line<=len(lines):
        return
    syntax,handlers = bindings(data,current,path,line)
    hits = [s for s in syntax if s["name"]==match[1]]
    if len(hits)!=1:
        return
    hit = hits[0]
    if not re.match(re.escape(hit["keyword"])+r"(?![\w'])",lines[line-1][col:]):
        return
    if loc[2].startswith("Tactic ") and hit["category"]!="tactic":
        return
    def site(s):
        return {k:s[k] for k in ("file","line","name")}
    result = dict(parser=site(hit))
    active = matching_handler(hit,handlers)
    if active:
        if len(active)==1:
            result["handler"] = site(active[0])
        else:
            result["multiple"] = True
        return result
    if not earlier or earlier.limited or path not in earlier.edges:
        return result
    old_lines = prior[path].removeprefix("\ufeff").split("\n")
    use = text.split("\n")[line-1]
    if old_lines.count(use)!=1 or text.split("\n").count(use)!=1:
        return result
    old_index = old_lines.index(use)
    if clean(prior[path].removeprefix("\ufeff")).split("\n")[old_index]!=lines[line-1]:
        return result
    old,registered = bindings(prior,earlier,path,old_index+1)
    prev = [s for s in old if s["category"]==hit["category"] and s["body"]==hit["body"]
            and s["file"]==hit["file"]]
    if len(prev)!=1:
        return result
    was = prev[0]
    history = matching_handler(was,registered)
    if len(history)==1:
        result["earlier"] = site(history[0])
        if was["name"]!=hit["name"]:
            result["old_parser"] = site(was)
            other = matching_handler(was,handlers)
            if len(other)==1:
                result["other"] = site(other[0])
    return result


def proof_origin(log, data, prior, prediction, trees, n):
    """One bounded, provisional starting point for the selected source error."""
    if (not trees or prediction.get("declarationWarning") or log.partial or n in log.notes
            or prediction.get("declarations",{}).get("limited")):
        return
    earlier,current = trees
    if current.limited or (earlier and earlier.limited):
        return
    site = next((s for s in prediction["ranked"] if s["log_line"]==n and s["kind"]=="source"),None)
    if not site:
        return
    path,line = site["file"],site["line"]
    loc = ERROR.match(diagnostic_text(log.errors[n]))
    if not loc:
        return
    message = loc[2].casefold()
    if loc[2]=="Missing cases:" or MISSING_FIELD.fullmatch(loc[2]):
        try:
            return type_origin(log,n,loc[2],path,line,current,earlier,data,prior)
        except ValueError:
            return
    if earlier and message.startswith("invalid name after"):
        return namespace_origin(path,line,loc[2],data,prior)
    for change in prediction.get("nameChanges",()):
        if (change["log"]==n and change["new"] and not change["lost"]
                and change["kind"] in ("Possible rename","Possible relocation","Possible case change")):
            return dict(file=change["new"]["file"],line=change["new"]["line"],
                        name=change["new"]["name"],kind=change["kind"],
                        previous=change["old"]["line"],old_file=change["old"]["file"])
    owner = next((d for d in current.files.get(path,()) if d.start<=line<=d.end),None)
    command = None
    if not owner and earlier and (command := command_pair(path,line,data,prior)):
        owner = command[0]
    if not owner or owner.kind not in KINDS | {"def","abbrev","command"}:
        return
    steps = proof_dependencies(owner,line)
    if not steps:
        return
    if message.startswith("function expected at") and not earlier:
        detail = next((o.detail for o in log.groups.get(loc[2],()) if o.line==n),"")
        if start := induction_source(owner,steps,detail):
            return dict(file=path,line=start,name=owner.name,kind="Induction hypothesis",
                        check="The branch uses a value as a function. Check whether induction fixed an argument that needs to vary.")
    if not earlier or not message.startswith(("type mismatch","application type mismatch","function expected",
            "tactic ","unsolved goals","failed to ","omega ","linarith ","grind ","invalid ")):
        return
    if command:
        old = [command[1]]
    else:
        old = [d for d in earlier.files.get(path,()) if d.name==owner.name]
        if len(old)!=1 or len(current.names[owner.name])!=1 or old[0].kind!=owner.kind:
            return
    # A constructor pattern can fail on the line after the scrutinee.
    if len(steps)==1 and steps[line].lstrip().startswith("|") and line>owner.start:
        previous = owner.code.split("\n")[line-owner.start-1]
        if re.fullmatch(r"(?:.*:=)?\s*match\s+.+\s+with\s*",previous):
            steps.update(proof_dependencies(owner,line-1))
    calls = changed_calls(owner,old[0],steps,earlier,current,data,prior)
    if calls:
        # A caller edit leaves a competing explanation, even if the statement changed.
        new_text = original_text(owner,data[path].removeprefix("\ufeff").split("\n"))
        old_text = original_text(old[0],prior[path].removeprefix("\ufeff").split("\n"))
        if len(calls)==1 and new_text == old_text:
            candidate = calls[0]
            if candidate.get("new_type"):
                # A concrete receiver named by Lean can contradict a
                # nearby call. Avoid blaming that call by proximity.
                field = re.search(r"does not contain `([\w'.]+)\.[\w']+`",loc[2])
                if field and field[1] != candidate["new_type"].split()[0]:
                    return
            return candidate
    elif owner.kind in KINDS and (start := changed_step(owner,old[0],line,steps,message)):
        return dict(file=path,line=start,name=owner.name,kind="Earlier proof step",
                    previous=old[0].start+start-owner.start,
                    check="One earlier step changed in this proof. Compare its result with what the failing step needs.")


def compare_sources(log, data, prediction, prior=None):
    trees = analyse_declarations(log, data, prediction, prior)
    if prior and prediction["ranked"]:
        if info := prediction.get("declarations"):
            check_headers(info,data,prior)
        prediction["nameChanges"] = name_evidence(log,data,prior,trees=trees) if trees and trees[0] else []
    return trees
