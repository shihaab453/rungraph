"""Opt-in TensorBoard scalar byte refresh on schema 0.5 through 0.11."""

from __future__ import annotations

import hashlib
import json
import struct
import zlib
from pathlib import Path

import pytest

import tensorboard_builder as tb
from runevidence import edit
from runevidence.checks.files import SnapshotRead
from runevidence.checks.results import TENSORBOARD_PROFILE_HINT
from runevidence.cli import main
from runevidence.manifest import validate_manifest


def event(tag: bytes = b"loss", value: float = 0.5, step: int = 1) -> bytes:
    return tb.records(
        tb.event(step=step, summary_bytes=tb.summary(tb.value(tag=tag, simple_value=value)))
    )


def string_event(tag: bytes = b"cfg", text: bytes = b"hello", step: int = 0) -> bytes:
    tensor = tb.tensor(dtype=7, shape_bytes=tb.shape([1]), extra=tb.bytes_field(8, text))
    return tb.records(
        tb.event(step=step, summary_bytes=tb.summary(tb.value(tag=tag, tensor_bytes=tensor)))
    )


def losing_tensor_event(value: float = 0.5, step: int = 1) -> bytes:
    """A scalar that wins its oneof beside a tensor no 0.5 parser decodes.

    The dim size is a length-delimited field instead of a varint, so only the
    0.9 and later parsers, which decode every tensor for its digest, refuse it.
    """
    bad_dim = tb.dim(extra=tb.bytes_field(1, b"\x01"))
    tensor = tb.tensor(dtype=1, shape_bytes=tb.shape([bad_dim]))
    payload = (
        tb.bytes_field(1, b"loss")
        + tb.bytes_field(8, tensor)
        + tb.float_field(2, value)
    )
    return tb.records(tb.event(step=step, summary_bytes=tb.summary(payload)))


def scalar_result(identifier: str = "r", *, tag: str = "loss", value=0.5, occurrence: int = 0) -> dict:
    return {
        "id": identifier,
        "run_id": "run",
        "name": tag,
        "value": value,
        "artifact_id": "a",
        "locator": {
            "kind": "tensorboard",
            "tag": tag,
            "step": 1,
            "occurrence": occurrence,
        },
    }


def make_root(
    tmp_path: Path,
    *,
    data: bytes | None = None,
    value: float = 0.5,
    schema: str = "0.5",
    artifact: dict | None = None,
    results: list[dict] | None = None,
    extra_results: list[dict] | None = None,
) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    data = event() if data is None else data
    (tmp_path / "e.tfevents").write_bytes(data)
    art = {
        "id": "a",
        "path": "e.tfevents",
        "sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data),
    }
    if artifact:
        art.update(artifact)
    if results is None:
        results = [
            {
                "id": "r",
                "run_id": "run",
                "name": "loss",
                "value": value,
                "artifact_id": "a",
                "locator": {
                    "kind": "tensorboard",
                    "tag": "loss",
                    "step": 1,
                    "occurrence": 0,
                },
            }
        ]
    else:
        results = [dict(result) for result in results]
    results.extend(extra_results or [])
    document = {
        "schema_version": schema,
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "run", "name": "R"}],
        "artifacts": [art],
        "results": results,
    }
    validate_manifest(document)
    (tmp_path / "runevidence.json").write_text(
        json.dumps(document), encoding="utf-8", newline="\n"
    )
    return tmp_path


def add_string_artifact(root: Path) -> None:
    """Add artifact ``b`` with one 0.6 string result, leaving ``a`` scalar-only."""
    data = string_event()
    (root / "s.tfevents").write_bytes(data)
    document = json.loads((root / "runevidence.json").read_text())
    document["artifacts"].append(
        {
            "id": "b",
            "path": "s.tfevents",
            "sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data),
        }
    )
    document["results"].append(
        {
            "id": "s",
            "run_id": "run",
            "name": "cfg",
            "value": "hello",
            "artifact_id": "b",
            "locator": {
                "kind": "tensorboard-string",
                "tag": "cfg",
                "step": 0,
                "occurrence": 0,
            },
        }
    )
    (root / "runevidence.json").write_text(json.dumps(document), encoding="utf-8")


def test_appended_bytes_refresh_without_rewriting_values(tmp_path: Path, capsys):
    root = make_root(tmp_path, artifact={"volatile": False})
    before = json.loads((root / "runevidence.json").read_text())
    (root / "e.tfevents").write_bytes(event() + event(value=0.6, step=2))

    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    out = capsys.readouterr().out
    after = json.loads((root / "runevidence.json").read_text())
    assert after["results"] == before["results"]
    assert after["artifacts"][0]["volatile"] is False
    assert after["artifacts"][0]["sha256"] != before["artifacts"][0]["sha256"]
    assert after["artifacts"][0]["size_bytes"] > before["artifacts"][0]["size_bytes"]
    assert "NOTE a: accepted new event bytes" in out
    assert "Re-recorded 1 file" in out
    assert "  Checked 1 result: 1 tensorboard" in out
    assert main(["validate", str(root), "--strict"]) == 0


