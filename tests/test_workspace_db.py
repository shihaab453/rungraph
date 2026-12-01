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

    def changed(stage, before):
        backup = original(stage, before)
        target.write_bytes(before + b"\n")
        return backup

    monkeypatch.setattr(workspace_db, "_write_backup", changed)
    code, data = _import(output, target, capsys, force=True)
    assert code == 2
    assert _error(data) == (
        "db-import: destination changed before replacement; nothing was replaced."
    )
    assert target.read_bytes() == document.read_bytes() + b"\n"
    backup = target.with_name(target.name + ".bak")
    assert backup.read_bytes() == document.read_bytes()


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


# ---------------------------------------------------------------------------
# Export target guard on the workspace route
# ---------------------------------------------------------------------------

import errno
import socket
import stat
from types import SimpleNamespace

from runevidence.db_export import (
    EXPORT_APPEARED,
    EXPORT_AUTHORITY,
    EXPORT_CHANGED,
    EXPORT_NOT_REGULAR,
    EXPORT_STAGING,
    EXPORT_UNPROVEN,
    EXPORT_UNREADABLE,
    EXPORT_WRITE_FAILED,
)

WORKSPACE_DOCUMENT = json.loads((WORKSPACE / "rungraph.json").read_text(encoding="utf-8"))
POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="POSIX-only filesystem entry")
posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX-only filesystem behaviour")
NOT_ROOT = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="a privileged user can read a mode-000 file",
)


def _export_run(output: Path, *, force: bool = False, root: Path = WORKSPACE) -> int:
    argv = ["db-export", str(root), "--output", str(output)]
    if force:
        argv.append("--force")
    return main(argv)


def _export_refusal(capsys, output: Path, *, force: bool, text: str, root: Path = WORKSPACE) -> dict:
    code = _export_run(output, force=force, root=root)
    data = json.loads(capsys.readouterr().out)
    assert code == 2
    assert data["format"] == "rungraph-error"
    assert data["command"] == "db-export"
    assert data["exit_code"] == 2
    assert data["error"] == {"code": "workspace", "message": text}
    try:
        leftovers = list(output.parent.glob(f".{output.name}.tmp-*"))
    except OSError:
        leftovers = []
    assert not leftovers
    return data


def _workspace_json(path: Path, document: dict) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _guard_stat(
    *, mode: int = stat.S_IFREG, device: int = 1, inode: int = 1, size: int = 0, mtime_ns: int = 0
) -> SimpleNamespace:
    return SimpleNamespace(
        st_mode=mode, st_dev=device, st_ino=inode, st_size=size, st_mtime_ns=mtime_ns
    )


def _guard_sequence_lstat(monkeypatch, plan: list) -> list:
    real = workspace_db._lstat if hasattr(workspace_db, "_lstat") else None
    from runevidence import db_export

    real = db_export._lstat
    calls: list[Path] = []

    def fake(path):
        calls.append(path)
        index = len(calls) - 1
        if index < len(plan):
            step = plan[index]
            if isinstance(step, BaseException):
                raise step
            if callable(step):
                return step(path)
            if step is not None:
                return step
        return real(path)

    monkeypatch.setattr(db_export, "_lstat", fake)
    return calls


