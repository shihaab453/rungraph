"""Read-only queries over a derived SQLite cache."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from runevidence.cli import main


def test_db_query_is_read_only_and_bounded(tmp_path: Path, capsys):
    database = tmp_path / "cache.sqlite"
    assert main(["db-export", "examples/generic-experiment", "--output", str(database)]) == 0
    capsys.readouterr()
    assert main(["db-query", "--db", str(database), "--sql", "select id from runs order by id"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["columns"] == ["id"]
    assert [row[0] for row in data["rows"]] == ["run-baseline", "run-tuned"]
    assert data["truncated"] is False

    assert main(["db-query", "--db", str(database), "--sql", "delete from runs"]) == 2
    assert "only SELECT/WITH" in json.loads(capsys.readouterr().out)["error"]


def test_db_query_limit_reports_truncated_rows(tmp_path: Path, capsys):
    database = tmp_path / "cache.sqlite"
    assert main(["db-export", "examples/generic-experiment", "--output", str(database)]) == 0
    capsys.readouterr()
    statement = "select id from runs order by id"

    assert main(["db-query", "--db", str(database), "--sql", statement, "--limit", "2"]) == 0
    complete = json.loads(capsys.readouterr().out)
    assert [row[0] for row in complete["rows"]] == ["run-baseline", "run-tuned"]
    assert complete["truncated"] is False

    assert main(["db-query", "--db", str(database), "--sql", statement, "--limit", "1"]) == 0
    truncated = json.loads(capsys.readouterr().out)
    assert [row[0] for row in truncated["rows"]] == ["run-baseline"]
    assert truncated["truncated"] is True


def test_db_query_reports_a_decode_failure_with_the_fixed_marker(tmp_path: Path, capsys):
    database = tmp_path / "cache.sqlite"
    assert main(["db-export", "examples/generic-experiment", "--output", str(database)]) == 0
    capsys.readouterr()
    connection = sqlite3.connect(database)
    try:
        connection.execute("update results set value=CAST(x'ff' AS TEXT) where rowid=1")
        connection.commit()
    finally:
        connection.close()
    assert main(["db-query", "--db", str(database), "--sql", "select value from results where rowid=1"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["error"] == "database-unreadable"
    assert "could not decode" not in json.dumps(data).lower()


def test_db_query_reports_a_corrupt_file_with_the_fixed_marker(tmp_path: Path, capsys):
    database = tmp_path / "cache.sqlite"
    database.write_bytes(b"not a sqlite database")
    assert main(["db-query", "--db", str(database), "--sql", "select count(*) from runs"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["error"] == "database-unreadable"


@pytest.mark.parametrize(
    "name",
    (
        "cache#1.sqlite",
        pytest.param(
            "cache?1.sqlite",
            marks=pytest.mark.skipif(
                os.name == "nt", reason="'?' is not a legal Windows filename character"
            ),
        ),
        "cache%1.sqlite",
        "cache&1.sqlite",
        "cache 1.sqlite",
    ),
)
def test_db_query_uri_metacharacters(tmp_path: Path, capsys, name):
    base = tmp_path / "base.sqlite"
    assert main(["db-export", "examples/generic-experiment", "--output", str(base)]) == 0
    capsys.readouterr()
    database = tmp_path / name
    database.write_bytes(base.read_bytes())
    assert main(["db-query", "--db", str(database), "--sql", "select count(*) from runs"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["rows"] == [[2]]
