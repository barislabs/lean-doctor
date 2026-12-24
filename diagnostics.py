"""Extract evidence from log text. Never resolve paths or run log content."""
import re
from collections import Counter
from dataclasses import dataclass, field

ANSI = re.compile(r"\x1b\[[0-9;]*m")
ERROR = re.compile(r"^error:\s+(.+?\.lean:\d+:\d+):\s*(.*)$")
CODE = r"[A-Za-z_][\w']*(?:\.[A-Za-z_][\w']*)*"
CODED = re.compile(rf"^(error|warning)\(({CODE})\):")
# A space in a relative path needs a directory separator as evidence.
# Otherwise prose such as "The compiler printed Demo.lean:..." looks like a path.
SOURCE_PATH = r"(?:\S+|(?:[A-Za-z]:)?[\\/].+?|[^:\s\\/][^:\\/]*(?<!\s)[\\/][^:]+?)"
LOCATION_FIRST = re.compile(rf"^({SOURCE_PATH}\.lean:\d+:\d+):\s+"
                            rf"(error|warning)(?:\(({CODE})\))?:\s*(.*)$")
OBJECT = re.compile(r"object file ['`](.+\.olean)['`] of module .+ does not exist\.?$")
WRAPPED_OBJECT = re.compile(r"\s+['`](.+\.olean)['`]\s*")
WRAPPED_MODULE = re.compile(r"\s+of module (\S+) does not exist\.?\s*")
TRUNCATED = re.compile(r"(?:\(truncated\)|\[truncated\])$", re.IGNORECASE)
SECTION = re.compile(r"^(?:#{1,6}(?:\s|$)|```|~~~|error: build failed\b|Build completed\b|Build failed\b)")
PARTIAL = re.compile(r"\.lean:(?:\d+(?::\d*)?)?$")
QUOTE = re.compile(r"^[ \t]*(?:>[ \t]?)+")
RENAME = re.compile(r"[`']([^`']+)[`'] has been deprecated: Use [`']([^`']+)[`'] instead\.?$")
IMPORT_HINT = re.compile(r"'([^']+)' has been deprecated: please replace this import by$")
BAD_IMPORT = re.compile(r"^error: (.+?\.lean)(?::\d+:\d+)?: bad import ['`]([^'`]+)['`]")
CHECKOUT = re.compile(r"^info: .+?: checking out revision '[^']+'$")
CASE_HEAD = re.compile(r"\(*([\w']+(?:\.[\w']+)+)")
NATIVE_ERROR = re.compile(r"^(ld\.lld|ld|lld-link|cc|gcc|g\+\+|clang|clang\+\+): error:")


@dataclass
class Occurrence:
    line: int
    location: str
    detail: str
    detail_end: int | None = None


@dataclass
class Notice:
    line: int
    label: str
    text: str
    context: tuple[int, str] | None = None


@dataclass
class Log:
    groups: dict[str, list[Occurrence]] = field(default_factory=dict)
    notices: list[Notice] = field(default_factory=list)
    markers: list[int] = field(default_factory=list)
    errors: dict[int, str] = field(default_factory=dict)
    codes: dict[int, str] = field(default_factory=dict)
    notes: dict[int, tuple[int, str]] = field(default_factory=dict)
    categories: Counter[str] = field(default_factory=Counter)
    hints: dict[tuple[str, str], list[int]] = field(default_factory=dict)
    section_starts: set[int] = field(default_factory=set)
    wrapped_objects: dict[int, str] = field(default_factory=dict)
    object_files: dict[int, str] = field(default_factory=dict)
    partial: bool = False
    empty_final: bool = False


def diagnostic(line: str) -> tuple[str, str | None]:
    """Normalise severity for matching only. Comparisons use the original line, including its code."""
    if match := LOCATION_FIRST.match(line):
        return f"{match[2]}: {match[1]}: {match[4]}", match[3]
    if match := CODED.match(line):
        return match[1] + ":" + line[match.end():], match[2]
    return line, None


