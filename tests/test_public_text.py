"""The public text checker flags objective hazards and nothing else.

The checker is driven as a user runs it: a real process, a body file and the
exit status. The em dash rule, the HTML comment rule and the trailer rule are
pinned in every position each names, the optional private name list is pinned
with and without a file, and every input failure is pinned as a clean usage
error rather than a traceback. One node reads the checker's own source and
fails on the shape of a shipped name list rather than on any word, so the guard
does not republish the vocabulary it forbids. The pull request template is
pinned to its five fixed sections and to a fixed set of body lines, so a
planted comment or note line fails.

Every name fixture in this module is neutral: ``alpha``, ``bravo``, ``charlie``,
``Widget``, ``Acme`` and ``SuperWidget``.
"""

from __future__ import annotations

import ast
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "check_public_text.py"
SOURCE = CHECKER.read_text(encoding="utf-8")
TEMPLATE = ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md"
TEMPLATE_SECTIONS = (
    "What this changes",
    "Why",
    "Verification",
    "What this could affect",
    "Limits",
)
TEMPLATE_BODY_LINES = (
    "",
    "Describe the change in one or two sentences.",
    "Explain the problem and why it matters.",
    "List the commands you ran and what they printed.",
    "List the files, behaviour or users that change, and anything that stays the same.",
    "List what this does not cover, and what remains uncertain.",
)

CLEAN_BODY = (
    "Add the counts page\n"
    "\n"
    "The page lists two numbers and the command that regenerates them.\n"
    "Nothing else changes.\n"
)

# A bare word, as a regex alternation would spell one.
_BARE_WORD = re.compile(r"[A-Za-z][A-Za-z']*")

# One parenthesised group inside a pattern string.
_GROUP = re.compile(r"\(([^()]*)\)")

# A source that plants a three-name collection, used to prove the guard bites.
PLANTED_COLLECTION = 'NAMES = ("alpha", "bravo", "charlie")\n'

# A source that plants a three-word alternation, used to prove the guard bites.
PLANTED_ALTERNATION = 'PATTERN = r"\\b(alpha|bravo|charlie)\\b"\n'

# An unreadable file only tests what it claims when the process cannot read it
# anyway, which is not true for root or on Windows.
CANNOT_MAKE_UNREADABLE = os.name != "posix" or getattr(os, "geteuid", lambda: 0)() == 0


def _run(*args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), *(str(arg) for arg in args)],
        capture_output=True,
        text=True,
        check=False,
    )


def _body(tmp_path: Path, text: str) -> Path:
    body = tmp_path / "body.md"
    body.write_text(text, encoding="utf-8")
    return body


def _tokens(tmp_path: Path, text: str) -> Path:
    tokens = tmp_path / "names.txt"
    tokens.write_text(text, encoding="utf-8")
    return tokens


def _string_constants(tree: ast.AST) -> list[str]:
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def _collection_lines(tree: ast.AST) -> list[int]:
    """Line numbers of every collection literal holding three string constants."""
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            values = list(node.elts)
        elif isinstance(node, ast.Dict):
            values = list(node.values)
        else:
            continue
        strings = [
            value
            for value in values
            if isinstance(value, ast.Constant) and isinstance(value.value, str)
        ]
        if len(strings) >= 3:
            lines.append(node.lineno)
    return lines


def _alternation_findings(tree: ast.AST) -> list[str]:
    """Pattern strings that alternate three or more bare words."""
    findings: list[str] = []
    for text in _string_constants(tree):
        for group in [*_GROUP.findall(text), text]:
            parts = [part.strip() for part in group.split("|")]
            if len(parts) >= 3 and all(_BARE_WORD.fullmatch(part) for part in parts):
                findings.append(group)
    return findings


def _headings(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"(?m)^#{1,6} (.+)$", text))


def _unknown_template_lines(text: str) -> list[str]:
    body = [line for line in text.splitlines() if not line.startswith("#")]
    return [line for line in body if line not in TEMPLATE_BODY_LINES]


