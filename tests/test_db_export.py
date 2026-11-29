"""Derived SQLite export of a validated manifest."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from runevidence.cli import main

MANIFEST = Path("examples/generic-experiment")


def test_export_builds_query_tables_without_touching_the_manifest(tmp_path: Path, capsys):
    before = (MANIFEST / "runevidence.json").read_bytes()
    output = tmp_path / "export.sqlite"
    assert main(["db-export", str(MANIFEST), "--output", str(output), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["format"] == "runevidence-db-export-v1"
    assert data["counts"]["runs"] == 2
    assert (MANIFEST / "runevidence.json").read_bytes() == before

    connection = sqlite3.connect(output)
    try:
        assert connection.execute("select value from meta where key='schema_version'").fetchone()[0] == "0.1"
        assert connection.execute("select count(*) from runs").fetchone()[0] == 2
        assert connection.execute("select count(*) from artifacts").fetchone()[0] == 9
        assert connection.execute("select count(*) from evidence_refs").fetchone()[0] >= 2
    finally:
        connection.close()


def test_export_refuses_to_replace_without_force(tmp_path: Path, capsys):
    output = tmp_path / "export.sqlite"
    output.write_bytes(b"keep")
    assert main(["db-export", str(MANIFEST), "--output", str(output)]) == 2
    assert output.read_bytes() == b"keep"
    assert main(["validate", str(MANIFEST)]) == 0


def test_export_refuses_to_replace_an_input_manifest(tmp_path: Path, capsys):
    import shutil

    root = tmp_path / "experiment"
    shutil.copytree(MANIFEST, root)
    manifest = root / "runevidence.json"
    before = manifest.read_bytes()
    assert main(["db-export", str(root), "--output", str(manifest), "--force"]) == 2
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "ERROR: db-export: refusing to write the cache over the input manifest.",
        "Nothing was written.",
    ]
    assert manifest.read_bytes() == before


def test_export_refuses_a_hard_link_to_the_input(tmp_path: Path, capsys):
    import shutil

    root = tmp_path / "experiment"
    shutil.copytree(MANIFEST, root)
    manifest = root / "runevidence.json"
    alias = tmp_path / "alias.sqlite"
    os.link(manifest, alias)
    assert main(["db-export", str(root), "--output", str(alias), "--force", "--json"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False
    assert data["error"] == "db-export: refusing to write the cache over the input manifest."
    assert os.stat(manifest).st_nlink == 2


@pytest.mark.parametrize("target", ("missing", "live", "loop"))
def test_export_refuses_a_symlink_output(tmp_path: Path, capsys, target):
    output = tmp_path / "cache.sqlite"
    if target == "missing":
        os.symlink(tmp_path / "absent.sqlite", output)
    elif target == "live":
        os.symlink(MANIFEST / "runevidence.json", output)
    else:
        os.symlink("cache.sqlite", output)
    assert main(["db-export", str(MANIFEST), "--output", str(output), "--force", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == (
        "db-export: refusing to write the cache to a symlink."
    )
    assert os.path.islink(output)
    assert not list(tmp_path.glob(".cache.sqlite*"))


def test_export_maps_a_write_failure_to_the_fixed_text(tmp_path: Path, capsys):
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"not a directory")
    output = blocker / "cache.sqlite"
    assert main(["db-export", str(MANIFEST), "--output", str(output), "--force"]) == 2
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "ERROR: db-export: the cache could not be written.",
        "Nothing was written.",
    ]
