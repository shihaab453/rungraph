"""The public text checker flags an em dash, a trailer and private names.

The checker is driven as a user runs it: a real process, a body file and the
exit status. The two objective hazards are pinned in every position the rule
names, the private name list is pinned with and without a file, and every
input failure is pinned as a clean usage error rather than a traceback. One
node reads the checker's own source, so a word list cannot ship there.
"""

from __future__ import annotations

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

CLEAN_BODY = (
    "Add the counts page\n"
    "\n"
    "The page lists two numbers and the command that regenerates them.\n"
    "Nothing else changes.\n"
)

# A sample of the words this checker must not carry. It is a specification
# for the source node below, not a list the checker reads at run time.
PROCESS_SAMPLE = (
    "panel",
    "reviewer",
    "seat",
    "delegate",
    "interrogation",
    "foreman",
    "model",
    "agent",
    "assistant",
)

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


def test_a_clean_neutral_body_passes(tmp_path: Path) -> None:
    body = tmp_path / "body.md"
    body.write_text(CLEAN_BODY, encoding="utf-8")
    result = _run(body)
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize(
    "line",
    (
        "The range goes from one \u2014 to two.",
        "See https://example.com/a\u2014b for details.",
        "See [the notes](https://example.com)\u2014the end.",
    ),
    ids=("plain", "inside-a-url", "after-a-link"),
)
def test_an_em_dash_is_flagged_in_plain_and_link_text(
    tmp_path: Path, line: str
) -> None:
    body = tmp_path / "body.md"
    body.write_text(f"Update the page\n\n{line}\n", encoding="utf-8")
    result = _run(body)
    assert result.returncode == 2
    assert f"{body}:3:" in result.stdout
    assert "em dash" in result.stdout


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
    body = tmp_path / "body.md"
    body.write_text(f"Update the page\n\n{line}\n", encoding="utf-8")
    result = _run(body)
    assert result.returncode == 2
    assert f"{body}:3:" in result.stdout
    assert "co-author trailer" in result.stdout


@pytest.mark.parametrize("text", ("WIDGET shipped today.", "widget shipped today."))
def test_a_private_name_matches_any_case(tmp_path: Path, text: str) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_text("Widget\n", encoding="utf-8")
    body = tmp_path / "body.md"
    body.write_text(text + "\n", encoding="utf-8")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout
    assert "blocked name: Widget" in result.stdout


def test_a_hyphenated_name_matches_its_words(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_text("Acme Widget\n", encoding="utf-8")
    body = tmp_path / "body.md"
    body.write_text("The Acme-Widget release ships today.\n", encoding="utf-8")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout
    assert "blocked name: Acme Widget" in result.stdout


def test_a_private_name_matches_a_hyphen_segment(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_text("Widget\n", encoding="utf-8")
    body = tmp_path / "body.md"
    body.write_text("The acme-widget release ships today.\n", encoding="utf-8")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout


def test_a_name_split_across_a_hard_wrap_is_flagged(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_text("Acme Widget\n", encoding="utf-8")
    body = tmp_path / "body.md"
    body.write_text("The Acme\nWidget release ships today.\n", encoding="utf-8")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout
    assert "blocked name: Acme Widget" in result.stdout


def test_a_private_name_matches_only_as_a_whole_word(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_text("Widget\n", encoding="utf-8")
    body = tmp_path / "body.md"
    body.write_text("Widgetry shipped today.\n", encoding="utf-8")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_private_name_inside_a_url_is_flagged(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_text("Widget\n", encoding="utf-8")
    body = tmp_path / "body.md"
    body.write_text("See https://example.com/widget/page for details.\n", encoding="utf-8")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout


def test_a_private_name_passes_when_no_list_is_supplied(tmp_path: Path) -> None:
    body = tmp_path / "body.md"
    body.write_text("Widget shipped today.\n", encoding="utf-8")
    result = _run(body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_no_arguments_is_a_usage_error() -> None:
    result = _run()
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_a_missing_name_list_is_a_usage_error(tmp_path: Path) -> None:
    body = tmp_path / "body.md"
    body.write_text(CLEAN_BODY, encoding="utf-8")
    result = _run("--tokens", tmp_path / "absent.txt", body)
    assert result.returncode == 1
    assert "absent.txt" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.skipif(
    CANNOT_MAKE_UNREADABLE, reason="file permissions cannot make a file unreadable"
)
def test_an_unreadable_name_list_is_a_usage_error(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_text("Widget\n", encoding="utf-8")
    tokens.chmod(0)
    body = tmp_path / "body.md"
    body.write_text(CLEAN_BODY, encoding="utf-8")
    try:
        result = _run("--tokens", tokens, body)
    finally:
        tokens.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_a_directory_name_list_is_a_usage_error(tmp_path: Path) -> None:
    tokens = tmp_path / "names"
    tokens.mkdir()
    body = tmp_path / "body.md"
    body.write_text(CLEAN_BODY, encoding="utf-8")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_a_non_utf8_name_list_is_a_usage_error(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_bytes(b"Widget \xff\n")
    body = tmp_path / "body.md"
    body.write_text(CLEAN_BODY, encoding="utf-8")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_a_missing_input_file_is_a_usage_error(tmp_path: Path) -> None:
    result = _run(tmp_path / "absent.md")
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_the_source_ships_no_word_list() -> None:
    for word in PROCESS_SAMPLE:
        assert re.search(rf"\b{re.escape(word)}\b", SOURCE, re.IGNORECASE) is None, word


def test_the_pull_request_template_carries_the_fixed_sections() -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    headings = re.findall(r"(?m)^## (.+)$", text)
    assert tuple(headings) == TEMPLATE_SECTIONS
    assert _run(TEMPLATE).returncode == 0