def test_changed_value_requires_result_edit_first(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    (root / "e.tfevents").write_bytes(event(value=0.75))
    before = (root / "runevidence.json").read_bytes()

    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    out = capsys.readouterr().out
    assert "recorded value does not match" in out
    assert out.count("Nothing was written.") == 1
    assert (root / "runevidence.json").read_bytes() == before

    entry = root / "r.json"
    entry.write_text('{"id":"r","value":0.75}', encoding="utf-8")
    assert main(["result", "edit", str(root), "--file", str(entry)]) == 0
    capsys.readouterr()
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    assert main(["validate", str(root), "--strict"]) == 0


def test_missing_locator_refuses_and_writes_nothing(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    (root / "e.tfevents").write_bytes(event(tag=b"other"))
    before = (root / "runevidence.json").read_bytes()
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    assert "was not found" in capsys.readouterr().out
    assert (root / "runevidence.json").read_bytes() == before


def test_mixed_locator_styles_are_refused(tmp_path: Path, capsys):
    root = make_root(
        tmp_path,
        extra_results=[
            {
                "id": "j",
                "run_id": "run",
                "name": "json",
                "value": 1,
                "artifact_id": "a",
                "locator": "/loss",
            }
        ],
    )
    before = (root / "runevidence.json").read_bytes()
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    out = capsys.readouterr().out
    assert (
        "ERROR: rehash cannot refresh 'a': the artifact reads a JSON-pointer result, "
        "which this command does not refresh\n"
        "Nothing was written.\n"
    ) == out
    assert (root / "runevidence.json").read_bytes() == before


@pytest.mark.parametrize(
    ("locator", "label"),
    (
        ({"kind": "jsonl", "line": 1, "pointer": "/loss"}, "jsonl"),
        ({"kind": "csv-cell", "row": 1, "column": 1, "header": "loss"}, "csv-cell"),
        ("/loss", "JSON-pointer"),
        (None, "locator-less"),
    ),
)
def test_unhandled_result_labels_are_named(tmp_path: Path, capsys, locator, label):
    root = make_root(
        tmp_path,
        extra_results=[
            {
                "id": "x",
                "run_id": "run",
                "name": "other",
                "value": 1,
                "artifact_id": "a",
                "locator": locator,
            }
        ],
    )
    before = (root / "runevidence.json").read_bytes()
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    assert (
        f"ERROR: rehash cannot refresh 'a': the artifact reads a {label} result, "
        "which this command does not refresh\nNothing was written.\n"
    ) == capsys.readouterr().out
    assert (root / "runevidence.json").read_bytes() == before


def test_schema_0_6_scalar_target_refreshes_beside_a_string_result(tmp_path: Path, capsys):
    root = make_root(tmp_path, schema="0.6")
    add_string_artifact(root)
    before = json.loads((root / "runevidence.json").read_text())
    (root / "e.tfevents").write_bytes(event() + event(value=0.6, step=2))

    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    out = capsys.readouterr().out
    after = json.loads((root / "runevidence.json").read_text())
    assert after["results"] == before["results"]
    assert after["artifacts"][0]["sha256"] != before["artifacts"][0]["sha256"]
    assert after["artifacts"][0]["size_bytes"] > before["artifacts"][0]["size_bytes"]
    assert after["artifacts"][1] == before["artifacts"][1]
    assert "Re-recorded 1 file" in out
    assert "  Checked 1 result: 1 tensorboard" in out
    assert main(["validate", str(root), "--strict"]) == 0


def test_schema_0_6_target_with_a_string_result_is_refreshed(tmp_path: Path, capsys):
    root = make_root(tmp_path, schema="0.6")
    document = json.loads((root / "runevidence.json").read_text())
    document["results"].append(
        {
            "id": "s2",
            "run_id": "run",
            "name": "cfg on a",
            "value": "hello",
            "artifact_id": "a",
            "locator": {
                "kind": "tensorboard-string",
                "tag": "cfg",
                "step": 0,
                "occurrence": 0,
            },
        }
    )
    (root / "runevidence.json").write_text(json.dumps(document), encoding="utf-8")
    before = json.loads((root / "runevidence.json").read_text())
    (root / "e.tfevents").write_bytes(string_event() + event())

    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    out = capsys.readouterr().out
    after = json.loads((root / "runevidence.json").read_text())
    assert after["results"] == before["results"]
    assert after["artifacts"][0]["sha256"] != before["artifacts"][0]["sha256"]
    assert (
        "  Checked 2 results: 1 tensorboard, 1 tensorboard-string" in out
    )
    assert main(["validate", str(root), "--strict"]) == 0


def test_schema_0_4_is_refused(tmp_path: Path, capsys):
    root = make_root(tmp_path, schema="0.4", results=[])
    before = (root / "runevidence.json").read_bytes()
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    assert (
        "ERROR: rehash cannot refresh: the manifest schema is not 0.5 through 0.11\n"
        "Nothing was written.\n"
    ) == capsys.readouterr().out
    assert (root / "runevidence.json").read_bytes() == before


def test_schema_0_4_valid_locator_is_refused(tmp_path: Path, capsys):
    root = make_root(
        tmp_path,
        schema="0.4",
        results=[
            {
                "id": "j",
                "run_id": "run",
                "name": "pointer",
                "value": 1,
                "artifact_id": "a",
                "locator": "/loss",
            }
        ],
    )
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    out = capsys.readouterr().out
    assert out.count("\n") == 2
    assert "the manifest schema is not 0.5 through 0.11" in out


@pytest.mark.parametrize("schema", ("0.6", "0.7", "0.8"))
def test_wide_schemas_accept_the_losing_tensor_bytes(tmp_path: Path, capsys, schema):
    root = make_root(tmp_path, schema=schema, data=losing_tensor_event())
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    out = capsys.readouterr().out
    assert "Verified 1 file; no changes." in out
    assert "  Checked 1 result: 1 tensorboard" in out


def test_schema_0_9_refuses_the_losing_tensor_bytes(tmp_path: Path, capsys):
    root = make_root(tmp_path, schema="0.9", data=losing_tensor_event())
    before = (root / "runevidence.json").read_bytes()
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    assert (
        f"ERROR: Cannot refresh event bytes for 'a': {TENSORBOARD_PROFILE_HINT}\n"
        "Nothing was written.\n"
    ) == capsys.readouterr().out
    assert (root / "runevidence.json").read_bytes() == before


def test_noop_and_size_only_output(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    out = capsys.readouterr().out
    assert "  Checked 1 result: 1 tensorboard\nVerified 1 file; no changes.\n" in out

    document = json.loads((root / "runevidence.json").read_text())
    document["artifacts"][0]["size_bytes"] = 1
    (root / "runevidence.json").write_text(json.dumps(document), encoding="utf-8")
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    out = capsys.readouterr().out
    assert "size 1 ->" in out
    assert "sha256 unchanged" in out
    assert "NOTE" not in out
    assert "  Checked 1 result: 1 tensorboard" in out


def test_occurrence_shift_with_equal_values_succeeds(tmp_path: Path, capsys):
    duplicate = event() + event()
    root = make_root(
        tmp_path,
        data=duplicate,
        results=[
            scalar_result("r0", occurrence=0),
            scalar_result("r1", occurrence=1),
        ],
    )
    before = json.loads((root / "runevidence.json").read_text())
    (root / "e.tfevents").write_bytes(event() + duplicate)

    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    out = capsys.readouterr().out
    after = json.loads((root / "runevidence.json").read_text())
    assert after["results"] == before["results"]
    assert after["artifacts"][0]["sha256"] != before["artifacts"][0]["sha256"]
    assert (
        "  NOTE a: accepted new event bytes; recorded TensorBoard locators are "
        "positional within their counting family, so a duplicate insertion or deletion "
        "can retarget an occurrence or a TF2 media element even when its value is "
        "unchanged" in out
    )
    assert "  Checked 2 results: 2 tensorboard" in out


def test_occurrence_past_the_end_refuses(tmp_path: Path, capsys):
    root = make_root(tmp_path, results=[scalar_result("r0", occurrence=1)])
    before = (root / "runevidence.json").read_bytes()
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    out = capsys.readouterr().out
    assert "locator tensorboard:step=1,occurrence=1 was not found in 'e.tfevents'." in out
    assert out.count("Nothing was written.") == 1
    assert (root / "runevidence.json").read_bytes() == before


def test_exact_id_selectors_and_flag_conflicts(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    for target in ("run:x", "path:x", "folder:x", "glob:*", "id:"):
        assert main(["rehash", str(root), target, "--refresh-locators"]) == 2
        assert "only exact artifact IDs" in capsys.readouterr().out
    for args in (
        ["--all"],
        ["--volatile"],
        ["--no-volatile"],
        ["--directory"],
    ):
        before = (root / "runevidence.json").read_bytes()
        assert main(["rehash", str(root), "a", "--refresh-locators", *args]) == 2
        assert (root / "runevidence.json").read_bytes() == before


def test_volatile_directory_and_null_digest_are_refused(tmp_path: Path, capsys):
    for artifact, reason in (
        ({"volatile": True}, "it is volatile"),
        ({"artifact_type": "directory", "digest_format": "runevidence-directory-v1"}, "directory"),
        ({"sha256": None}, "no recorded digest"),
    ):
        root = make_root(tmp_path / reason.replace(" ", "-"), artifact=artifact)
        assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
        assert reason in capsys.readouterr().out


def test_10001_entries_cap_is_checked_before_reads(tmp_path: Path, capsys, monkeypatch):
    results = [
        {
            "id": f"r{index}",
            "run_id": "run",
            "name": f"m{index}",
            "value": 0.5,
            "artifact_id": "a",
            "locator": {"kind": "tensorboard", "tag": "loss", "step": 1, "occurrence": 0},
        }
        for index in range(10_001)
    ]
    root = make_root(tmp_path, extra_results=results[1:])
    called = {"read": False}

    def fail_read(*args, **kwargs):
        called["read"] = True
        raise AssertionError("read must not run after cap refusal")

    monkeypatch.setattr(edit, "_read_snapshot_parts", fail_read)
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    assert (
        "ERROR: the selected TensorBoard summaries exceed the 10,000-result, 16 MiB "
        "tag or 16 MiB histogram-JSON limit; nothing was written\n"
        "Nothing was written.\n"
    ) == capsys.readouterr().out
    assert called["read"] is False


def test_tag_metadata_cap_is_checked_before_reads(tmp_path: Path, capsys, monkeypatch):
    tag = "t" * 4096
    results = [scalar_result(f"r{index}", tag=tag) for index in range(4097)]
    root = make_root(tmp_path, data=event(tag=tag.encode()), results=results)
    called = {"read": False}

    def fail_read(*args, **kwargs):
        called["read"] = True
        raise AssertionError("read must not run after cap refusal")

    monkeypatch.setattr(edit, "_read_snapshot_parts", fail_read)
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    out = capsys.readouterr().out
    assert out.count("\n") == 2
    assert "the selected TensorBoard summaries exceed" in out
    assert called["read"] is False


def test_null_digest_target_is_refused_before_the_cap(tmp_path: Path, capsys):
    results = [
        {
            "id": f"r{index}",
            "run_id": "run",
            "name": f"m{index}",
            "value": 0.5,
            "artifact_id": "a",
            "locator": {"kind": "tensorboard", "tag": "loss", "step": 1, "occurrence": 0},
        }
        for index in range(10_001)
    ]
    root = make_root(tmp_path, artifact={"sha256": None}, extra_results=results[1:])
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    out = capsys.readouterr().out
    assert "it has no recorded digest" in out
    assert "summaries exceed" not in out


@pytest.mark.parametrize(
    ("schema", "name"),
    (
        ("0.5", "scan_scalars"),
        ("0.6", "scan_tensorboard_06"),
        ("0.7", "scan_tensorboard_07"),
        ("0.8", "scan_tensorboard_08"),
        ("0.9", "scan_tensorboard_09"),
        ("0.10", "scan_tensorboard_10"),
        ("0.11", "scan_tensorboard_10"),
    ),
)
def test_scanner_is_selected_by_schema(tmp_path: Path, capsys, monkeypatch, schema, name):
    root = make_root(tmp_path, schema=schema)
    calls = {name: 0, "reads": 0}
    real_scan = getattr(edit, name)
    real_read = edit._read_snapshot_parts

    def scan(*args, **kwargs):
        calls[name] += 1
        return real_scan(*args, **kwargs)

    def read(*args, **kwargs):
        calls["reads"] += 1
        return real_read(*args, **kwargs)

    monkeypatch.setattr(edit, name, scan)
    monkeypatch.setattr(edit, "_read_snapshot_parts", read)
    for other in (
        "scan_scalars",
        "scan_tensorboard_06",
        "scan_tensorboard_07",
        "scan_tensorboard_08",
        "scan_tensorboard_09",
        "scan_tensorboard_10",
    ):
        if other == name:
            continue
        monkeypatch.setattr(
            edit,
            other,
            lambda *args, _other=other, **kwargs: (_ for _ in ()).throw(
                AssertionError(_other)
            ),
        )
    (root / "e.tfevents").write_bytes(event() + event(value=0.6, step=2))
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    assert calls == {name: 1, "reads": 1}


def test_schema_0_11_still_calls_the_tf2_histogram_scanner_empty(
    tmp_path: Path, capsys, monkeypatch
):
    root = make_root(tmp_path, schema="0.11")
    seen = []
    real_scan = edit.scan_tf2_histograms

    def scan(data, requests):
        seen.append(list(requests))
        return real_scan(data, requests)

    monkeypatch.setattr(edit, "scan_tf2_histograms", scan)
    (root / "e.tfevents").write_bytes(event() + event(value=0.6, step=2))
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    assert seen == [[]]


def test_refresh_uses_one_snapshot_and_no_sha256_file(tmp_path: Path, monkeypatch):
    root = make_root(tmp_path)
    count = {"reads": 0}
    real_read = edit._read_snapshot_parts

    def counted(*args, **kwargs):
        count["reads"] += 1
        return real_read(*args, **kwargs)

    monkeypatch.setattr(edit, "_read_snapshot_parts", counted)
    monkeypatch.setattr(edit, "sha256_file", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("sha256_file")))
    (root / "e.tfevents").write_bytes(event() + event(value=0.6, step=2))
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    assert count["reads"] == 1


def test_digest_change_warns_about_dependent_claims(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    document = json.loads((root / "runevidence.json").read_text())
    document["evidence"] = [
        {"id": "c", "claim": "loss is stable", "supports": ["r"], "contradicts": []}
    ]
    (root / "runevidence.json").write_text(json.dumps(document), encoding="utf-8")
    (root / "e.tfevents").write_bytes(event() + event(value=0.6, step=2))
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    assert "Re-read these claims" in capsys.readouterr().out


def test_dry_run_refreshes_nothing(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    before = (root / "runevidence.json").read_bytes()
    (root / "e.tfevents").write_bytes(event() + event(value=0.6, step=2))
    assert main(["rehash", str(root), "a", "--refresh-locators", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Would re-record 1 file" in out
    assert "  Would check 1 result: 1 tensorboard" in out
    assert "Checked" not in out
    assert "Dry run: nothing was written." in out
    assert (root / "runevidence.json").read_bytes() == before


def test_unknown_id_and_default_refusal(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    assert main(["rehash", str(root), "missing", "--refresh-locators"]) == 2
    assert "no artifact has ID 'missing'" in capsys.readouterr().out
    assert main(["rehash", str(root), "a"]) == 2
    assert "LOCATOR_REFRESH_UNSUPPORTED" in capsys.readouterr().out


def test_missing_event_file_uses_the_state_message(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    (root / "e.tfevents").unlink()
    before = (root / "runevidence.json").read_bytes()
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    assert "Cannot refresh event bytes for 'a': the event file is missing" in capsys.readouterr().out
    assert (root / "runevidence.json").read_bytes() == before


def test_late_second_artifact_failure_writes_nothing(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    document = json.loads((root / "runevidence.json").read_text())
    second = event(tag=b"other")
    (root / "e2.tfevents").write_bytes(second)
    document["artifacts"].append(
        {
            "id": "b",
            "path": "e2.tfevents",
            "sha256": hashlib.sha256(second).hexdigest(),
            "size_bytes": len(second),
        }
    )
    document["results"].append(
        {
            "id": "r2",
            "run_id": "run",
            "name": "other",
            "value": 0.5,
            "artifact_id": "b",
            "locator": {"kind": "tensorboard", "tag": "other", "step": 1, "occurrence": 0},
        }
    )
    (root / "runevidence.json").write_text(json.dumps(document), encoding="utf-8")
    (root / "e.tfevents").write_bytes(event() + event(value=0.6, step=2))
    (root / "e2.tfevents").write_bytes(event(tag=b"changed"))
    before = (root / "runevidence.json").read_bytes()
    assert main(["rehash", str(root), "a", "b", "--refresh-locators"]) == 2
    out = capsys.readouterr().out
    assert "was not found" in out
    assert out.count("Nothing was written.") == 1
    assert (root / "runevidence.json").read_bytes() == before
    assert sorted(path.name for path in root.iterdir()) == [
        "e.tfevents",
        "e2.tfevents",
        "runevidence.json",
    ]


def test_non_numeric_recorded_value_is_refused(tmp_path: Path, capsys):
    root = make_root(tmp_path, value=True)
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    assert "is not a TensorBoard scalar" in capsys.readouterr().out


def test_same_size_digest_change_updates_only_the_digest(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    (root / "e.tfevents").write_bytes(event(value=0.75))
    entry = root / "r.json"
    entry.write_text('{"id":"r","value":0.75}', encoding="utf-8")
    assert main(["result", "edit", str(root), "--file", str(entry)]) == 0
    capsys.readouterr()
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 0
    out = capsys.readouterr().out
    assert "sha256" in out
    assert "-> " in out
    assert "size " not in out


def test_validate_points_to_refresh_for_a_changed_scalar(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    (root / "e.tfevents").write_bytes(event(value=0.75))
    assert main(["validate", str(root)]) == 1
    assert "--refresh-locators" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("state", "message"),
    (
        ("missing", "the event file is missing"),
        ("unreadable", "the event file is unreadable"),
        ("changed", "the event file changed during the read or is not a regular file"),
        ("symlinked-parent", "a parent of the event file is a symlink"),
        ("refused-path", "the event path has a refused shape"),
        ("refused-alias", "the event path resolves through a refused alias"),
        ("escapes-root", "the event path escapes the experiment folder"),
        ("over-cap", "the event file exceeds the 128 MiB TensorBoard limit"),
    ),
)
def test_snapshot_states_use_the_class_e_form(
    tmp_path: Path, capsys, monkeypatch, state, message
):
    root = make_root(tmp_path)
    before = (root / "runevidence.json").read_bytes()
    monkeypatch.setattr(edit, "_read_snapshot_parts", lambda *args, **kwargs: SnapshotRead(state))
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    assert (
        f"ERROR: Cannot refresh event bytes for 'a': {message}\nNothing was written.\n"
    ) == capsys.readouterr().out
    assert (root / "runevidence.json").read_bytes() == before


def test_refresh_never_prints_a_finding_code(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    (root / "e.tfevents").write_bytes(event(tag=b"other"))
    assert main(["validate", str(root)]) == 1
    validate_out = capsys.readouterr().out
    assert "locator-mismatch" in validate_out
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    refresh_out = capsys.readouterr().out
    assert "was not found" in refresh_out
    assert "locator-mismatch" not in refresh_out
    assert "ERROR " not in refresh_out


def test_value_mismatch_parity_with_validate(tmp_path: Path, capsys):
    root = make_root(tmp_path)
    (root / "e.tfevents").write_bytes(event(value=0.75))
    assert main(["validate", str(root)]) == 1
    validate_out = capsys.readouterr().out
    assert "result-value-mismatch" in validate_out
    before = (root / "runevidence.json").read_bytes()
    assert main(["rehash", str(root), "a", "--refresh-locators"]) == 2
    refresh_out = capsys.readouterr().out
    assert (
        "ERROR: Cannot refresh result 'r': recorded value does not match the current "
        "locator. Record the intended value with 'runevidence result edit' first.\n"
        "Nothing was written.\n"
    ) == refresh_out
    assert "result-value-mismatch" not in refresh_out
    assert (root / "runevidence.json").read_bytes() == before


def test_two_artifacts_are_read_once_each(tmp_path: Path, monkeypatch):
    root = make_root(tmp_path)
    second = event(tag=b"other")
    (root / "e2.tfevents").write_bytes(second)
    document = json.loads((root / "runevidence.json").read_text())
    document["artifacts"].append(
        {
            "id": "b",
            "path": "e2.tfevents",
            "sha256": hashlib.sha256(second).hexdigest(),
            "size_bytes": len(second),
        }
    )
    document["results"].append(
        {
            "id": "r2",
            "run_id": "run",
            "name": "other",
            "value": 0.5,
            "artifact_id": "b",
            "locator": {"kind": "tensorboard", "tag": "other", "step": 1, "occurrence": 0},
        }
    )
    (root / "runevidence.json").write_text(json.dumps(document), encoding="utf-8")
    count = {"reads": 0}
    real_read = edit._read_snapshot_parts

    def counted(*args, **kwargs):
        count["reads"] += 1
        return real_read(*args, **kwargs)

    monkeypatch.setattr(edit, "_read_snapshot_parts", counted)
    monkeypatch.setattr(
        edit, "sha256_file", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("sha256_file"))
    )
    assert main(["rehash", str(root), "a", "b", "--refresh-locators"]) == 0
    assert count["reads"] == 2


REFRESH_HINT = (
    "This artifact feeds recorded values read through a structured locator. "
    "If every recorded TensorBoard locator still matches, refresh the bytes with "
    "`runevidence rehash <folder> a --refresh-locators`; otherwise restore the "
    "original file."
)
STRUCTURED_ONLY_HINT = (
    "This artifact feeds recorded values read through a structured locator, "
    "so `runevidence rehash` cannot accept its bytes. Restore the original "
    "file, or regenerate the manifest with the adapter that produced it."
)


@pytest.mark.parametrize("schema", ("0.5", "0.6", "0.7", "0.8", "0.9", "0.10", "0.11"))
def test_validate_hint_covers_every_schema(tmp_path: Path, capsys, schema):
    root = make_root(tmp_path, schema=schema)
    (root / "e.tfevents").write_bytes(event(value=0.75))
    assert main(["validate", str(root)]) == 1
    out = capsys.readouterr().out
    assert REFRESH_HINT in out
    assert STRUCTURED_ONLY_HINT not in out


def test_validate_hint_covers_a_handled_string_result(tmp_path: Path, capsys):
    root = make_root(tmp_path, schema="0.6")
    add_string_artifact(root)
    document = json.loads((root / "runevidence.json").read_text())
    document["results"].append(
        {
            "id": "s2",
            "run_id": "run",
            "name": "cfg on a",
            "value": "hello",
            "artifact_id": "a",
            "locator": {
                "kind": "tensorboard-string",
                "tag": "cfg",
                "step": 0,
                "occurrence": 0,
            },
        }
    )
    (root / "runevidence.json").write_text(json.dumps(document), encoding="utf-8")
    (root / "e.tfevents").write_bytes(event(value=0.75))
    assert main(["validate", str(root)]) == 1
    out = capsys.readouterr().out
    assert REFRESH_HINT in out
    assert STRUCTURED_ONLY_HINT not in out


def test_validate_hint_gate_keeps_a_jsonl_result_out(tmp_path: Path, capsys):
    root = make_root(tmp_path, schema="0.6")
    document = json.loads((root / "runevidence.json").read_text())
    document["results"].append(
        {
            "id": "j",
            "run_id": "run",
            "name": "line",
            "value": 1,
            "artifact_id": "a",
            "locator": {"kind": "jsonl", "line": 1, "pointer": "/loss"},
        }
    )
    (root / "runevidence.json").write_text(json.dumps(document), encoding="utf-8")
    (root / "e.tfevents").write_bytes(event(value=0.75))
    assert main(["validate", str(root)]) == 1
    out = capsys.readouterr().out
    assert STRUCTURED_ONLY_HINT in out
    assert REFRESH_HINT not in out


# --- every handled locator kind ---------------------------------------------


def png(width: int = 8, height: int = 8, *, body: bytes = b"\x01") -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", body)
        + chunk(b"IEND", b"")
    )


def wav(frames: bytes = b"\x00\x00" * 4) -> bytes:
    fmt = struct.pack("<HHIIHH", 1, 1, 8000, 16000, 2, 16)
    chunks = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    chunks += b"data" + struct.pack("<I", len(frames)) + frames
    return b"RIFF" + struct.pack("<I", len(chunks) + 4) + b"WAVE" + chunks


def histogram_event(
    tag: bytes = b"hist",
    *,
    step: int = 0,
    values=(0.0, 1.0, 2.0, 0.5, 0.25),
    limits=(0.5,),
    counts=(2.0,),
) -> bytes:
    message = b"".join(tb.double_field(index + 1, value) for index, value in enumerate(values))
    message += b"".join(tb.double_field(6, value) for value in limits)
    message += b"".join(tb.double_field(7, value) for value in counts)
    return tb.event(step=step, summary_bytes=tb.summary(tb.value(tag=tag, histo=message)))


def image_event(tag: bytes = b"samples", *, step: int = 0, payload: bytes | None = None) -> bytes:
    payload = png() if payload is None else payload
    message = tb.varint_field(1, 8) + tb.varint_field(2, 8) + tb.bytes_field(4, payload)
    return tb.event(step=step, summary_bytes=tb.summary(tb.value(tag=tag, image=message)))


def audio_event(tag: bytes = b"audio", *, step: int = 0, payload: bytes | None = None) -> bytes:
    payload = wav() if payload is None else payload
    message = tb.bytes_field(5, b"audio/wav") + tb.bytes_field(4, payload)
    return tb.event(step=step, summary_bytes=tb.summary(tb.value(tag=tag, audio=message)))


def tensor_event(
    tag: bytes = b"tensor", *, step: int = 0, floats=(1.0, 2.0, 3.0, 4.0)
) -> bytes:
    tensor = tb.tensor(
        dtype=1, shape_bytes=tb.shape([len(floats)]), float_values=list(floats)
    )
    return tb.event(step=step, summary_bytes=tb.summary(tb.value(tag=tag, tensor_bytes=tensor)))


def tf2_image_event(
    tag: bytes = b"samples", *, step: int = 0, payloads: tuple = (png(),)
) -> bytes:
    parts = [tb.varint_field(1, 7), tb.bytes_field(2, tb.shape([2 + len(payloads)]))]
    parts.append(tb.bytes_field(8, b"8"))
    parts.append(tb.bytes_field(8, b"8"))
    parts.extend(tb.bytes_field(8, payload) for payload in payloads)
    return tb.event(
        step=step, summary_bytes=tb.summary(tb.value(tag=tag, tensor_bytes=b"".join(parts)))
    )


def tf2_audio_event(
    tag: bytes = b"audio", *, step: int = 0, rows: tuple = ((wav(), b"0"),)
) -> bytes:
    parts = [tb.varint_field(1, 7), tb.bytes_field(2, tb.shape([len(rows), 2]))]
    for payload, label in rows:
        parts.append(tb.bytes_field(8, payload))
        parts.append(tb.bytes_field(8, label))
    return tb.event(
        step=step, summary_bytes=tb.summary(tb.value(tag=tag, tensor_bytes=b"".join(parts)))
    )


def tf2_histogram_event(
    tag: bytes = b"hist", *, step: int = 0, rows: tuple = ((0.0, 1.0, 2.0),)
) -> bytes:
    flat = [item for row in rows for item in row]
    tensor = tb.tensor(dtype=2, shape_bytes=tb.shape([len(rows), 3]), double_values=flat)
    return tb.event(
        step=step, summary_bytes=tb.summary(tb.value(tag=tag, tensor_bytes=tensor))
    )


def scalar_payload(tag: bytes = b"loss", value: float = 0.5, step: int = 1) -> bytes:
    return tb.event(
        step=step, summary_bytes=tb.summary(tb.value(tag=tag, simple_value=value))
    )


def string_payload(tag: bytes = b"cfg", text: bytes = b"hello", step: int = 0) -> bytes:
    tensor = tb.tensor(dtype=7, shape_bytes=tb.shape([1]), extra=tb.bytes_field(8, text))
    return tb.event(
        step=step, summary_bytes=tb.summary(tb.value(tag=tag, tensor_bytes=tensor))
    )


KIND_CASES = {
    "tensorboard": {
        "flags": [],
        "label": "scalar",
        "token": "tensorboard",
        "initial": lambda: scalar_payload(),
        "appended": lambda: scalar_payload(value=0.7, step=2),
        "changed": lambda: scalar_payload(value=0.75),
        "wrong": True,
    },
    "tensorboard-string": {
        "flags": ["--include-strings"],
        "label": "string",
        "token": "tensorboard-string",
        "initial": lambda: string_payload(),
        "appended": lambda: string_payload(step=1, text=b"later"),
        "changed": lambda: string_payload(text=b"changed"),
        "wrong": 1,
    },
    "tensorboard-histogram": {
        "flags": ["--include-histograms"],
        "label": "histogram",
        "token": "tensorboard-histogram",
        "initial": lambda: histogram_event(),
        "appended": lambda: histogram_event(step=1, limits=(0.25,), counts=(1.0,)),
        "changed": lambda: histogram_event(counts=(3.0,)),
        "wrong": "wrong",
    },
    "tensorboard-image": {
        "flags": ["--include-images"],
        "label": "image",
        "token": "tensorboard-image",
        "initial": lambda: image_event(),
        "appended": lambda: image_event(step=1, payload=png(body=b"\x02")),
        "changed": lambda: image_event(payload=png(body=b"\x02")),
        "wrong": "wrong",
    },
    "tensorboard-audio": {
        "flags": ["--include-audio"],
        "label": "audio",
        "token": "tensorboard-audio",
        "initial": lambda: audio_event(),
        "appended": lambda: audio_event(step=1, payload=wav(b"\x01\x00" * 4)),
        "changed": lambda: audio_event(payload=wav(b"\x01\x00" * 4)),
        "wrong": "wrong",
    },
    "tensorboard-tensor": {
        "flags": ["--include-tensors"],
        "label": "tensor",
        "token": "tensorboard-tensor",
        "initial": lambda: tensor_event(),
        "appended": lambda: tensor_event(step=1, floats=(5.0, 6.0, 7.0, 8.0)),
        "changed": lambda: tensor_event(floats=(5.0, 6.0, 7.0, 8.0)),
        "wrong": "wrong",
    },
    "tensorboard-tf2-image": {
        "flags": ["--include-tf2-media"],
        "label": "tf2 image",
        "token": "tensorboard-tf2-image",
        "initial": lambda: tf2_image_event(),
        "appended": lambda: tf2_image_event(step=1, payloads=(png(body=b"\x02"),)),
        "changed": lambda: tf2_image_event(payloads=(png(body=b"\x02"),)),
        "wrong": "wrong",
    },
    "tensorboard-tf2-audio": {
        "flags": ["--include-tf2-media"],
        "label": "tf2 audio",
        "token": "tensorboard-tf2-audio",
        "initial": lambda: tf2_audio_event(),
        "appended": lambda: tf2_audio_event(step=1, rows=((wav(b"\x01\x00" * 4), b"0"),)),
        "changed": lambda: tf2_audio_event(rows=((wav(b"\x01\x00" * 4), b"0"),)),
        "wrong": "wrong",
    },
    "tensorboard-tf2-histogram": {
        "flags": ["--include-tf2-histograms"],
        "label": "tf2 histogram",
        "token": "tensorboard-tf2-histogram",
        "initial": lambda: tf2_histogram_event(),
        "appended": lambda: tf2_histogram_event(step=1, rows=((0.0, 1.0, 3.0),)),
        "changed": lambda: tf2_histogram_event(rows=((0.0, 1.0, 3.0),)),
        "wrong": 1,
    },
}


def author(
    base: Path, name: str, flags: list[str], events: list[bytes]
) -> Path:
    """Author a TensorBoard manifest for one event file through ``init``."""
    root = base / name
    root.mkdir(parents=True, exist_ok=True)
    (root / "e.tfevents").write_bytes(tb.records(*events))
    assert (
        main(
            [
                "init",
                str(root),
                "--adapter",
                "tensorboard",
                "--name",
                name,
                "--id",
                "p",
                *flags,
            ]
        )
        == 0
    )
    return root


def document_of(root: Path) -> dict:
    return json.loads((root / "runevidence.json").read_text(encoding="utf-8"))


def write_document(root: Path, document: dict) -> None:
    (root / "runevidence.json").write_text(
        json.dumps(document), encoding="utf-8", newline="\n"
    )


def refresh(root: Path, artifact_id: str, *extra: str) -> int:
    return main(["rehash", str(root), artifact_id, "--refresh-locators", *extra])


@pytest.mark.parametrize("kind", list(KIND_CASES))
def test_each_kind_refreshes_appended_bytes(tmp_path: Path, capsys, kind):
    case = KIND_CASES[kind]
    root = author(tmp_path, "base", case["flags"], [case["initial"]()])
    capsys.readouterr()
    before = document_of(root)
    artifact_id = before["artifacts"][0]["id"]
    before_artifact = dict(before["artifacts"][0])

    (root / "e.tfevents").write_bytes(
        tb.records(case["initial"](), case["appended"]())
    )
    assert refresh(root, artifact_id) == 0
    out = capsys.readouterr().out
    after = document_of(root)

    assert after["results"] == before["results"]
    after_artifact = after["artifacts"][0]
    assert after_artifact["sha256"] != before_artifact["sha256"]
    assert after_artifact["size_bytes"] > before_artifact["size_bytes"]
    assert {
        key: value
        for key, value in after_artifact.items()
        if key not in ("sha256", "size_bytes")
    } == {
        key: value
        for key, value in before_artifact.items()
        if key not in ("sha256", "size_bytes")
    }
    assert f"  Checked 1 result: 1 {case['token']}" in out
    assert main(["validate", str(root), "--strict"]) == 0


@pytest.mark.parametrize("kind", list(KIND_CASES))
def test_each_kind_refuses_a_changed_value_then_accepts_a_result_edit(
    tmp_path: Path, capsys, kind
):
    case = KIND_CASES[kind]
    root = author(tmp_path, "base", case["flags"], [case["initial"]()])
    capsys.readouterr()
    document = document_of(root)
    artifact_id = document["artifacts"][0]["id"]
    result_id = document["results"][0]["id"]

    changed = tb.records(case["changed"]())
    (root / "e.tfevents").write_bytes(changed)
    before = (root / "runevidence.json").read_bytes()
    assert refresh(root, artifact_id) == 2
    out = capsys.readouterr().out
    assert out == (
        f"ERROR: Cannot refresh result {result_id!r}: recorded value does not match "
        "the current locator. Record the intended value with 'runevidence result "
        "edit' first.\nNothing was written.\n"
    )
    assert (root / "runevidence.json").read_bytes() == before

    authored = author(tmp_path / "changed", "value", case["flags"], [case["changed"]()])
    new_value = document_of(authored)["results"][0]["value"]
    entry = tmp_path / "edit.json"
    entry.write_text(
        json.dumps({"id": result_id, "value": new_value}), encoding="utf-8"
    )
    assert main(["result", "edit", str(root), "--file", str(entry)]) == 0
    capsys.readouterr()
    assert refresh(root, artifact_id) == 0
    assert main(["validate", str(root), "--strict"]) == 0


@pytest.mark.parametrize("kind", list(KIND_CASES))
def test_each_kind_refuses_a_wrong_recorded_type(tmp_path: Path, capsys, kind):
    case = KIND_CASES[kind]
    root = author(tmp_path, "base", case["flags"], [case["initial"]()])
    capsys.readouterr()
    document = document_of(root)
    artifact_id = document["artifacts"][0]["id"]
    result_id = document["results"][0]["id"]
    document["results"][0]["value"] = case["wrong"]
    write_document(root, document)
    before = (root / "runevidence.json").read_bytes()

    assert refresh(root, artifact_id) == 2
    out = capsys.readouterr().out
    assert out == (
        f"ERROR: Cannot refresh result {result_id!r}: the recorded value is not a "
        f"TensorBoard {case['label']}. Fix it with 'runevidence result edit' "
        "first.\nNothing was written.\n"
    )
    assert (root / "runevidence.json").read_bytes() == before


VALUE_MUTATIONS = {
    "tensorboard": lambda result: result.__setitem__("value", 0.75),
    "tensorboard-string": lambda result: result.__setitem__("value", "changed"),
    "tensorboard-histogram": lambda result: result["value"].__setitem__("min", -1.0),
    "tensorboard-image": lambda result: result["value"].__setitem__("sha256", "0" * 64),
    "tensorboard-audio": lambda result: result["value"].__setitem__("sha256", "0" * 64),
    "tensorboard-tensor": lambda result: result["value"].__setitem__("sha256", "0" * 64),
    "tensorboard-tf2-image": lambda result: result["value"].__setitem__("sha256", "0" * 64),
    "tensorboard-tf2-audio": lambda result: result["value"].__setitem__("sha256", "0" * 64),
    "tensorboard-tf2-histogram": lambda result: result["value"]["buckets"][0].__setitem__(
        "count", 3.0
    ),
}


@pytest.mark.parametrize("kind", list(KIND_CASES))
def test_validate_parity_for_each_kind(tmp_path: Path, capsys, kind):
    case = KIND_CASES[kind]
    for row in ("value", "locator"):
        root = author(
            tmp_path, f"{kind}-{row}", case["flags"], [case["initial"]()]
        )
        capsys.readouterr()
        document = document_of(root)
        artifact_id = document["artifacts"][0]["id"]
        result = document["results"][0]
        if row == "value":
            VALUE_MUTATIONS[kind](result)
            code = "result-value-mismatch"
            phrase = "recorded value does not match the current locator"
        else:
            result["locator"]["tag"] = "absent-tag"
            code = "locator-mismatch"
            phrase = "was not found"
        write_document(root, document)

        assert main(["validate", str(root)]) == 1
        validate_out = capsys.readouterr().out
        assert code in validate_out

        assert refresh(root, artifact_id) == 2
        refresh_out = capsys.readouterr().out
        assert phrase in refresh_out
        assert "result-value-mismatch" not in refresh_out
        assert "locator-mismatch" not in refresh_out
        assert "ERROR " not in refresh_out


def test_tally_prints_kinds_in_fixed_order(tmp_path: Path, capsys):
    root = author(
        tmp_path,
        "mixed",
        ["--include-tf2-histograms"],
        [tf2_histogram_event(), scalar_payload()],
    )
    capsys.readouterr()
    document = document_of(root)
    document["results"].reverse()
    write_document(root, document)
    artifact_id = document["artifacts"][0]["id"]
    (root / "e.tfevents").write_bytes(
        tb.records(tf2_histogram_event(), scalar_payload(), scalar_payload(value=0.7, step=2))
    )
    assert refresh(root, artifact_id) == 0
    out = capsys.readouterr().out
    assert (
        "  Checked 2 results: 1 tensorboard, 1 tensorboard-tf2-histogram" in out
    )


def test_unhandled_result_on_another_artifact_does_not_block(tmp_path: Path, capsys):
    root = make_root(tmp_path, schema="0.6")
    document = document_of(root)
    (root / "b.json").write_text('{"loss": 1}\n', encoding="utf-8")
    payload = (root / "b.json").read_bytes()
    document["artifacts"].append(
        {
            "id": "b",
            "path": "b.json",
            "sha256": hashlib.sha256(payload).hexdigest(),
            "size_bytes": len(payload),
        }
    )
    document["results"].append(
        {
            "id": "j",
            "run_id": "run",
            "name": "other",
            "value": 1,
            "artifact_id": "b",
            "locator": {"kind": "jsonl", "line": 1, "pointer": "/loss"},
        }
    )
    write_document(root, document)
    (root / "e.tfevents").write_bytes(event() + event(value=0.6, step=2))
    assert refresh(root, "a") == 0
    out = capsys.readouterr().out
    assert "  Checked 1 result: 1 tensorboard" in out
    assert "does not refresh" not in out


def test_string_insertion_does_not_move_scalar_occurrence(tmp_path: Path, capsys):
    root = make_root(tmp_path, schema="0.6")
    before = document_of(root)
    (root / "e.tfevents").write_bytes(
        tb.records(string_payload(tag=b"loss", step=1), scalar_payload())
    )
    assert refresh(root, "a") == 0
    out = capsys.readouterr().out
    after = document_of(root)
    assert after["results"] == before["results"]
    assert "  Checked 1 result: 1 tensorboard" in out


def test_plain_tensor_does_not_move_tf2_histogram_occurrence(tmp_path: Path, capsys):
    root = author(
        tmp_path, "hist", ["--include-tf2-histograms"], [tf2_histogram_event()]
    )
    capsys.readouterr()
    document = document_of(root)
    artifact_id = document["artifacts"][0]["id"]
    (root / "e.tfevents").write_bytes(
        tb.records(tensor_event(tag=b"hist", step=0), tf2_histogram_event())
    )
    assert refresh(root, artifact_id) == 0
    assert "  Checked 1 result: 1 tensorboard-tf2-histogram" in capsys.readouterr().out


def test_tf2_histogram_insertion_moves_the_tensor_occurrence(tmp_path: Path, capsys):
    root = author(
        tmp_path,
        "shared",
        ["--include-tf2-histograms", "--include-tensors"],
        [tf2_histogram_event(tag=b"hist"), tensor_event(tag=b"hist")],
    )
    capsys.readouterr()
    document = document_of(root)
    artifact_id = document["artifacts"][0]["id"]
    by_kind = {result["locator"]["kind"]: result for result in document["results"]}
    assert by_kind["tensorboard-tf2-histogram"]["locator"]["occurrence"] == 0
    assert by_kind["tensorboard-tensor"]["locator"]["occurrence"] == 1

    document["results"] = [by_kind["tensorboard-tensor"]]
    write_document(root, document)
    (root / "e.tfevents").write_bytes(tb.records(tensor_event(tag=b"hist")))
    before = (root / "runevidence.json").read_bytes()
    assert refresh(root, artifact_id) == 2
    assert "was not found" in capsys.readouterr().out
    assert (root / "runevidence.json").read_bytes() == before

    stale = by_kind["tensorboard-tensor"]
    entry = tmp_path / "renumber.json"
    entry.write_text(
        json.dumps(
            {
                "id": stale["id"],
                "locator": {**stale["locator"], "occurrence": 0},
            }
        ),
        encoding="utf-8",
    )
    assert main(["result", "edit", str(root), "--file", str(entry)]) == 0
    capsys.readouterr()
    assert refresh(root, artifact_id) == 0
    assert "  Checked 1 result: 1 tensorboard-tensor" in capsys.readouterr().out


def test_tf2_missing_element_refuses(tmp_path: Path, capsys):
    root = author(
        tmp_path,
        "tf2",
        ["--include-tf2-media"],
        [tf2_image_event(payloads=(png(), png(body=b"\x02")))],
    )
    capsys.readouterr()
    document = document_of(root)
    artifact_id = document["artifacts"][0]["id"]
    document["results"] = [
        result for result in document["results"] if result["locator"]["element"] == 0
    ]
    document["results"][0]["locator"]["element"] = 1
    write_document(root, document)
    (root / "e.tfevents").write_bytes(tb.records(tf2_image_event()))
    before = (root / "runevidence.json").read_bytes()

    assert refresh(root, artifact_id) == 2
    out = capsys.readouterr().out
    assert "was not found" in out
    assert "tensorboard-tf2-image:step=0,occurrence=0,element=1" in out
    assert (root / "runevidence.json").read_bytes() == before


def test_tf2_prepended_identical_element_succeeds_with_the_note(
    tmp_path: Path, capsys
):
    root = author(tmp_path, "tf2", ["--include-tf2-media"], [tf2_image_event()])
    capsys.readouterr()
    document = document_of(root)
    artifact_id = document["artifacts"][0]["id"]
    (root / "e.tfevents").write_bytes(
        tb.records(tf2_image_event(payloads=(png(), png())))
    )
    assert refresh(root, artifact_id) == 0
    out = capsys.readouterr().out
    assert "  NOTE" in out
    assert "can retarget an occurrence or a TF2 media element" in out
    assert "  Checked 1 result: 1 tensorboard-tf2-image" in out


def test_tf2_prepended_different_element_refuses(tmp_path: Path, capsys):
    root = author(tmp_path, "tf2", ["--include-tf2-media"], [tf2_image_event()])
    capsys.readouterr()
    document = document_of(root)
    artifact_id = document["artifacts"][0]["id"]
    (root / "e.tfevents").write_bytes(
        tb.records(tf2_image_event(payloads=(png(body=b"\x02"), png())))
    )
    before = (root / "runevidence.json").read_bytes()
    assert refresh(root, artifact_id) == 2
    assert "recorded value does not match" in capsys.readouterr().out
    assert (root / "runevidence.json").read_bytes() == before


def test_non_scalar_occurrence_past_the_end_refuses(tmp_path: Path, capsys):
    root = author(
        tmp_path, "hist", ["--include-histograms"], [histogram_event()]
    )
    capsys.readouterr()
    document = document_of(root)
    artifact_id = document["artifacts"][0]["id"]
    document["results"][0]["locator"]["occurrence"] = 1
    write_document(root, document)
    assert refresh(root, artifact_id) == 2
    out = capsys.readouterr().out
    assert (
        "locator tensorboard-histogram:step=0,occurrence=1 was not found" in out
    )
    assert out.count("Nothing was written.") == 1


def test_histogram_json_cap_is_checked_before_reads(tmp_path: Path, capsys, monkeypatch):
    root = author(
        tmp_path, "cap", ["--include-tf2-histograms"], [tf2_histogram_event()]
    )
    capsys.readouterr()
    result = document_of(root)["results"][0]
    measured = len(
        json.dumps(
            result["value"]["buckets"],
            ensure_ascii=True,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    tag_bytes = len(result["locator"]["tag"].encode("utf-8"))
    assert tag_bytes < measured
    monkeypatch.setattr(
        "runevidence.checks.TENSORBOARD_MAX_TAG_BYTES", measured - 1
    )
    called = {"read": False}

    def fail_read(*args, **kwargs):
        called["read"] = True
        raise AssertionError("read must not run after cap refusal")

    monkeypatch.setattr(edit, "_read_snapshot_parts", fail_read)
    assert refresh(root, document_of(root)["artifacts"][0]["id"]) == 2
    assert (
        "ERROR: the selected TensorBoard summaries exceed the 10,000-result, 16 MiB "
        "tag or 16 MiB histogram-JSON limit; nothing was written\n"
        "Nothing was written.\n"
    ) == capsys.readouterr().out
    assert called["read"] is False


def test_schema_0_11_runs_both_scanners_on_one_snapshot(
    tmp_path: Path, capsys, monkeypatch
):
    root = author(
        tmp_path, "two-pass", ["--include-tf2-histograms"], [tf2_histogram_event()]
    )
    capsys.readouterr()
    document = document_of(root)
    artifact_id = document["artifacts"][0]["id"]
    seen = {"ten": [], "hist": [], "reads": 0}
    real_ten = edit.scan_tensorboard_10
    real_hist = edit.scan_tf2_histograms
    real_read = edit._read_snapshot_parts

    def ten(data, *args):
        seen["ten"].append((data, args))
        return real_ten(data, *args)

    def hist(data, requests):
        seen["hist"].append((data, list(requests)))
        return real_hist(data, requests)

    def counted(*args, **kwargs):
        seen["reads"] += 1
        return real_read(*args, **kwargs)

    monkeypatch.setattr(edit, "scan_tensorboard_10", ten)
    monkeypatch.setattr(edit, "scan_tf2_histograms", hist)
    monkeypatch.setattr(edit, "_read_snapshot_parts", counted)
    (root / "e.tfevents").write_bytes(
        tb.records(tf2_histogram_event(), tf2_histogram_event(step=1))
    )
    assert refresh(root, artifact_id) == 0
    assert seen["reads"] == 1
    assert len(seen["ten"]) == 1 and len(seen["hist"]) == 1
    assert seen["ten"][0][0] is seen["hist"][0][0]
    assert seen["hist"][0][1] == [(b"hist", 0, 0)]
