"""Latest-step metric selection for workspace comparison surfaces."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from runevidence.rungraph_cli import main


def manifest(results: list[tuple[str, float]]) -> dict:
    return {
        "schema_version": "0.11",
        "project": {"id": "p", "name": "p"},
        "runs": [{"id": "r"}],
        "results": [
            {"id": f"res-{index}", "run_id": "r", "name": name, "value": value}
            for index, (name, value) in enumerate(results)
        ],
    }


def make_root(root: Path) -> Path:
    left = root / "a"
    left.mkdir(parents=True)
    (left / "runevidence.json").write_text(
        json.dumps(
            manifest(
                [
                    ("loss @ 5", 0.9),
                    ("loss @ 10", 0.5),
                    ("accuracy @ 3", 0.7),
                ]
            )
        ),
        encoding="utf-8",
    )
    right = root / "b"
    right.mkdir()
    (right / "runevidence.json").write_text(
        json.dumps(manifest([("loss @ 20", 0.4), ("accuracy @ 3", 0.8)])),
        encoding="utf-8",
    )
    assert main(["init", str(root), "--id", "study", "--name", "Study"]) == 0
    return root


def test_latest_selects_the_highest_step_per_run(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    capsys.readouterr()

    assert main(["compare", str(root), "--metric", "loss"]) == 0
    exact = json.loads(capsys.readouterr().out)
    assert exact["rows"] == []

    assert main(["compare", str(root), "--metric", "loss", "--latest"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["latest"] is True
    assert {row["value"] for row in data["rows"]} == {0.5, 0.4}
    assert {row["step"] for row in data["rows"]} == {10, 20}
    assert {row["name"] for row in data["rows"]} == {"loss"}


def test_latest_matrix_uses_base_names_and_steps(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    capsys.readouterr()

    assert main(["matrix", str(root), "--latest"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["latest"] is True
    assert data["metrics"] == ["accuracy", "loss"]
    losses = [cell for cell in data["cells"] if cell["metric"] == "loss"]
    assert {cell["value"] for cell in losses} == {0.4, 0.5}
    assert {cell["step"] for cell in losses} == {10, 20}


def test_latest_leaderboard_ranks_the_selected_values(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    capsys.readouterr()

    assert main(
        ["leaderboard", str(root), "--metric", "loss", "--direction", "min", "--latest"]
    ) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["latest"] is True
    assert [row["value"] for row in data["rows"]] == [0.4, 0.5]


STEP_EIGHT = 0.1111111119389534
INITIAL = "loss @ 9 [events.out.tfevents.initial] #c3ae4771e129faa9"
RESUMED = "loss @ 9 [events.out.tfevents.resumed] #0ed3f16731039a1d"


def spanning_manifest() -> dict:
    results = [
        ("loss @ 0", 0.9),
        ("loss @ 1", 0.8),
        ("loss @ 2", 0.7),
        ("loss @ 3", 0.6),
        ("loss @ 4", 0.5),
        ("loss @ 5", 0.4),
        ("loss @ 6", 0.3),
        ("loss @ 7", 0.2),
        ("loss @ 8", STEP_EIGHT),
        (INITIAL, 0.1),
        (RESUMED, 0.05),
    ]
    return manifest(results)


def make_spanning_root(root: Path) -> Path:
    for member in ("a", "b"):
        directory = root / member
        directory.mkdir(parents=True)
        (directory / "runevidence.json").write_text(
            json.dumps(spanning_manifest()), encoding="utf-8"
        )
    assert main(["init", str(root), "--id", "study", "--name", "Study"]) == 0
    return root


def test_latest_reads_spanning_file_names_in_workspace_stats_and_compare(
    tmp_path: Path, capsys
):
    root = make_spanning_root(tmp_path)
    capsys.readouterr()

    assert main(["stats", str(root), "--metric", "loss", "--latest", "--json"]) == 0
    stats = json.loads(capsys.readouterr().out)
    entry = stats["metrics"][0]
    assert entry["name"] == "loss"
    assert entry["rows"] == 4
    assert entry["ambiguous"] == 2
    assert entry["min"] == pytest.approx(0.05)
    assert entry["max"] == pytest.approx(0.1)
    assert entry["min"] != pytest.approx(STEP_EIGHT)

    assert main(["compare", str(root), "--metric", "loss", "--latest", "--json"]) == 0
    compared = json.loads(capsys.readouterr().out)
    assert {row["name"] for row in compared["rows"]} == {"loss"}
    assert {row["step"] for row in compared["rows"]} == {9}
    assert sorted(row["value"] for row in compared["rows"]) == pytest.approx(
        [0.05, 0.05, 0.1, 0.1]
    )

    assert main(["matrix", str(root), "--latest", "--json"]) == 0
    matrix = json.loads(capsys.readouterr().out)
    assert matrix["metrics"] == ["loss"]
    assert matrix["ambiguous"] == 2
    loss_cells = [cell for cell in matrix["cells"] if cell["metric"] == "loss"]
    assert all(cell["state"] == "ambiguous" for cell in loss_cells)
    assert "0.111111" not in json.dumps(matrix)
