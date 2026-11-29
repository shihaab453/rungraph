"""The read-only ``adapter-tags`` route, end to end.

Every case runs through the public CLI on generated event files: the listing,
the JSON document, the pattern derivation, the closed refusal set, the stream
split, the no-write guarantee and the route pins.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path

import pytest

from runevidence import adapter_tags
from runevidence import adapters as adapters_module
from runevidence import manifest as manifest_module
from runevidence.adapters import Adapter, AdapterError, Discovery
from runevidence.checks import files as files_module
from runevidence.cli import build_parser, main
from runevidence.tag_filter import TagFilter

import tensorboard_builder as tb

from test_experimental_cli_parser_contract import (
    CLI_HASH,
    HISTORICAL_38_ROUTE_CLI_HASH,
    HISTORICAL_39_ROUTE_CLI_HASH,
    HISTORICAL_READER_HASHES,
    READER_HASH,
    ROUTES,
)

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "runevidence"
TEXTS = adapter_tags.TEXTS
EVENT_VERSION = b"brain.Event:2"
PREVIOUS_READER_PIN = "ee55e8524c11f50089148f419c0938ba7e363925b2637019f04acbf94151ad5a"


def _folder(tmp_path: Path, name: str = "logs") -> Path:
    folder = tmp_path / name
    folder.mkdir()
    return folder


def _events(*tags: bytes) -> bytes:
    payloads = [tb.event(file_version=EVENT_VERSION)]
    for step, tag in enumerate(tags):
        payloads.append(tb.scalar_event(tag, float(step), step=step))
    return tb.records(*payloads)


def _write(folder: Path, name: str, data: bytes) -> Path:
    path = folder / name
    path.write_bytes(data)
    return path


def _adapter_module():
    module = pytest.importorskip(
        "runevidence_tensorboard.adapter",
        reason="install packages/runevidence-tensorboard to run these tests",
    )
    return module


def _run(folder: Path, *extra: str, adapter: str = "tensorboard") -> int:
    return main(["adapter-tags", str(folder), "--adapter", adapter, *extra])


def _assert_text_refusal(capsys, code: str, exit_code: int) -> None:
    out, err = capsys.readouterr()
    assert exit_code == 2
    assert out == ""
    assert err == f"ERROR: {TEXTS[code]}\n"


def _assert_json_refusal(capsys, code: str, exit_code: int) -> dict:
    out, err = capsys.readouterr()
    assert exit_code == 2
    assert err == ""
    document = json.loads(out)
    assert document == {
        "format": "runevidence-adapter-tags-v1",
        "version": "0.1",
        "ok": False,
        "code": code,
        "error": TEXTS[code],
        "exit_code": 2,
    }
    return document


class _StubAdapter(Adapter):
    """An adapter that returns one prepared envelope."""

    name = "stub"
    description = "stub tag inventory"
    envelope: object = None
    calls = 0

    def discover(self, root: Path) -> Discovery:
        return Discovery(root=root)

    def extract(self, root, discovery, *, project_id, project_name):
        raise AdapterError("stub has no extract")

    def _tag_inventory(self, root: Path) -> object:
        type(self).calls += 1
        return type(self).envelope


class _WrongSignatureAdapter(_StubAdapter):
    name = "stub-wrong-signature"

    def _tag_inventory(self, *, root):  # noqa: D401 - deliberately unbindable
        return None


class _Uninspectable:
    """A callable that refuses to describe its own signature."""

    def __call__(self, root):  # pragma: no cover - never reached
        return None

    @property
    def __signature__(self):
        raise ValueError("this callable has no signature")


class _BuiltinSignatureAdapter(_StubAdapter):
    name = "stub-builtin-signature"
    _tag_inventory = _Uninspectable()


@pytest.fixture
def stub(monkeypatch):
    _adapter_module()
    monkeypatch.setitem(adapters_module.BUILTIN, _StubAdapter.name, _StubAdapter)
    monkeypatch.setitem(
        adapters_module.BUILTIN, _WrongSignatureAdapter.name, _WrongSignatureAdapter
    )
    monkeypatch.setitem(
        adapters_module.BUILTIN, _BuiltinSignatureAdapter.name, _BuiltinSignatureAdapter
    )
    monkeypatch.setattr(_StubAdapter, "calls", 0)
    return _StubAdapter


# --------------------------------------------------------------------------- #
# Listing, totals, patterns
# --------------------------------------------------------------------------- #


def test_text_listing_prints_one_row_per_line(tmp_path, capsys):
    folder = _folder(tmp_path)
    _write(
        folder,
        "a.events.tfevents.1",
        _events(b"loss", b"eval/acc", b"loss"),
    )
    _write(folder, "b.events.tfevents.2", _events(b"eval/f1", b"eval/acc"))

    assert _run(folder) == 0
    out, err = capsys.readouterr()
    assert err == ""
    assert out.splitlines() == ['"eval/acc" 2', '"eval/f1" 1', '"loss" 2']
    assert out.count("\n") == 3


def test_json_document_carries_every_field_and_derived_total(tmp_path, capsys):
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"eval/acc", b"loss*"))
    _write(folder, "b.events.tfevents.2", _events(b"eval/acc"))

    assert _run(folder, "--json") == 0
    out, err = capsys.readouterr()
    assert err == ""
    document = json.loads(out)
    assert document == {
        "format": "runevidence-adapter-tags-v1",
        "version": "0.1",
        "adapter": "tensorboard",
        "rows": [
            {"tag": "eval/acc", "kind": "scalar", "count": 2, "pattern": "eval/acc"},
            {"tag": "loss*", "kind": "scalar", "count": 1, "pattern": "loss\\*"},
        ],
        "totals": {"tags": 2, "entries": 3, "tag_bytes": 13, "event_files": 2},
        "exit_code": 0,
    }
    assert "ok" not in document


def test_zero_rows_without_event_files(tmp_path, capsys):
    folder = _folder(tmp_path)
    _write(folder, "notes.txt", b"not an event file")

    assert _run(folder) == 0
    out, err = capsys.readouterr()
    assert err == ""
    assert out == "no scalar tags were found\n"

    assert _run(folder, "--json") == 0
    out, err = capsys.readouterr()
    document = json.loads(out)
    assert document["rows"] == []
    assert document["totals"] == {
        "tags": 0,
        "entries": 0,
        "tag_bytes": 0,
        "event_files": 0,
    }
    assert document["exit_code"] == 0


def test_zero_rows_with_one_event_file(tmp_path, capsys):
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", tb.records(tb.event(file_version=EVENT_VERSION)))

    assert _run(folder, "--json") == 0
    out, err = capsys.readouterr()
    document = json.loads(out)
    assert document["rows"] == []
    assert document["totals"]["event_files"] == 1


def test_patterns_escape_literals_and_go_null(tmp_path, capsys):
    long_tag = b"a" * 1024
    over_long = b"b" * 1025
    tags = [
        b"back\\slash",
        b"star*",
        b"quest?ion",
        b"new\nline",
        b"nul\x00tag",
        "rocket \U0001f680".encode("utf-8"),
        long_tag,
        over_long,
    ]
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(*tags))

    assert _run(folder, "--json") == 0
    out, err = capsys.readouterr()
    assert err == ""
    rows = {row["tag"]: row for row in json.loads(out)["rows"]}
    assert len(rows) == len(tags)

    assert rows["back\\slash"]["pattern"] == "back\\\\slash"
    assert rows["star*"]["pattern"] == "star\\*"
    assert rows["quest?ion"]["pattern"] == "quest\\?ion"
    assert rows["new\nline"]["pattern"] == "new\nline"
    assert rows["rocket \U0001f680"]["pattern"] == "rocket \U0001f680"
    assert rows["nul\x00tag"]["pattern"] is None
    assert rows[long_tag.decode()]["pattern"] == long_tag.decode()
    assert rows[over_long.decode()]["pattern"] is None
    assert rows["nul\x00tag"]["count"] == 1
    assert rows[over_long.decode()]["count"] == 1

    for tag, row in rows.items():
        if row["pattern"] is None:
            continue
        assert TagFilter([row["pattern"]]).matches(tag)
        assert not TagFilter([row["pattern"]]).matches(tag + "x")


def test_text_rows_escape_non_ascii_and_newlines(tmp_path, capsys):
    folder = _folder(tmp_path)
    _write(
        folder,
        "a.events.tfevents.1",
        _events(b"line\nbreak", "wide \U0001f680".encode("utf-8"), b"quote\"tag"),
    )

    assert _run(folder) == 0
    out, err = capsys.readouterr()
    assert err == ""
    assert out.splitlines() == [
        '"line\\nbreak" 1',
        '"quote\\"tag" 1',
        '"wide \\ud83d\\ude80" 1',
    ]


# --------------------------------------------------------------------------- #
# Core codes
# --------------------------------------------------------------------------- #


def test_invalid_arguments_without_json(tmp_path, capsys):
    folder = _folder(tmp_path)
    for argv in (
        ["adapter-tags"],
        ["adapter-tags", str(folder)],
        ["adapter-tags", str(folder), "--adapter"],
        ["adapter-tags", "--adapter", "tensorboard"],
        ["adapter-tags", str(folder), "--adapter", "tensorboard", "extra"],
        ["adapter-tags", str(folder), "--bogus", "--adapter", "tensorboard"],
    ):
        capsys.readouterr()
        assert main(argv) == 2
        out, err = capsys.readouterr()
        assert out == ""
        assert err == f"ERROR: {TEXTS['INVALID_ARGUMENTS']}\n"


def test_invalid_arguments_honours_json_after_the_bad_token(capsys):
    assert main(["adapter-tags", "--bogus", "--json"]) == 2
    _assert_json_refusal(capsys, "INVALID_ARGUMENTS", 2)


def test_help_stays_on_stdout_with_exit_zero(capsys):
    assert main(["adapter-tags", "--help"]) == 0
    out, err = capsys.readouterr()
    assert err == ""
    assert "usage: runevidence adapter-tags" in out
    assert "read-only" in out or "never writes" in out


def test_not_a_directory(tmp_path, capsys):
    file_path = tmp_path / "manifest-like.json"
    file_path.write_text("{}", encoding="utf-8")
    missing = tmp_path / "missing"

    for path in (file_path, missing):
        capsys.readouterr()
        assert main(["adapter-tags", str(path), "--adapter", "tensorboard"]) == 2
        _assert_text_refusal(capsys, "NOT_A_DIRECTORY", 2)


def test_unknown_adapter(tmp_path, capsys):
    folder = _folder(tmp_path)
    assert _run(folder, adapter="not-installed") == 2
    _assert_text_refusal(capsys, "UNKNOWN_ADAPTER", 2)

    assert _run(folder, "--json", adapter="not-installed") == 2
    _assert_json_refusal(capsys, "UNKNOWN_ADAPTER", 2)


def test_adapter_without_the_method_is_unsupported(tmp_path, capsys):
    _adapter_module()
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"score"))

    assert _run(folder, adapter="generic") == 2
    _assert_text_refusal(capsys, "ADAPTER_UNSUPPORTED", 2)
    assert _run(folder, "--json", adapter="generic") == 2
    _assert_json_refusal(capsys, "ADAPTER_UNSUPPORTED", 2)


def test_wrong_signature_is_unsupported_before_any_walk(tmp_path, capsys, stub):
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"score"))
    assert _run(folder, adapter=_WrongSignatureAdapter.name) == 2
    _assert_text_refusal(capsys, "ADAPTER_UNSUPPORTED", 2)
    assert stub.calls == 0

    assert _run(folder, adapter=_BuiltinSignatureAdapter.name) == 2
    _assert_text_refusal(capsys, "ADAPTER_UNSUPPORTED", 2)
    assert stub.calls == 0


# --------------------------------------------------------------------------- #
# Adapter codes, each reached for real
# --------------------------------------------------------------------------- #


def test_no_files(tmp_path, capsys):
    _adapter_module()
    folder = _folder(tmp_path)
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "NO_FILES", 2)


def test_event_path_backslash(tmp_path, capsys):
    if os.name == "nt":
        pytest.skip("a backslash is a separator on Windows")
    _adapter_module()
    folder = _folder(tmp_path)
    _write(folder, "back\\slash.tfevents.1", _events(b"score"))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "EVENT_PATH_BACKSLASH", 2)


def test_path_unrepresentable(tmp_path, capsys):
    if os.name == "nt":
        pytest.skip("a lone surrogate filename is a POSIX-only fixture here")
    _adapter_module()
    folder = _folder(tmp_path)
    name = os.fsdecode(b"bad\xff.tfevents.1")
    try:
        _write(folder, name, _events(b"score"))
    except OSError as exc:
        pytest.skip(f"this filesystem rejects an invalid UTF-8 filename: {exc}")
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "PATH_UNREPRESENTABLE", 2)


def test_event_profile(tmp_path, capsys):
    _adapter_module()
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", b"this is not a framed event file")
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "EVENT_PROFILE", 2)


def test_file_over_cap(tmp_path, capsys, monkeypatch):
    adapter_module = _adapter_module()
    monkeypatch.setattr(adapter_module, "TENSORBOARD_MAX_FILE_BYTES", 16)
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"score"))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "FILE_OVER_CAP", 2)


def test_total_read_over_cap(tmp_path, capsys, monkeypatch):
    adapter_module = _adapter_module()
    monkeypatch.setattr(adapter_module, "TAG_INVENTORY_MAX_TOTAL_READ_BYTES", 1)
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"score"))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "TOTAL_READ_OVER_CAP", 2)


def test_tag_unrepresentable(tmp_path, capsys):
    _adapter_module()
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b""))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "TAG_UNREPRESENTABLE", 2)


def test_entry_limit(tmp_path, capsys, monkeypatch):
    adapter_module = _adapter_module()
    monkeypatch.setattr(adapter_module, "TAG_INVENTORY_MAX_ENTRIES", 1)
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"a", b"b"))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "ENTRY_LIMIT", 2)


def test_tag_byte_scan_limit(tmp_path, capsys, monkeypatch):
    adapter_module = _adapter_module()
    monkeypatch.setattr(adapter_module, "TAG_INVENTORY_MAX_SCANNED_TAG_BYTES", 1)
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"ab"))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "TAG_BYTE_SCAN_LIMIT", 2)


def test_row_limit(tmp_path, capsys, monkeypatch):
    adapter_module = _adapter_module()
    monkeypatch.setattr(adapter_module, "MAX_RESULTS", 1)
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"a", b"b"))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "ROW_LIMIT", 2)


def test_retained_byte_limit(tmp_path, capsys, monkeypatch):
    adapter_module = _adapter_module()
    monkeypatch.setattr(adapter_module, "MAX_TAG_BYTES", 1)
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"ab"))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "RETAINED_BYTE_LIMIT", 2)


def test_scan_limit(tmp_path, capsys, monkeypatch):
    _adapter_module()
    monkeypatch.setattr(files_module, "MAX_SCAN_FILES", 1)
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"score"))
    _write(folder, "b.txt", b"plain")
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "SCAN_LIMIT", 2)


def test_scan_limit_text_matches_the_walker_constants():
    expected = (
        f"the folder tree exceeds the {files_module.MAX_SCAN_DEPTH}-depth, "
        f"{files_module.MAX_SCAN_DIRECTORIES}-folder or "
        f"{files_module.MAX_SCAN_FILES}-entry scan limit; nothing was written"
    )
    assert TEXTS["SCAN_LIMIT"] == expected


def test_too_many_event_files(tmp_path, capsys, monkeypatch):
    adapter_module = _adapter_module()
    monkeypatch.setattr(adapter_module, "TAG_INVENTORY_MAX_EVENT_FILES", 1)
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"a"))
    _write(folder, "b.events.tfevents.2", _events(b"b"))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "TOO_MANY_EVENT_FILES", 2)


def test_event_path_limit(tmp_path, capsys, monkeypatch):
    adapter_module = _adapter_module()
    monkeypatch.setattr(adapter_module, "TAG_INVENTORY_MAX_EVENT_PATH_BYTES", 1)
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"a"))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "EVENT_PATH_LIMIT", 2)


def test_adapter_incompatible(tmp_path, capsys, monkeypatch):
    _adapter_module()
    monkeypatch.setattr(files_module, "_read_scan_parts", None)
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"a"))
    assert _run(folder) == 2
    _assert_text_refusal(capsys, "ADAPTER_INCOMPATIBLE", 2)
    assert _run(folder, "--json") == 2
    _assert_json_refusal(capsys, "ADAPTER_INCOMPATIBLE", 2)


def test_every_adapter_code_has_one_text():
    assert len(adapter_tags.ADAPTER_CODES) == 15
    assert len(set(adapter_tags.ADAPTER_CODES)) == 15
    assert set(adapter_tags.ADAPTER_CODES) <= set(TEXTS)
    for code in adapter_tags.ADAPTER_CODES:
        assert TEXTS[code].endswith("; nothing was written")


def test_every_core_code_has_one_text():
    assert len(adapter_tags.CORE_CODES) == 5
    assert set(adapter_tags.CORE_CODES) <= set(TEXTS)
    for code in adapter_tags.CORE_CODES:
        assert TEXTS[code].endswith("; nothing was written")
    assert len(adapter_tags.CODES) == 20


def test_shared_sentences_match_the_adapter_constants():
    adapter_module = _adapter_module()
    assert TEXTS["EVENT_PROFILE"] == adapter_module.PROFILE_MESSAGE
    assert TEXTS["FILE_OVER_CAP"] == adapter_module.OVER_CAP_MESSAGE
    assert TEXTS["TAG_UNREPRESENTABLE"] == adapter_module.TAG_MESSAGE
    assert TEXTS["EVENT_PATH_BACKSLASH"] == adapter_module.BACKSLASH_MESSAGE
    assert TEXTS["PATH_UNREPRESENTABLE"] == adapter_module.SURROGATE_MESSAGE


# --------------------------------------------------------------------------- #
# Envelope validation
# --------------------------------------------------------------------------- #

_ENVELOPE_CASES = [
    ("not-a-dict", lambda: 42),
    ("status-not-a-string", lambda: {"status": 1}),
    ("status-unknown", lambda: {"status": "maybe"}),
    (
        "refused-unknown-code",
        lambda: {"status": "refused", "code": "NOT_A_DIRECTORY"},
    ),
    ("refused-code-not-a-string", lambda: {"status": "refused", "code": 7}),
    ("rows-missing", lambda: {"status": "ok", "event_files": 1}),
    ("rows-a-tuple", lambda: {"status": "ok", "rows": (), "event_files": 1}),
    ("event-files-missing", lambda: {"status": "ok", "rows": []}),
    (
        "event-files-a-bool",
        lambda: {"status": "ok", "rows": [[b"a", 1]], "event_files": True},
    ),
    (
        "event-files-over-the-cap",
        lambda: {"status": "ok", "rows": [], "event_files": 1025},
    ),
    (
        "event-files-negative",
        lambda: {"status": "ok", "rows": [], "event_files": -1},
    ),
    (
        "event-files-zero-with-rows",
        lambda: {"status": "ok", "rows": [[b"a", 1]], "event_files": 0},
    ),
    (
        "row-of-three-items",
        lambda: {"status": "ok", "rows": [[b"a", 1, 2]], "event_files": 1},
    ),
    (
        "row-not-a-sequence",
        lambda: {"status": "ok", "rows": [b"ab"], "event_files": 1},
    ),
    (
        "tag-a-string",
        lambda: {"status": "ok", "rows": [["a", 1]], "event_files": 1},
    ),
    (
        "tag-empty",
        lambda: {"status": "ok", "rows": [[b"", 1]], "event_files": 1},
    ),
    (
        "tag-over-the-byte-cap",
        lambda: {"status": "ok", "rows": [[b"x" * 4097, 1]], "event_files": 1},
    ),
    (
        "tag-invalid-utf8",
        lambda: {"status": "ok", "rows": [[b"\xff", 1]], "event_files": 1},
    ),
    (
        "tag-a-bytearray",
        lambda: {"status": "ok", "rows": [[bytearray(b"a"), 1]], "event_files": 1},
    ),
    (
        "count-a-bool",
        lambda: {"status": "ok", "rows": [[b"a", True]], "event_files": 1},
    ),
    (
        "count-zero",
        lambda: {"status": "ok", "rows": [[b"a", 0]], "event_files": 1},
    ),
    (
        "count-over-the-row-cap",
        lambda: {"status": "ok", "rows": [[b"a", 2_000_001]], "event_files": 1},
    ),
    (
        "count-sum-over-the-cap",
        lambda: {
            "status": "ok",
            "rows": [[b"a", 1_000_001], [b"b", 1_000_000]],
            "event_files": 1,
        },
    ),
    (
        "duplicate-tag",
        lambda: {"status": "ok", "rows": [[b"a", 1], [b"a", 1]], "event_files": 1},
    ),
    (
        "over-sixteen-mib-of-distinct-tags",
        lambda: {
            "status": "ok",
            "rows": [
                [(b"%08d" % index) + b"x" * 4088, 1] for index in range(4097)
            ],
            "event_files": 1,
        },
    ),
]


class _ExplodingRows(list):
    def __iter__(self):
        raise AssertionError("a row was examined past the row-count cap")

    def __getitem__(self, index):
        raise AssertionError("a row was examined past the row-count cap")


def _ten_thousand_and_one_rows() -> dict:
    return {
        "status": "ok",
        "rows": _ExplodingRows([[b"a", 1]] * 10_001),
        "event_files": 1,
    }


@pytest.mark.parametrize(
    "make",
    [case[1] for case in _ENVELOPE_CASES] + [_ten_thousand_and_one_rows],
    ids=[case[0] for case in _ENVELOPE_CASES] + ["ten-thousand-and-one-rows"],
)
def test_invalid_envelopes_are_one_refusal(tmp_path, capsys, stub, monkeypatch, make):
    monkeypatch.setattr(stub, "envelope", make())
    folder = _folder(tmp_path)
    assert _run(folder, "--json", adapter=stub.name) == 2
    _assert_json_refusal(capsys, "INVALID_ADAPTER_RESULT", 2)
    assert stub.calls == 1


def test_adapter_exception_is_never_a_traceback(tmp_path, capsys, stub, monkeypatch):
    class _Boom(_StubAdapter):
        name = _StubAdapter.name

        def _tag_inventory(self, root):
            type(self).calls += 1
            raise RuntimeError("exploding adapter")

    monkeypatch.setitem(adapters_module.BUILTIN, _Boom.name, _Boom)
    monkeypatch.setattr(_Boom, "calls", 0)
    folder = _folder(tmp_path)
    assert _run(folder, adapter=_Boom.name) == 2
    _assert_text_refusal(capsys, "INVALID_ADAPTER_RESULT", 2)
    assert _Boom.calls == 1


def test_valid_envelope_is_sorted_and_keeps_the_adapter_event_count(
    tmp_path, capsys, stub, monkeypatch
):
    monkeypatch.setattr(
        stub,
        "envelope",
        {
            "status": "ok",
            "rows": [[b"zeta", 2], [b"alpha", 1], ["wide \U0001f680".encode(), 4]],
            "event_files": 5,
        },
    )
    folder = _folder(tmp_path)
    assert _run(folder, "--json", adapter=stub.name) == 0
    out, err = capsys.readouterr()
    assert err == ""
    document = json.loads(out)
    assert [row["tag"] for row in document["rows"]] == [
        "alpha",
        "wide \U0001f680",
        "zeta",
    ]
    assert document["adapter"] == "stub"
    assert document["totals"] == {
        "tags": 3,
        "entries": 7,
        "tag_bytes": len(b"alpha") + len("wide \U0001f680".encode()) + len(b"zeta"),
        "event_files": 5,
    }


def test_refused_envelope_returns_its_own_code(tmp_path, capsys, stub, monkeypatch):
    monkeypatch.setattr(
        stub, "envelope", {"status": "refused", "code": "RETAINED_BYTE_LIMIT"}
    )
    folder = _folder(tmp_path)
    assert _run(folder, adapter=stub.name) == 2
    _assert_text_refusal(capsys, "RETAINED_BYTE_LIMIT", 2)


# --------------------------------------------------------------------------- #
# Streams and a late failure
# --------------------------------------------------------------------------- #


def test_text_refusal_leaves_stdout_empty_and_writes_one_line(tmp_path, capsys):
    _adapter_module()
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", b"corrupt")
    assert _run(folder) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.count("\n") == 1
    assert err.startswith("ERROR: ")
    assert err.rstrip("\n") == f"ERROR: {TEXTS['EVENT_PROFILE']}"


def test_json_refusal_writes_one_document_and_no_stderr(tmp_path, capsys):
    _adapter_module()
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", b"corrupt")
    assert _run(folder, "--json") == 2
    _assert_json_refusal(capsys, "EVENT_PROFILE", 2)


def test_failure_in_the_last_file_behaves_identically(tmp_path, capsys):
    _adapter_module()
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"good", b"tags"))
    _write(folder, "z.events.tfevents.2", b"corrupt")

    assert _run(folder) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err == f"ERROR: {TEXTS['EVENT_PROFILE']}\n"

    assert _run(folder, "--json") == 2
    document = _assert_json_refusal(capsys, "EVENT_PROFILE", 2)
    assert "rows" not in document


# --------------------------------------------------------------------------- #
# No writes
# --------------------------------------------------------------------------- #

_FORBIDDEN = {
    "open",
    "os.open",
    "os.remove",
    "os.replace",
    "os.rename",
    "os.unlink",
    "os.mkdir",
    "os.makedirs",
    "os.rmdir",
    "shutil.copy",
    "shutil.copyfile",
    "shutil.move",
    "save_manifest",
    "save_raw",
    "load_manifest",
    "load_raw",
    "_writer_lock",
    "flock",
}


def _forbidden_calls(tree: ast.AST) -> list[str]:
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = ast.unparse(node.func)
        if name in _FORBIDDEN or name.endswith(
            (".write_text", ".write_bytes", ".touch", ".mkdir", ".unlink")
        ):
            hits.append(name)
    return hits


def test_core_module_contains_no_write_call():
    tree = ast.parse((PACKAGE / "adapter_tags.py").read_text(encoding="utf-8"))
    assert _forbidden_calls(tree) == []
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert "manifest" not in imported
    assert not any("manifest" in name for name in imported)


def test_cli_handler_contains_no_write_call_and_no_lock():
    tree = ast.parse((PACKAGE / "cli.py").read_text(encoding="utf-8"))
    handler = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "cmd_adapter_tags"
    )
    assert _forbidden_calls(handler) == []
    source = ast.unparse(handler)
    assert "_writer_lock" not in source
    assert "save_manifest" not in source
    assert "load_manifest" not in source
    calls = [ast.unparse(node.func) for node in ast.walk(handler) if isinstance(node, ast.Call)]
    assert calls == ["adapter_tags.run"]


def test_route_never_opens_a_file_for_writing_at_runtime(tmp_path, monkeypatch, capsys):
    _adapter_module()
    folder = _folder(tmp_path)
    _write(folder, "a.events.tfevents.1", _events(b"score"))

    def deny(*args, **kwargs):
        raise AssertionError("the route tried to write")

    monkeypatch.setattr("builtins.open", deny)
    monkeypatch.setattr(Path, "write_text", deny)
    monkeypatch.setattr(Path, "write_bytes", deny)
    monkeypatch.setattr(Path, "touch", deny)
    monkeypatch.setattr(Path, "mkdir", deny)
    monkeypatch.setattr(os, "replace", deny)
    monkeypatch.setattr(os, "remove", deny)
    monkeypatch.setattr(manifest_module, "save_manifest", deny)
    monkeypatch.setattr(manifest_module, "save_raw", deny)

    assert _run(folder) == 0
    assert capsys.readouterr().out == '"score" 1\n'
    assert _run(folder, "--json") == 0
    assert json.loads(capsys.readouterr().out)["exit_code"] == 0
    assert _run(folder, "--adapter", "generic") == 2
    assert capsys.readouterr().err.startswith("ERROR: ")
    assert sorted(path.name for path in folder.iterdir()) == ["a.events.tfevents.1"]


# --------------------------------------------------------------------------- #
# Pins
# --------------------------------------------------------------------------- #


def test_route_is_registered_last_and_pinned():
    assert ROUTES[-1] == "rescan"
    assert ROUTES[-2] == "adapter-tags"
    assert ROUTES.count("adapter-tags") == 1
    assert len(ROUTES) == 40
    parser = build_parser()
    sub = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    assert list(sub.choices)[-1] == "rescan"
    assert list(sub.choices)[-2] == "adapter-tags"
    assert len(sub.choices) == 40
    assert set(sub.choices) == set(ROUTES)
    route = sub.choices["adapter-tags"]
    options = {option for action in route._actions for option in action.option_strings}
    assert "--adapter" in options and "--json" in options
    assert "--directory-artifacts" not in options and "--dry-run" not in options


def test_cli_hash_pair_matches_this_checkout():
    data = (PACKAGE / "cli.py").read_bytes()
    lf = hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
    crlf = hashlib.sha256(
        data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    ).hexdigest()
    assert CLI_HASH == frozenset({lf, crlf})
    assert len(CLI_HASH) == 2
    assert CLI_HASH.isdisjoint(HISTORICAL_38_ROUTE_CLI_HASH)
    assert CLI_HASH.isdisjoint(HISTORICAL_39_ROUTE_CLI_HASH)


def test_reader_pin_covers_the_route_set():
    data = (ROOT / "tests" / "test_experimental_staged_reader.py").read_bytes()
    # Git may check the reviewed LF source out as CRLF on Windows. The pin
    # names the reviewed LF bytes, so hash that canonical form.
    assert hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest() == READER_HASH
    assert b'"adapter-tags"' in data or b"'adapter-tags'" in data
    assert PREVIOUS_READER_PIN in HISTORICAL_READER_HASHES
    assert READER_HASH not in HISTORICAL_READER_HASHES


def test_core_never_imports_the_tensorboard_package():
    offenders = []
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                if name == "runevidence_tensorboard" or name.startswith(
                    "runevidence_tensorboard."
                ):
                    offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []
