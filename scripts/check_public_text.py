#!/usr/bin/env python3
"""Reject public text that carries review-process vocabulary or private names.

A pull request body and a squash message are public. They describe what the
change does, not how it was decided, so the words used to run a review belong in
the private operating record instead. This checker reads one or more text files,
line by line, and exits nonzero naming every line that breaks that rule.

Three kinds of line are reported:

* process vocabulary, matched as whole words and case-insensitively: the
  phrases and words in ``PROCESS_TERMS``. A term inside a longer hyphenated or
  underscored word is not a standalone use, so ``delegation-free`` and a word
  like ``gateway`` pass. Two-word terms accept any whitespace between the words.
* the em dash character, written here as an escape so this source stays ASCII.
* a ``Co-authored-by`` trailer, at the start of a line.

A private name list is supplied at run time with ``--tokens PATH``: one name per
line, case-insensitive, matched with the same whole-word rule. Blank lines and
lines starting with ``#`` are skipped. The checker works without the file, so it
can run in a clean checkout, and nothing in this source names a person, a model
or a tool.

A URL is never scanned. A scheme URL, a ``www.`` host and a bare host with an
optional path are blanked out of the line before the word checks, so a link
that happens to hold a term does not flag.

The exit status is 0 when every file is clean, 2 when at least one line is
flagged after the findings are printed as ``path:line: reason``, and 1 for a
usage error such as a missing argument or an unreadable file.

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

# Process vocabulary, matched as whole words. Two-word terms are listed before
# any single word they contain, so the report names the phrase that was used.
PROCESS_TERMS = (
    "review round",
    "round of review",
    "task id",
    "panel",
    "seat",
    "delegate",
    "delegation",
    "reviewer",
    "interrogation",
    "model",
    "agent",
    "assistant",
    "bot",
    "foreman",
)

# A scheme URL, a `www.` host, or a bare host with an optional path. The match
# is blanked before the word checks so a URL never flags.
URL = re.compile(
    r"(?i)\b(?:(?:https?|ftp)://|www\.)[^\s<>\"'`]*"
    r"|\b(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s<>\"'`]*)?",
)

# The trailer GitHub adds for a second author, at the start of its own line.
TRAILER = re.compile(r"(?i)^\s*co-authored-by\s*:")

# A whole word: neither neighbour is a letter, digit, underscore or hyphen.
# Treating the hyphen as part of the word is what leaves `delegation-free` and
# other compounds alone.
LEFT_EDGE = r"(?<![\w-])"
RIGHT_EDGE = r"(?![\w-])"


class UsageError(Exception):
    """A command-line or input problem, reported with exit status 1."""


class _Parser(argparse.ArgumentParser):
    """Map argparse's error exit status 2 to this tool's usage status 1."""

    def error(self, message: str) -> None:
        raise UsageError(message)


def _pattern(text: str) -> re.Pattern[str]:
    """Compile one name or phrase as a whole-word match, any case, any gaps."""
    words = [re.escape(word) for word in text.split()]
    joined = r"\s+".join(words)
    return re.compile(LEFT_EDGE + joined + RIGHT_EDGE, re.IGNORECASE)


PROCESS_PATTERNS = tuple((term, _pattern(term)) for term in PROCESS_TERMS)


def _load_tokens(path: Path) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Read the private name list, one name per line, skipping blanks and notes."""
    tokens = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        name = raw.strip()
        if not name or name.startswith("#"):
            continue
        tokens.append((name, _pattern(name)))
    return tuple(tokens)


def _reasons(
    line: str, tokens: tuple[tuple[str, re.Pattern[str]], ...]
) -> list[str]:
    """Return every reason this line is flagged, in a stable order."""
    reasons = []
    visible = URL.sub(" ", line)
    vocabulary = [
        term for term, pattern in PROCESS_PATTERNS if pattern.search(visible)
    ]
    if vocabulary:
        reasons.append("process vocabulary: " + ", ".join(vocabulary))
    names = [name for name, pattern in tokens if pattern.search(visible)]
    if names:
        reasons.append("blocked name: " + ", ".join(names))
    if EM_DASH in visible:
        reasons.append("em dash")
    if TRAILER.match(line):
        reasons.append("co-authored-by trailer")
    return reasons


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UsageError(f"cannot read {path}: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(
        description=(
            "Flag process vocabulary, private names, em dashes and "
            "Co-authored-by trailers in public text."
        )
    )
    parser.add_argument(
        "--tokens",
        type=Path,
        metavar="PATH",
        help="private name list, one name per line, matched case-insensitively",
    )
    parser.add_argument(
        "paths", nargs="+", type=Path, metavar="PATH", help="text file to check"
    )
    try:
        args = parser.parse_args(argv)
        tokens = _load_tokens(args.tokens) if args.tokens is not None else ()
        texts = [(path, _read(path)) for path in args.paths]
    except UsageError as exc:
        parser.print_usage(sys.stderr)
        print(f"{parser.prog}: error: {exc}", file=sys.stderr)
        return 1
    flagged = 0
    for path, text in texts:
        for number, line in enumerate(text.splitlines(), 1):
            reasons = _reasons(line, tokens)
            if reasons:
                print(f"{path}:{number}: {'; '.join(reasons)}")
                flagged += 1
    return 2 if flagged else 0


if __name__ == "__main__":
    raise SystemExit(main())
