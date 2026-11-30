"""Bounded round-trip import from a derived SQLite manifest cache."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from pathlib import Path

import pytest

from runevidence import db_import
from runevidence.cli import main

EXAMPLES = ("generic-experiment", "hydra-sweep", "wandb-summary", "dogfood-mlp-sweep")


def _export(root: Path, database: Path, capsys) -> None:
    assert main(["db-export", str(root), "--output", str(database)]) == 0
    capsys.readouterr()


def _import(database: Path, output: Path, capsys, *, force: bool = False) -> tuple[int, dict]:
    argv = ["db-import", "--db", str(database), "--output", str(output), "--json"]
    if force:
        argv.append("--force")
    code = main(argv)
    return code, json.loads(capsys.readouterr().out)


def _manifest_text(metadata: str) -> str:
    return (
        '{"schema_version": "0.1", "project": {"id": "p", "name": "n", '
        f'"metadata": {metadata}}}}}'
    )


def _cache_for(tmp_path: Path, text: str, capsys, name: str = "cache.sqlite") -> tuple[Path, Path]:
    source = tmp_path / "source" / "runevidence.json"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(text)
    database = tmp_path / name
    _export(source.parent, database, capsys)
    return database, source


def _edit(database: Path, statement: str, parameters: tuple = ()) -> None:
    connection = sqlite3.connect(database)
    try:
        connection.execute(statement, parameters)
        connection.commit()
    finally:
        connection.close()


def _set_hash(database: Path, value: str, key: str = "manifest_sha256") -> None:
    _edit(database, "update meta set value=? where key=?", (value, key))


def _target_copy(source: Path, target: Path) -> None:
    target.write_bytes(source.read_bytes())


def test_db_import_round_trips_and_refuses_overwrite(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "imported.json"
    _export(source, database, capsys)
    code, data = _import(database, target, capsys)
    assert code == 0
    assert data["counts"]["runs"] == 2
    from runevidence.manifest import load_manifest

    loaded = load_manifest(target)
    assert len(loaded.manifest.runs) == 2
    assert len(loaded.manifest.results) == 2
    before = target.read_bytes()
    code, data = _import(database, target, capsys)
    assert code == 2
    assert data["exit_code"] == 2
    assert target.read_bytes() == before


def test_db_import_new_path_authors_without_backup(tmp_path: Path, capsys):
    source = Path("examples/dogfood-mlp-sweep/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "new.json"
    _export(source.parent, database, capsys)
    code, data = _import(database, target, capsys)
    assert code == 0
    assert data["counts"]["results"] == 6
    assert not target.with_name(target.name + ".bak").exists()
    from runevidence.manifest import load_manifest

    values = [result.value for result in load_manifest(target).manifest.results]
    assert any(isinstance(value, float) and math.isnan(value) for value in values)


@pytest.mark.parametrize("name", EXAMPLES)
def test_db_import_force_round_trips_committed_examples(tmp_path: Path, capsys, name):
    source = Path("examples") / name / "runevidence.json"
    database = tmp_path / "cache.sqlite"
    authored = tmp_path / "new.json"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    code, _ = _import(database, authored, capsys)
    assert code == 0
    _target_copy(source, target)
    code, data = _import(database, target, capsys, force=True)
    assert code == 0
    assert target.read_bytes() == authored.read_bytes()
    backup = target.with_name(target.name + ".bak")
    assert backup.read_bytes() == source.read_bytes()
    assert data["backup"] == str(backup)


def test_db_import_force_accepts_unsorted_parameter_keys(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    document = json.loads(source.read_text())
    assert list(document["runs"][0]["params"]) != sorted(document["runs"][0]["params"])
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    code, _ = _import(database, target, capsys, force=True)
    assert code == 0


def test_db_import_refuses_an_edited_cache_row(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    _edit(database, "update results set value='99.5' where rowid=1")
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == "db-import: cache content does not match the destination document."
    assert target.read_bytes() == source.read_bytes()
    assert not target.with_name(target.name + ".bak").exists()


@pytest.mark.parametrize(
    ("stored", "edited"),
    (
        ("true", "1"),
        ("0", "false"),
        ("1", "1.0"),
        ("-0.0", "0.0"),
    ),
)
def test_db_import_refuses_scalar_type_changes(tmp_path: Path, capsys, stored, edited):
    database, source = _cache_for(tmp_path, _manifest_text('{"flag": ' + stored + "}"), capsys)
    target = tmp_path / "target.json"
    _target_copy(source, target)
    _edit(database, "update project set metadata=?", ('{"flag": ' + edited + "}",))
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == "db-import: cache content does not match the destination document."
    assert target.read_bytes() == source.read_bytes()


def test_db_import_refuses_a_token_outside_the_result_value(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    _edit(database, "update artifacts set metadata=? where rowid=1", ('{"token": NaN}',))
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == "db-import: cache could not be read."
    assert target.read_bytes() == source.read_bytes()


def test_db_import_refuses_an_overflowing_result_value(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    _edit(database, "update results set value='1e400' where rowid=1")
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == "db-import: cache could not be read."


@pytest.mark.parametrize(
    "statement",
    (
        "delete from meta where key='manifest_sha256'",
        "update meta set value='abc' where key='manifest_sha256'",
        "update meta set value=replace(value, 'a', 'z') where key='manifest_sha256'",
    ),
)
def test_db_import_refuses_an_unverifiable_hash(tmp_path: Path, capsys, statement):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    _edit(database, statement)
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == (
        "db-import: cache has no verifiable source hash; refusing to replace an "
        "existing destination."
    )
    assert target.read_bytes() == source.read_bytes()


def test_db_import_refuses_a_stale_hash(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    target.write_bytes(source.read_bytes() + b"\n")
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == "db-import: cache does not match the destination."
    assert not target.with_name(target.name + ".bak").exists()


def test_db_import_refuses_a_wrong_or_unknown_cache_kind(tmp_path: Path, capsys):
    from runevidence.rungraph_cli import main as rungraph_main

    workspace = Path("examples/workspace-study")
    database = tmp_path / "workspace.sqlite"
    assert rungraph_main(["db-export", str(workspace), "--output", str(database)]) == 0
    capsys.readouterr()
    target = tmp_path / "target.json"
    target.write_bytes(b"{}")
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == "db-import: cache is a workspace export, not a manifest export."

    _set_hash(database, "whatever", "format")
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == (
        "db-import: cache is neither a manifest export nor a workspace export."
    )


def test_db_import_refuses_an_unsupported_schema_on_a_new_path(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _set_hash(database, "0.99", "schema_version")
    code, data = _import(database, target, capsys)
    assert code == 2
    assert data["error"] == "db-import: cache schema version is not supported."
    assert not target.exists()


def test_db_import_reports_a_missing_meta_row_with_the_fixed_text(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "out.json"
    _export(source, database, capsys)
    _edit(database, "delete from meta where key='schema_version'")
    code, data = _import(database, target, capsys)
    assert code == 2
    assert data["error"] == "db-import: cache schema version is not supported."
    assert "schema_version" not in json.dumps(data)
    assert not target.exists()


def test_db_import_reports_a_missing_meta_table_with_the_fixed_text(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "out.json"
    _export(source, database, capsys)
    _edit(database, "drop table meta")
    code, data = _import(database, target, capsys)
    assert code == 2
    assert data["error"] == "db-import: cache could not be read."
    assert not target.exists()


def test_db_import_refuses_an_invalid_destination(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    _export(source.parent, database, capsys)
    text = source.read_text()
    candidates = {
        "duplicate": text.replace(
            '"schema_version": "0.1",', '"schema_version": "0.1", "project": {"id": "x"},', 1
        ),
        "digits": text.replace(
            '"params": {', '"params": {"big": ' + "1" * 5000 + ", ", 1
        ),
        "type": text.replace('"project": {', '"project": [],', 1),
    }
    for name, text in candidates.items():
        target = tmp_path / f"{name}.json"
        target.write_text(text)
        _set_hash(database, hashlib.sha256(target.read_bytes()).hexdigest())
        code, data = _import(database, target, capsys, force=True)
        assert code == 2, name
        assert data["error"] == "db-import: destination is not a valid manifest.", name
        assert target.read_text() == text, name


def test_db_import_refuses_a_lone_surrogate_destination(tmp_path: Path, capsys):
    text = (
        '{"schema_version": "0.1", "project": {"id": "p", "name": "n", '
        '"metadata": {"x": "\\ud800"}}}'
    )
    database, source = _cache_for(tmp_path, text, capsys)
    target = tmp_path / "target.json"
    _target_copy(source, target)
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == "db-import: document comparison or serialization failed."
    assert "\\ud800" not in json.dumps(data)


def test_db_import_reports_a_vanished_destination(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    original = db_import._read_before

    def vanished(path):
        path.unlink()
        return original(path)

    monkeypatch.setattr(db_import, "_read_before", vanished)
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == "db-import: destination is missing or unreadable."
    assert not target.exists()


def test_db_import_refuses_a_destination_changed_during_the_backup(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    original = db_import._write_backup

    def changed(output, before):
        backup = original(output, before)
        output.write_bytes(before + b"\n")
        return backup

    monkeypatch.setattr(db_import, "_write_backup", changed)
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == (
        "db-import: destination changed before replacement; nothing was replaced."
    )
    assert target.read_bytes() == source.read_bytes() + b"\n"
    backup = target.with_name(target.name + ".bak")
    assert backup.read_bytes() == source.read_bytes()
    assert not list(tmp_path.glob(".target.json*"))


def test_db_import_refuses_a_backup_that_does_not_match(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    original = db_import._write_backup

    def raced(output, before):
        output.write_bytes(before + b"x")
        try:
            return original(output, before)
        finally:
            output.write_bytes(before)

    monkeypatch.setattr(db_import, "_write_backup", raced)
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == (
        "db-import: backup does not match the destination bytes; nothing was replaced."
    )
    assert target.read_bytes() == source.read_bytes()
    assert not target.with_name(target.name + ".bak").exists()


def test_db_import_reports_an_unreadable_backup(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    real_read_bytes = Path.read_bytes

    def read_bytes(path):
        if path.name.startswith(target.name + ".bak"):
            raise OSError("backup is unreadable")
        return real_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == (
        "db-import: could not create or verify the backup; nothing was replaced."
    )
    assert target.read_bytes() == source.read_bytes()
    assert not target.with_name(target.name + ".bak").exists()


def test_db_import_refuses_a_truncated_backup(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    real_read_bytes = Path.read_bytes

    def read_bytes(path):
        data = real_read_bytes(path)
        if path.name.startswith(target.name + ".bak"):
            return data[:5]
        return data

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == (
        "db-import: backup does not match the destination bytes; nothing was replaced."
    )
    assert not target.with_name(target.name + ".bak").exists()


def test_db_import_refuses_a_destination_that_appeared(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    original = db_import._serialize

    def appear(manifest):
        target.write_bytes(b"appeared")
        return original(manifest)

    monkeypatch.setattr(db_import, "_serialize", appear)
    code, data = _import(database, target, capsys)
    assert code == 2
    assert data["error"] == (
        "db-import: destination appeared after the import started; nothing was written."
    )
    assert target.read_bytes() == b"appeared"
    assert not target.with_name(target.name + ".bak").exists()


def test_db_import_text_mode_prints_one_fixed_line(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    _edit(database, "update results set value='1' where rowid=1")
    capsys.readouterr()
    assert main(["db-import", "--db", str(database), "--output", str(target), "--force"]) == 2
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "ERROR: db-import: cache content does not match the destination document.",
        "Nothing was written.",
    ]


@pytest.mark.parametrize(
    "name",
    (
        "a#b.sqlite",
        pytest.param(
            "a?b.sqlite",
            marks=pytest.mark.skipif(
                os.name == "nt", reason="'?' is not a legal Windows filename character"
            ),
        ),
        "a%b.sqlite",
        "a&b.sqlite",
        "a b.sqlite",
    ),
)
def test_db_import_uri_metacharacters(tmp_path: Path, capsys, name):
    source = Path("examples/generic-experiment/runevidence.json")
    base = tmp_path / "base.sqlite"
    _export(source.parent, base, capsys)
    database = tmp_path / name
    database.write_bytes(base.read_bytes())
    if "#" in name:
        decoy = tmp_path / "a"
        decoy.write_bytes(b"not sqlite")
    assert main(["db-check", str(source.parent), "--db", str(database), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert main(["db-query", "--db", str(database), "--sql", "select count(*) from runs"]) == 0
    assert json.loads(capsys.readouterr().out)["rows"] == [[2]]
    target = tmp_path / "target.json"
    code, data = _import(database, target, capsys)
    assert code == 0
    assert data["counts"]["runs"] == 2
    if "#" in name:
        assert decoy.read_bytes() == b"not sqlite"