def diagnostic_text(line: str) -> str:
    return diagnostic(line)[0]


def adjacent_note(lines: list[str], number: int) -> tuple[int, str] | None:
    """A single explicit compiler note may follow the diagnostic across one blank line."""
    index = number
    if index < len(lines) and not lines[index].strip():
        index += 1
    if index < len(lines):
        text = lines[index].strip()
        if text.startswith("Note: ") and text[6:].strip():
            return index + 1, text
    return None


def excerpt(following: str) -> str:
    if not following.startswith((" ", "\t")):
        return ""
    text = following.strip()
    if diagnostic_text(text).startswith(("error:", "warning:", "info:", "trace:", "Note: ")):
        return ""
    return text if len(text) <= 100 else text[:99] + "…"


def proof_excerpt(lines: list[str], number: int, message: str) -> tuple[str, int | None]:
    """Keep a bounded preview of Lean's printed comparison or first remaining goal."""
    first = excerpt(lines[number]) if number < len(lines) else ""
    lower = message.casefold()
    if message == "Missing cases:" and number<len(lines):
        raw = lines[number].strip()
        if len(raw)<=2048 and (initial := CASE_HEAD.match(raw)):
            # Lean can enumerate the same missing constructor against
            # many patterns in other arguments. Surface a competing head.
            for index in range(number+1,min(len(lines),number+257)):
                other = lines[index].strip()
                head = CASE_HEAD.match(other,0,2048)
                if not head:
                    break
                if head[1]!=initial[1]:
                    return excerpt(raw)+"\n"+excerpt(other),index+1
            return (raw if len(raw)<=240 else raw[:239]+"…"),number+1
    mismatch = lower.startswith(("type mismatch", "application type mismatch"))
    if not mismatch and not lower.startswith(("unsolved goals", "tactic ")):
        return first, None
    parts = []
    end = number
    for i in range(number, min(len(lines), number + 24)):
        raw = lines[i]
        if len(raw) > 2048:
            break
        text = raw.strip()
        if (not text or SECTION.match(text) or TRUNCATED.search(text) or NATIVE_ERROR.match(text)
                or diagnostic_text(text).startswith(("error:", "warning:", "info:", "trace:", "Note:", "Hint:"))):
            break
        indented = raw.startswith((" ", "\t"))
        if parts and text.startswith("⊢ "):
            break
        if text.startswith("⊢ "):
            parts = [text]
        elif mismatch and (indented or text in ("has type", "but is expected to have type")):
            parts.append(text)
        elif not parts and text == "in the target expression" and first:
            parts = [text]
        elif parts and indented:
            parts.append(text)
        elif not mismatch and not parts:
            if indented or text.startswith("case ") or " : " in text:
                continue
            break
        else:
            break
        end = i + 1
    if not parts or parts == ["in the target expression"] or (mismatch and "has type" not in parts
                                                             and "but is expected to have type" not in parts):
        return first, None
    preview = " ".join(parts)
    if not mismatch and first and not preview.startswith(first):
        preview = first + " · " + preview
    if len(preview) > 480 or end == number + 24:
        preview = preview[:479] + "…"
    return preview, end


def collect_hint(log: Log, lines: list[str], number: int, line: str) -> None:
    if match := RENAME.search(line):
        log.hints.setdefault(match.groups(), []).append(number)
    elif match := IMPORT_HINT.search(line):
        # Lean can print a blank line followed by one or more import statements.
        i = number
        if i < len(lines) and not lines[i].strip():
            i += 1
        while i < len(lines) and re.fullmatch(r"import\s+\S+", lines[i].strip()):
            key = "import " + match[1], lines[i].strip()
            log.hints.setdefault(key, []).extend([number, i + 1])
            i += 1


