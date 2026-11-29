"""``init --force`` binds an acknowledged replacement to the snapshot it names.

The loss report is computed before any backup and printed on refusal; replacing
a manifest that holds authored data or does not parse needs ``--accept-loss``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from runevidence import cli
from runevidence.cli import main
from runevidence.manifest import dump_raw

MANIFEST = "runevidence.json"
BAK = MANIFEST + ".bak"


def make_folder(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "runs" / "a").mkdir(parents=True)
    (root / "runs" / "a" / "metrics.json").write_bytes(b'{"accuracy": 1.0}\n')
    (root / "notes.txt").write_bytes(b"notes\n")
    assert main(["init", str(root)]) == 0
    return root


def read(root: Path) -> dict:
    return json.loads((root / MANIFEST).read_text(encoding="utf-8"))


def write(root: Path, doc: dict) -> bytes:
    data = dump_raw(doc).encode("utf-8")
    (root / MANIFEST).write_bytes(data)
    return data


def backups(root: Path) -> dict[str, bytes]:
    return {
        path.name: path.read_bytes()
        for path in root.iterdir()
        if path.name.startswith(BAK)
    }


def hand_write(root: Path) -> bytes:
    doc = read(root)
    run_id = doc["runs"][0]["id"]
    artifact_id = doc["artifacts"][0]["id"]
    doc["results"].append(
        {
            "id": "canary-result",
            "run_id": run_id,
            "name": "canary",
            "value": 1.0,
            "artifact_id": artifact_id,
        }
    )
    doc["evidence"].append(
        {
            "id": "canary-claim",
            "claim": "a hand-written claim",
            "supports": ["canary-result"],
        }
    )
    doc["relationships"].append(
        {"source": "canary-result", "target": run_id, "type": "result_of"}
    )
    doc["project"]["description"] = "hand-written"
    return write(root, doc)


def test_an_empty_parsed_manifest_needs_no_flag(tmp_path, capsys):
    root = make_folder(tmp_path)
    empty = {
        "schema_version": "0.1",
        "project": {"id": "empty", "name": "Empty"},
    }
    before = write(root, empty)
    capsys.readouterr()

    assert main(["init", str(root), "--force"]) == 0

    out = capsys.readouterr().out
    assert "accept-loss" not in out
    assert backups(root) == {BAK: before}


def test_a_non_empty_manifest_refuses_and_creates_no_backup(
    tmp_path, capsys, monkeypatch
):
    root = make_folder(tmp_path)
    before = hand_write(root)
    capsys.readouterr()

    def forbidden(*args, **kwargs):
        raise AssertionError("backup ran before the loss report was acknowledged")

    monkeypatch.setattr(cli, "_backup_existing", forbidden)

    assert main(["init", str(root), "--force"]) == 2

    out = capsys.readouterr().out
    assert "ERROR: the existing manifest holds data" in out
    assert "1 result" in out
    assert "1 claim" in out
    assert "1 relationship" in out
    assert "project description" in out
    assert "--accept-loss" in out
    assert (root / MANIFEST).read_bytes() == before
    assert backups(root) == {}


def test_the_flag_reports_the_loss_and_replaces_the_manifest(tmp_path, capsys):
    root = make_folder(tmp_path)
    before = hand_write(root)
    capsys.readouterr()

    assert main(["init", str(root), "--force", "--accept-loss"]) == 0

    out = capsys.readouterr().out
    assert "1 result" in out
    assert "1 claim" in out
    assert "1 relationship" in out
    assert backups(root) == {BAK: before}
    doc = read(root)
    assert doc["results"] == []
    assert doc["evidence"] == []
    assert doc["relationships"] == []
    assert doc["project"]["description"] is None


def test_the_acknowledged_snapshot_is_passed_to_save_raw(tmp_path, monkeypatch):
    root = make_folder(tmp_path)
    before = hand_write(root)
    seen: list[bytes] = []
    real_save = cli.save_raw

    def save(raw, path, *, expected_bytes):
        seen.append(expected_bytes)
        return real_save(raw, path, expected_bytes=expected_bytes)

    monkeypatch.setattr(cli, "save_raw", save)

    assert main(["init", str(root), "--force", "--accept-loss"]) == 0

    assert seen == [before]
    assert read(root)["results"] == []


def test_a_byte_change_before_the_save_exits_two(tmp_path, capsys, monkeypatch):
    root = make_folder(tmp_path)
    before = hand_write(root)
    capsys.readouterr()
    real_backup = cli._backup_existing

    def mutate(out, new):
        backup = real_backup(out, new)
        out.write_bytes(before + b" ")
        return backup

    monkeypatch.setattr(cli, "_backup_existing", mutate)

    assert main(["init", str(root), "--force", "--accept-loss"]) == 2

    assert cli.STALE_BYTES_TEXT in capsys.readouterr().out
    assert (root / MANIFEST).read_bytes() == before + b" "
    assert backups(root) == {BAK: before}


def test_an_unparseable_manifest_reports_bytes_and_digest(tmp_path, capsys):
    root = make_folder(tmp_path)
    unreadable = b"{not a manifest\n"
    (root / MANIFEST).write_bytes(unreadable)
    capsys.readouterr()

    assert main(["init", str(root), "--force"]) == 2

    out = capsys.readouterr().out
    assert f"{len(unreadable)} bytes" in out
    assert hashlib.sha256(unreadable).hexdigest() in out
    assert "--accept-loss" in out
    assert (root / MANIFEST).read_bytes() == unreadable
    assert backups(root) == {}


def test_an_unparseable_manifest_is_replaced_with_the_flag(tmp_path, capsys):
    root = make_folder(tmp_path)
    unreadable = b"{not a manifest\n"
    (root / MANIFEST).write_bytes(unreadable)
    capsys.readouterr()

    assert main(["init", str(root), "--force", "--accept-loss"]) == 0

    assert backups(root) == {BAK: unreadable}
    assert read(root)["schema_version"] == "0.1"


@pytest.mark.parametrize("version", ["0.2", "0.5", "0.11"])
def test_versioned_refusals_ignore_the_flag(tmp_path, capsys, version):
    root = make_folder(tmp_path)
    old = (root / MANIFEST).read_bytes()
    doc = read(root)
    doc["schema_version"] = version
    path = root / MANIFEST
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    before = path.read_bytes()
    capsys.readouterr()

    assert main(["init", str(root), "--force", "--accept-loss"]) == 2

    out = capsys.readouterr().out
    assert "declares schema" in out and "Nothing was written" in out
    assert path.read_bytes() == before
    assert backups(root) == {}


def test_accept_loss_without_force_is_a_usage_error(tmp_path, capsys):
    root = make_folder(tmp_path)
    before = (root / MANIFEST).read_bytes()
    capsys.readouterr()

    assert main(["init", str(root), "--accept-loss"]) == 2

    out = capsys.readouterr().out
    assert "--accept-loss requires --force" in out
    assert (root / MANIFEST).read_bytes() == before
    assert backups(root) == {}