def _guard_after_first_lstat(monkeypatch, transform) -> list:
    from runevidence import db_export

    real = db_export._lstat
    calls: list[Path] = []

    def fake(path):
        calls.append(path)
        info = real(path)
        if len(calls) == 1:
            return info
        return transform(info)

    monkeypatch.setattr(db_export, "_lstat", fake)
    return calls


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_loadable_manifest_target(tmp_path: Path, capsys, force):
    manifest = Path("examples/generic-experiment/runevidence.json")
    output = tmp_path / "payload.json"
    output.write_bytes(manifest.read_bytes())
    before = output.read_bytes()
    _export_refusal(capsys, output, force=force, text=EXPORT_AUTHORITY)
    assert output.read_bytes() == before


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_loadable_workspace_target(tmp_path: Path, capsys, force):
    output = _workspace_json(tmp_path / "other.document", WORKSPACE_DOCUMENT)
    before = output.read_bytes()
    _export_refusal(capsys, output, force=force, text=EXPORT_AUTHORITY)
    assert output.read_bytes() == before


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_workspace_over_sixteen_mebibytes(
    tmp_path: Path, capsys, force
):
    document = dict(WORKSPACE_DOCUMENT)
    document["description"] = "x" * (16 * 1024 * 1024 + 1)
    document["members"] = [{"id": "absent", "path": "absent"}]
    output = _workspace_json(tmp_path / "other.document", document)
    assert output.stat().st_size > 16 * 1024 * 1024
    _export_refusal(capsys, output, force=force, text=EXPORT_AUTHORITY)


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_member_path_that_cannot_resolve(
    tmp_path: Path, capsys, force
):
    document = dict(WORKSPACE_DOCUMENT)
    document["members"] = [{"id": "absent", "path": "absent"}]
    output = _workspace_json(tmp_path / "other.document", document)
    _export_refusal(capsys, output, force=force, text=EXPORT_AUTHORITY)


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_replaces_a_future_version_document(tmp_path: Path, capsys, force):
    document = dict(WORKSPACE_DOCUMENT)
    document["version"] = "0.2"
    output = _workspace_json(tmp_path / "other.document", document)
    if force:
        assert _export_run(output, force=True) == 0
        capsys.readouterr()
        assert output.read_bytes().startswith(b"SQLite format 3\x00")
    else:
        _export_refusal(
            capsys, output, force=False, text=f"{output} already exists; use --force to replace it"
        )


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_canonical_generation_name(tmp_path: Path, capsys, force):
    output = tmp_path / "rungraph.json.bak.3"
    output.write_bytes(b"damaged")
    _export_refusal(capsys, output, force=force, text=EXPORT_AUTHORITY)
    assert output.read_bytes() == b"damaged"


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_directory_target(tmp_path: Path, capsys, force):
    output = tmp_path / "cache.sqlite"
    output.mkdir()
    text = EXPORT_NOT_REGULAR if os.name != "nt" else EXPORT_UNREADABLE
    _export_refusal(capsys, output, force=force, text=text)
    assert output.is_dir()


@POSIX_ONLY
@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_unix_socket(
    tmp_path: Path, short_socket_dir: Path, capsys, force
):
    output = short_socket_dir / "cache.socket"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(output))
    try:
        _export_refusal(capsys, output, force=force, text=EXPORT_NOT_REGULAR)
    finally:
        listener.close()


@POSIX_ONLY
@pytest.mark.parametrize("error_number", (errno.ENXIO, errno.EOPNOTSUPP))
def test_workspace_db_export_publishes_after_a_refused_socket_open(
    tmp_path: Path, capsys, monkeypatch, error_number
):
    from runevidence import db_export

    output = tmp_path / "cache.sqlite"
    real_open = os.open
    target = os.fspath(output)

    def fake_open(path, flags, *args, **kwargs):
        if os.fspath(path) == target:
            raise OSError(error_number, "refused")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", fake_open)
    assert _export_run(output) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")


@POSIX_ONLY
@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_reports_a_socket_replaced_by_a_regular_file(
    tmp_path: Path, short_socket_dir: Path, capsys, monkeypatch, force
):
    output = short_socket_dir / "cache.socket"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(output))
    real_open = os.open
    target = os.fspath(output)

    def fake_open(path, flags, *args, **kwargs):
        if os.fspath(path) == target:
            os.unlink(target)
            Path(target).write_bytes(b"replacement")
            raise OSError(errno.ENXIO, "refused")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", fake_open)
    try:
        _export_refusal(capsys, output, force=force, text=EXPORT_UNREADABLE)
    finally:
        listener.close()
    assert output.read_bytes() == b"replacement"


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_an_over_cap_object_prefix(
    tmp_path: Path, capsys, monkeypatch, force
):
    from runevidence import db_export

    output = tmp_path / "other.document"
    output.write_bytes(b"{" + b" " * 199)
    monkeypatch.setattr(db_export, "MAX_AUTHORITY_BYTES", 64)
    _export_refusal(capsys, output, force=force, text=EXPORT_AUTHORITY)


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_replaces_an_over_cap_array_prefix(
    tmp_path: Path, capsys, monkeypatch, force
):
    from runevidence import db_export

    output = tmp_path / "other.document"
    output.write_bytes(b" " * 100 + b"[" + b" " * 99)
    monkeypatch.setattr(db_export, "MAX_AUTHORITY_BYTES", 64)
    if force:
        assert _export_run(output, force=True) == 0
        capsys.readouterr()
        assert output.read_bytes().startswith(b"SQLite format 3\x00")
    else:
        _export_refusal(
            capsys, output, force=False, text=f"{output} already exists; use --force to replace it"
        )


