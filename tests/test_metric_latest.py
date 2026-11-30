"""Latest-step selection for single-manifest comparison routes."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from runevidence.cli import main
from runevidence.metric_steps import latest_names, split_step_name


def manifest() -> dict:
    return {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "p"},
        "runs": [{"id": "r1"}, {"id": "r2"}],
        "results": [
            {"id": "a10", "run_id": "r1", "name": "loss @ 10", "value": 0.5},
            {"id": "a20", "run_id": "r2", "name": "loss @ 20", "value": 0.4},
            {"id": "acc1", "run_id": "r1", "name": "accuracy @ 3", "value": 0.7},
            {"id": "acc2", "run_id": "r2", "name": "accuracy @ 3", "value": 0.8},
        ],
    }


def make_root(tmp_path: Path) -> Path:
    (tmp_path / "runevidence.json").write_text(json.dumps(manifest()), encoding="utf-8")
    return tmp_path


def test_compare_latest_matches_step_families(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    assert main(
        ["compare", str(root), "--base", "r1", "--target", "r2", "--latest", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["latest"] is True
    row = next(item for item in data["results"] if item["name"] == "loss")
    assert row["baseline"] == 0.5
    assert row["target"] == 0.4
    assert row["delta"] == pytest.approx(-0.1)

    assert main(["compare", str(root), "--base", "r1", "--target", "r2", "--json"]) == 0
    exact = json.loads(capsys.readouterr().out)
    names = {item["name"] for item in exact["results"]}
    assert "loss" not in names


def test_matrix_latest_uses_base_names(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    assert main(["matrix", str(root), "--latest", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["latest"] is True
    assert [row["metric"] for row in data["runs"][0]["values"]] == ["accuracy", "loss"]


def test_leaderboard_latest_ranks_base_metric(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    assert main(
        ["leaderboard", str(root), "--metric", "loss", "--direction", "min", "--latest", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["latest"] is True
    assert data["metric"] == "loss"
    assert [row["value"] for row in data["ranked"]] == [0.4, 0.5]


# --- names that span event files -------------------------------------------

INITIAL = "loss @ 9 [events.out.tfevents.initial] #c3ae4771e129faa9"
RESUMED = "loss @ 9 [events.out.tfevents.resumed] #0ed3f16731039a1d"
STEP_EIGHT = 0.1111111119389534


def test_split_step_name_reads_the_spanning_file_form():
    assert split_step_name("loss @ 8") == ("loss", 8)
    assert split_step_name(INITIAL) == ("loss", 9)
    assert split_step_name(RESUMED) == ("loss", 9)


def test_latest_names_keeps_every_name_at_the_highest_spanning_step():
    names = [f"loss @ {step}" for step in range(9)] + [INITIAL, RESUMED]
    assert latest_names(names) == {INITIAL, RESUMED}


# An independent event writer (CRC32C, varints, protobuf message bytes), so the
# fixture needs no TensorBoard, TensorFlow, protobuf or google-crc32c.
_MASK_DELTA = 0xA282EAD8


def _build_crc32c_table() -> tuple[int, ...]:
    table = []
    polynomial = 0x82F63B78
    for index in range(256):
        crc = index
        for _ in range(8):
            crc = (crc >> 1) ^ polynomial if crc & 1 else crc >> 1
        table.append(crc)
    return tuple(table)


_CRC32C_TABLE = _build_crc32c_table()


def _crc32c(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for byte in data:
        crc = _CRC32C_TABLE[(crc ^ byte) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF


def _masked_crc32c(data: bytes) -> int:
    crc = _crc32c(data)
    return (((crc >> 15) | (crc << 17)) + _MASK_DELTA) & 0xFFFFFFFF


def _varint(value: int) -> bytes:
    encoded = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            encoded.append(byte | 0x80)
        else:
            encoded.append(byte)
            return bytes(encoded)


def _key(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _varint_field(field: int, value: int) -> bytes:
    return _key(field, 0) + _varint(value)


def _bytes_field(field: int, payload: bytes) -> bytes:
    return _key(field, 2) + _varint(len(payload)) + payload


def _float_field(field: int, value: float) -> bytes:
    return _key(field, 5) + struct.pack("<f", value)


def _record(payload: bytes) -> bytes:
    header = struct.pack("<Q", len(payload))
    return (
        header
        + struct.pack("<I", _masked_crc32c(header))
        + payload
        + struct.pack("<I", _masked_crc32c(payload))
    )


def _scalar_event(tag: bytes, number: float, *, step: int) -> bytes:
    value = _bytes_field(1, tag) + _float_field(2, number)
    summary = _bytes_field(1, value)
    payload = _varint_field(2, step) + _bytes_field(5, summary)
    return _record(payload)


@pytest.fixture
def spanning_root(tmp_path: Path) -> Path:
    """Two event files in each of two runs: steps 0-9 in one, step 9 in the other."""
    root = tmp_path / "experiment"
    numbers = [0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 1.0 / 9.0, 0.1]
    for name in ("a", "b"):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / "events.out.tfevents.initial").write_bytes(
            b"".join(
                _scalar_event(b"loss", number, step=step)
                for step, number in enumerate(numbers)
            )
        )
        (directory / "events.out.tfevents.resumed").write_bytes(
            _scalar_event(b"loss", 0.05, step=9)
        )
    assert main(["init", str(root), "--adapter", "tensorboard"]) == 0
    return root


def _run_ids(root: Path) -> dict[str, str]:
    document = json.loads((root / "runevidence.json").read_text(encoding="utf-8"))
    return {run["name"]: run["id"] for run in document["runs"]}


def test_stats_latest_reads_the_highest_spanning_file_step(spanning_root: Path, capsys):
    capsys.readouterr()
    assert main(
        ["stats", str(spanning_root), "--metric", "loss", "--latest", "--json"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    entry = data["metrics"][0]
    assert entry["name"] == "loss"
    assert entry["rows"] == 4
    assert entry["min"] == pytest.approx(0.05)
    assert entry["max"] == pytest.approx(0.1)
    assert entry["mean"] == pytest.approx(0.075)
    assert entry["min"] != pytest.approx(STEP_EIGHT)


def test_matrix_latest_refuses_the_ambiguous_spanning_step(spanning_root: Path, capsys):
    capsys.readouterr()
    assert main(["matrix", str(spanning_root), "--latest", "--json"]) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["ok"] is False
    assert "multiple results named 'loss'; refusing ambiguous matrix" in document["error"]
    assert "0.111111" not in json.dumps(document)


def test_leaderboard_latest_refuses_the_ambiguous_spanning_step(
    spanning_root: Path, capsys
):
    capsys.readouterr()
    assert main(
        [
            "leaderboard",
            str(spanning_root),
            "--metric",
            "loss",
            "--direction",
            "min",
            "--latest",
            "--json",
        ]
    ) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["ok"] is False
    assert (
        "multiple results named 'loss'; refusing ambiguous leaderboard"
        in document["error"]
    )
    assert "0.111111" not in json.dumps(document)


def test_compare_latest_refuses_the_ambiguous_spanning_step(spanning_root: Path, capsys):
    capsys.readouterr()
    runs = _run_ids(spanning_root)
    assert main(
        [
            "compare",
            str(spanning_root),
            "--base",
            runs["a"],
            "--target",
            runs["b"],
            "--latest",
            "--json",
        ]
    ) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["ok"] is False
    assert (
        "multiple latest results named 'loss'; refusing ambiguous comparison"
        in document["error"]
    )
    assert "0.111111" not in json.dumps(document)
