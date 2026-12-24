"""Rank investigation leads from printed evidence. Never consult the filesystem."""
from dataclasses import dataclass, field
import re

from diagnostics import BAD_IMPORT, ERROR, NATIVE_ERROR, TRUNCATED, Log, classify, diagnostic_text

EXIT = re.compile(r"error: external command '([^']+)' exited with code -?[1-9]\d*")


@dataclass
class Lead:
    line: int
    title: str
    check: str
    evidence: int | None = None
    path: str = ""
    # Child error -> one earlier supporting error, never a context-only line.
    imports: dict[int, int] = field(default_factory=dict)
    exit_line: int | None = None
    project_status: str = ""


def normalise(path: str) -> str:
    path = path.replace("\\", "/")
    prefix = "/" if path.startswith("/") else ""
    return prefix + "/".join(part for part in path.split("/") if part and part != ".")


def source_check(message: str) -> str:
    message = message.casefold()
    if message.startswith(("type mismatch", "application type mismatch")):
        return "Compare the expected and actual types in the log. Check each occurrence separately."
    if message.startswith(("unknown identifier", "unknown constant")):
        return "Check the name, namespace and imports at this location. Look for an earlier failed import."
    if message.startswith(("unsolved goals", "tactic ")):
        return "Read the local hypotheses and remaining goal at this step of the proof."
    if message.startswith("numeric projections are disallowed"):
        return "Inspect the numbered projection and the type of the expression it projects from."
    return "Inspect the diagnostic and its surrounding code in this file."


class Modules:
    """Index earlier failed files by path, retaining conflicting explanations."""

    def __init__(self):
        # basename -> full path -> (root, witness) or None for an ambiguous path
        self.files: dict[str, dict[str, tuple[int, int] | None]] = {}

    def add(self, path: str, root: int | None, line: int):
        path = normalise(path)
        paths = self.files.setdefault(path.rsplit("/", 1)[-1], {})
        if path not in paths:
            paths[path] = (root, line) if root is not None else None
        elif paths[path] is not None and paths[path][0] != root:
            # Two failures in the same file need not have the same cause.
            paths[path] = None

    def match(self, importer: str, module: str) -> tuple[int, int] | None:
        parts = module.split(".")
        if any(not p or "/" in p or "\\" in p or p.strip() != p for p in parts):
            return None
        suffix = "/" + "/".join(parts) + ".lean"
        if ("/" + normalise(importer)).endswith(suffix):
            return None
        paths = self.files.get(parts[-1] + ".lean", {})
        matches = [ref for path, ref in paths.items() if ("/" + path).endswith(suffix)]
        return matches[0] if len(matches) == 1 else None


def investigate(log: Log) -> list[Lead]:
    """Prefer traceable failure chains, then specific evidence, then a reading aid."""
    notices = {item.line: item for item in log.notices}
    candidates: dict[int, Lead] = {}
    modules = Modules()
    first_source = None
    for n, raw in log.errors.items():
        text = diagnostic_text(raw)
        if n in log.section_starts:
            modules = Modules()
        if TRUNCATED.search(text):
            continue
        if bad := BAD_IMPORT.match(text):
            importer, module = bad.groups()
            ref = modules.match(importer, module)
            if ref:
                root, parent = ref
                candidates[root].imports[n] = parent
            # An unexplained import failure must still block later ambiguous links.
            modules.add(importer, ref[0] if ref else None, n)
            continue

        notice = notices.get(n)
        context = notice.context if notice else None
        if context and TRUNCATED.search(context[1]):
            context = None
        if context:
            evidence, detail = context
            if detail.startswith("file: ") and (path := detail[6:].strip()):
                check = ("Check whether the module moved or was renamed, then verify the importing files."
                         if path.endswith(".lean") else "Check the reported path and working directory.")
                candidates[n] = Lead(n, "Missing file", check, evidence, path)
                if path.endswith(".lean"):
                    modules.add(path, n, n)
            elif detail.startswith("info: caused by:") and detail.removeprefix("info: caused by:").strip():
                candidates[n] = Lead(n, "Download failed", "Check the reported reason and the download "
                                     "location before investigating source errors.", evidence)
            elif notice.label == "Git checkout context":
                candidates[n] = Lead(n, "Git command failed", "Check the adjacent checkout and revision. "
                                     "Parallel jobs can print unrelated lines together.", evidence)
            continue

        if native := NATIVE_ERROR.match(text):
            lead = Lead(n, "Native tool error", "Check the option, file or symbol named by the native tool.")
            status = EXIT.fullmatch(log.errors.get(n + 1, ""))
            if status and status[1] == native[1] and n + 1 not in log.section_starts:
                lead.exit_line = n + 1
            candidates[n] = lead
            continue

        located = ERROR.match(text)
        message = located[2] if located else text.removeprefix("error: ").strip()
        category = classify(text, bool(located))
        if n in log.object_files:
            lead = Lead(n, "Missing compiled module", "Check the named module’s build output and import path.",
                        n + 2 if n in log.wrapped_objects else None)
        elif message.startswith(("unknown module prefix ", "unknown module '")):
            lead = Lead(n, "Module not found", "Check the module name and the search paths in the log.")
        elif category == "Configuration" and message:
            lead = Lead(n, "Project configuration", "Check the reported settings against the selected toolchain.")
        elif located and message:
            lead = Lead(n, "Source error", source_check(message))
            first_source = first_source or n
        else:
            continue
        candidates[n] = lead
        if located:
            modules.add(located[1].rsplit(":", 2)[0], n, n)

    # Repeats do not strengthen a hypothesis. Every linked chain is retained.
    # Show one representative for each kind of unlinked evidence.
    chains, clues = [], {}
    for lead in candidates.values():
        if lead.imports or lead.exit_line:
            chains.append(lead)
        elif lead.title != "Source error":
            clues.setdefault(lead.title, lead)
    chains.sort(key=lambda lead: (not lead.imports, lead.line))
    if chains or clues:
        return chains + list(clues.values())
    return [candidates[first_source]] if first_source else []
