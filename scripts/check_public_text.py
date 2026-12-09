#!/usr/bin/env python3
"""Check public text for objective hazards.

The checker reads one or more text files and flags two things: the em dash
character anywhere in a line, and a ``co-authored-by`` token anywhere in a
line, including after a bullet, a quote marker, a note marker or other text.

A private name list can be supplied with ``--tokens PATH``: one name per line,
with blank lines and lines starting with ``#`` skipped. A name matches
case-insensitively as whole words, with hyphens and whitespace acting as word
separators, and across a hard wrap inside a paragraph. The list is optional,
and the checker ships no name or word list of its own.

Text is scanned as written. A URL is not treated differently from any other
text, so a match inside one is reported like any other match.

The exit status is 0 when every file is clean, 2 when any line is flagged,
printed as ``path:line: reason``, and 1 for a usage error. Every input problem,
including a missing, unreadable, directory or non-UTF-8 file, is reported on
standard error without a traceback.

The checker is advisory until a workflow invokes it.

Usage::

    python scripts/check_public_text.py BODY.md
    python scripts/check_public_text.py --tokens private-names.txt BODY.md
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

EM_DASH = "\u2014"

# A co-author trailer, wherever it appears in a line. Any list, quote or note
# marker before it is ordinary text, so the token itself is the whole rule.
TRAILER = re.compile(r"(?i)(?<!\w)co-authored-by(?!\w)")

# Whole words: neither neighbour is a letter, digit or underscore. A hyphen is
# a separator, so a hyphenated name is read as its words.
LEFT_EDGE = r"(?<!\w)"
RIGHT_EDGE = r"(?!\w)"


class UsageError(Exception):
    """A command-line or input problem, reported with exit status 1."""


class _Parser(argparse.ArgumentParser):
    """Map argparse's error exit status 2 to this checker's usage status 1."""

    def error(self, message: str) -> None:
        raise UsageError(message)


def _name_pattern(name: str) -> re.Pattern[str] | None:
    """Compile one name as whole words, any case, hyphens or gaps between."""
    parts = [
        re.escape(part) for part in re.split(r"[\s\-]+", name.strip()) if part
    ]
    if not parts:
        return None
    joined = r"[\s\-]+".join(parts)
    return re.compile(LEFT_EDGE + joined + RIGHT_EDGE, re.IGNORECASE)


def _load_names(path: Path) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Read the private name list, one name per line, skipping blanks and notes."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UsageError(f"cannot read {path}: {exc}") from exc
    names = []
    for raw in text.splitlines():
        name = raw.strip()
        if not name or name.startswith("#"):
            continue
        pattern = _name_pattern(name)
        if pattern is not None:
            names.append((name, pattern))
    return tuple(names)


def _paragraphs(lines: list[str]) -> list[list[tuple[int, str]]]:
    """Group consecutive non-blank lines, keeping each line's number."""
    groups: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    for number, line in enumerate(lines, 1):
        if line.strip():
            current.append((number, line))
        elif current:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _add(flagged: dict[int, list[str]], number: int, reason: str) -> None:
    """Record a reason once for a line."""
    reasons = flagged.setdefault(number, [])
    if reason not in reasons:
        reasons.append(reason)


def _name_findings(
    lines: list[str], names: tuple[tuple[str, re.Pattern[str]], ...]
) -> dict[int, list[str]]:
    """Match each name across every paragraph and name the starting line."""
    flagged: dict[int, list[str]] = {}
    for group in _paragraphs(lines):
        joined = " ".join(line for _, line in group)
        starts = []
        offset = 0
        for number, line in group:
            starts.append((offset, number))
            offset += len(line) + 1
        for name, pattern in names:
            for match in pattern.finditer(joined):
                number = starts[0][1]
                for start, candidate in starts:
                    if start <= match.start():
                        number = candidate
                _add(flagged, number, f"blocked name: {name}")
    return flagged


def _scan(
    text: str, names: tuple[tuple[str, re.Pattern[str]], ...]
) -> dict[int, list[str]]:
    """Return every flagged line with its reasons, in a stable order."""
    lines = text.splitlines()
    flagged = _name_findings(lines, names)
    for number, line in enumerate(lines, 1):
        if EM_DASH in line:
            _add(flagged, number, "em dash")
        if TRAILER.search(line):
            _add(flagged, number, "co-author trailer")
    return flagged


def _read(path: Path) -> str:
    """Read one text file, turning every read failure into a usage error."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UsageError(f"cannot read {path}: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(
        description=(
            "Flag em dashes, co-author trailers and optional private names "
            "in text files."
        )
    )
    parser.add_argument(
        "--tokens",
        type=Path,
        metavar="PATH",
        help="optional private name list, one name per line",
    )
    parser.add_argument(
        "paths", nargs="+", type=Path, metavar="PATH", help="text file to check"
    )
    try:
        args = parser.parse_args(argv)
        names = _load_names(args.tokens) if args.tokens is not None else ()
        texts = [(path, _read(path)) for path in args.paths]
    except UsageError as exc:
        parser.print_usage(sys.stderr)
        print(f"{parser.prog}: error: {exc}", file=sys.stderr)
        return 1
    flagged = 0
    for path, text in texts:
        findings = _scan(text, names)
        for number in sorted(findings):
            print(f"{path}:{number}: {'; '.join(findings[number])}")
            flagged += 1
    return 2 if flagged else 0


if __name__ == "__main__":
    raise SystemExit(main())
