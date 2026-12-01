"""Bounded round-trip import from a derived SQLite manifest cache."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from runevidence import db_export, db_import
from runevidence.cli import main

EXAMPLES = ("generic-experiment", "hydra-sweep", "wandb-summary", "dogfood-mlp-sweep")

posix_only = pytest.mark.skipif(
    os.name == "nt",
    reason="POSIX-only: Windows refuses to rename a file while its descriptor is open",
)

try:
    import fcntl

    _FCNTL_FLOCK = hasattr(fcntl, "flock")
except ImportError:  # pragma: no cover - Windows and hosts without fcntl
    _FCNTL_FLOCK = False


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
    assert _private_dirs(tmp_path) == []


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

    def changed(stage, before):
        backup = original(stage, before)
        target.write_bytes(before + b"\n")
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

    def corrupt(stage):
        (stage.path / "backup.bak").write_bytes(b"not the destination bytes")

    monkeypatch.setattr(db_import, "_before_private_backup_readback", corrupt)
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

    def unreadable(fd, limit):
        raise OSError("backup is unreadable")

    monkeypatch.setattr(db_import, "_read_exact", unreadable)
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

    def truncated(fd, limit):
        return b"short"

    monkeypatch.setattr(db_import, "_read_exact", truncated)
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


# ---------------------------------------------------------------------------
# Private staging directory containment
# ---------------------------------------------------------------------------


def _private_dirs(root: Path) -> list[Path]:
    return sorted(p for p in root.glob(".runevidence-stage-*") if p.is_dir())


def _import_lines(database: Path, output: Path, capsys, *, force: bool = True) -> tuple[int, list[str]]:
    argv = ["db-import", "--db", str(database), "--output", str(output)]
    if force:
        argv.append("--force")
    code = main(argv)
    return code, capsys.readouterr().out.splitlines()


def _corrupt_after_backup(target: Path, action) -> object:
    original = db_import._write_backup

    def wrapper(stage, before):
        path = original(stage, before)
        action(target, before)
        return path

    return wrapper


def test_staged_file_zero_pair_leaves_directory(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    real_fstat = db_import._stage_fstat
    real_lstat = db_export._stage_lstat
    rmdirs: list = []
    publishes: list = []
    calls = {"fstat": 0, "lstat": 0}

    def fstat(fd):
        info = real_fstat(fd)
        calls["fstat"] += 1
        if calls["fstat"] == 1:
            return stat_result(stat.S_IFREG, 0, 0)
        return info

    def lstat(path, *, dir_fd=None):
        info = real_lstat(path, dir_fd=dir_fd)
        if dir_fd is not None:
            calls["lstat"] += 1
            if calls["lstat"] <= 2:
                return stat_result(stat.S_IFREG, 0, 0)
        return info

    monkeypatch.setattr(db_import, "_stage_fstat", fstat)
    monkeypatch.setattr(db_export, "_stage_lstat", lstat)
    monkeypatch.setattr(db_export, "_stage_rmdir", lambda path: rmdirs.append(path))
    monkeypatch.setattr(
        db_import, "_publish", lambda staging, output: publishes.append(output)
    )
    code, lines = _import_lines(database, target, capsys, force=False)
    assert code == 2
    assert lines == [
        "ERROR: db-import: the staging file could not be verified.",
        "Nothing was written.",
    ]
    assert publishes == []
    assert rmdirs == []
    assert not target.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "payload.json").exists()


@posix_only
def test_staged_failure_leaves_a_swapped_foreign_entry(
    tmp_path: Path, capsys, monkeypatch
):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)

    # A write or fsync failure after the private name is swapped for a foreign
    # regular file must leave that entry and the directory untouched.
    def fail(fd):
        (directory,) = _private_dirs(tmp_path)
        staged = directory / "payload.json"
        staged.rename(directory / "payload.kept")
        staged.write_bytes(b"foreign payload")
        raise OSError(5, "input/output error")

    monkeypatch.setattr(db_import, "_stage_fsync", fail)
    code, lines = _import_lines(database, target, capsys, force=False)
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not write the destination.",
        "Nothing was written.",
    ]
    assert not target.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "payload.json").read_bytes() == b"foreign payload"
    assert (directory / "payload.kept").exists()


def test_staged_identity_mismatch_leaves_directory(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    real_name_lstat = db_import._stage_name_lstat

    # Windows cannot rename an open file, so this variant reports a foreign
    # regular pair for the name instead of swapping a real entry. The decision
    # under test is the same: a path pair that differs from the descriptor pair
    # clears ownership and leaves the directory.
    def name_lstat(stage, name):
        info = real_name_lstat(stage, name)
        if name == "payload.json":
            return stat_result(stat.S_IFREG, info.st_dev, info.st_ino + 1)
        return info

    def fail(fd):
        raise OSError(5, "input/output error")

    monkeypatch.setattr(db_import, "_stage_fsync", fail)
    monkeypatch.setattr(db_import, "_stage_name_lstat", name_lstat)
    code, lines = _import_lines(database, target, capsys, force=False)
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not write the destination.",
        "Nothing was written.",
    ]
    assert not target.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "payload.json").exists()


@pytest.mark.parametrize(
    ("module", "name"),
    ((db_export, "_stage_write"), (db_import, "_stage_fsync")),
    ids=("write", "fsync"),
)
def test_staged_real_write_or_fsync_failure_keeps_ownership(
    tmp_path: Path, capsys, monkeypatch, module, name
):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    rmdirs: list = []

    # The real write and fsync failure branches, with the payload never renamed,
    # so nothing but the failure itself is under test on any platform.
    def fail(*args):
        raise OSError(5, "input/output error")

    monkeypatch.setattr(module, name, fail)
    real_rmdir = db_export._stage_rmdir
    monkeypatch.setattr(
        db_export,
        "_stage_rmdir",
        lambda path: (rmdirs.append(path), real_rmdir(path)),
    )
    code, lines = _import_lines(database, target, capsys, force=False)
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not write the destination.",
        "Nothing was written.",
    ]
    assert not target.exists()
    assert _private_dirs(tmp_path) == []
    (removed,) = rmdirs
    assert not removed.exists()


def stat_result(mode: int, device: int, inode: int):
    from types import SimpleNamespace

    return SimpleNamespace(
        st_mode=mode, st_dev=device, st_ino=inode, st_size=0, st_mtime_ns=0
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX private directory modes")
def test_umask_preserves_delivered_modes(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment")
    modes: list[int] = []
    real_import = db_import._private_stage
    real_export = db_export._private_stage

    def record_import(output, text):
        stage = real_import(output, text)
        modes.append(stat.S_IMODE(db_export._stage_fstat(stage.fd).st_mode))
        return stage

    def record_export(output, text):
        stage = real_export(output, text)
        modes.append(stat.S_IMODE(db_export._stage_fstat(stage.fd).st_mode))
        return stage

    monkeypatch.setattr(db_import, "_private_stage", record_import)
    monkeypatch.setattr(db_export, "_private_stage", record_export)

    for umask in (0o022, 0o077, 0o027):
        modes.clear()
        database = tmp_path / f"cache-{umask}.sqlite"
        target = tmp_path / f"out-{umask}.json"
        old = os.umask(umask)
        try:
            _export(source, database, capsys)
            code, _ = _import(database, target, capsys)
            assert code == 0
            _target_copy(source / "runevidence.json", target)
            code, _ = _import(database, target, capsys, force=True)
            assert code == 0
        finally:
            os.umask(old)
        assert modes == [0o700, 0o700, 0o700]
        assert stat.S_IMODE(target.stat().st_mode) == 0o666 & ~umask
        backup = target.with_name(target.name + ".bak")
        assert stat.S_IMODE(backup.stat().st_mode) == 0o666 & ~umask
        assert stat.S_IMODE(database.stat().st_mode) == 0o644 & ~umask


@pytest.mark.skipif(os.name == "nt", reason="umask does not restrict a Windows directory")
@pytest.mark.parametrize("umask", (0o200, 0o400, 0o777))
def test_umask_refuses_an_unusable_private_directory(tmp_path: Path, capsys, umask):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "out.json"
    _export(source.parent, database, capsys)
    old = os.umask(umask)
    try:
        code = main(["db-import", "--db", str(database), "--output", str(target)])
        lines = capsys.readouterr().out.splitlines()
        leftovers = _private_dirs(tmp_path)
    finally:
        os.umask(old)
        for directory in _private_dirs(tmp_path):
            os.chmod(directory, 0o700)
            shutil.rmtree(directory, ignore_errors=True)
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not write the destination.",
        "Nothing was written.",
    ]
    assert not target.exists()
    assert leftovers != []


def test_import_missing_parent_write_text(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    _export(source.parent, database, capsys)
    output = tmp_path / "missing" / "out.json"
    with pytest.raises(ValueError) as record:
        db_import.import_sqlite(database, output)
    assert str(record.value) == db_import.WRITE_FAILED
    assert not output.parent.exists()


@pytest.mark.skipif(
    os.name != "posix" or not hasattr(os, "O_DIRECTORY") or not _FCNTL_FLOCK,
    reason="the manifest writer lock needs POSIX, O_DIRECTORY and fcntl.flock",
)
def test_import_missing_parent_lock_text(tmp_path: Path, capsys):
    from runevidence import cli

    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    _export(source.parent, database, capsys)
    output = tmp_path / "missing" / "out.json"
    capsys.readouterr()

    def unavailable():
        return True

    assert cli._directory_flock_available()
    code = main(["db-import", "--db", str(database), "--output", str(output)])
    lines = capsys.readouterr().out.splitlines()
    assert code == 2
    assert lines == [cli.LOCK_UNAVAILABLE_TEXT]
    assert not output.parent.exists()


def test_import_missing_parent_no_lock_text(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    _export(source.parent, database, capsys)
    output = tmp_path / "missing" / "out.json"
    capsys.readouterr()
    monkeypatch.delattr(os, "O_DIRECTORY", raising=False)
    code = main(["db-import", "--db", str(database), "--output", str(output)])
    lines = capsys.readouterr().out.splitlines()
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not write the destination.",
        "Nothing was written.",
    ]
    assert not output.parent.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows-only writer-lock predicate")
def test_import_missing_parent_windows_text(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    _export(source.parent, database, capsys)
    output = tmp_path / "missing" / "out.json"
    capsys.readouterr()
    code = main(["db-import", "--db", str(database), "--output", str(output)])
    lines = capsys.readouterr().out.splitlines()
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not write the destination.",
        "Nothing was written.",
    ]
    assert not output.parent.exists()


def _force_target(tmp_path: Path, capsys) -> tuple[Path, Path, Path]:
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    return database, target, source


def test_import_suffix_after_backup_destination_changed(
    tmp_path: Path, capsys, monkeypatch
):
    database, target, source = _force_target(tmp_path, capsys)
    monkeypatch.setattr(
        db_import,
        "_write_backup",
        _corrupt_after_backup(target, lambda path, before: path.write_bytes(before + b"\n")),
    )
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == [
        "ERROR: db-import: destination changed before replacement; nothing was replaced."
    ]
    assert target.read_bytes() == source.read_bytes() + b"\n"
    assert target.with_name(target.name + ".bak").read_bytes() == source.read_bytes()


def test_import_suffix_after_backup_destination_missing(
    tmp_path: Path, capsys, monkeypatch
):
    database, target, source = _force_target(tmp_path, capsys)
    monkeypatch.setattr(
        db_import,
        "_write_backup",
        _corrupt_after_backup(target, lambda path, before: path.unlink()),
    )
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == ["ERROR: db-import: destination is missing or unreadable."]
    assert not target.exists()
    assert target.with_name(target.name + ".bak").read_bytes() == source.read_bytes()


def test_import_suffix_after_backup_destination_not_regular(
    tmp_path: Path, capsys, monkeypatch
):
    database, target, source = _force_target(tmp_path, capsys)
    referent = tmp_path / "referent.json"
    referent.write_bytes(source.read_bytes())

    def swap(path, before):
        path.unlink()
        os.symlink(referent, path)

    monkeypatch.setattr(
        db_import, "_write_backup", _corrupt_after_backup(target, swap)
    )
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == ["ERROR: db-import: destination is not a regular file."]
    assert referent.read_bytes() == source.read_bytes()
    assert target.with_name(target.name + ".bak").read_bytes() == source.read_bytes()


def test_import_suffix_after_backup_staging_recheck(
    tmp_path: Path, capsys, monkeypatch
):
    database, target, source = _force_target(tmp_path, capsys)

    def swap(path, before):
        (directory,) = _private_dirs(tmp_path)
        staged = directory / "payload.json"
        staged.unlink()
        staged.write_bytes(b"foreign payload")

    monkeypatch.setattr(
        db_import, "_write_backup", _corrupt_after_backup(target, swap)
    )
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == ["ERROR: db-import: the staging file could not be verified."]
    assert target.read_bytes() == source.read_bytes()
    assert target.with_name(target.name + ".bak").read_bytes() == source.read_bytes()


def test_new_path_link_success_and_appearance(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    _export(source.parent, database, capsys)
    staged = tmp_path / "staged"
    staged.write_bytes(b"linked bytes")
    output = tmp_path / "linked.json"
    db_import._publish(staged, output)
    assert output.read_bytes() == b"linked bytes"

    def appear(manifest):
        target.write_bytes(b"appeared")
        return original(manifest)

    target = tmp_path / "appeared.json"
    original = db_import._serialize
    monkeypatch.setattr(db_import, "_serialize", appear)
    code, lines = _import_lines(database, target, capsys, force=False)
    assert code == 2
    assert lines == [
        "ERROR: db-import: destination appeared after the import started; nothing was written.",
        "Nothing was written.",
    ]
    assert target.read_bytes() == b"appeared"
    assert not target.with_name(target.name + ".bak").exists()


def test_new_path_returned_link_absent_output(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    monkeypatch.setattr(db_import, "_link", lambda staging, output: None)
    code = main(["db-import", "--db", str(database), "--output", str(target)])
    lines = capsys.readouterr().out.splitlines()
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not confirm the destination was published; "
        "inspect the destination and any backup."
    ]
    assert not target.exists()
    assert not target.with_name(target.name + ".bak").exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "payload.json").exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX FIFO and fork")
def test_fifo_destination_nonblocking(tmp_path: Path, capsys):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    result = tmp_path / "result.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)

    # The child swaps the destination for a FIFO with no writer immediately
    # before the real open. Without O_NONBLOCK it blocks forever here, so the
    # parent kills it and fails this one test instead of the whole session.
    pid = os.fork()
    if pid == 0:
        real = db_import._open_destination

        def swap(path):
            path.unlink()
            os.mkfifo(path)
            return real(path)

        buffer = io.StringIO()
        try:
            db_import._open_destination = swap
            with redirect_stdout(buffer):
                code = main(
                    ["db-import", "--db", str(database), "--output", str(target), "--force"]
                )
            result.write_text(json.dumps({"code": code, "out": buffer.getvalue()}))
        except BaseException as exc:  # pragma: no cover - reported by the parent
            result.write_text(json.dumps({"code": None, "out": repr(exc)}))
        finally:
            os._exit(0)

    deadline = time.monotonic() + 10
    while True:
        done, _ = os.waitpid(pid, os.WNOHANG)
        if done:
            break
        if time.monotonic() >= deadline:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            pytest.fail("the FIFO destination open did not return within 10 s")
        time.sleep(0.01)

    assert result.exists()
    data = json.loads(result.read_text())
    assert data["code"] == 2
    assert data["out"].splitlines() == [
        "ERROR: db-import: destination is not a regular file.",
        "Nothing was written.",
    ]
    assert stat.S_ISFIFO(os.stat(target).st_mode)
    assert _private_dirs(tmp_path) == []


def test_destination_open_failure_classified(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    _export(source.parent, database, capsys)
    for variant, expected in (
        ("absent", db_import.DESTINATION_MISSING),
        ("symlink", db_import.NOT_REGULAR),
        ("unreadable", db_import.DESTINATION_MISSING),
    ):
        target = tmp_path / f"{variant}.json"
        _target_copy(source, target)
        real = db_import._open_destination

        def refused(path, variant=variant):
            if variant == "absent":
                path.unlink()
                raise FileNotFoundError(2, "missing")
            if variant == "symlink":
                path.unlink()
                os.symlink(source, path)
                raise OSError(40, "too many levels of symbolic links")
            raise PermissionError(13, "denied")

        monkeypatch.setattr(db_import, "_open_destination", refused)
        code, data = _import(database, target, capsys, force=True)
        assert code == 2, variant
        assert data["error"] == expected, variant


def test_destination_open_to_lstat_swap(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    real_lstat = db_import._destination_lstat
    calls = {"count": 0}

    # The first observation is the pre-read classification; the next is the
    # path check after the real descriptor is open. A stat seam works on every
    # platform, unlike a real swap of an open file on Windows.
    def lstat(path):
        info = real_lstat(path)
        calls["count"] += 1
        if calls["count"] >= 2:
            return stat_result(stat.S_IFREG, info.st_dev + 7, info.st_ino + 9)
        return info

    monkeypatch.setattr(db_import, "_destination_lstat", lstat)
    monkeypatch.setattr(
        db_import,
        "_destination_read",
        lambda fd, count: pytest.fail("no bytes are read from the replacement"),
    )
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == db_import.NOT_REGULAR
    assert target.read_bytes() == source.read_bytes()


def test_destination_descriptor_type_zero_pair(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    real_lstat = db_import._destination_lstat
    calls = {"lstat": 0}

    def lstat(path):
        info = real_lstat(path)
        calls["lstat"] += 1
        if calls["lstat"] >= 2:
            return stat_result(stat.S_IFREG, 7, 0)
        return info

    monkeypatch.setattr(db_import, "_destination_lstat", lstat)
    monkeypatch.setattr(
        db_import,
        "_destination_fstat",
        lambda fd: stat_result(stat.S_IFIFO, 7, 0),
    )
    monkeypatch.setattr(
        db_import,
        "_destination_read",
        lambda fd, count: pytest.fail("no bytes are read"),
    )
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == db_import.NOT_REGULAR


def test_destination_zero_pair_unreadable(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    _target_copy(source, target)
    real_lstat = db_import._destination_lstat
    calls = {"lstat": 0}

    def lstat(path):
        info = real_lstat(path)
        calls["lstat"] += 1
        if calls["lstat"] >= 2:
            return stat_result(stat.S_IFREG, 0, 0)
        return info

    monkeypatch.setattr(db_import, "_destination_lstat", lstat)
    monkeypatch.setattr(
        db_import, "_destination_fstat", lambda fd: stat_result(stat.S_IFREG, 7, 5)
    )
    monkeypatch.setattr(
        db_import,
        "_destination_read",
        lambda fd, count: pytest.fail("no bytes are read"),
    )
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert data["error"] == db_import.DESTINATION_MISSING


def test_not_regular_destination_refused(tmp_path: Path, short_socket_dir: Path, capsys):
    import socket

    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    _export(source.parent, database, capsys)
    referent = tmp_path / "referent.json"
    referent.write_bytes(source.read_bytes())
    link = tmp_path / "link.json"
    os.symlink(referent, link)
    dangling = tmp_path / "dangling.json"
    os.symlink(tmp_path / "absent.json", dangling)
    directory = tmp_path / "directory.json"
    directory.mkdir()
    cases = [link, dangling, directory]
    socket_path = short_socket_dir / "socket.json"
    if os.name == "posix":
        fifo = tmp_path / "fifo.json"
        os.mkfifo(fifo)
        cases.append(fifo)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(socket_path))
        cases.append(socket_path)
    try:
        for target in cases:
            code, data = _import(database, target, capsys, force=True)
            assert code == 2, target
            assert data["error"] == db_import.NOT_REGULAR, target
        assert referent.read_bytes() == source.read_bytes()
        assert link.is_symlink()
        assert dangling.is_symlink()
        assert directory.is_dir()
        if os.name == "posix":
            assert stat.S_ISFIFO(os.stat(fifo).st_mode)
            assert stat.S_ISSOCK(os.stat(socket_path).st_mode)
        if os.name == "posix":
            code, data = _import(database, Path("/dev/null"), capsys, force=True)
            assert code == 2
            assert data["error"] == db_import.NOT_REGULAR
    finally:
        if os.name == "posix":
            listener.close()


def test_backup_generation_after_retained_bak(tmp_path: Path, capsys):
    database, target, source = _force_target(tmp_path, capsys)
    code, first = _import(database, target, capsys, force=True)
    assert code == 0
    first_backup = target.with_name(target.name + ".bak")
    assert Path(first["backup"]) == first_backup
    first_bytes = first_backup.read_bytes()
    _target_copy(source, target)
    code, second = _import(database, target, capsys, force=True)
    assert code == 0
    assert Path(second["backup"]) == target.with_name(target.name + ".bak.2")
    assert first_backup.read_bytes() == first_bytes
    assert target.with_name(target.name + ".bak.2").exists()


def test_backup_dangling_symlink_generation(tmp_path: Path, capsys):
    database, target, source = _force_target(tmp_path, capsys)
    dangling = target.with_name(target.name + ".bak")
    os.symlink(tmp_path / "absent.json", dangling)
    code, data = _import(database, target, capsys, force=True)
    assert code == 0
    assert Path(data["backup"]) == target.with_name(target.name + ".bak.2")
    assert dangling.is_symlink()
    assert not (tmp_path / "absent.json").exists()


def test_backup_eexist_refused(tmp_path: Path, capsys, monkeypatch):
    database, target, source = _force_target(tmp_path, capsys)
    attempts: list[Path] = []

    def plant(attempt):
        attempts.append(attempt)
        attempt.write_bytes(b"occupied")

    monkeypatch.setattr(db_import, "_before_backup_create", plant)
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not create or verify the backup; nothing was replaced."
    ]
    (attempt,) = attempts
    assert attempt.read_bytes() == b"occupied"
    assert target.read_bytes() == source.read_bytes()


def test_backup_returned_copy_mismatch_kept(tmp_path: Path, capsys, monkeypatch):
    database, target, source = _force_target(tmp_path, capsys)

    def swap(attempt):
        attempt.rename(tmp_path / "old.bak")
        attempt.write_bytes(b"replacement copy")

    monkeypatch.setattr(db_import, "_before_backup_name_check", swap)
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not create or verify the backup; nothing was replaced."
    ]
    assert target.with_name(target.name + ".bak").read_bytes() == b"replacement copy"
    assert target.read_bytes() == source.read_bytes()


def test_backup_published_readback_mismatch(tmp_path: Path, capsys, monkeypatch):
    database, target, source = _force_target(tmp_path, capsys)

    def corrupt(attempt):
        attempt.write_bytes(b"not the destination bytes")

    monkeypatch.setattr(db_import, "_before_published_backup_readback", corrupt)
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == [
        "ERROR: db-import: backup does not match the destination bytes; nothing was replaced."
    ]
    assert target.with_name(target.name + ".bak").exists()
    assert target.read_bytes() == source.read_bytes()


def test_backup_private_long_readback_mismatch(tmp_path: Path, capsys, monkeypatch):
    database, target, source = _force_target(tmp_path, capsys)

    def extend(stage):
        staged = stage.path / "backup.bak"
        staged.write_bytes(staged.read_bytes() + b"extra")

    monkeypatch.setattr(db_import, "_before_private_backup_readback", extend)
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == [
        "ERROR: db-import: backup does not match the destination bytes; nothing was replaced.",
        "Nothing was written.",
    ]
    assert not target.with_name(target.name + ".bak").exists()
    assert target.read_bytes() == source.read_bytes()


def test_backup_published_long_readback_mismatch(tmp_path: Path, capsys, monkeypatch):
    database, target, source = _force_target(tmp_path, capsys)

    def extend(attempt):
        attempt.write_bytes(attempt.read_bytes() + b"extra")

    monkeypatch.setattr(db_import, "_before_published_backup_readback", extend)
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == [
        "ERROR: db-import: backup does not match the destination bytes; nothing was replaced."
    ]
    assert target.with_name(target.name + ".bak").exists()
    assert target.read_bytes() == source.read_bytes()


def test_backup_published_zero_pair(tmp_path: Path, capsys, monkeypatch):
    database, target, source = _force_target(tmp_path, capsys)
    real_open = db_import._stage_open
    real_fstat = db_import._stage_fstat
    real_lstat = db_import._stage_lstat
    copy_fds: set[int] = set()

    def open_(target_name, flags, mode=0o777, *, dir_fd=None):
        fd = real_open(target_name, flags, mode, dir_fd=dir_fd)
        if str(target_name).endswith(".bak"):
            copy_fds.add(fd)
        return fd

    def fstat(fd):
        info = real_fstat(fd)
        if fd in copy_fds:
            return stat_result(stat.S_IFREG, 0, 0)
        return info

    def lstat(path, *, dir_fd=None):
        info = real_lstat(path, dir_fd=dir_fd)
        if str(path).endswith(".bak"):
            return stat_result(stat.S_IFREG, 0, 0)
        return info

    monkeypatch.setattr(db_import, "_stage_open", open_)
    monkeypatch.setattr(db_import, "_stage_fstat", fstat)
    monkeypatch.setattr(db_import, "_stage_lstat", lstat)
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not create or verify the backup; nothing was replaced."
    ]
    assert target.with_name(target.name + ".bak").exists()
    assert target.read_bytes() == source.read_bytes()


def test_backup_source_swap_before_publish(tmp_path: Path, capsys, monkeypatch):
    database, target, source = _force_target(tmp_path, capsys)
    foreign = tmp_path / "foreign.bak"
    foreign.write_bytes(b"foreign source")

    def swap(stage):
        staged = stage.path / "backup.bak"
        os.replace(foreign, staged)

    monkeypatch.setattr(db_import, "_before_backup_source_check", swap)
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not create or verify the backup; nothing was replaced.",
        "Nothing was written.",
    ]
    assert not target.with_name(target.name + ".bak").exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "backup.bak").read_bytes() == b"foreign source"
    assert target.read_bytes() == source.read_bytes()
    assert _private_dirs(tmp_path) != []


def test_backup_source_zero_pair(tmp_path: Path, capsys, monkeypatch):
    database, target, source = _force_target(tmp_path, capsys)
    real_open = db_export._stage_open
    real_fstat = db_import._stage_fstat
    real_lstat = db_export._stage_lstat
    private_fds: set[int] = set()

    def open_(target_name, flags, mode=0o777, *, dir_fd=None):
        fd = real_open(target_name, flags, mode, dir_fd=dir_fd)
        if Path(target_name).name == "backup.bak":
            private_fds.add(fd)
        return fd

    def fstat(fd):
        info = real_fstat(fd)
        if fd in private_fds:
            return stat_result(stat.S_IFREG, 0, 0)
        return info

    def lstat(path, *, dir_fd=None):
        info = real_lstat(path, dir_fd=dir_fd)
        if Path(path).name == "backup.bak":
            return stat_result(stat.S_IFREG, 0, 0)
        return info

    monkeypatch.setattr(db_export, "_stage_open", open_)
    monkeypatch.setattr(db_import, "_stage_fstat", fstat)
    monkeypatch.setattr(db_export, "_stage_lstat", lstat)
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not create or verify the backup; nothing was replaced.",
        "Nothing was written.",
    ]
    assert not target.with_name(target.name + ".bak").exists()
    assert _private_dirs(tmp_path) != []


def test_backup_hardlinkless_volume(tmp_path: Path, capsys, monkeypatch):
    database, target, source = _force_target(tmp_path, capsys)

    def no_link(*args, **kwargs):
        pytest.fail("the backup must not require os.link")

    monkeypatch.setattr(os, "link", no_link)
    code, data = _import(database, target, capsys, force=True)
    assert code == 0
    backup = target.with_name(target.name + ".bak")
    assert backup.read_bytes() == source.read_bytes()
    assert Path(data["backup"]) == backup


@pytest.mark.parametrize("planted", ("file", "symlink", "hardlink"))
def test_old_shared_staging_name_is_never_touched(tmp_path: Path, capsys, planted):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    old = tmp_path / f".{target.name}.tmp-{os.getpid()}"
    referent = tmp_path / "referent.json"
    referent.write_bytes(source.read_bytes())
    if planted == "file":
        old.write_bytes(b"planted")
    elif planted == "symlink":
        os.symlink(referent, old)
    else:
        os.link(referent, old)
    code, _ = _import(database, target, capsys)
    assert code == 0
    assert _private_dirs(tmp_path) == []
    if planted == "file":
        assert old.read_bytes() == b"planted"
    elif planted == "symlink":
        assert old.is_symlink()
    else:
        assert old.stat().st_ino == referent.stat().st_ino
    assert referent.read_bytes() == source.read_bytes()


def test_replace_commits_then_raises(tmp_path: Path, capsys, monkeypatch):
    database, target, source = _force_target(tmp_path, capsys)
    authored = tmp_path / "authored.json"
    code, _ = _import(database, authored, capsys)
    assert code == 0
    real = db_import._replace

    def replace(staging, output):
        real(staging, output)
        raise OSError(5, "input/output error")

    monkeypatch.setattr(db_import, "_replace", replace)
    code, data = _import(database, target, capsys, force=True)
    assert code == 0
    assert target.read_bytes() == authored.read_bytes()
    assert target.with_name(target.name + ".bak").read_bytes() == source.read_bytes()


def test_new_path_link_commits_then_raises(tmp_path: Path, capsys, monkeypatch):
    database, _, source = _force_target(tmp_path, capsys)
    authored = tmp_path / "authored.json"
    code, _ = _import(database, authored, capsys)
    assert code == 0
    target = tmp_path / "linked.json"
    real = db_import._link

    def link(staging, output):
        real(staging, output)
        raise OSError(5, "input/output error")

    monkeypatch.setattr(db_import, "_link", link)
    code, data = _import(database, target, capsys)
    assert code == 0
    assert target.read_bytes() == authored.read_bytes()
    assert not target.with_name(target.name + ".bak").exists()
    assert _private_dirs(tmp_path) == []


@pytest.mark.parametrize("outcome", ("absent", "changed"))
def test_raised_replace_uncertain_output(tmp_path: Path, capsys, monkeypatch, outcome):
    database, target, source = _force_target(tmp_path, capsys)
    injected = b"injected bytes"

    def replace(staging, output):
        output.unlink()
        if outcome == "changed":
            output.write_bytes(injected)
        raise OSError(5, "input/output error")

    monkeypatch.setattr(db_import, "_replace", replace)
    code, lines = _import_lines(database, target, capsys)
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not confirm the destination was published; "
        "inspect the destination and any backup."
    ]
    assert target.with_name(target.name + ".bak").read_bytes() == source.read_bytes()
    if outcome == "changed":
        assert target.read_bytes() == injected
    else:
        assert not target.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "payload.json").exists()


def test_new_path_link_raises_eexist_absent_output(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)

    def link(staging, output):
        raise FileExistsError(17, "exists")

    monkeypatch.setattr(db_import, "_link", link)
    code = main(["db-import", "--db", str(database), "--output", str(target)])
    lines = capsys.readouterr().out.splitlines()
    assert code == 2
    assert lines == [
        "ERROR: db-import: could not confirm the destination was published; "
        "inspect the destination and any backup."
    ]
    assert not target.exists()
    assert not target.with_name(target.name + ".bak").exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "payload.json").exists()


def test_import_private_dir_swapped_before_publish(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    real = db_import._write_staged_payload
    links: list = []

    def swap(stage, payload):
        identity = real(stage, payload)
        (directory,) = _private_dirs(tmp_path)
        directory.rename(tmp_path / "moved-stage")
        directory.mkdir()
        (directory / "payload.json").write_bytes(b"replacement payload")
        return identity

    monkeypatch.setattr(db_import, "_write_staged_payload", swap)
    monkeypatch.setattr(db_import, "_link", lambda *args: links.append(args))
    code, lines = _import_lines(database, target, capsys, force=False)
    assert code == 2
    assert lines == [
        "ERROR: db-import: the staging file could not be verified.",
        "Nothing was written.",
    ]
    assert links == []
    assert not target.exists()
    assert (tmp_path / "moved-stage" / "payload.json").exists()
    (replacement,) = [
        path for path in tmp_path.iterdir()
        if path.is_dir() and path.name.startswith(".runevidence-stage-")
    ]
    assert replacement.joinpath("payload.json").read_bytes() == b"replacement payload"


def test_import_new_path_staging_swap(tmp_path: Path, capsys, monkeypatch):
    source = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "cache.sqlite"
    target = tmp_path / "target.json"
    _export(source.parent, database, capsys)
    real = db_import._write_staged_payload
    links: list = []

    def swap(stage, payload):
        identity = real(stage, payload)
        staged = stage.path / "payload.json"
        staged.rename(stage.path / "payload.old")
        staged.write_bytes(b"foreign payload")
        return identity

    monkeypatch.setattr(db_import, "_write_staged_payload", swap)
    monkeypatch.setattr(
        db_import, "_link", lambda staging, output: links.append(output)
    )
    code, lines = _import_lines(database, target, capsys, force=False)
    assert code == 2
    assert lines == [
        "ERROR: db-import: the staging file could not be verified.",
        "Nothing was written.",
    ]
    assert links == []
    assert not target.exists()
