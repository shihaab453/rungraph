"""Derived SQLite export and bounded import for workspaces."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from runevidence import workspace_db
from runevidence.rungraph_cli import main

WORKSPACE = Path("examples/workspace-study")


def _export(root: Path, database: Path, capsys) -> None:
    assert main(["db-export", str(root), "--output", str(database)]) == 0
    capsys.readouterr()


def _import(database: Path, output: Path, capsys, *, force: bool = False) -> tuple[int, dict]:
    argv = ["db-import", "--db", str(database), "--output", str(output), "--json"]
    if force:
        argv.append("--force")
    code = main(argv)
    return code, json.loads(capsys.readouterr().out)


def _error(data: dict):
    error = data.get("error")
    return error["message"] if isinstance(error, dict) else error


def _edit(database: Path, statement: str, parameters: tuple = ()) -> None:
    connection = sqlite3.connect(database)
    try:
        connection.execute(statement, parameters)
        connection.commit()
    finally:
        connection.close()


def _set_hash(database: Path, value: str, key: str = "workspace_sha256") -> None:
    _edit(database, "update meta set value=? where key=?", (value, key))


def _copy_workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    shutil.copytree(WORKSPACE, root)
    return root


def _unsorted_document() -> dict:
    return {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Unsorted members and claims",
        "metadata": {"note": "kept"},
        "members": [
            {"id": "tuned", "path": "tuned", "role": ""},
            {"id": "baseline", "path": "baseline"},
        ],
        "claims": [
            {
                "id": "z-claim",
                "claim": "Tuned reports higher accuracy.",
                "supports": [{"member": "tuned", "id": "tuned-accuracy"}],
                "contradicts": [{"member": "baseline", "id": "baseline-accuracy"}],
                "source": "",
            },
            {"id": "a-claim", "claim": "Baseline is the reference.", "metadata": {"n": 1}},
        ],
        "relationships": [
            {
                "id": "r2",
                "type": "derived_from",
                "source": {"claim": "z-claim"},
                "target": {"claim": "a-claim"},
            },
            {
                "id": "r1",
                "type": "derived_from",
                "source": {"claim": "a-claim"},
                "target": {"claim": "z-claim"},
            },
        ],
    }


def test_workspace_db_export(tmp_path: Path, capsys):
    output = tmp_path / "workspace.sqlite"
    assert main(["db-export", str(WORKSPACE), "--output", str(output), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["format"] == "rungraph-sqlite-export-v1"
    assert data["counts"]["members"] == 2
    connection = sqlite3.connect(output)
    try:
        assert connection.execute("select count(*) from members").fetchone()[0] == 2
        assert connection.execute("select count(*) from claims").fetchone()[0] == 1
    finally:
        connection.close()


def test_workspace_db_export_refuses_overwrite(tmp_path: Path):
    output = tmp_path / "workspace.sqlite"
    output.write_bytes(b"keep")
    assert main(["db-export", str(WORKSPACE), "--output", str(output)]) == 2
    assert output.read_bytes() == b"keep"


def test_workspace_db_check_detects_drift(tmp_path: Path, capsys):
    output = tmp_path / "workspace.sqlite"
    _export(WORKSPACE, output, capsys)
    assert main(["db-check", str(WORKSPACE), "--db", str(output), "--json"]) == 0
    capsys.readouterr()
    _edit(output, "delete from members where rowid=1")
    assert main(["db-check", str(WORKSPACE), "--db", str(output), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert any(item["table"] == "members" for item in data["mismatches"])


def test_workspace_db_check_reports_a_missing_meta_table_as_drift(tmp_path: Path, capsys):
    output = tmp_path / "workspace.sqlite"
    _export(WORKSPACE, output, capsys)
    _edit(output, "drop table meta")
    assert main(["db-check", str(WORKSPACE), "--db", str(output), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["mismatches"][0] == {"table": "meta", "reason": "workspace-changed"}


def test_workspace_db_check_passes_a_missing_database_marker_through(tmp_path: Path, capsys):
    missing = tmp_path / "missing.sqlite"
    assert main(["db-check", str(WORKSPACE), "--db", str(missing)]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["format"] == "rungraph-error"
    assert data["error"] == {"code": "workspace", "message": "database-not-found"}
    assert data["exit_code"] == 2


def test_workspace_db_import_round_trips(tmp_path: Path, capsys):
    output = tmp_path / "workspace.sqlite"
    target = tmp_path / "rungraph.json"
    _export(WORKSPACE, output, capsys)
    code, data = _import(output, target, capsys)
    assert code == 0
    assert data["counts"]["members"] == 2
    assert json.loads(target.read_text())["format"] == "rungraph-workspace"


def test_workspace_db_import_refuses_a_corrupt_database_without_traceback(tmp_path: Path, capsys):
    database = tmp_path / "bad.sqlite"
    database.write_bytes(b"not a sqlite database")
    target = tmp_path / "rungraph.json"
    code, data = _import(database, target, capsys)
    assert code == 2
    assert _error(data) == "db-import: cache could not be read."
    assert not target.exists()


def test_workspace_db_import_force_keeps_the_replaced_output_bytes(tmp_path: Path, capsys):
    output = tmp_path / "workspace.sqlite"
    target = tmp_path / "rungraph.json"
    _export(WORKSPACE, output, capsys)
    document = WORKSPACE / "rungraph.json"
    target.write_bytes(document.read_bytes())
    code, data = _import(output, target, capsys, force=True)
    assert code == 0
    backup = target.with_name(target.name + ".bak")
    assert backup.read_bytes() == document.read_bytes()
    assert data["backup"] == str(backup)


def test_workspace_db_import_round_trips_unsorted_members_and_claims(tmp_path: Path, capsys):
    root = _copy_workspace(tmp_path)
    document = root / "rungraph.json"
    document.write_text(json.dumps(_unsorted_document(), indent=2) + "\n")
    database = tmp_path / "workspace.sqlite"
    _export(root, database, capsys)
    target = tmp_path / "target.json"
    target.write_bytes(document.read_bytes())
    code, _ = _import(database, target, capsys, force=True)
    assert code == 0
    rewritten = json.loads(target.read_text())
    assert [member["id"] for member in rewritten["members"]] == ["baseline", "tuned"]
    assert [claim["id"] for claim in rewritten["claims"]] == ["a-claim", "z-claim"]
    assert rewritten["members"][0]["role"] is None
    assert all(claim["source"] is None for claim in rewritten["claims"])
    assert [ref for ref in rewritten["claims"][1]["supports"]] == [
        {"claim": None, "member": "tuned", "id": "tuned-accuracy"}
    ]
    assert [item["id"] for item in rewritten["relationships"]] == ["r2", "r1"]


def test_workspace_db_import_refuses_edited_cache_values(tmp_path: Path, capsys):
    root = _copy_workspace(tmp_path)
    document = root / "rungraph.json"
    database = tmp_path / "workspace.sqlite"
    _export(root, database, capsys)
    target = tmp_path / "target.json"
    target.write_bytes(document.read_bytes())
    _edit(database, "update claims set metadata=? where id='tuned-higher'", ('{"edited": true}',))
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert _error(data) == "db-import: cache content does not match the destination document."
    assert target.read_bytes() == document.read_bytes()
    assert not target.with_name(target.name + ".bak").exists()


def test_workspace_db_import_refuses_infinity_replaced_by_null(tmp_path: Path, capsys):
    root = _copy_workspace(tmp_path)
    document = root / "rungraph.json"
    text = document.read_text().replace(
        '"name": "Baseline versus tuned",',
        '"name": "Baseline versus tuned",\n  "metadata": {"budget": 1e400},',
    )
    document.write_text(text)
    database = tmp_path / "workspace.sqlite"
    _export(root, database, capsys)
    target = tmp_path / "target.json"
    target.write_bytes(document.read_bytes())
    _edit(database, "update workspace set metadata='{\"budget\": null}'")
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert _error(data) == "db-import: cache content does not match the destination document."
    assert target.read_bytes() == document.read_bytes()


def test_workspace_db_import_refuses_a_faithful_infinity(tmp_path: Path, capsys):
    root = _copy_workspace(tmp_path)
    document = root / "rungraph.json"
    text = document.read_text().replace(
        '"name": "Baseline versus tuned",',
        '"name": "Baseline versus tuned",\n  "metadata": {"budget": 1e400},',
    )
    document.write_text(text)
    database = tmp_path / "workspace.sqlite"
    _export(root, database, capsys)
    connection = sqlite3.connect(database)
    try:
        assert connection.execute("select metadata from workspace").fetchone()[0] == (
            '{"budget": Infinity}'
        )
    finally:
        connection.close()
    target = tmp_path / "target.json"
    target.write_bytes(document.read_bytes())
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert _error(data) == "db-import: cache content does not match the destination document."
    assert target.read_bytes() == document.read_bytes()


def test_workspace_db_import_authors_a_new_path_with_the_writer_rendering(tmp_path: Path, capsys):
    root = _copy_workspace(tmp_path)
    document = root / "rungraph.json"
    document.write_text(
        document.read_text().replace(
            '"name": "Baseline versus tuned",',
            '"name": "Baseline versus tuned",\n  "metadata": {"budget": 1e400},',
        )
    )
    database = tmp_path / "workspace.sqlite"
    _export(root, database, capsys)
    target = tmp_path / "new.json"
    code, _ = _import(database, target, capsys)
    assert code == 0
    assert json.loads(target.read_text())["metadata"] == {"budget": None}
    assert not target.with_name(target.name + ".bak").exists()


def test_workspace_db_import_refuses_a_wrong_kind_or_version(tmp_path: Path, capsys):
    from runevidence.cli import main as runevidence_main

    manifest = Path("examples/generic-experiment/runevidence.json")
    database = tmp_path / "manifest.sqlite"
    assert runevidence_main(["db-export", str(manifest.parent), "--output", str(database)]) == 0
    capsys.readouterr()
    target = tmp_path / "target.json"
    target.write_bytes(b"{}")
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert _error(data) == "db-import: cache is a manifest export, not a workspace export."

    workspace_cache = tmp_path / "workspace.sqlite"
    _export(WORKSPACE, workspace_cache, capsys)
    _set_hash(workspace_cache, "0.2", "version")
    code, data = _import(workspace_cache, target, capsys, force=True)
    assert code == 2
    assert _error(data) == "db-import: cache version is not supported."


def test_workspace_db_import_refuses_a_stale_or_unverifiable_hash(tmp_path: Path, capsys):
    output = tmp_path / "workspace.sqlite"
    document = WORKSPACE / "rungraph.json"
    target = tmp_path / "target.json"
    _export(WORKSPACE, output, capsys)
    target.write_bytes(document.read_bytes() + b"\n")
    code, data = _import(output, target, capsys, force=True)
    assert code == 2
    assert _error(data) == "db-import: cache does not match the destination."

    target.write_bytes(document.read_bytes())
    _edit(output, "delete from meta where key='workspace_sha256'")
    code, data = _import(output, target, capsys, force=True)
    assert code == 2
    assert _error(data) == (
        "db-import: cache has no verifiable workspace hash; refusing to replace "
        "an existing workspace document."
    )
    assert target.read_bytes() == document.read_bytes()


@pytest.mark.parametrize(
    "case",
    ("duplicate", "token", "digits", "type"),
)
def test_workspace_db_import_refuses_an_invalid_destination(tmp_path: Path, capsys, case):
    root = _copy_workspace(tmp_path)
    document = root / "rungraph.json"
    database = tmp_path / "workspace.sqlite"
    _export(root, database, capsys)
    text = document.read_text()
    if case == "duplicate":
        text = text.replace(
            '"format": "rungraph-workspace",', '"format": "rungraph-workspace", "format": "x",', 1
        )
    elif case == "token":
        text = text.replace(
            '"name": "Baseline versus tuned",',
            '"name": "Baseline versus tuned", "metadata": {"budget": Infinity},',
            1,
        )
    elif case == "digits":
        text = text.replace(
            '"name": "Baseline versus tuned",',
            '"name": "Baseline versus tuned", "metadata": {"big": ' + "1" * 5000 + "},",
            1,
        )
    elif case == "type":
        text = text.replace('"version": "0.1",', '"version": 0.1,', 1)
    target = tmp_path / "target.json"
    target.write_text(text)
    _set_hash(database, hashlib.sha256(target.read_bytes()).hexdigest())
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert _error(data) == "db-import: destination is not a valid workspace document."
    assert "Traceback" not in json.dumps(data)


def test_workspace_db_import_refuses_a_comparison_recursion(tmp_path: Path, capsys):
    import sys

    root = _copy_workspace(tmp_path)
    document = root / "rungraph.json"
    original = json.loads(document.read_text())
    # Leave headroom so decoding and validation succeed on every supported
    # interpreter and only the recursive comparison overflows.
    depth = max(200, sys.getrecursionlimit() - 100)
    original["metadata"] = {"deep": json.loads("[" * depth + "0" + "]" * depth)}
    document.write_text(json.dumps(original, indent=2) + "\n")
    database = tmp_path / "workspace.sqlite"
    _export(root, database, capsys)
    target = tmp_path / "target.json"
    target.write_bytes(document.read_bytes())
    code, data = _import(database, target, capsys, force=True)
    assert code == 2
    assert _error(data) == "db-import: document comparison or serialization failed."
    assert target.read_bytes() == document.read_bytes()
    assert not target.with_name(target.name + ".bak").exists()


def test_workspace_db_import_refuses_a_destination_changed_during_the_backup(
    tmp_path: Path, capsys, monkeypatch
):
    output = tmp_path / "workspace.sqlite"
    document = WORKSPACE / "rungraph.json"
    target = tmp_path / "target.json"
    _export(WORKSPACE, output, capsys)
    target.write_bytes(document.read_bytes())
    original = workspace_db._write_backup

    def changed(path, before):
        backup = original(path, before)
        path.write_bytes(before + b"\n")
        return backup

    monkeypatch.setattr(workspace_db, "_write_backup", changed)
    code, data = _import(output, target, capsys, force=True)
    assert code == 2
    assert _error(data) == (
        "db-import: destination changed before replacement; nothing was replaced."
    )
    assert target.read_bytes() == document.read_bytes() + b"\n"
    assert not target.with_name(target.name + ".bak").exists()


def test_workspace_db_import_reports_a_vanished_destination(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "workspace.sqlite"
    document = WORKSPACE / "rungraph.json"
    target = tmp_path / "target.json"
    _export(WORKSPACE, output, capsys)
    target.write_bytes(document.read_bytes())
    original = workspace_db._read_before

    def vanished(path):
        path.unlink()
        return original(path)

    monkeypatch.setattr(workspace_db, "_read_before", vanished)
    code, data = _import(output, target, capsys, force=True)
    assert code == 2
    assert _error(data) == "db-import: destination is missing or unreadable."


def test_workspace_db_import_refuses_a_destination_that_appeared(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "workspace.sqlite"
    target = tmp_path / "target.json"
    _export(WORKSPACE, output, capsys)
    original = workspace_db._serialize

    def appear(document):
        target.write_bytes(b"appeared")
        return original(document)

    monkeypatch.setattr(workspace_db, "_serialize", appear)
    code, data = _import(output, target, capsys)
    assert code == 2
    assert _error(data) == (
        "db-import: destination appeared after the import started; nothing was written."
    )
    assert target.read_bytes() == b"appeared"


def test_workspace_db_export_refuses_its_inputs(tmp_path: Path, capsys):
    root = _copy_workspace(tmp_path)
    document = root / "rungraph.json"
    member = root / "baseline" / "runevidence.json"
    before = document.read_bytes()
    member_before = member.read_bytes()
    assert main(["db-export", str(root), "--output", str(document), "--force"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["error"] == {
        "code": "workspace",
        "message": "db-export: refusing to write the cache over the input workspace document.",
    }
    assert main(["db-export", str(root), "--output", str(member), "--force"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["error"] == {
        "code": "workspace",
        "message": "db-export: refusing to write the cache over an input member manifest.",
    }
    assert document.read_bytes() == before
    assert member.read_bytes() == member_before


def test_workspace_db_export_refuses_a_hard_link_to_an_input(tmp_path: Path, capsys):
    root = _copy_workspace(tmp_path)
    document = root / "rungraph.json"
    member = root / "baseline" / "runevidence.json"
    document_link = tmp_path / "document.sqlite"
    member_link = tmp_path / "member.sqlite"
    os.link(document, document_link)
    os.link(member, member_link)
    assert main(["db-export", str(root), "--output", str(document_link), "--force"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["message"] == (
        "db-export: refusing to write the cache over the input workspace document."
    )
    assert main(["db-export", str(root), "--output", str(member_link), "--force"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["message"] == (
        "db-export: refusing to write the cache over an input member manifest."
    )
    assert os.stat(document).st_nlink == 2
    assert os.stat(member).st_nlink == 2


@pytest.mark.parametrize("target", ("missing", "live", "loop"))
def test_workspace_db_export_refuses_a_symlink_output(tmp_path: Path, capsys, target):
    root = _copy_workspace(tmp_path)
    output = tmp_path / "cache.sqlite"
    if target == "missing":
        os.symlink(tmp_path / "absent.sqlite", output)
    elif target == "live":
        os.symlink(root / "rungraph.json", output)
    else:
        os.symlink("cache.sqlite", output)
    assert main(["db-export", str(root), "--output", str(output), "--force"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["error"] == {
        "code": "workspace",
        "message": "db-export: refusing to write the cache to a symlink.",
    }
    assert os.path.islink(output)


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
def test_workspace_db_uri_metacharacters(tmp_path: Path, capsys, name):
    output = tmp_path / "workspace.sqlite"
    _export(WORKSPACE, output, capsys)
    database = tmp_path / name
    database.write_bytes(output.read_bytes())
    if "#" in name:
        decoy = tmp_path / "a"
        decoy.write_bytes(b"not sqlite")
    assert main(["db-check", str(WORKSPACE), "--db", str(database), "--json"]) == 0
    capsys.readouterr()
    target = tmp_path / "target.json"
    code, data = _import(database, target, capsys)
    assert code == 0
    assert data["counts"]["members"] == 2
    if "#" in name:
        assert decoy.read_bytes() == b"not sqlite"
