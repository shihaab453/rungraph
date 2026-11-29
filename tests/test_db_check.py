"""Checks between a derived SQLite cache and its manifest."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from runevidence.cli import main

MANIFEST = Path("examples/generic-experiment")


def test_db_check_matches_after_export_and_detects_drift(tmp_path: Path, capsys):
    database = tmp_path / "cache.sqlite"
    assert main(["db-export", str(MANIFEST), "--output", str(database)]) == 0
    capsys.readouterr()
    assert main(["db-check", str(MANIFEST), "--db", str(database), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    (tmp_path / "copy").mkdir()
    for name in ("runevidence.json",):
        (tmp_path / "copy" / name).write_bytes((MANIFEST / name).read_bytes())
    document = json.loads((tmp_path / "copy" / "runevidence.json").read_text())
    document["results"] = document["results"][:1]
    (tmp_path / "copy" / "runevidence.json").write_text(json.dumps(document))
    assert main(["db-check", str(tmp_path / "copy"), "--db", str(database), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["mismatches"][0]["table"] == "meta"


def test_db_check_detects_relationship_and_reference_drift(tmp_path: Path, capsys):
    database = tmp_path / "cache.sqlite"
    assert main(["db-export", str(MANIFEST), "--output", str(database)]) == 0
    capsys.readouterr()
    connection = sqlite3.connect(database)
    try:
        connection.execute("delete from relationships where source='run-tuned'")
        connection.commit()
    finally:
        connection.close()
    assert main(["db-check", str(MANIFEST), "--db", str(database), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert any(item["table"] == "relationships" for item in data["mismatches"])


def test_db_check_detects_value_drift(tmp_path: Path, capsys):
    database = tmp_path / "cache.sqlite"
    assert main(["db-export", str(MANIFEST), "--output", str(database)]) == 0
    capsys.readouterr()
    connection = sqlite3.connect(database)
    try:
        connection.execute("update results set value='0.1' where rowid=1")
        connection.commit()
    finally:
        connection.close()
    assert main(["db-check", str(MANIFEST), "--db", str(database), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert any(item["table"] == "results" for item in data["mismatches"])


def test_db_check_reports_a_missing_meta_table_as_drift(tmp_path: Path, capsys):
    database = tmp_path / "cache.sqlite"
    assert main(["db-export", str(MANIFEST), "--output", str(database)]) == 0
    capsys.readouterr()
    connection = sqlite3.connect(database)
    try:
        connection.execute("drop table meta")
        connection.commit()
    finally:
        connection.close()
    assert main(["db-check", str(MANIFEST), "--db", str(database), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["mismatches"][0] == {"table": "meta", "reason": "manifest-changed"}
    assert "Traceback" not in json.dumps(data)


def test_db_check_returns_the_fixed_marker_for_an_unreadable_cache(tmp_path: Path, capsys):
    database = tmp_path / "cache.sqlite"
    assert main(["db-export", str(MANIFEST), "--output", str(database)]) == 0
    capsys.readouterr()
    connection = sqlite3.connect(database)
    try:
        connection.execute("update meta set value=CAST(x'ff' AS TEXT) where key='manifest_sha256'")
        connection.commit()
    finally:
        connection.close()
    assert main(["db-check", str(MANIFEST), "--db", str(database), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["mismatches"][0]["table"] == "meta"

    database.write_bytes(b"not a sqlite database")
    assert main(["db-check", str(MANIFEST), "--db", str(database), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["mismatches"][0] == {"table": "meta", "reason": "manifest-changed"}
    assert "not a sqlite" not in json.dumps(data)


def test_db_check_keeps_the_not_found_marker_in_both_modes(tmp_path: Path, capsys):
    missing = tmp_path / "missing.sqlite"
    assert main(["db-check", str(MANIFEST), "--db", str(missing), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == "database-not-found"
    assert main(["db-check", str(MANIFEST), "--db", str(missing)]) == 2
    lines = capsys.readouterr().out.splitlines()
    assert lines == ["ERROR: database-not-found"]