@NOT_ROOT
@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_an_unreadable_target(tmp_path: Path, capsys, force):
    output = tmp_path / "other.document"
    output.write_bytes(b"secret")
    output.chmod(0o000)
    try:
        _export_refusal(capsys, output, force=force, text=EXPORT_UNREADABLE)
    finally:
        output.chmod(0o600)
    assert output.read_bytes() == b"secret"


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_reports_a_parent_that_is_a_file(tmp_path: Path, capsys, force):
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"not a directory")
    output = blocker / "cache.sqlite"
    _export_refusal(capsys, output, force=force, text=EXPORT_WRITE_FAILED)
    assert blocker.read_bytes() == b"not a directory"


def test_workspace_db_export_reports_an_entry_that_appears(tmp_path: Path, capsys, monkeypatch):
    from runevidence import db_export

    output = tmp_path / "cache.sqlite"
    monkeypatch.setattr(db_export, "_before_publish_new", lambda: output.write_bytes(b"appeared"))
    _export_refusal(capsys, output, force=False, text=EXPORT_APPEARED)
    assert output.read_bytes() == b"appeared"


def test_workspace_db_export_reports_a_changed_target(tmp_path: Path, capsys, monkeypatch):
    from runevidence import db_export

    output = tmp_path / "cache.sqlite"
    output.write_bytes(b"target-bytes")
    real = workspace_db._recheck_target

    def recheck(path, identity):
        path.write_bytes(b"edited while exporting")
        real(path, identity)

    monkeypatch.setattr(workspace_db, "_recheck_target", recheck)
    _export_refusal(capsys, output, force=True, text=EXPORT_CHANGED)
    assert output.read_bytes() == b"edited while exporting"


def test_workspace_db_export_reports_an_unproven_publish(tmp_path: Path, capsys, monkeypatch):
    from runevidence import db_export

    output = tmp_path / "cache.sqlite"
    real_link = db_export._link

    def link(staging, target):
        real_link(staging, target)
        target.unlink()
        os.symlink(staging, target)

    monkeypatch.setattr(db_export, "_link", link)
    _export_refusal(capsys, output, force=False, text=EXPORT_UNPROVEN)
    assert os.path.islink(output)


def test_workspace_db_export_reports_a_recheck_lstat_error(tmp_path: Path, capsys, monkeypatch):
    from runevidence import db_export

    output = tmp_path / "cache.sqlite"
    output.write_bytes(b"target-bytes")
    monkeypatch.setattr(
        db_export, "_lstat", lambda path: (_ for _ in ()).throw(OSError(errno.EIO, "recheck failed"))
    )
    _export_refusal(capsys, output, force=True, text=EXPORT_UNPROVEN)
    assert output.read_bytes() == b"target-bytes"


def test_workspace_db_export_reports_a_returned_link_with_no_entry(
    tmp_path: Path, capsys, monkeypatch
):
    from runevidence import db_export

    output = tmp_path / "cache.sqlite"
    monkeypatch.setattr(db_export, "_link", lambda *args: None)
    _export_refusal(capsys, output, force=False, text=EXPORT_UNPROVEN)