def classify(line: str, located: bool) -> str:
    """Classify the printed symptom only, including generic job status."""
    if line == "error: build failed" or line.startswith("error: Lean exited with code "):
        return "Build status"
    if re.search(r"(?:[ /\\])lakefile\.(?:lean|toml):", line, re.I) or line.startswith("error: Version mismatch"):
        return "Configuration"
    if BAD_IMPORT.match(line) or line.startswith(("error: dependency ", "error: unknown module",
                                                  "error: object file ", "error: external command 'git'")):
        return "Dependency"
    if located:
        return "Compiler"
    if line.startswith("error: no such file or directory"):
        return "File access"
    if NATIVE_ERROR.match(line) or line.startswith((
        "error: external command ", "error: could not download", "error: failed to download"
    )):
        return "Infrastructure"
    return "Other"


def notice(number: int, line: str, previous: str, following: str, category: str) -> Notice:
    text = line.removeprefix("error:").strip()
    if match := NATIVE_ERROR.match(line):
        label = "Linker error" if match[1] in ("ld.lld", "ld", "lld-link") else "Native compiler error"
        return Notice(number, label, line)
    if text == "build failed":
        return Notice(number, "Build failure", line)
    if TRUNCATED.search(text):
        return Notice(number, "Truncated error", line)
    if not text or PARTIAL.search(text):
        return Notice(number, "Possibly incomplete error", line)
    context = None
    if text.startswith("external command 'git'") and CHECKOUT.fullmatch(previous):
        context = number - 1, previous
    elif text.startswith(("could not download", "failed to download")) and following.startswith("info: caused by:"):
        context = number + 1, following
    elif text.startswith("no such file or directory") and following.startswith("file: "):
        context = number + 1, following
    if BAD_IMPORT.match(line):
        label = "Bad import"
    elif context and text.startswith("external command 'git'"):
        label = "Git checkout context"
    elif category == "Other":
        label = "Error without a recognised location"
    else:
        label = category
    return Notice(number, label, line, context)


def parse(log: str) -> Log:
    lines = [QUOTE.sub("", s) for s in re.split(r"\r\n?|\n", ANSI.sub("", log).rstrip())]
    result = Log()
    new_section = True
    for number, raw in enumerate(lines, 1):
        line, code = diagnostic(raw.strip())
        if SECTION.match(line):
            new_section = True
        if TRUNCATED.search(line):
            result.markers.append(number)
            new_section = True
        if line.startswith(("warning:", "error:")) and "has been deprecated" in line:
            collect_hint(result, lines, number, line)
        if not (line.startswith("error:") or NATIVE_ERROR.match(line)):
            continue
        if new_section:
            result.section_starts.add(number)
            new_section = False
        result.errors[number] = raw.strip()
        if code:
            result.codes[number] = code
        match = ERROR.match(line)
        category = classify(line, bool(match))
        result.categories[category] += 1
        following = lines[number] if number < len(lines) else ""
        message = match[2] if match else line.removeprefix("error: ").strip()
        if obj := OBJECT.fullmatch(message):
            result.object_files[number] = obj[1]
        if match:
            location, message = match.groups()
            if note := adjacent_note(lines, number):
                result.notes[number] = note
            if (message == "object file" and number + 1 < len(lines)
                    and (obj := WRAPPED_OBJECT.fullmatch(following))
                    and (wrapped := WRAPPED_MODULE.fullmatch(lines[number + 1]))):
                result.wrapped_objects[number] = wrapped[1]
                result.object_files[number] = obj[1]
            if not message and number == len(lines):
                result.empty_final = True
            result.groups.setdefault(message, []).append(Occurrence(number, location, *proof_excerpt(lines, number, message)))
        else:
            previous = lines[number - 2].strip() if number > 1 else ""
            item = notice(number, line, previous, following.strip(), category)
            result.notices.append(item)
            if item.label.startswith("Possibly incomplete"):
                result.partial = True
    result.partial |= bool(result.markers) or result.empty_final
    return result


def unmatched(current: Log, other: Log) -> list[int]:
    """Pair equal error lines once each, independent of parallel job ordering."""
    available = Counter(other.errors.values())
    numbers = []
    for number, text in current.errors.items():
        if available[text]:
            available[text] -= 1
        else:
            numbers.append(number)
    return numbers
