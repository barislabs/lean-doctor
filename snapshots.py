"""Read saved Lake inputs without resolving dependencies or following package paths."""
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Package:
    kind: str
    pin: str  # Resolved Git revision or declared local directory.
    inherited: bool | None
    requested: str | None = None
    url: str | None = None
    subdir: str | None = None
    scope: str = ""
    copy: bool = False


@dataclass
class Snapshot:
    toolchain: str | None = None
    packages: dict[str, Package] | None = None
    problems: list[str] = field(default_factory=list)


def unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def invalid_number(value: str):
    raise ValueError("invalid JSON number")


def parse_manifest(text: str) -> dict[str, Package]:
    data = json.loads(text, object_pairs_hook=unique_object, parse_constant=invalid_number)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    version = data.get("version", data.get("schemaVersion"))
    if not isinstance(version, str) or not re.fullmatch(r"1\.[0-3]\.0(?:-[\w.-]+)?", version):
        raise ValueError("missing or unsupported manifest version")
    if not isinstance(data.get("packages"), list):
        raise ValueError("missing or invalid packages list")

    packages = {}
    for index, item in enumerate(data["packages"], 1):
        if not isinstance(item, dict):
            raise ValueError(f"invalid package {index}")
        kind = item.get("type")
        if kind not in ("git", "path"):
            raise ValueError(f"package {index} has an unsupported type")
        pin = "rev" if kind == "git" else "dir"
        for key in ("name", pin):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f"package {index} has missing or invalid {key}")
        for key in ("url", "inputRev", "subDir", "scope"):
            if item.get(key) is not None and not isinstance(item[key], str):
                raise ValueError(f"package {index} has invalid {key}")
        for key in ("inherited", "copy"):
            if key in item and not isinstance(item[key], bool):
                raise ValueError(f"package {index} has invalid {key}")
        name = item["name"]
        if name in packages:
            raise ValueError(f"duplicate package name at entry {index}")
        packages[name] = Package(
            kind, item[pin], item.get("inherited"),
            requested=item.get("inputRev") if kind == "git" else None,
            url=item.get("url") if kind == "git" else None,
            subdir=item.get("subDir") if kind == "git" else None,
            scope=item.get("scope") or "",
            copy=item.get("copy", False) if kind == "path" else False,
        )
    return packages


def read_snapshot(folder: Path, side: str) -> Snapshot:
    return load_snapshot(lambda name: (folder / name).read_text(encoding="utf-8-sig"), side)


def load_snapshot(read: Callable[[str], str], side: str) -> Snapshot:
    """Use the same validation for files on disk and in-memory selections."""
    snapshot = Snapshot()
    for filename in ("lean-toolchain", "lake-manifest.json"):
        try:
            text = read(filename)
            if filename == "lean-toolchain":
                if len(text.strip().splitlines()) != 1:
                    raise ValueError("expected a single non-empty toolchain line")
                snapshot.toolchain = text.strip()
            else:
                snapshot.packages = parse_manifest(text)
            continue
        except FileNotFoundError:
            reason = "missing"
        except OSError:
            reason = "cannot read file"
        except UnicodeError:
            reason = "invalid UTF-8"
        except json.JSONDecodeError as exc:
            reason = f"malformed JSON at line {exc.lineno}, column {exc.colno}"
        except RecursionError:
            reason = "JSON nested too deeply"
        except ValueError as exc:
            reason = str(exc)
        snapshot.problems.append(f"{side}/{filename} ({reason})")
    return snapshot