def test_workspace_db_export_accepts_a_weak_identity_match(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    _guard_after_first_lstat(
        monkeypatch,
        lambda info: _guard_stat(
            device=0, inode=0, size=info.st_size, mtime_ns=info.st_mtime_ns
        ),
    )
    assert _export_run(output) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")


def test_workspace_db_export_reports_a_size_mismatch_on_a_new_path(
    tmp_path: Path, capsys, monkeypatch
):
    output = tmp_path / "cache.sqlite"
    _guard_after_first_lstat(
        monkeypatch,
        lambda info: _guard_stat(
            device=0, inode=0, size=info.st_size + 1, mtime_ns=info.st_mtime_ns
        ),
    )
    _export_refusal(capsys, output, force=False, text=EXPORT_UNPROVEN)


def test_workspace_db_export_accepts_a_matching_existing_replace(
    tmp_path: Path, capsys
):
    output = tmp_path / "cache.sqlite"
    output.write_bytes(b"old-bytes")
    assert _export_run(output, force=True) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")


def test_workspace_db_export_reports_a_vanished_target_at_the_recheck(
    tmp_path: Path, capsys, monkeypatch
):
    from runevidence import db_export

    output = tmp_path / "cache.sqlite"
    output.write_bytes(b"target-bytes")
    _guard_sequence_lstat(
        monkeypatch, [FileNotFoundError(errno.ENOENT, "gone")]
    )
    _export_refusal(capsys, output, force=True, text=EXPORT_CHANGED)
    assert output.read_bytes() == b"target-bytes"


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_canonical_directory(tmp_path: Path, capsys, force):
    output = tmp_path / "rungraph.json"
    output.mkdir()
    text = EXPORT_NOT_REGULAR if os.name != "nt" else EXPORT_UNREADABLE
    _export_refusal(capsys, output, force=force, text=text)
    assert output.is_dir()


@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_over_cap_whitespace(
    tmp_path: Path, capsys, monkeypatch, force
):
    from runevidence import db_export

    output = tmp_path / "other.document"
    output.write_bytes(b" " * 200)
    monkeypatch.setattr(db_export, "MAX_AUTHORITY_BYTES", 64)
    _export_refusal(capsys, output, force=force, text=EXPORT_AUTHORITY)


@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_parent_name_that_is_too_long(tmp_path: Path, capsys, force):
    output = tmp_path / ("x" * 300) / "cache.sqlite"
    _export_refusal(capsys, output, force=force, text=EXPORT_UNREADABLE)


@POSIX_ONLY
@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_symlink_loop_in_a_parent(tmp_path: Path, capsys, force):
    loop = tmp_path / "loop"
    os.symlink("loop", loop)
    output = loop / "cache.sqlite"
    _export_refusal(capsys, output, force=force, text=EXPORT_UNREADABLE)
    assert os.path.islink(loop)


def test_workspace_db_export_reads_only_the_header_of_a_sqlite_cache(
    tmp_path: Path, capsys, monkeypatch
):
    from runevidence import db_export

    output = tmp_path / "cache.sqlite"
    output.write_bytes(b"SQLite format 3\x00" + b"\x00" * 100)
    real = db_export._read
    calls: list[int] = []

    def spy(fd, count):
        calls.append(count)
        return real(fd, count)

    monkeypatch.setattr(db_export, "_read", spy)
    monkeypatch.setattr(
        db_export,
        "parse_manifest_source",
        lambda *args: pytest.fail("the header decides before any parse"),
    )
    assert _export_run(output, force=True) == 0
    assert calls == [16]


def test_workspace_db_export_classifies_a_document_read_one_byte_at_a_time(
    tmp_path: Path, capsys, monkeypatch
):
    from runevidence import db_export

    output = _workspace_json(tmp_path / "other.document", WORKSPACE_DOCUMENT)
    real = db_export._read

    def one_byte(fd, count):
        return real(fd, 1)

    monkeypatch.setattr(db_export, "_read", one_byte)
    _export_refusal(capsys, output, force=True, text=EXPORT_AUTHORITY)


def test_workspace_db_export_replaces_a_hard_link_to_a_corrupt_file(tmp_path: Path, capsys):
    document = tmp_path / "other.document"
    document.write_bytes(b"corrupt, not a document")
    output = tmp_path / "alias.sqlite"
    os.link(document, output)
    assert _export_run(output, force=True) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert document.read_bytes() == b"corrupt, not a document"


@POSIX_ONLY
@pytest.mark.parametrize("force", (False, True))
def test_workspace_db_export_refuses_a_character_device(tmp_path: Path, capsys, force):
    master, slave = os.openpty()
    try:
        output = Path(os.ttyname(slave))
        _export_refusal(capsys, output, force=force, text=EXPORT_NOT_REGULAR)
    finally:
        os.close(master)
        os.close(slave)


# ---------------------------------------------------------------------------
# Private staging directory containment
# ---------------------------------------------------------------------------


@pytest.mark.skipif(os.name != "posix", reason="POSIX workspace lock")
def test_workspace_import_missing_parent_lock_error(tmp_path: Path, capsys):
    output_db = tmp_path / "workspace.sqlite"
    _export(WORKSPACE, output_db, capsys)
    target = tmp_path / "missing" / "out.json"
    code, data = _import(output_db, target, capsys)
    assert code == 2
    message = _error(data)
    assert message.startswith("cannot lock ")
    assert not target.parent.exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX workspace lock")
def test_workspace_import_missing_parent_no_directory_flag(tmp_path: Path, capsys, monkeypatch):
    output_db = tmp_path / "workspace.sqlite"
    _export(WORKSPACE, output_db, capsys)
    target = tmp_path / "missing" / "out.json"
    monkeypatch.delattr(os, "O_DIRECTORY", raising=False)
    code, data = _import(output_db, target, capsys)
    assert code == 2
    message = _error(data)
    assert message.startswith("cannot lock ")
    assert not target.parent.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows-only workspace lock predicate")
def test_workspace_import_missing_parent_windows_text(tmp_path: Path, capsys):
    output_db = tmp_path / "workspace.sqlite"
    _export(WORKSPACE, output_db, capsys)
    target = tmp_path / "missing" / "out.json"
    code, data = _import(output_db, target, capsys)
    assert code == 2
    assert _error(data) == "db-import: could not write the destination."
    assert not target.parent.exists()


def _private_dirs(root: Path) -> list[Path]:
    return sorted(p for p in root.glob(".runevidence-stage-*") if p.is_dir())


@pytest.mark.parametrize("planted", ("file", "symlink"))
def test_workspace_db_import_ignores_the_old_shared_staging_name(
    tmp_path: Path, capsys, planted
):
    database = tmp_path / "workspace.sqlite"
    _export(WORKSPACE, database, capsys)
    target = tmp_path / "target.json"
    old = tmp_path / f".{target.name}.tmp-{os.getpid()}"
    referent = tmp_path / "referent.json"
    referent.write_bytes((WORKSPACE / "rungraph.json").read_bytes())
    if planted == "file":
        old.write_bytes(b"planted")
    else:
        os.symlink(referent, old)
    code, _ = _import(database, target, capsys)
    assert code == 0
    assert _private_dirs(tmp_path) == []
    if planted == "file":
        assert old.read_bytes() == b"planted"
    else:
        assert old.is_symlink()
    assert referent.read_bytes() == (WORKSPACE / "rungraph.json").read_bytes()


@pytest.mark.parametrize("planted", ("file", "symlink"))
def test_workspace_db_export_ignores_the_old_shared_staging_name(
    tmp_path: Path, capsys, planted
):
    output = tmp_path / "cache.sqlite"
    old = tmp_path / f".{output.name}.tmp-{os.getpid()}"
    referent = tmp_path / "referent"
    referent.write_bytes(b"referent bytes")
    if planted == "file":
        old.write_bytes(b"planted bytes")
        before = old.read_bytes()
    else:
        os.symlink(referent, old)
        before = None
    assert _export_run(output) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert _private_dirs(tmp_path) == []
    if before is not None:
        assert old.read_bytes() == before
    else:
        assert old.is_symlink()
        assert referent.read_bytes() == b"referent bytes"


def test_workspace_db_export_leaves_shared_sidecars_untouched(tmp_path: Path, capsys):
    output = tmp_path / "cache.sqlite"
    old = tmp_path / f".{output.name}.tmp-{os.getpid()}"
    sidecars = {
        "journal": Path(str(old) + "-journal"),
        "wal": Path(str(old) + "-wal"),
        "shm": Path(str(old) + "-shm"),
    }
    for name, path in sidecars.items():
        path.write_bytes(b"planted " + name.encode())
    assert _export_run(output) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert _private_dirs(tmp_path) == []
    for name, path in sidecars.items():
        assert path.read_bytes() == b"planted " + name.encode()


def test_workspace_db_export_preconnect_swap(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    foreign = tmp_path / "foreign.bin"
    foreign.write_bytes(b"foreign")
    real = workspace_db._export_preconnect
    connects: list = []

    def swap(stage):
        staged = stage.path / "stage.db"
        staged.unlink()
        os.symlink(foreign, staged)
        real(stage)

    monkeypatch.setattr(workspace_db, "_export_preconnect", swap)
    monkeypatch.setattr(
        workspace_db, "_connect_staging", lambda path: connects.append(path)
    )
    _export_refusal(capsys, output, force=False, text=EXPORT_STAGING)
    assert connects == []
    assert foreign.read_bytes() == b"foreign"
    assert not output.exists()


def test_workspace_db_export_private_dir_swap_before_publish(
    tmp_path: Path, capsys, monkeypatch
):
    from runevidence import db_export

    output = tmp_path / "cache.sqlite"
    real_recheck = db_export._recheck_target
    links: list = []

    # The descriptor still matches the renamed directory; only the directory
    # name check can refuse before the link resolves the replacement.
    def swap(path, identity):
        (directory,) = _private_dirs(tmp_path)
        directory.rename(tmp_path / "moved-stage")
        directory.mkdir()
        directory.joinpath("stage.db").write_bytes(b"replacement stage")
        real_recheck(path, identity)

    monkeypatch.setattr(db_export, "_recheck_target", swap)
    monkeypatch.setattr(db_export, "_link", lambda *args: links.append(args))
    _export_refusal(capsys, output, force=False, text=EXPORT_STAGING)
    assert links == []
    assert not output.exists()
    assert (tmp_path / "moved-stage" / "stage.db").exists()


@pytest.mark.parametrize("outcome", ("absent", "changed"))
def test_workspace_db_import_raised_replace_uncertain_keeps_private_dir(
    tmp_path: Path, capsys, monkeypatch, outcome
):
    from runevidence import db_import

    output = tmp_path / "workspace.sqlite"
    document = WORKSPACE / "rungraph.json"
    target = tmp_path / "target.json"
    _export(WORKSPACE, output, capsys)
    target.write_bytes(document.read_bytes())
    injected = b"injected bytes"

    def replace(staging, path):
        path.unlink()
        if outcome == "changed":
            path.write_bytes(injected)
        raise OSError(errno.EIO, "input/output error")

    monkeypatch.setattr(db_import, "_replace", replace)
    code, data = _import(output, target, capsys, force=True)
    assert code == 2
    assert data["format"] == "rungraph-error"
    assert data["exit_code"] == 2
    assert data["error"] == {
        "code": "workspace",
        "message": db_import.PUBLICATION_UNCERTAIN,
    }
    assert target.with_name(target.name + ".bak").read_bytes() == document.read_bytes()
    if outcome == "changed":
        assert target.read_bytes() == injected
    else:
        assert not target.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "payload.json").exists()


def test_workspace_db_export_replace_raises_leaves_private_dir(
    tmp_path: Path, capsys, monkeypatch
):
    from runevidence import db_export

    output = tmp_path / "cache.sqlite"
    output.write_bytes(b"old-bytes")

    def replace(staging, target):
        target.write_bytes(b"other bytes")
        raise OSError(errno.EIO, "input/output error")

    monkeypatch.setattr(db_export, "_replace", replace)
    _export_refusal(capsys, output, force=True, text=EXPORT_UNPROVEN)
    assert output.read_bytes() == b"other bytes"
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").exists()
