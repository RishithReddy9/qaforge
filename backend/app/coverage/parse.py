"""Parsers for the two coverage formats CI tools publish. Both return {file path: {line number: was it hit}}.
The input is a file produced by a pipeline, so it is treated as untrusted: size-limited, no XML entities."""
from __future__ import annotations

import xml.etree.ElementTree as ET

MAX_CHARS = 8_000_000
MAX_FILES = 20_000


class CoverageError(ValueError):
    pass


def _clean(path: str) -> str:
    p = (path or "").strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p[:400]


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_cobertura(text: str) -> dict[str, dict[int, bool]]:
    if len(text) > MAX_CHARS:
        raise CoverageError("coverage file is too large")
    if "<!ENTITY" in text:
        raise CoverageError("XML entity declarations are not allowed")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise CoverageError(f"not valid XML: {e}") from e
    if root.tag != "coverage":
        raise CoverageError("not a Cobertura report (root element is not <coverage>)")
    files: dict[str, dict[int, bool]] = {}
    for cls in root.iter("class"):
        name = _clean(cls.get("filename", ""))
        if not name:
            continue
        lines = files.setdefault(name, {})
        for line in cls.findall("./lines/line"):
            n, hits = _int(line.get("number")), _int(line.get("hits"))
            if n is not None and hits is not None:
                lines[n] = lines.get(n, False) or hits > 0
        if len(files) > MAX_FILES:
            raise CoverageError("too many files")
    return {k: v for k, v in files.items() if v}


def parse_lcov(text: str) -> dict[str, dict[int, bool]]:
    if len(text) > MAX_CHARS:
        raise CoverageError("coverage file is too large")
    files: dict[str, dict[int, bool]] = {}
    current: dict[int, bool] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("SF:"):
            current = files.setdefault(_clean(line[3:]), {})
            if len(files) > MAX_FILES:
                raise CoverageError("too many files")
        elif line.startswith("DA:") and current is not None:
            parts = line[3:].split(",")
            n, hits = _int(parts[0]), _int(parts[1]) if len(parts) > 1 else None
            if n is not None and hits is not None:
                current[n] = current.get(n, False) or hits > 0
        elif line == "end_of_record":
            current = None
    if not files:
        raise CoverageError("not an lcov report (no SF: records)")
    return {k: v for k, v in files.items() if k and v}


def parse(fmt: str, text: str) -> dict[str, dict[int, bool]]:
    if fmt == "cobertura":
        return parse_cobertura(text)
    if fmt == "lcov":
        return parse_lcov(text)
    raise CoverageError(f"unknown coverage format '{fmt}'")


def match_path(name: str, repo_files: list[str]) -> str:
    """Coverage paths may be absolute ('/home/runner/work/x/app/a.py') or relative to a sub-folder ('a.py').
    Map them onto the repository's own paths when that is unambiguous."""
    if name in repo_files:
        return name
    longer = [f for f in repo_files if name.endswith("/" + f)]
    if longer:
        return max(longer, key=len)
    shorter = [f for f in repo_files if f.endswith("/" + name)]
    return shorter[0] if len(shorter) == 1 else name
