"""Lean package roots and log evidence shared by the reader and optional build tools."""
from diagnostics import BAD_IMPORT, ERROR, TRUNCATED, diagnostic_text

CONFIG = {"lakefile.toml", "lakefile.lean", "lean-toolchain", "lake-manifest.json"}
ROOTS = {"mathlib": "Mathlib", "aesop": "Aesop", "proofwidgets": "ProofWidgets",
         "batteries": "Batteries", "importGraph": "ImportGraph", "plausible": "Plausible",
         "Cli": "Cli", "LeanSearchClient": "LeanSearchClient", "Qq": "Qq"}


def fingerprint(log, line, contexts):
    raw = log.errors.get(line, "")
    message = diagnostic_text(raw)
    if not raw or TRUNCATED.search(raw):
        return None
    located = ERROR.match(message)
    if BAD_IMPORT.match(message) or (located and located[2] and line not in log.wrapped_objects):
        return raw
    if raw.startswith("error: no such file or directory"):
        detail = contexts.get(line, "")
        if detail.startswith("file: ") and not TRUNCATED.search(detail):
            return raw + "\n" + detail
    return None