def test_a_clean_neutral_body_passes(tmp_path: Path) -> None:
    body = _body(tmp_path, CLEAN_BODY)
    result = _run(body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_the_checker_passes_on_its_own_source() -> None:
    result = _run(CHECKER)
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize(
    "line",
    (
        "The range goes from one \u2014 to two.",
        "See https://example.com/a\u2014b for details.",
        "See [the notes](https://example.com)\u2014the end.",
        "Use `alpha \u2014 bravo` here.",
        "```\nalpha \u2014 bravo\n```",
    ),
    ids=("plain", "inside-a-url", "after-a-link", "a-code-span", "a-fenced-block"),
)
def test_an_em_dash_is_flagged_in_plain_and_link_text(
    tmp_path: Path, line: str
) -> None:
    body = _body(tmp_path, f"Update the page\n\n{line}\n")
    result = _run(body)
    assert result.returncode == 2
    assert "em dash" in result.stdout


@pytest.mark.parametrize(
    "line",
    (
        "The range goes from one &mdash; to two.",
        "The range goes from one &#8212; to two.",
        "The range goes from one &#08212; to two.",
        "The range goes from one &#x2014; to two.",
        "The range goes from one &#X2014; to two.",
    ),
    ids=("named", "decimal", "decimal-padded", "hex", "hex-upper"),
)
def test_the_entity_form_of_an_em_dash_is_flagged(
    tmp_path: Path, line: str
) -> None:
    body = _body(tmp_path, f"Update the page\n\n{line}\n")
    result = _run(body)
    assert result.returncode == 2
    assert f"{body}:3:" in result.stdout
    assert "em dash" in result.stdout


@pytest.mark.parametrize(
    "line",
    (
        "The range goes from one \u2012 to two.",
        "The range goes from one \u2013 to two.",
        "The range goes from one \u2015 to two.",
        "The range goes from one \u2212 to two.",
    ),
    ids=("figure-dash", "en-dash", "horizontal-bar", "minus-sign"),
)
def test_a_non_em_unicode_dash_stays_clean(tmp_path: Path, line: str) -> None:
    body = _body(tmp_path, f"Update the page\n\n{line}\n")
    result = _run(body)
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize(
    "line",
    (
        "Co-authored-by: A. Person <person@example.com>",
        "- Co-authored-by: A. Person <person@example.com>",
        "> Co-authored-by: A. Person <person@example.com>",
        "    Co-authored-by: A. Person <person@example.com>",
        "Add the notes. Co-authored-by: A. Person <person@example.com>",
        "NOTE: co-authored-by: A. Person <person@example.com>",
    ),
    ids=(
        "line-start",
        "after-a-bullet",
        "after-a-quote-marker",
        "indented",
        "inline",
        "lowercase-after-a-note-marker",
    ),
)
def test_a_co_author_trailer_is_flagged_in_every_position(
    tmp_path: Path, line: str
) -> None:
    body = _body(tmp_path, f"Update the page\n\n{line}\n")
    result = _run(body)
    assert result.returncode == 2
    assert f"{body}:3:" in result.stdout
    assert "co-author trailer" in result.stdout


@pytest.mark.parametrize(
    "line",
    (
        "Co-authored by: A. Person <person@example.com>",
        "Co - authored - by: A. Person <person@example.com>",
        "Co\u2011authored\u2011by: A. Person <person@example.com>",
        "Co\u00b7authored\u00b7by: A. Person <person@example.com>",
        "Co\u00a0authored\u00a0by: A. Person <person@example.com>",
    ),
    ids=(
        "space",
        "spaced-hyphen",
        "non-breaking-hyphen",
        "middle-dot",
        "non-breaking-space",
    ),
)
def test_a_trailer_tolerates_every_separator_between_its_words(
    tmp_path: Path, line: str
) -> None:
    body = _body(tmp_path, f"Update the page\n\n{line}\n")
    result = _run(body)
    assert result.returncode == 2
    assert f"{body}:3:" in result.stdout
    assert "co-author trailer" in result.stdout


@pytest.mark.parametrize(
    "line",
    (
        "The co-authored by two people note stays.",
        "Co-authoring this page took an hour.",
        "Authorship of the page is shared.",
        "The changes were coauthored last week.",
        "The co-author list is in the readme.",
    ),
    ids=("no-colon", "co-authoring", "authorship", "coauthored", "co-author"),
)
def test_benign_co_author_prose_stays_clean(tmp_path: Path, line: str) -> None:
    body = _body(tmp_path, f"Update the page\n\n{line}\n")
    result = _run(body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_trailer_phrase_inside_a_longer_word_stays_clean(tmp_path: Path) -> None:
    body = _body(
        tmp_path,
        "Update the page\n\nmyco-authored-by: A. Person <person@example.com>\n",
    )
    result = _run(body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_trailer_phrase_followed_by_a_letter_stays_clean(tmp_path: Path) -> None:
    body = _body(
        tmp_path,
        "Update the page\n\nco-authored-byline: A. Person <person@example.com>\n",
    )
    result = _run(body)
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize(
    "line",
    (
        "<!-- alpha note -->",
        "Add the notes. <!-- alpha note -->",
        "```\n<!-- alpha note -->\n```",
    ),
    ids=("line-start", "inline", "a-fenced-block"),
)
def test_an_html_comment_is_flagged(tmp_path: Path, line: str) -> None:
    body = _body(tmp_path, f"Update the page\n\n{line}\n")
    result = _run(body)
    assert result.returncode == 2
    assert "HTML comment" in result.stdout


@pytest.mark.parametrize("text", ("WIDGET shipped today.", "widget shipped today."))
def test_a_private_name_matches_any_case(tmp_path: Path, text: str) -> None:
    tokens = _tokens(tmp_path, "Widget\n")
    body = _body(tmp_path, text + "\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout
    assert "blocked name: Widget" in result.stdout


def test_a_hyphenated_name_matches_its_words(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Acme Widget\n")
    body = _body(tmp_path, "The Acme-Widget release ships today.\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout
    assert "blocked name: Acme Widget" in result.stdout


def test_a_private_name_matches_a_hyphen_segment(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Widget\n")
    body = _body(tmp_path, "The acme-widget release ships today.\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout


def test_a_name_split_across_a_hard_wrap_is_flagged(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Acme Widget\n")
    body = _body(tmp_path, "The Acme\nWidget release ships today.\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout
    assert "blocked name: Acme Widget" in result.stdout


def test_a_private_name_matches_only_as_a_whole_word(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Widget\n")
    body = _body(tmp_path, "SuperWidget shipped today.\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_private_name_inside_a_url_is_flagged(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Widget\n")
    body = _body(tmp_path, "See https://example.com/widget/page for details.\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout


def test_a_private_name_inside_a_code_span_is_flagged(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Widget\n")
    body = _body(tmp_path, "Run `Widget --help` for details.\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout


def test_a_name_on_a_separate_list_item_is_not_one_name(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Acme Widget\n")
    body = _body(tmp_path, "- Acme\n- Widget\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_name_after_a_quote_marker_is_a_new_paragraph(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Acme Widget\n")
    body = _body(tmp_path, "> Acme\nWidget\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_name_after_a_heading_is_a_new_paragraph(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Acme Widget\n")
    body = _body(tmp_path, "## Acme\nWidget\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_name_on_a_separate_table_row_is_not_one_name(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Acme Widget\n")
    body = _body(tmp_path, "| Acme -\nWidget\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_private_name_passes_when_no_list_is_supplied(tmp_path: Path) -> None:
    body = _body(tmp_path, "Widget shipped today.\n")
    result = _run(body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_byte_order_mark_does_not_hide_the_first_name(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_bytes(b"\xef\xbb\xbfWidget\n")
    body = _body(tmp_path, "Widget shipped today.\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert "blocked name: Widget" in result.stdout


def test_a_name_cannot_start_with_a_comment_marker(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "#Widget\nAcme\n")
    body = _body(tmp_path, "#Widget ships today.\n")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize(
    "text",
    ("", "# alpha\n# bravo\n", "---\n", "\n\n"),
    ids=("empty", "comment-only", "separator-only", "blank-only"),
)
def test_a_name_list_that_names_nothing_is_a_usage_error(
    tmp_path: Path, text: str
) -> None:
    tokens = _tokens(tmp_path, text)
    body = _body(tmp_path, CLEAN_BODY)
    result = _run("--tokens", tokens, body)
    assert result.returncode == 1
    assert result.stdout == ""
    assert "names nothing" in result.stderr
    assert "Traceback" not in result.stderr


def test_no_arguments_is_a_usage_error() -> None:
    result = _run()
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_a_missing_name_list_is_a_usage_error(tmp_path: Path) -> None:
    body = _body(tmp_path, CLEAN_BODY)
    result = _run("--tokens", tmp_path / "absent.txt", body)
    assert result.returncode == 1
    assert "absent.txt" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.skipif(
    CANNOT_MAKE_UNREADABLE, reason="file permissions cannot make a file unreadable"
)
def test_an_unreadable_name_list_is_a_usage_error(tmp_path: Path) -> None:
    tokens = _tokens(tmp_path, "Widget\n")
    tokens.chmod(0)
    body = _body(tmp_path, CLEAN_BODY)
    try:
        result = _run("--tokens", tokens, body)
    finally:
        tokens.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_a_directory_name_list_is_a_usage_error(tmp_path: Path) -> None:
    tokens = tmp_path / "names"
    tokens.mkdir()
    body = _body(tmp_path, CLEAN_BODY)
    result = _run("--tokens", tokens, body)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_a_non_utf8_name_list_is_a_usage_error(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_bytes(b"Widget \xff\n")
    body = _body(tmp_path, CLEAN_BODY)
    result = _run("--tokens", tokens, body)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_a_missing_input_file_is_a_usage_error(tmp_path: Path) -> None:
    result = _run(tmp_path / "absent.md")
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_the_source_guard_sees_a_nested_name_collection() -> None:
    planted = ast.parse(PLANTED_COLLECTION)
    assert _collection_lines(planted) == [1]
    nested = ast.parse(
        "def f():\n"
        "    return {'alpha': 'bravo', 'charlie': 'Widget', 'Acme': 'SuperWidget'}\n"
    )
    assert _collection_lines(nested) == [2]


def test_the_source_guard_sees_a_word_alternation() -> None:
    planted = ast.parse(PLANTED_ALTERNATION)
    assert _alternation_findings(planted) == ["alpha|bravo|charlie"]


def test_the_checker_source_ships_no_name_collection() -> None:
    assert _collection_lines(ast.parse(SOURCE)) == []


def test_the_checker_source_ships_no_word_alternation() -> None:
    assert _alternation_findings(ast.parse(SOURCE)) == []


def test_the_pull_request_template_carries_only_the_fixed_sections() -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    assert "<!" + "--" not in text
    assert _headings(text) == TEMPLATE_SECTIONS
    assert _unknown_template_lines(text) == []
    assert _run(TEMPLATE).returncode == 0


def test_a_planted_comment_in_the_template_fails(tmp_path: Path) -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    planted = _body(tmp_path, text.replace("## Why", "<!-- alpha note -->\n\n## Why"))
    result = _run(planted)
    assert result.returncode == 2
    assert "HTML comment" in result.stdout


def test_a_planted_note_line_in_the_template_fails() -> None:
    text = TEMPLATE.read_text(encoding="utf-8") + "A note about alpha.\n"
    assert _unknown_template_lines(text) == ["A note about alpha."]
    assert _headings(text) == TEMPLATE_SECTIONS
