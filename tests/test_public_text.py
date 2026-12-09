"""The public text checker flags process vocabulary, a dash and a trailer.

The checker is driven as a user runs it: a real process, a body file and the
exit status. Each process term in the rule is proven on its own body, so a term
dropped from the tool fails here instead of shrinking the check. The private
name list is exercised both with a file and without one, because a clean
checkout has no list to supply.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "check_public_text.py"

# The process vocabulary the rule names. Kept here as a specification, not
# imported from the tool, so a deletion in the tool is a test failure.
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

CLEAN_BODY = (
    "Add the counts page\n"
    "\n"
    "The page lists two numbers and the command that regenerates them.\n"
    "Nothing else changes.\n"
)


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


@pytest.mark.parametrize("term", PROCESS_TERMS)
def test_each_process_term_fails_and_names_its_line(
    tmp_path: Path, term: str
) -> None:
    body = tmp_path / "body.md"
    body.write_text(
        f"Update the page\n\nThe paragraph mentions {term} once.\n",
        encoding="utf-8",
    )
    result = _run(body)
    assert result.returncode == 2
    assert f"{body}:3:" in result.stdout
    assert "process vocabulary" in result.stdout
    assert term in result.stdout.lower()


def test_the_em_dash_character_fails(tmp_path: Path) -> None:
    body = tmp_path / "body.md"
    body.write_text(
        "Update the page\n\nThe range goes from one \u2014 to two.\n",
        encoding="utf-8",
    )
    result = _run(body)
    assert result.returncode == 2
    assert f"{body}:3:" in result.stdout
    assert "em dash" in result.stdout


def test_a_co_authored_by_trailer_fails(tmp_path: Path) -> None:
    body = tmp_path / "body.md"
    body.write_text(
        "Update the page\n"
        "\n"
        "Co-authored-by: A. Person <person@example.com>\n",
        encoding="utf-8",
    )
    result = _run(body)
    assert result.returncode == 2
    assert f"{body}:3:" in result.stdout
    assert "co-authored-by trailer" in result.stdout


def test_a_gateway_and_a_benign_sentence_pass(tmp_path: Path) -> None:
    body = tmp_path / "body.md"
    body.write_text(
        "The gateway forwards requests to the upstream service.\n",
        encoding="utf-8",
    )
    result = _run(body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_hyphenated_compound_passes(tmp_path: Path) -> None:
    body = tmp_path / "body.md"
    body.write_text(
        "A delegation-free sentence stays clean.\n",
        encoding="utf-8",
    )
    result = _run(body)
    assert result.returncode == 0


def test_a_url_is_never_scanned(tmp_path: Path) -> None:
    body = tmp_path / "body.md"
    body.write_text(
        "See https://example.com/panel/review-round and example.com/seat.\n",
        encoding="utf-8",
    )
    result = _run(body)
    assert result.returncode == 0


def test_a_private_name_list_is_honoured_when_supplied(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_text("# a private list\n\nwidget\n", encoding="utf-8")
    body = tmp_path / "body.md"
    body.write_text("Widget shipped today.\n", encoding="utf-8")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 2
    assert f"{body}:1:" in result.stdout
    assert "blocked name" in result.stdout
    assert "widget" in result.stdout.lower()


def test_a_private_name_is_not_flagged_when_no_list_is_supplied(
    tmp_path: Path,
) -> None:
    body = tmp_path / "body.md"
    body.write_text("Widget shipped today.\n", encoding="utf-8")
    result = _run(body)
    assert result.returncode == 0
    assert result.stdout == ""


def test_a_private_name_matches_only_as_a_whole_word(tmp_path: Path) -> None:
    tokens = tmp_path / "names.txt"
    tokens.write_text("widget\n", encoding="utf-8")
    body = tmp_path / "body.md"
    body.write_text("Widgetry shipped today.\n", encoding="utf-8")
    result = _run("--tokens", tokens, body)
    assert result.returncode == 0


def test_no_arguments_is_a_usage_error() -> None:
    result = _run()
    assert result.returncode == 1


def test_a_missing_name_list_is_a_usage_error(tmp_path: Path) -> None:
    body = tmp_path / "body.md"
    body.write_text(CLEAN_BODY, encoding="utf-8")
    result = _run("--tokens", tmp_path / "absent.txt", body)
    assert result.returncode == 1


def test_a_missing_input_file_is_a_usage_error(tmp_path: Path) -> None:
    result = _run(tmp_path / "absent.md")
    assert result.returncode == 1
