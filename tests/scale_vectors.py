"""Fixtures, builders and one-operation plans for the scale vectors.

Every byte a vector measures is written before its child starts. The shared
128 MiB event file, the 128 MiB + 1 copy, the two CSV files, the member
folders and the 16 MiB claim document are built once per session against one
cumulative allowance; a breach raises :class:`scale_harness.SessionBuildDeadline`
so every dependent vector errors.

The child imports this module after it has armed its absolute prepare
deadline. :func:`prepare` performs every non-measured load and returns a
:class:`Plan` whose ``operation`` runs exactly once inside the measured
window. ``describe`` and ``post_check`` run after the peak read and never
allocate inside the window.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import pytest

import scale_harness
import tensorboard_builder as tb
from discover_errors import discover_earlier_errors
from runevidence.checks import run_checks
from runevidence.checks import files as check_files
from runevidence.manifest import dump_manifest, load_manifest
from runevidence.models import Manifest05
from runevidence.tensorboard_events import MAX_SUMMARY_BYTES
from runevidence.workspace import WORKSPACE_FILENAME, load_workspace
from runevidence.workspace import (
    CONSTRUCTION_REFUSAL,
    NESTING_REFUSAL,
    PROCESS_FLOOR_MB,
    _PathIndex,
    _nested_messages,
    _preflight,
    discover,
)
from runevidence.workspace_graph import (
    build_graph,
    claim_states,
    run_member_checks,
)
from runevidence_tensorboard.adapter import TensorboardAdapter

# Exact fixture sizes.
EXACT_EVENT_BYTES = 134_217_728
PLUS_ONE_EVENT_BYTES = 134_217_729
EXACT_CSV_BYTES = 52_428_800
PLUS_ONE_CSV_BYTES = 52_428_801
DOCUMENT_BYTES = 16 * 1024 * 1024

RESULT_COUNT = 10_000
CI_MEMBER_COUNT = 2_000
FULL_MEMBER_COUNT = 10_000
CLAIM_COUNT = 10_000

# One merged-summary cap per padding record; the final record is solved.
PADDING_SUMMARIES = 7

SESSION_BUILD_BUDGET_S = 300.0


@dataclass
class Plan:
    """One prepared fixture: the measured callable and its off-window readers."""

    operation: Callable[[], Any]
    describe: Callable[[Any], dict[str, Any]]
    post_check: Callable[[], dict[str, Any]] | None = None


# --- event fixtures --------------------------------------------------------


def _padding_record_of_size(total: int) -> bytes:
    """One event record of exactly ``total`` bytes, solved from the framing."""
    for width in range(8, 0, -1):
        summary_size = total - 17 - width
        if summary_size <= 0 or summary_size > MAX_SUMMARY_BYTES:
            continue
        if len(tb.varint(summary_size)) != width:
            continue
        record = tb.records(tb.event(summary_bytes=tb.padding_summary(summary_size)))
        if len(record) == total:
            return record
    raise ValueError(f"cannot frame a {total}-byte padding record")


def build_event_bytes() -> bytes:
    """The exact 134,217,728-byte scalar event file."""
    scalar_records = b"".join(
        tb.records(tb.scalar_event(f"m{index:05d}".encode("ascii"), 0.5, step=index))
        for index in range(RESULT_COUNT)
    )
    padding = tb.records(
        tb.event(summary_bytes=tb.padding_summary(MAX_SUMMARY_BYTES))
    )
    prefix = scalar_records + padding * PADDING_SUMMARIES
    final = _padding_record_of_size(EXACT_EVENT_BYTES - len(prefix))
    data = prefix + final
    if len(data) != EXACT_EVENT_BYTES:
        raise AssertionError(f"event file is {len(data)} bytes")
    return data


# --- CSV fixtures ----------------------------------------------------------

CSV_HEADER = b"run_id,value\n"
CSV_ROW_BYTES = 60
CSV_FINAL_ROW_BYTES = 67
CSV_ORDINARY_ROWS = 873_812
CSV_VALUE = "1" + "0" * 47
CSV_FINAL_VALUE = "1" + "0" * 54
CSV_FIRST_VALUE = int(CSV_VALUE)


def build_csv_bytes() -> bytes:
    """The exact 52,428,800-byte ``metrics.csv``."""
    if len(CSV_HEADER) != 13:
        raise AssertionError(f"CSV header is {len(CSV_HEADER)} bytes")
    buffer = bytearray(CSV_HEADER)
    for index in range(1, CSV_ORDINARY_ROWS + 1):
        row = f"run-{index:06d},{CSV_VALUE}\n".encode("ascii")
        if len(row) != CSV_ROW_BYTES:
            raise AssertionError(f"CSV row {index} is {len(row)} bytes")
        buffer.extend(row)
    final = f"run-{CSV_ORDINARY_ROWS + 1:06d},{CSV_FINAL_VALUE}\n".encode("ascii")
    if len(final) != CSV_FINAL_ROW_BYTES:
        raise AssertionError(f"CSV final row is {len(final)} bytes")
    buffer.extend(final)
    if len(buffer) != EXACT_CSV_BYTES:
        raise AssertionError(f"CSV file is {len(buffer)} bytes")
    return bytes(buffer)


# --- manifests -------------------------------------------------------------


def write_manifest(
    root: Path, results: list[dict[str, Any]], artifacts: list[dict[str, Any]]
) -> None:
    document = {
        "schema_version": "0.5",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "run", "name": "Run"}],
        "artifacts": artifacts,
        "results": results,
        "evidence": [],
    }
    (root / "runevidence.json").write_text(
        dump_manifest(Manifest05.model_validate(document)),
        encoding="utf-8",
        newline="\n",
    )


def _scalar_result(index: int) -> dict[str, Any]:
    return {
        "id": f"r{index}",
        "run_id": "run",
        "name": f"metric{index}",
        "value": 0.5,
        "artifact_id": "a",
        "locator": {
            "kind": "tensorboard",
            "tag": f"m{index:05d}",
            "step": index,
            "occurrence": 0,
        },
    }


def _one_scalar_result() -> dict[str, Any]:
    return {
        "id": "r1",
        "run_id": "run",
        "name": "metric",
        "value": 0.5,
        "artifact_id": "a",
        "locator": {
            "kind": "tensorboard",
            "tag": "m00000",
            "step": 0,
            "occurrence": 0,
        },
    }


def _csv_result() -> dict[str, Any]:
    return {
        "id": "r1",
        "run_id": "run",
        "name": "metric",
        "value": CSV_FIRST_VALUE,
        "artifact_id": "a",
        "locator": {
            "kind": "csv-cell",
            "row": 1,
            "column": 2,
            "header": "value",
        },
    }


# --- workspace fixtures ----------------------------------------------------


def _member_manifest(member_id: str) -> dict[str, Any]:
    return {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": f"run-{member_id}", "name": f"Run {member_id}"}],
    }


def build_member_workspace(root: Path, members: int) -> None:
    root.mkdir(parents=True, exist_ok=True)
    declared = []
    for index in range(members):
        member_id = f"m{index:05d}"
        folder_name = f"member-{index:05d}"
        folder = root / folder_name
        folder.mkdir()
        (folder / "runevidence.json").write_text(
            json.dumps(_member_manifest(member_id), sort_keys=True),
            encoding="utf-8",
        )
        declared.append({"id": member_id, "path": folder_name})
    document = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": declared,
    }
    (root / WORKSPACE_FILENAME).write_text(json.dumps(document), encoding="utf-8")


def build_document_workspace(root: Path) -> None:
    """A 16 MiB workspace document with 10,000 claims and one member."""
    root.mkdir(parents=True, exist_ok=True)
    folder = root / "member-00000"
    folder.mkdir()
    (folder / "runevidence.json").write_text(
        json.dumps(_member_manifest("m00000"), sort_keys=True), encoding="utf-8"
    )
    claims = [{"id": f"c{index:05d}", "claim": ""} for index in range(CLAIM_COUNT)]
    document = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": [{"id": "m00000", "path": "member-00000"}],
        "claims": claims,
    }
    empty_size = len(_document_bytes(document))
    base, remainder = divmod(DOCUMENT_BYTES - empty_size, CLAIM_COUNT)
    if base < 0:
        raise AssertionError("the empty document already exceeds its cap")
    for claim in claims:
        claim["claim"] = "x" * base
    # One solved claim absorbs the remainder; it stays well under 64 KiB.
    claims[-1]["claim"] = "x" * (base + remainder)
    raw = _document_bytes(document)
    if len(raw) != DOCUMENT_BYTES:
        raise AssertionError(f"workspace document is {len(raw)} bytes")
    if len(claims[-1]["claim"]) > 64 * 1024:
        raise AssertionError("the solved claim exceeds the claim cap")
    (root / WORKSPACE_FILENAME).write_bytes(raw)


def _document_bytes(document: dict[str, Any]) -> bytes:
    return json.dumps(document, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


# --- declared-load fixtures (docs/discover-declared-load-rfc.md section 7.1) --

DECLARED_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"
ROW_A_DEPTH = 500
ROW_A_DOCUMENT_BYTES = {2_000: 3_092_087, 4_000: 6_184_087, 10_000: 15_460_087}
WIDE150_DOCUMENT_BYTES = 518_687
CJK50_DOCUMENT_BYTES = 498_687
D100W2_DOCUMENT_BYTES = 68_687
D100W15_DOCUMENT_BYTES = 328_687
DECLARED_WIDTH_MEMBERS = 200
HEAVY_MEMBERS = 1_000
HEAVY_MANIFEST_BYTES = 59_000
HEAVY_MANIFEST_ROWS = 7_200
HEAVY_DOCUMENT_BYTES = 38_087
DECLARED_DOCUMENT_ROW_BYTES = 15_600_000


def imported_package_file() -> str:
    """The package file the child actually imported, never a requested path."""
    import runevidence

    return str(Path(runevidence.__file__).resolve())


def _declared_component(index: int) -> str:
    """A unique two-character ASCII component name for ``index``."""
    first, second = divmod(index, len(DECLARED_ALPHABET))
    if first >= len(DECLARED_ALPHABET):
        raise ValueError("component index does not fit in two characters")
    return DECLARED_ALPHABET[first] + DECLARED_ALPHABET[second]


def _row_a_prefix() -> str:
    return "node_modules/" + "/".join(
        _declared_component(index) for index in range(ROW_A_DEPTH)
    )


def _declared_document(entries: list[dict[str, Any]], *, ensure_ascii: bool = True) -> bytes:
    document = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": entries,
    }
    return json.dumps(
        document, separators=(",", ":"), ensure_ascii=ensure_ascii
    ).encode("utf-8")


def _declared_entries(
    paths: list[str], *, start: int = 0, width: int = 5
) -> list[dict[str, str]]:
    return [
        {"id": f"m{index:0{width}d}", "path": path}
        for index, path in enumerate(paths, start=start)
    ]


def _write_declared_member(root: Path, relative: str, member_id: str) -> None:
    folder = root / relative
    folder.mkdir(parents=True)
    (folder / "runevidence.json").write_text(
        json.dumps(_member_manifest(member_id), sort_keys=True), encoding="utf-8"
    )


def _write_declared_document(
    root: Path, entries: list[dict[str, Any]], expected_bytes: int, *,
    ensure_ascii: bool = True,
) -> None:
    raw = _declared_document(entries, ensure_ascii=ensure_ascii)
    if len(raw) != expected_bytes:
        raise AssertionError(f"declared document is {len(raw)} bytes")
    (root / WORKSPACE_FILENAME).write_bytes(raw)


def build_declared_row_a(root: Path, members: int) -> None:
    """Row A: 10,000-scale declared siblings under one 500-deep prefix."""
    expected = ROW_A_DOCUMENT_BYTES[members]
    root.mkdir(parents=True, exist_ok=True)
    chain = root / "node_modules"
    chain.mkdir()
    for index in range(ROW_A_DEPTH):
        chain = chain / _declared_component(index)
        chain.mkdir()
    paths = []
    prefix = _row_a_prefix()
    for index in range(members):
        leaf = f"l{index:06d}"
        folder = chain / leaf
        folder.mkdir()
        (folder / "runevidence.json").write_text(
            json.dumps(_member_manifest(f"m{index:05d}"), sort_keys=True),
            encoding="utf-8",
        )
        paths.append(f"{prefix}/{leaf}")
    _write_declared_document(root, _declared_entries(paths), expected)


def _build_declared_width(
    root: Path, prefix: str, expected_bytes: int, *, ensure_ascii: bool = True
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    paths = []
    for index in range(DECLARED_WIDTH_MEMBERS):
        leaf = f"l{index:03d}"
        _write_declared_member(root, f"{prefix}/{leaf}", f"m{index:05d}")
        paths.append(f"{prefix}/{leaf}")
    _write_declared_document(
        root, _declared_entries(paths), expected_bytes, ensure_ascii=ensure_ascii
    )


def build_declared_wide150(root: Path) -> None:
    prefix = "node_modules/" + "/".join(
        f"w{index:015d}" for index in range(150)
    )
    _build_declared_width(root, prefix, WIDE150_DOCUMENT_BYTES)


def build_declared_cjk50(root: Path) -> None:
    components = []
    for index in range(50):
        components.append(
            "".join(chr(0x4E00 + index * 16 + offset) for offset in range(16))
        )
    prefix = "node_modules/" + "/".join(components)
    _build_declared_width(root, prefix, CJK50_DOCUMENT_BYTES, ensure_ascii=False)


def build_declared_d100w2(root: Path) -> None:
    prefix = "node_modules/" + "/".join(f"{index:02d}" for index in range(100))
    _build_declared_width(root, prefix, D100W2_DOCUMENT_BYTES)


def build_declared_d100w15(root: Path) -> None:
    prefix = "node_modules/" + "/".join(
        f"d{index:014d}" for index in range(100)
    )
    _build_declared_width(root, prefix, D100W15_DOCUMENT_BYTES)


def _heavy_manifest_bytes(*, padded: bool) -> bytes:
    document = {
        "schema_version": "0.3",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r", "name": "R"}],
        "artifacts": [],
        "results": [
            {
                "id": "r",
                "run_id": "r",
                "name": "R",
                "value": 1.0,
                "metadata": {},
            }
        ],
    }
    entry = document["results"][0]
    if padded:
        entry["metadata"] = {"pad": ""}
        base = json.dumps(document, separators=(",", ":")).encode("utf-8")
        filler = HEAVY_MANIFEST_BYTES - len(base)
        entry["metadata"]["pad"] = " " * filler
        raw = json.dumps(document, separators=(",", ":")).encode("utf-8")
    else:
        entry["metadata"] = {"rows": [{"i": 0} for _ in range(HEAVY_MANIFEST_ROWS)]}
        text = json.dumps(document, separators=(",", ":"))
        marker = '"metadata":{'
        index = text.index(marker) + len(marker)
        padding = HEAVY_MANIFEST_BYTES - len(text.encode("utf-8"))
        text = text[:index] + " " * padding + text[index:]
        raw = text.encode("utf-8")
    if len(raw) != HEAVY_MANIFEST_BYTES:
        raise AssertionError(f"heavy manifest is {len(raw)} bytes")
    return raw


def build_declared_heavy(root: Path, *, padded: bool = False) -> None:
    """1,000 depth-1 members, each with one exact 59,000-byte manifest."""
    root.mkdir(parents=True, exist_ok=True)
    source = _heavy_manifest_bytes(padded=padded)
    entries = []
    for index in range(HEAVY_MEMBERS):
        folder = root / f"member-{index:05d}"
        folder.mkdir()
        (folder / "runevidence.json").write_bytes(source)
        entries.append({"id": f"m{index:05d}", "path": f"member-{index:05d}"})
    _write_declared_document(root, entries, HEAVY_DOCUMENT_BYTES)


def build_declared_heavy_padded(root: Path) -> None:
    build_declared_heavy(root, padded=True)


def build_declared_small(root: Path) -> None:
    """1,000 depth-1 members, each a minimal few-dozen-byte manifest.

    The workspace document is the exact 38,087-byte HEAVY_DOCUMENT_BYTES
    document, so only the member manifest size differs from the heavy rows.
    """
    root.mkdir(parents=True, exist_ok=True)
    entries = []
    for index in range(HEAVY_MEMBERS):
        folder = root / f"member-{index:05d}"
        folder.mkdir()
        (folder / "runevidence.json").write_bytes(
            json.dumps(
                _member_manifest(f"m{index:05d}"),
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        entries.append({"id": f"m{index:05d}", "path": f"member-{index:05d}"})
    _write_declared_document(root, entries, HEAVY_DOCUMENT_BYTES)


# --- row-route streamed load (docs/row-route-streamed-load-rfc.md) ----------


def build_row_route_heavy(root: Path, members: int) -> None:
    """``members`` depth-1 members, each one exact 59,000-byte manifest."""
    root.mkdir(parents=True, exist_ok=True)
    source = _heavy_manifest_bytes(padded=False)
    entries = []
    for index in range(members):
        folder = root / f"member-{index:05d}"
        folder.mkdir()
        (folder / "runevidence.json").write_bytes(source)
        entries.append({"id": f"m{index:05d}", "path": f"member-{index:05d}"})
    (root / WORKSPACE_FILENAME).write_bytes(_declared_document(entries))


def build_row_route_tiny(root: Path, members: int) -> None:
    """The matching tiny control: same member count, minimal manifests."""
    root.mkdir(parents=True, exist_ok=True)
    entries = []
    for index in range(members):
        folder = root / f"member-{index:05d}"
        folder.mkdir()
        (folder / "runevidence.json").write_bytes(
            json.dumps(
                _member_manifest(f"m{index:05d}"),
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        entries.append({"id": f"m{index:05d}", "path": f"member-{index:05d}"})
    (root / WORKSPACE_FILENAME).write_bytes(_declared_document(entries))


def _row_route_large_document(result_count: int, *, extra_names: tuple[str, ...]) -> dict:
    results = [
        {
            "id": f"r{index:06d}",
            "run_id": "r",
            "name": "loss",
            "value": float(index % 1_000),
        }
        for index in range(result_count)
    ]
    for position, name in enumerate(extra_names):
        results.append(
            {
                "id": f"x{position:06d}",
                "run_id": "r",
                "name": name,
                "value": float(position),
            }
        )
    return {
        "schema_version": "0.3",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r", "name": "R"}],
        "results": results,
    }


def build_row_route_single_large(root: Path, *, members: int = 20, result_count: int = 120_000) -> None:
    """Fixed N with one large manifest and small peers, for the parse transient."""
    root.mkdir(parents=True, exist_ok=True)
    entries = []
    for index in range(members):
        folder = root / f"member-{index:05d}"
        folder.mkdir()
        if index == 0:
            document = _row_route_large_document(result_count, extra_names=())
        else:
            document = _member_manifest(f"m{index:05d}")
        (folder / "runevidence.json").write_bytes(
            json.dumps(document, separators=(",", ":")).encode("utf-8")
        )
        entries.append({"id": f"m{index:05d}", "path": f"member-{index:05d}"})
    (root / WORKSPACE_FILENAME).write_bytes(_declared_document(entries))


def build_row_route_near_cap_pair(root: Path, *, result_count: int = 800_000) -> None:
    """One near-cap manifest with two matching rows, plus a tiny peer."""
    root.mkdir(parents=True, exist_ok=True)
    large = _row_route_large_document(result_count, extra_names=("loss",))
    # Two matching rows in the same manifest make a same-manifest pair live.
    large["results"].insert(0, {"id": "pair-a", "run_id": "r", "name": "pair", "value": 1.0})
    large["results"].insert(1, {"id": "pair-b", "run_id": "r", "name": "pair", "value": 2.0})
    entries = []
    for index, document in enumerate((large, _member_manifest("m00001"))):
        folder = root / f"member-{index:05d}"
        folder.mkdir()
        (folder / "runevidence.json").write_bytes(
            json.dumps(document, separators=(",", ":")).encode("utf-8")
        )
        entries.append({"id": f"m{index:05d}", "path": f"member-{index:05d}"})
    (root / WORKSPACE_FILENAME).write_bytes(_declared_document(entries))


def build_row_route_payload(
    root: Path, members: int, *, placement: str, payload_bytes: int = 131_072
) -> None:
    """``members`` manifests with one large payload in the named placement.

    ``params`` is held by reference, ``conditions`` is copied by
    ``inventory_rows``, and ``summaries`` is a whitelisted ``mlflow`` copy.
    """
    if placement not in {"params", "conditions", "summaries"}:
        raise ValueError(f"payload placement must be known, not {placement!r}")
    root.mkdir(parents=True, exist_ok=True)
    blob = "x" * payload_bytes
    entries = []
    for index in range(members):
        document = {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [{"id": "r", "name": "R"}],
            "results": [{"id": "r", "run_id": "r", "name": "R", "value": 1.0}],
        }
        run = document["runs"][0]
        if placement == "params":
            run["params"] = {"blob": blob}
        elif placement == "conditions":
            run["conditions"] = {"environment": {"blob": blob}}
        else:
            run["metadata"] = {
                "mlflow": {
                    "run_id": f"ml-{index:05d}",
                    "experiment_id": "e1",
                    "experiment_name": blob,
                }
            }
        folder = root / f"member-{index:05d}"
        folder.mkdir()
        (folder / "runevidence.json").write_bytes(
            json.dumps(document, separators=(",", ":")).encode("utf-8")
        )
        entries.append({"id": f"m{index:05d}", "path": f"member-{index:05d}"})
    (root / WORKSPACE_FILENAME).write_bytes(_declared_document(entries))


# --- full-set decomposition (docs/full-set-decomposition-rfc.md) -----------


def _full_set_basic_document(index: int) -> dict[str, Any]:
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r0", "name": "Run"}],
        "results": [
            {
                "id": f"loss-{index}",
                "run_id": "r0",
                "name": "loss",
                "value": float(index),
            }
        ],
    }


def _full_set_workspace(root: Path, entries: list[dict[str, Any]], documents: list[Any]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for entry, document in zip(entries, documents):
        folder = root / entry["path"]
        folder.mkdir(parents=True, exist_ok=True)
        if isinstance(document, str):
            (folder / "runevidence.json").write_text(document, encoding="utf-8")
        else:
            (folder / "runevidence.json").write_bytes(
                json.dumps(document, separators=(",", ":")).encode("utf-8")
            )
        rows.append({"id": entry["id"], "path": entry["path"]})
    (root / WORKSPACE_FILENAME).write_bytes(_declared_document(rows))


def _full_set_heavy_manifest_bytes(*, padded: bool) -> bytes:
    """The heavy manifest with unique run and result ids.

    The delivered ``_heavy_manifest_bytes`` reuses ``"r"`` for both the run and
    the result, so every heavy member is ambiguous and the graph skips its
    object graph. This copy keeps the exact 59,000 bytes, the 7,200 metadata
    rows and the same object counts, and makes ``result.run_id`` resolve.
    """
    document = {
        "schema_version": "0.3",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "run-0", "name": "R"}],
        "artifacts": [],
        "results": [
            {
                "id": "result-0",
                "run_id": "run-0",
                "name": "R",
                "value": 1.0,
                "metadata": {},
            }
        ],
    }
    entry = document["results"][0]
    if padded:
        entry["metadata"] = {"pad": ""}
        base = json.dumps(document, separators=(",", ":")).encode("utf-8")
        filler = HEAVY_MANIFEST_BYTES - len(base)
        entry["metadata"]["pad"] = " " * filler
        raw = json.dumps(document, separators=(",", ":")).encode("utf-8")
    else:
        entry["metadata"] = {"rows": [{"i": 0} for _ in range(HEAVY_MANIFEST_ROWS)]}
        text = json.dumps(document, separators=(",", ":"))
        marker = '"metadata":{'
        index = text.index(marker) + len(marker)
        padding = HEAVY_MANIFEST_BYTES - len(text.encode("utf-8"))
        text = text[:index] + " " * padding + text[index:]
        raw = text.encode("utf-8")
    if len(raw) != HEAVY_MANIFEST_BYTES:
        raise AssertionError(f"full-set heavy manifest is {len(raw)} bytes")
    return raw


def build_full_set_heavy(root: Path, members: int, *, padded: bool = False) -> None:
    """``members`` depth-1 members with one exact 59,000-byte manifest each.

    The manifest carries unique run and result ids, so the graph builds every
    member's object graph. At the canonical 1,000 members the workspace
    document is the same 38,087-byte ``_declared_document`` as
    ``build_declared_heavy``.
    """
    root.mkdir(parents=True, exist_ok=True)
    source = _full_set_heavy_manifest_bytes(padded=padded)
    entries = []
    for index in range(members):
        folder = root / f"member-{index:05d}"
        folder.mkdir()
        (folder / "runevidence.json").write_bytes(source)
        entries.append({"id": f"m{index:05d}", "path": f"member-{index:05d}"})
    document = _declared_document(entries)
    if members == HEAVY_MEMBERS and len(document) != HEAVY_DOCUMENT_BYTES:
        raise AssertionError(f"full-set heavy document is {len(document)} bytes")
    (root / WORKSPACE_FILENAME).write_bytes(document)


def build_full_set_heavy_padded(root: Path, members: int) -> None:
    build_full_set_heavy(root, members, padded=True)


def build_full_set_rich(root: Path, members: int = 3) -> None:
    """Many objects per member and little retained metadata.

    The RFC's 20-member arm exceeds the 120 s operation budget. Three members
    keep the rich object mix (40 runs, 40 artifacts, 120 results, 40 evidence
    and 20 relationships per member) and measure well inside the budget with
    the phase apparatus' ``tracemalloc`` tracing active.
    """
    entries = []
    for index in range(members):
        runs = [{"id": f"r{position}", "name": "R"} for position in range(40)]
        artifacts = [
            {"id": f"a{position}", "path": "data.txt", "run_id": "r0"}
            for position in range(40)
        ]
        results = [
            {
                "id": f"x{position}",
                "run_id": f"r{position % 40}",
                "name": "loss",
                "value": float(position),
                "artifact_id": f"a{position % 40}",
            }
            for position in range(120)
        ]
        evidence = [
            {
                "id": f"e{position}",
                "claim": "loss is recorded",
                "supports": [f"x{position}"],
                "contradicts": [],
            }
            for position in range(40)
        ]
        relationships = [
            {
                "source": f"a{position}",
                "target": f"a{(position + 1) % 40}",
                "type": "derived_from",
            }
            for position in range(20)
        ]
        document = {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": runs,
            "artifacts": artifacts,
            "results": results,
            "evidence": evidence,
            "relationships": relationships,
        }
        entries.append({"id": f"m{index:05d}", "path": f"member-{index:05d}"})
        folder = root / f"member-{index:05d}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "runevidence.json").write_bytes(
            json.dumps(document, separators=(",", ":")).encode("utf-8")
        )
        (folder / "data.txt").write_text("data\n", encoding="utf-8")
    root.mkdir(parents=True, exist_ok=True)
    (root / WORKSPACE_FILENAME).write_bytes(_declared_document(entries))


def build_full_set_near_cap(root: Path, *, result_count: int = 800_000) -> None:
    """One member near the 50 MiB protected read cap, plus a tiny peer."""
    root.mkdir(parents=True, exist_ok=True)
    large = _row_route_large_document(result_count, extra_names=())
    entries = []
    for index, document in enumerate((large, _member_manifest("m00001"))):
        folder = root / f"member-{index:05d}"
        folder.mkdir()
        (folder / "runevidence.json").write_bytes(
            json.dumps(document, separators=(",", ":")).encode("utf-8")
        )
        entries.append({"id": f"m{index:05d}", "path": f"member-{index:05d}"})
    (root / WORKSPACE_FILENAME).write_bytes(_declared_document(entries))


def build_full_set_small_failed(root: Path) -> None:
    """Five members: one invalid, one duplicate-id, one empty, two readable."""
    entries = [
        {"id": f"m{index:05d}", "path": f"member-{index:05d}"}
        for index in range(5)
    ]
    duplicate = {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r0", "name": "Run"}],
        "results": [
            {"id": "dupe", "run_id": "r0", "name": "a", "value": 1.0},
            {"id": "dupe", "run_id": "r0", "name": "b", "value": 2.0},
        ],
    }
    empty = {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [],
        "results": [],
    }
    documents = [
        _full_set_basic_document(0),
        "{not json",
        duplicate,
        empty,
        _full_set_basic_document(4),
    ]
    _full_set_workspace(root, entries, documents)


def build_full_set_one_member(root: Path) -> None:
    _full_set_workspace(
        root,
        [{"id": "m00000", "path": "member-00000"}],
        [_full_set_basic_document(0)],
    )


def build_full_set_empty_members(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / WORKSPACE_FILENAME).write_bytes(_declared_document([]))


def build_full_set_zero_byte(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / WORKSPACE_FILENAME).write_bytes(b"")


def _full_set_baseline(root: Path, variant: str, members: int = 5) -> None:
    entries = [
        {"id": f"m{index:05d}", "path": f"member-{index:05d}"}
        for index in range(members)
    ]
    documents = [_full_set_basic_document(index) for index in range(members)]
    _full_set_workspace(root, entries, documents)
    base = root / "baseline"
    if variant == "identical":
        _full_set_workspace(base, entries, documents)
    elif variant == "changed":
        changed = [_full_set_basic_document(index) for index in range(members)]
        changed[2]["results"][0]["value"] = 99.0
        _full_set_workspace(base, entries, changed)
    elif variant == "re-keyed":
        rekeyed = [
            {"id": f"b{index:05d}", "path": f"member-{index:05d}"}
            for index in range(members)
        ]
        _full_set_workspace(base, rekeyed, documents)
    elif variant == "re-pathed":
        repathed = [
            {"id": f"m{index:05d}", "path": f"base-{index:05d}"}
            for index in range(members)
        ]
        _full_set_workspace(base, repathed, documents)
    elif variant == "baseline-missing":
        missing = [_full_set_basic_document(index) for index in range(members)]
        missing[2] = "{not json"
        _full_set_workspace(base, entries, missing)
    else:  # pragma: no cover - parametrization is closed
        raise ValueError(f"unknown baseline variant {variant!r}")


def build_full_set_baseline(root: Path, variant: str, members: int = 5) -> None:
    _full_set_baseline(root, variant, members=members)


def build_full_set_baseline_heavy(
    root: Path, variant: str = "identical", members: int = 250
) -> None:
    """A heavy target and a heavy baseline for the streamed baseline rows.

    The manifest is the canonical 59,000-byte schema 0.3 shape with unique run
    and result ids. The baseline declares the same ids and paths unless the
    variant re-keys or re-paths them.
    """
    text = _full_set_heavy_manifest_bytes(padded=False).decode("utf-8")
    entries = [
        {"id": f"m{index:05d}", "path": f"member-{index:05d}"}
        for index in range(members)
    ]
    documents: list[Any] = [text] * members
    _full_set_workspace(root, entries, documents)
    base_entries = entries
    base_documents = documents
    if variant == "changed":
        changed = json.loads(text)
        changed["results"][0]["value"] = 99.0
        base_documents = list(documents)
        base_documents[2] = json.dumps(changed, separators=(",", ":"))
    elif variant == "re-keyed":
        base_entries = [
            {"id": f"b{index:05d}", "path": f"member-{index:05d}"}
            for index in range(members)
        ]
    elif variant == "re-pathed":
        base_entries = [
            {"id": f"m{index:05d}", "path": f"base-{index:05d}"}
            for index in range(members)
        ]
    elif variant == "baseline-missing":
        base_documents = list(documents)
        base_documents[2] = "{not json"
    elif variant != "identical":  # pragma: no cover - parametrization is closed
        raise ValueError(f"unknown baseline variant {variant!r}")
    _full_set_workspace(root / "baseline", base_entries, base_documents)


def build_declared_db_cache(root: Path, cache_path: Path) -> str:
    """Build a db-check cache from the core, never from ``load_workspace``.

    This runs in the parent, before the child starts, so the cache cannot
    depend on a member loop having run. It returns the cache sha256 the child
    row records.
    """
    from runevidence.workspace import LoadedWorkspace, _load_workspace_core
    from runevidence.workspace_db import export_workspace

    loaded_root, path, document, members = _load_workspace_core(Path(root))
    loaded = LoadedWorkspace(
        root=loaded_root, path=path, document=document, members=members
    )
    cache_path = Path(cache_path)
    if cache_path.exists():
        cache_path.unlink()
    export_workspace(loaded, cache_path, force=True)
    return hashlib.sha256(cache_path.read_bytes()).hexdigest()


def _declared_document_row_bytes(pad: str) -> bytes:
    document = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": [{"id": "m00000", "path": "member-00000"}],
        "metadata": {"pad": pad},
    }
    return json.dumps(
        document, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _build_declared_document_row(root: Path, pad: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    folder = root / "member-00000"
    folder.mkdir()
    (folder / "runevidence.json").write_text(
        json.dumps(_member_manifest("m00000"), sort_keys=True), encoding="utf-8"
    )
    raw = _declared_document_row_bytes(pad)
    if len(raw) != DECLARED_DOCUMENT_ROW_BYTES:
        raise AssertionError(f"document row is {len(raw)} bytes")
    (root / WORKSPACE_FILENAME).write_bytes(raw)


def build_declared_doc_ascii(root: Path) -> None:
    padding = DECLARED_DOCUMENT_ROW_BYTES - len(_declared_document_row_bytes(""))
    _build_declared_document_row(root, "x" * padding)


def build_declared_doc_astral(root: Path) -> None:
    padding = DECLARED_DOCUMENT_ROW_BYTES - len(_declared_document_row_bytes(""))
    characters = padding // 4
    remainder = padding - characters * 4
    _build_declared_document_row(root, "\U0001F600" * characters + "x" * remainder)


# --- discover fixtures -----------------------------------------------------

DISCOVER_CJK = "\u4e2d"
DISCOVER_CHAIN_DEPTH = 9
DISCOVER_CHAIN_COMPONENT = DISCOVER_CJK * 84  # 252 UTF-8 bytes, under the 255 limit
DISCOVER_BOUNDARY_LEAVES = 700
DISCOVER_BOUNDARY_REFUSED_LEAVES = 710


def build_discover_boundary(root: Path, leaves: int = DISCOVER_BOUNDARY_LEAVES) -> None:
    """A synthetic boundary pair: a root key, a 9-deep CJK chain and leaves.

    The 84-CJK chain component and the 87-character leaf are an in-process
    approximation of the RFC boundary fixture, not its measured 859-character
    leaf, so the row reproduces the accept/refuse split rather than the exact
    RFC predictions of 198.10 / 200.42 MiB. The RFC's own measurements are
    167.65 / 177.48 MiB for boundary-700 and 170.06 / 179.28 MiB for
    boundary-710; the 710 row is uncapped in that record.
    """
    root.mkdir(parents=True, exist_ok=True)
    (root / "runevidence.json").write_text(
        json.dumps(_member_manifest("root"), sort_keys=True), encoding="utf-8"
    )
    current = root
    for depth in range(DISCOVER_CHAIN_DEPTH):
        current = current / DISCOVER_CHAIN_COMPONENT
        current.mkdir()
        (current / "runevidence.json").write_text(
            json.dumps(_member_manifest(f"chain-{depth}"), sort_keys=True),
            encoding="utf-8",
        )
    for leaf in range(leaves):
        folder = current / (DISCOVER_CJK * 84 + f"{leaf:03d}")
        folder.mkdir()
        (folder / "runevidence.json").write_text(
            json.dumps(_member_manifest(f"leaf-{leaf}"), sort_keys=True),
            encoding="utf-8",
        )


def build_discover_boundary_refused(root: Path) -> None:
    """The refused half of the boundary pair: 710 leaves, P = 7,145."""
    build_discover_boundary(root, DISCOVER_BOUNDARY_REFUSED_LEAVES)


def build_discover_fan(root: Path) -> None:
    """The RFC fan: root, 62 chain keys and 9,937 leaves at depth 63."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "runevidence.json").write_text(
        json.dumps(_member_manifest("root"), sort_keys=True), encoding="utf-8"
    )
    current = root
    for depth in range(62):
        current = current / f"c{depth:02d}"
        current.mkdir()
        (current / "runevidence.json").write_text(
            json.dumps(_member_manifest(f"chain-{depth}"), sort_keys=True),
            encoding="utf-8",
        )
    for leaf in range(9_937):
        folder = current / f"l{leaf:031d}"
        folder.mkdir()
        (folder / "runevidence.json").write_text(
            json.dumps(_member_manifest(f"leaf-{leaf}"), sort_keys=True),
            encoding="utf-8",
        )


DISCOVER_P65_SIBLINGS = 65
DISCOVER_P65_ARTIFACTS = 5_000


def build_discover_p65(root: Path) -> None:
    """A valid root plus 65 invalid sibling manifests (the refused P=65 row).

    Each manifest carries 5,000 three-field invalid artifact entries, so its
    load error is about 1,091,673 characters, the v5 fixture size.
    """
    root.mkdir(parents=True, exist_ok=True)
    (root / "runevidence.json").write_text(
        json.dumps(_member_manifest("root"), sort_keys=True), encoding="utf-8"
    )
    document = {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "p"},
        "artifacts": [
            {"id": "!", "path": "", "sha256": "zz"}
            for _ in range(DISCOVER_P65_ARTIFACTS)
        ],
    }
    raw = json.dumps(document, separators=(",", ":")).encode("utf-8")
    for sibling in range(DISCOVER_P65_SIBLINGS):
        folder = root / f"bad-{sibling:02d}"
        folder.mkdir()
        (folder / "runevidence.json").write_bytes(raw)


def build_discover_last_manifest(root: Path, source_bytes: int) -> None:
    """A valid root manifest plus one child padded to ``source_bytes``."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "runevidence.json").write_text(
        json.dumps(_member_manifest("root"), sort_keys=True), encoding="utf-8"
    )
    child = root / "z-padded"
    child.mkdir()
    core = json.dumps(_member_manifest("padded"), sort_keys=True).encode("utf-8")
    padding = source_bytes - len(core)
    if padding < 0:
        raise AssertionError("the padded manifest is smaller than its JSON")
    with (child / "runevidence.json").open("wb") as handle:
        handle.write(core)
        handle.write(b" " * padding)



# --- session fixtures ------------------------------------------------------


class ScaleFixtures:
    """Session-scoped fixture factory, keyed and charged once."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.specs = base / "specs"
        self.roots = base / "roots"
        self.specs.mkdir(parents=True)
        self.roots.mkdir(parents=True)
        self.spent_s = 0.0
        self._charging = 0
        self._event_path: Path | None = None
        self._event_plus_one_path: Path | None = None
        self._csv_path: Path | None = None
        self._csv_plus_one_path: Path | None = None
        self._workspaces: dict[int, Path] = {}
        self._document_root: Path | None = None
        self._roots: dict[str, Path] = {}
        self._file_info: dict[Path, tuple[str, int]] = {}

    def _charge(self, build: Callable[[], Any]) -> Any:
        """Charge one top-level build; nested builds are part of the outer one."""
        if self.spent_s > SESSION_BUILD_BUDGET_S:
            raise scale_harness.SessionBuildDeadline(
                f"session fixture builds spent {self.spent_s:.1f} s, over the "
                f"{SESSION_BUILD_BUDGET_S:.0f} s allowance"
            )
        if self._charging:
            return build()
        self._charging += 1
        try:
            started = time.monotonic()
            value = build()
            self.spent_s += time.monotonic() - started
        finally:
            self._charging -= 1
        if self.spent_s > SESSION_BUILD_BUDGET_S:
            raise scale_harness.SessionBuildDeadline(
                f"session fixture builds spent {self.spent_s:.1f} s, over the "
                f"{SESSION_BUILD_BUDGET_S:.0f} s allowance"
            )
        return value

    def file_info(self, path: Path) -> tuple[str, int]:
        """The digest and size of one fixture file, computed once."""
        if path not in self._file_info:

            def build() -> tuple[str, int]:
                digest = hashlib.sha256()
                with path.open("rb") as handle:
                    while True:
                        chunk = handle.read(1024 * 1024)
                        if not chunk:
                            break
                        digest.update(chunk)
                return digest.hexdigest(), path.stat().st_size

            self._file_info[path] = self._charge(build)
        return self._file_info[path]

    def _event(self) -> Path:
        if self._event_path is None:

            def build() -> Path:
                path = self.base / "events.tfevents.probe"
                path.write_bytes(build_event_bytes())
                return path

            self._event_path = self._charge(build)
        return self._event_path

    def _event_plus_one(self) -> Path:
        if self._event_plus_one_path is None:

            def build() -> Path:
                source = self._event()
                path = self.base / "events.tfevents.probe.plus-one"
                shutil.copyfile(source, path)
                with path.open("ab") as handle:
                    handle.write(b"\x00")
                if path.stat().st_size != PLUS_ONE_EVENT_BYTES:
                    raise AssertionError("the +1 event copy has the wrong size")
                return path

            self._event_plus_one_path = self._charge(build)
        return self._event_plus_one_path

    def _csv(self) -> Path:
        if self._csv_path is None:

            def build() -> Path:
                path = self.base / "metrics.csv"
                path.write_bytes(build_csv_bytes())
                return path

            self._csv_path = self._charge(build)
        return self._csv_path

    def _csv_plus_one(self) -> Path:
        if self._csv_plus_one_path is None:

            def build() -> Path:
                source = self._csv()
                path = self.base / "metrics.plus-one.csv"
                shutil.copyfile(source, path)
                with path.open("ab") as handle:
                    handle.write(b"\n")
                if path.stat().st_size != PLUS_ONE_CSV_BYTES:
                    raise AssertionError("the +1 CSV copy has the wrong size")
                return path

            self._csv_plus_one_path = self._charge(build)
        return self._csv_plus_one_path

    def _link(self, source: Path, destination: Path) -> None:
        try:
            os.link(source, destination)
        except OSError:
            shutil.copyfile(source, destination)

    def event_root(self, name: str) -> Path:
        """A per-vector artifact root over the shared event file."""
        if name in self._roots:
            return self._roots[name]

        def build() -> Path:
            root = self.roots / name
            root.mkdir(parents=True)
            target = root / "events.tfevents.probe"
            if name == "v2_tb_refuse":
                self._link(self._event_plus_one(), target)
                write_manifest(
                    root,
                    [_one_scalar_result()],
                    [
                        {
                            "id": "a",
                            "path": "events.tfevents.probe",
                            "sha256": "0" * 64,
                            "size_bytes": PLUS_ONE_EVENT_BYTES,
                        }
                    ],
                )
            elif name == "v1_check":
                self._link(self._event(), target)
                digest, size = self.file_info(self._event())
                write_manifest(
                    root,
                    [_scalar_result(index) for index in range(RESULT_COUNT)],
                    [
                        {
                            "id": "a",
                            "path": "events.tfevents.probe",
                            "sha256": digest,
                            "size_bytes": size,
                        }
                    ],
                )
            elif name == "v1_adapter":
                self._link(self._event(), target)
            elif name == "v2_tb_accept":
                self._link(self._event(), target)
                digest, size = self.file_info(self._event())
                write_manifest(
                    root,
                    [_one_scalar_result()],
                    [
                        {
                            "id": "a",
                            "path": "events.tfevents.probe",
                            "sha256": digest,
                            "size_bytes": size,
                        }
                    ],
                )
            elif name == "v4":
                self._link(self._event(), target)
            else:
                raise ValueError(f"unknown event root {name!r}")
            return root

        self._roots[name] = self._charge(build)
        return self._roots[name]

    def csv_root(self, name: str) -> Path:
        if name in self._roots:
            return self._roots[name]

        def build() -> Path:
            root = self.roots / name
            root.mkdir(parents=True)
            target = root / "metrics.csv"
            if name == "v2_csv_accept":
                self._link(self._csv(), target)
                digest, size = self.file_info(self._csv())
                write_manifest(
                    root,
                    [_csv_result()],
                    [
                        {
                            "id": "a",
                            "path": "metrics.csv",
                            "sha256": digest,
                            "size_bytes": size,
                        }
                    ],
                )
            elif name == "v2_csv_refuse":
                self._link(self._csv_plus_one(), target)
                digest, size = self.file_info(self._csv_plus_one())
                write_manifest(
                    root,
                    [_csv_result()],
                    [
                        {
                            "id": "a",
                            "path": "metrics.csv",
                            "sha256": digest,
                            "size_bytes": size,
                        }
                    ],
                )
            else:
                raise ValueError(f"unknown CSV root {name!r}")
            return root

        self._roots[name] = self._charge(build)
        return self._roots[name]

    def workspace(self, members: int) -> Path:
        if members not in self._workspaces:

            def build() -> Path:
                root = self.roots / f"workspace-{members}"
                build_member_workspace(root, members)
                return root

            self._workspaces[members] = self._charge(build)
        return self._workspaces[members]

    def document_workspace(self) -> Path:
        if self._document_root is None:

            def build() -> Path:
                root = self.roots / "document-workspace"
                build_document_workspace(root)
                return root

            self._document_root = self._charge(build)
        return self._document_root

    def discover_root(self, name: str, builder) -> Path:
        if name in self._roots:
            return self._roots[name]

        def build() -> Path:
            root = self.roots / name
            builder(root)
            return root

        self._roots[name] = self._charge(build)
        return self._roots[name]

    def write_spec(self, name: str, spec: dict[str, Any]) -> Path:
        path = self.specs / f"{name}.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        return path

    def scratch_root(self, name: str) -> Path:
        """An empty root the child fills during its measured prepare phase."""
        root = self.roots / name
        root.mkdir(parents=True, exist_ok=True)
        return root


@pytest.fixture(scope="session")
def scale_fixtures(tmp_path_factory: pytest.TempPathFactory) -> ScaleFixtures:
    return ScaleFixtures(tmp_path_factory.mktemp("scale-fixtures"))


# --- measured plans --------------------------------------------------------


def _describe_report(report: Any) -> dict[str, Any]:
    return {
        "findings": len(report.findings),
        "codes": sorted(finding.code.value for finding in report.findings),
        "messages": [finding.message for finding in report.findings],
    }


def _describe_workspace(loaded: Any) -> dict[str, Any]:
    member_ids = list(loaded.members)
    return {
        "members": len(member_ids),
        "claims": len(loaded.document.claims),
        "errors": sorted(
            member_id
            for member_id, item in loaded.members.items()
            if item.error is not None
        ),
        "run_ids": {
            member_id: (
                item.manifest.runs[0].id
                if item.manifest is not None and item.manifest.runs
                else None
            )
            for member_id, item in loaded.members.items()
        },
    }


def _prepare_v1_check(spec: dict[str, Any]) -> Plan:
    loaded = load_manifest(Path(spec["root"]))

    def describe(report: Any) -> dict[str, Any]:
        facts = _describe_report(report)
        facts["results"] = len(loaded.manifest.results)
        return facts

    return Plan(lambda: run_checks(loaded), describe)


def _prepare_v1_adapter(spec: dict[str, Any]) -> Plan:
    root = Path(spec["root"])

    def operation() -> Any:
        adapter = TensorboardAdapter()
        discovery = adapter.discover(root)
        return adapter.extract(
            root, discovery, project_id="p", project_name="P"
        )

    def describe(manifest: Any) -> dict[str, Any]:
        return {
            "results": len(manifest.results),
            "artifacts": len(manifest.artifacts),
            "schema": manifest.schema_version,
        }

    return Plan(operation, describe)


def _prepare_v2_tb_refuse(spec: dict[str, Any]) -> Plan:
    loaded = load_manifest(Path(spec["root"]))
    root = Path(spec["root"])

    def describe(report: Any) -> dict[str, Any]:
        facts = _describe_report(report)
        facts["results"] = len(loaded.manifest.results)
        return facts

    def post_check() -> dict[str, Any]:
        artifact = loaded.manifest.artifacts[0]
        parts, parts_state = check_files._targeted_parts(root, artifact.path)
        read = check_files._read_snapshot_parts(
            root,
            parts,
            cap=check_files.TENSORBOARD_MAX_FILE_BYTES,
            tensorboard_raised=True,
        )
        oracle = hashlib.sha256()
        with (root / artifact.path).open("rb") as handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                oracle.update(chunk)
        snapshot = read.snapshot
        return {
            "state": read.state,
            "parts_state": parts_state,
            "data_is_none": snapshot is not None and snapshot.data is None,
            "size": None if snapshot is None else snapshot.size,
            "reader_digest": None if snapshot is None else snapshot.digest,
            "oracle_digest": oracle.hexdigest(),
        }

    return Plan(lambda: run_checks(loaded), describe, post_check)


def _prepare_csv(spec: dict[str, Any]) -> Plan:
    loaded = load_manifest(Path(spec["root"]))
    return Plan(lambda: run_checks(loaded), _describe_report)


def _prepare_workspace_load(spec: dict[str, Any]) -> Plan:
    root = Path(spec["root"]).resolve()
    return Plan(lambda: load_workspace(root), _describe_workspace)


def _prepare_workspace_members(spec: dict[str, Any]) -> Plan:
    root = Path(spec["root"]).resolve()
    loaded = load_workspace(root)

    def operation() -> Any:
        return run_member_checks(loaded)

    def describe(result: Any) -> dict[str, Any]:
        facts = _describe_workspace(loaded)
        facts["reports"] = len(result["reports"])
        facts["failed"] = sorted(result["failed"])
        facts["findings"] = sum(
            len(findings) for findings in result["findings"].values()
        )
        return facts

    return Plan(operation, describe)


def _prepare_workspace_claims(spec: dict[str, Any]) -> Plan:
    root = Path(spec["root"]).resolve()
    loaded = load_workspace(root)

    def operation() -> Any:
        graph = build_graph(loaded)
        checked = run_member_checks(loaded)
        return claim_states(loaded, graph, checked["findings"], checked["failed"])

    def describe(states: Any) -> dict[str, Any]:
        return {
            "states": len(states),
            "labels": [state.label for state in states],
            "members": len(loaded.members),
        }

    return Plan(operation, describe)


def _prepare_tag_inventory(spec: dict[str, Any]) -> Plan:
    root = Path(spec["root"]).resolve()

    def operation() -> Any:
        return TensorboardAdapter()._tag_inventory(root)

    def describe(inventory: Any) -> dict[str, Any]:
        if inventory.get("status") != "ok":
            return {
                "status": inventory.get("status"),
                "code": inventory.get("code"),
                "rows": None,
                "event_files": None,
            }
        return {
            "status": inventory["status"],
            "event_files": inventory["event_files"],
            "rows": [
                [tag.decode("ascii"), count] for tag, count in inventory["rows"]
            ],
        }

    return Plan(operation, describe)


def _discover_index(root: Path, members: list[Any]) -> _PathIndex | None:
    index = _PathIndex()
    for order, item in enumerate(members):
        resolved = root if item.path == "." else root / item.path
        if not index.insert(resolved.resolve(), item.path, order):
            return None
    return index


def _discover_facts(root: Path) -> dict[str, Any]:
    """The exact P, n and predicted peak, recomputed off the measured window."""
    result = discover(root)
    index = _discover_index(root, result.members)
    if index is None:
        return {"P": 0, "predicted_mb": None, "f0_mb": PROCESS_FLOOR_MB,
                "refused": "construction"}
    earlier = discover_earlier_errors(result.errors, result.members)
    preflight = _preflight(index, result.members, earlier, str(result.root))
    return {
        "P": preflight.p,
        "n": preflight.n,
        "c": preflight.c,
        "predicted_mb": preflight.predicted_mb,
        "predicted_ref_mb": preflight.predicted_ref_mb,
        "earlier_errors": len(earlier),
        "f0_mb": PROCESS_FLOOR_MB,
    }


def _prepare_discover(spec: dict[str, Any]) -> Plan:
    root = Path(spec["root"]).resolve()
    flow = spec.get("discover_flow", "json")
    capture = bool(spec.get("capture", False))
    facts = _discover_facts(root)
    if flow == "init":
        arguments = ["init", str(root)]
    elif flow == "text":
        arguments = ["discover", str(root)]
    else:
        arguments = ["discover", "--json", str(root)]

    output_path: Path | None = None
    if capture:
        # Capture to a file, not a StringIO: the refused P=65 payload is more
        # than 100 MiB of JSON, and holding it in memory inside the measured
        # window would inflate the peak the row is meant to check.
        fd, name = tempfile.mkstemp(
            prefix=f"discover-{root.name}-{flow}-", suffix=".out", dir=root.parent
        )
        os.close(fd)
        output_path = Path(name)

    def operation() -> Any:
        from runevidence.rungraph_cli import main

        saved = sys.stdout
        if capture:
            sink = open(output_path, "w", encoding="utf-8")
        else:
            sink = open(os.devnull, "w", encoding="utf-8")
        sys.stdout = sink
        try:
            code = main(arguments)
        finally:
            sys.stdout = saved
            sink.close()
        if capture:
            return code, output_path
        return code

    def describe(result: Any) -> dict[str, Any]:
        if capture:
            code, path = result
            captured = dict(facts)
            captured["output_bytes"] = path.stat().st_size
            output = path.read_text(encoding="utf-8")
            payload = json.loads(output)
            if isinstance(payload, dict):
                if "errors" in payload:
                    captured["errors"] = payload["errors"]
                    captured["error_count"] = len(payload["errors"])
                if isinstance(payload.get("error"), dict):
                    captured["message"] = payload["error"].get("message")
            path.unlink(missing_ok=True)
            return {**captured, "exit_code": code, "flow": flow}
        return {**facts, "exit_code": result, "flow": flow}

    return Plan(operation, describe)


def _prepare_discover_reference(spec: dict[str, Any]) -> Plan:
    """The uncapped reference emitter for one refused discover shape."""
    root = Path(spec["root"]).resolve()
    result = discover(root)
    index = _discover_index(root, result.members)
    if index is None:
        raise AssertionError("the reference shape was construction-refused")
    earlier = discover_earlier_errors(result.errors, result.members)
    preflight = _preflight(index, result.members, earlier, str(result.root))
    facts = {
        "P": preflight.p,
        "n": preflight.n,
        "c": preflight.c,
        "predicted_mb": preflight.predicted_mb,
        "f0_mb": PROCESS_FLOOR_MB,
    }

    def operation() -> None:
        errors = list(earlier)
        errors.extend(_nested_messages(index))
        payload = {
            "format": "rungraph-discover",
            "version": "0.1",
            "root": str(result.root),
            "members": [
                {
                    "path": item.path,
                    "id": item.id,
                    "stable": item.stable,
                    "loads": item.loads,
                    "schema_version": item.schema_version,
                    "duplicate": item.duplicate,
                    "error": item.error,
                    "check": None,
                }
                for item in result.members
            ],
            "errors": errors,
            "exit_code": 2,
        }
        text = json.dumps(payload, indent=2, sort_keys=False)
        with open(os.devnull, "w", encoding="utf-8") as sink:
            sink.write(text)

    return Plan(operation, lambda _result: dict(facts))


def _prepare_contract_sleep(spec: dict[str, Any]) -> Plan:
    time.sleep(float(spec.get("prepare_seconds", 0.0)))

    def operation() -> dict[str, Any]:
        time.sleep(float(spec.get("operation_seconds", 0.0)))
        return {"slept": True}

    return Plan(operation, lambda result: dict(result))


# --- fingerprint 0.2 vectors -------------------------------------------------


def _fingerprint_document(count: int, *, change_index: int | None = None) -> dict[str, Any]:
    results = [
        {
            "id": f"r{index}",
            "run_id": "run",
            "name": f"metric{index}",
            "value": 0.5 if index != change_index else 0.75,
        }
        for index in range(count)
    ]
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "run"}],
        "results": results,
    }


def _write_fingerprint_manifest(folder: Path, count: int, *,
                                change_index: int | None = None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    document = _fingerprint_document(count, change_index=change_index)
    (folder / "runevidence.json").write_text(
        json.dumps(document, separators=(",", ":")), encoding="utf-8"
    )


def _prepare_fingerprint(spec: dict[str, Any]) -> Plan:
    from runevidence.run_fingerprint import manifest_fingerprint

    root = Path(spec["root"])
    count = int(spec["results"])
    _write_fingerprint_manifest(root, count)
    loaded = load_manifest(root)
    source_size = len(loaded.source_bytes)

    def operation() -> dict[str, Any]:
        return manifest_fingerprint(
            loaded.manifest, manifest_path=str(loaded.path), source_size=source_size
        )

    def describe(result: dict[str, Any]) -> dict[str, Any]:
        fingerprint = result["fingerprint"]
        return {
            "digest": fingerprint["digest"],
            "objects": fingerprint["objects"],
            "relationships": fingerprint["relationships"],
            "semantic_format": fingerprint["semantic_format"],
            "source_bytes": source_size,
        }

    return Plan(operation, describe)


def _prepare_fingerprint_compare(spec: dict[str, Any]) -> Plan:
    from runevidence.run_fingerprint import manifest_fingerprint

    root = Path(spec["root"])
    count = int(spec["results"])
    _write_fingerprint_manifest(root, count)
    loaded = load_manifest(root)
    source_size = len(loaded.source_bytes)

    def operation() -> tuple[dict[str, Any], dict[str, Any]]:
        before = manifest_fingerprint(
            loaded.manifest, manifest_path=str(loaded.path), source_size=source_size
        )
        after = manifest_fingerprint(
            loaded.manifest, manifest_path=str(loaded.path), source_size=source_size
        )
        return before, after

    def describe(result: tuple[dict[str, Any], dict[str, Any]]) -> dict[str, Any]:
        before, after = result
        return {
            "before_digest": before["fingerprint"]["digest"],
            "after_digest": after["fingerprint"]["digest"],
            "matched": before["fingerprint"]["digest"] == after["fingerprint"]["digest"],
            "objects": before["fingerprint"]["objects"],
            "source_bytes": source_size,
        }

    return Plan(operation, describe)


def _prepare_fingerprint_depth(spec: dict[str, Any]) -> Plan:
    from runevidence.run_fingerprint import manifest_fingerprint

    root = Path(spec["root"])
    root.mkdir(parents=True, exist_ok=True)
    value: Any = "leaf"
    for _ in range(int(spec.get("depth", 480))):
        value = {"k": value}
    document = {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "run", "conditions": {"environment": value}}],
    }
    raw = json.dumps(document, separators=(",", ":")).encode("utf-8")
    path = root / "runevidence.json"
    path.write_bytes(raw)
    loaded = load_manifest(root)

    def operation() -> dict[str, Any]:
        return manifest_fingerprint(
            loaded.manifest, manifest_path=str(loaded.path),
            source_size=len(loaded.source_bytes),
        )

    return Plan(operation, lambda result: {
        "digest": result["fingerprint"]["digest"],
        "objects": result["fingerprint"]["objects"],
        "source_bytes": len(loaded.source_bytes),
    })


def _prepare_explain(spec: dict[str, Any]) -> Plan:
    from runevidence.run_fingerprint_explain import explain_manifest_difference

    root = Path(spec["root"])
    count = int(spec["results"])
    before_root = root / "before"
    after_root = root / "after"
    _write_fingerprint_manifest(before_root, count, change_index=count // 2)
    _write_fingerprint_manifest(after_root, count, change_index=count // 2 + 1)
    before = load_manifest(before_root)
    after = load_manifest(after_root)
    before_size = len(before.source_bytes)
    after_size = len(after.source_bytes)

    def operation() -> dict[str, Any]:
        return explain_manifest_difference(
            before.manifest, after.manifest,
            before_source_size=before_size, after_source_size=after_size,
        )

    def describe(report: dict[str, Any]) -> dict[str, Any]:
        return {
            "semantic_format": report.get("semantic_format"),
            "object_changes": report["summary"]["object_changes"],
            "relationship_changes": report["summary"]["relationship_changes"],
            "source_bytes": before_size + after_size,
        }

    return Plan(operation, describe)


def _prepare_declared_discover(spec: dict[str, Any]) -> Plan:
    """A no-op prepare: the parent already built the whole fixture.

    Nothing is loaded, discovered or written before the reset. The measured
    operation is the first and only load in the child.
    """
    root = Path(spec["root"]).resolve()
    flow = spec.get("flow", "json")
    # Only the JSON flow is a document the describe step can read. A text row
    # would make the describe step json.loads plain text, so refuse it at
    # prepare time instead of crashing after the measured run.
    if flow != "json":
        raise ValueError(
            "declared_discover scale rows support flow='json' only, "
            f"not {flow!r}"
        )
    arguments = ["discover", "--json", str(root)]
    before = root.parent
    fd, name = tempfile.mkstemp(
        prefix=f"declared-{root.name}-{flow}-", suffix=".out", dir=before
    )
    os.close(fd)
    output_path = Path(name)

    def operation() -> int:
        from runevidence.rungraph_cli import main

        saved = sys.stdout
        sink = open(output_path, "w", encoding="utf-8")
        sys.stdout = sink
        try:
            code = main(arguments)
        finally:
            sys.stdout = saved
            sink.close()
        return code

    def describe(code: int) -> dict[str, Any]:
        output_bytes = output_path.stat().st_size
        members = None
        if output_bytes:
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("members"), list):
                members = len(payload["members"])
        output_path.unlink(missing_ok=True)
        return {
            "exit_code": code,
            "flow": flow,
            "members": members,
            "output_bytes": output_bytes,
            "source_root": imported_package_file(),
        }

    return Plan(operation, describe)


def _prepare_declared_db(spec: dict[str, Any]) -> Plan:
    """One db-check or db-export row with a DB-specific counter set.

    The child does not prepare anything: the parent already built the fixture
    and, for db-check, the cache. The measured operation is the route's own
    ``main`` call with stdout sent to a temporary sink.
    """
    from runevidence import manifest as manifest_module
    from runevidence import workspace as workspace_module

    root = Path(spec["root"]).resolve()
    route = spec.get("route")
    if route == "db-check":
        arguments = [
            "db-check",
            str(root),
            "--db",
            str(Path(spec["db"])),
            "--json",
        ]
    elif route == "db-export":
        arguments = [
            "db-export",
            str(root),
            "--output",
            str(Path(spec["output"])),
        ]
    else:
        raise ValueError(f"declared_db route must be db-check or db-export, not {route!r}")

    counters = {"read_member_manifest": 0, "parse_manifest_source": 0}
    real_read = workspace_module.read_member_manifest
    real_parse = manifest_module.parse_manifest_source

    def read_member_manifest(*args, **kwargs):
        counters["read_member_manifest"] += 1
        return real_read(*args, **kwargs)

    def parse_manifest_source(*args, **kwargs):
        counters["parse_manifest_source"] += 1
        return real_parse(*args, **kwargs)

    workspace_module.read_member_manifest = read_member_manifest
    manifest_module.parse_manifest_source = parse_manifest_source

    fd, name = tempfile.mkstemp(
        prefix=f"declared-db-{root.name}-{route}-", suffix=".out", dir=root.parent
    )
    os.close(fd)
    output_path = Path(name)

    def operation() -> int:
        from runevidence.rungraph_cli import main

        saved = sys.stdout
        sink = open(output_path, "w", encoding="utf-8")
        sys.stdout = sink
        try:
            code = main(arguments)
        finally:
            sys.stdout = saved
            sink.close()
        return code

    def describe(code: int) -> dict[str, Any]:
        output_bytes = output_path.stat().st_size
        output_path.unlink(missing_ok=True)
        if route == "db-export":
            Path(spec["output"]).unlink(missing_ok=True)
        facts = {
            "route": route,
            "exit_code": code,
            "read_member_manifest": counters["read_member_manifest"],
            "parse_manifest_source": counters["parse_manifest_source"],
            "output_bytes": output_bytes,
            "source_root": imported_package_file(),
        }
        if spec.get("cache_sha256"):
            facts["cache_sha256"] = spec["cache_sha256"]
        return facts

    return Plan(operation, describe)


def _prepare_row_route(spec: dict[str, Any]) -> Plan:
    """One row-route scale row with read, parse and pair-load counters."""
    from runevidence import manifest as manifest_module
    from runevidence import workspace as workspace_module

    root = Path(spec["root"]).resolve()
    route = spec["route"]
    metric = spec.get("metric", "loss")
    if route == "stats":
        arguments = ["stats", str(root), "--json"]
    elif route == "matrix":
        arguments = ["matrix", str(root), "--json"]
    elif route == "compare":
        arguments = ["compare", str(root), "--metric", metric, "--json"]
    elif route == "leaderboard":
        arguments = [
            "leaderboard",
            str(root),
            "--metric",
            metric,
            "--direction",
            "max",
            "--json",
        ]
    elif route == "runs":
        arguments = ["runs", str(root), "--json"]
    elif route == "runs-summaries":
        arguments = ["runs", str(root), "--summaries", "--json"]
    elif route == "runs-metadata":
        arguments = ["runs", str(root), "--metadata", "--json"]
    else:
        raise ValueError(f"row-route route must be known, not {route!r}")

    counters = {"read_member_manifest": 0, "parse_manifest_source": 0, "load_manifest": 0}
    real_read = workspace_module.read_member_manifest
    real_parse = manifest_module.parse_manifest_source
    real_load = manifest_module.load_manifest

    def read_member_manifest(*args, **kwargs):
        counters["read_member_manifest"] += 1
        return real_read(*args, **kwargs)

    def parse_manifest_source(*args, **kwargs):
        counters["parse_manifest_source"] += 1
        return real_parse(*args, **kwargs)

    def load_manifest(*args, **kwargs):
        counters["load_manifest"] += 1
        return real_load(*args, **kwargs)

    workspace_module.read_member_manifest = read_member_manifest
    manifest_module.parse_manifest_source = parse_manifest_source
    manifest_module.load_manifest = load_manifest

    fd, name = tempfile.mkstemp(
        prefix=f"row-route-{root.name}-{route}-", suffix=".out", dir=root.parent
    )
    os.close(fd)
    output_path = Path(name)

    def operation() -> int:
        from runevidence.rungraph_cli import main

        saved = sys.stdout
        sink = open(output_path, "w", encoding="utf-8")
        sys.stdout = sink
        try:
            code = main(arguments)
        finally:
            sys.stdout = saved
            sink.close()
        return code

    def describe(code: int) -> dict[str, Any]:
        output_bytes = output_path.stat().st_size
        output_path.unlink(missing_ok=True)
        return {
            **counters,
            "route": route,
            "exit_code": code,
            "output_bytes": output_bytes,
            "members": spec.get("members"),
            "source_root": imported_package_file(),
        }

    return Plan(operation, describe)


def _prepare_declared_probe(spec: dict[str, Any]) -> Plan:
    """One boundary sample inside the row's own load, after its own reset.

    This does not use the delivered ``mode == "probe"`` branch, which runs
    before the reset and inside the preparation timer.
    """
    from runevidence import workspace as workspace_module

    root = Path(spec["root"]).resolve()
    stage = spec["stage"]
    state: dict[str, Any] = {"sample_kb": None}
    counters = {
        "read_member_manifest": 0,
        "load_manifest": 0,
        "resolve_members": 0,
    }
    fd, name = tempfile.mkstemp(
        prefix=f"declared-probe-{root.name}-{stage}-", suffix=".out", dir=root.parent
    )
    os.close(fd)
    output_path = Path(name)
    real_read = workspace_module.read_member_manifest
    real_load = workspace_module.load_manifest
    real_resolve = workspace_module._resolve_members

    def read_member_manifest(*args, **kwargs):
        counters["read_member_manifest"] += 1
        return real_read(*args, **kwargs)

    def load_manifest(*args, **kwargs):
        counters["load_manifest"] += 1
        return real_load(*args, **kwargs)

    def resolve_members(*args, **kwargs):
        counters["resolve_members"] += 1
        loaded = real_resolve(*args, **kwargs)
        if stage == "resolve" and state["sample_kb"] is None:
            state["sample_kb"] = scale_harness.read_vm()[1]
        return loaded

    workspace_module.read_member_manifest = read_member_manifest
    workspace_module.load_manifest = load_manifest
    workspace_module._resolve_members = resolve_members
    if stage == "scan":
        real_scan = workspace_module._iter_manifest_folders

        def iter_manifest_folders(*args, **kwargs):
            if state["sample_kb"] is None:
                state["sample_kb"] = scale_harness.read_vm()[1]
            return real_scan(*args, **kwargs)

        workspace_module._iter_manifest_folders = iter_manifest_folders
    elif stage != "resolve":
        raise ValueError(f"unknown declared probe stage {stage!r}")

    def operation() -> int:
        from runevidence.rungraph_cli import main

        saved = sys.stdout
        sink = open(output_path, "w", encoding="utf-8")
        sys.stdout = sink
        try:
            code = main(["discover", "--json", str(root)])
        finally:
            sys.stdout = saved
            sink.close()
        return code

    def describe(code: int) -> dict[str, Any]:
        if state["sample_kb"] is None:
            raise AssertionError("the named probe took no sample")
        output_bytes = output_path.stat().st_size
        output_path.unlink(missing_ok=True)
        return {
            **counters,
            "sample_kb": state["sample_kb"],
            "output_bytes": output_bytes,
            "stage": stage,
            "exit_code": code,
            "source_root": imported_package_file(),
        }

    return Plan(operation, describe)


def _prepare_full_set(spec: dict[str, Any]) -> Plan:
    """One full-set row with the eight phase seams and seven marginal arms.

    The split is record-only: diagnosis, never an admission test. The seams are
    test-side wrappers; no seam, flag or variable ships in ``src``.
    """
    import tracemalloc

    from runevidence import _workspace_index as index_module
    from runevidence import manifest as manifest_module
    from runevidence import rungraph_cli as cli_module
    from runevidence import workspace as workspace_module
    from runevidence import workspace_consumers as consumers_module
    from runevidence import workspace_graph as graph_module
    from runevidence.workspace import LoadedWorkspace

    root = Path(spec["root"]).resolve()
    route = spec["route"]
    members = spec.get("members")
    arms = list(spec.get("arms") or ["full"])
    trace = bool(spec.get("trace", True))
    baseline_root = None
    if route == "report-baseline":
        baseline_root = (root / spec["baseline"]).resolve()
    counters = {
        "read_member_manifest": 0,
        "parse_manifest_source": 0,
        "document_reads": 0,
        "projection_calls": 0,
        "target_reads": 0,
        "target_parses": 0,
        "baseline_reads": 0,
        "baseline_parses": 0,
    }
    real_read = workspace_module.read_member_manifest
    real_parse = manifest_module.parse_manifest_source
    real_document = getattr(workspace_module, "_read_document", None)
    real_projection = getattr(consumers_module, "_projection", None)

    def on_baseline(value) -> bool:
        """Classify a read root or manifest path against the baseline root."""
        if baseline_root is None:
            return False
        try:
            path = Path(value).resolve()
        except (TypeError, OSError, ValueError):
            return False
        return path == baseline_root or path.is_relative_to(baseline_root)

    def read_member_manifest(*args, **kwargs):
        counters["read_member_manifest"] += 1
        if on_baseline(args[0] if args else kwargs.get("root")):
            counters["baseline_reads"] += 1
        else:
            counters["target_reads"] += 1
        return real_read(*args, **kwargs)

    def parse_manifest_source(*args, **kwargs):
        counters["parse_manifest_source"] += 1
        if on_baseline(args[0] if args else kwargs.get("path")):
            counters["baseline_parses"] += 1
        else:
            counters["target_parses"] += 1
        return real_parse(*args, **kwargs)

    def read_document(*args, **kwargs):
        counters["document_reads"] += 1
        return real_document(*args, **kwargs)

    def projection(manifest):
        counters["projection_calls"] += 1
        return real_projection(manifest)

    workspace_module.read_member_manifest = read_member_manifest
    manifest_module.parse_manifest_source = parse_manifest_source
    # The check pass imports the read by name at module scope, so the phase
    # counters must rebind that binding too, as the differential bootstrap does.
    graph_module.read_member_manifest = read_member_manifest
    if real_document is not None:
        workspace_module._read_document = read_document
    if real_projection is not None:
        consumers_module._projection = projection

    run_root = root
    if route == "author":
        # The author route writes the document; measure a private copy so the
        # shared session fixture is never mutated.
        run_root = root.parent / f"full-set-author-{root.name}"
        if run_root.exists():
            shutil.rmtree(run_root)
        shutil.copytree(root, run_root)

    payload_path = None
    expected_sha = None
    if route == "author":
        expected_sha = hashlib.sha256(
            (run_root / WORKSPACE_FILENAME).read_bytes()
        ).hexdigest()
        payload_path = run_root / "patch.json"
        payload_path.write_text(
            json.dumps(
                {
                    "format": "rungraph-patch",
                    "version": "0.1",
                    "expected_sha256": expected_sha,
                    "operations": [
                        {
                            "op": "add-claim",
                            "claim": {"id": "c-measured", "claim": "measured claim"},
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

    if route == "validate":
        arguments = ["validate", str(run_root), "--json"]
    elif route == "report":
        arguments = ["report", str(run_root), "--json"]
    elif route == "report-baseline":
        arguments = [
            "report",
            str(run_root),
            "--json",
            "--baseline",
            str(run_root / spec["baseline"]),
        ]
    elif route == "impact":
        arguments = [
            "impact",
            str(run_root),
            "--from",
            spec.get("source", "result:m00000#result-0"),
        ]
    elif route == "graph":
        arguments = ["graph", str(run_root)]
    elif route == "graph-detail":
        arguments = ["graph", str(run_root), "--detail"]
    elif route == "author":
        arguments = [
            "patch",
            str(run_root),
            "--file",
            str(payload_path),
            "--expected-sha256",
            str(expected_sha),
        ]
    else:
        raise ValueError(f"full-set route must be known, not {route!r}")

    fd, name = tempfile.mkstemp(
        prefix=f"full-set-{root.name}-{route}-", suffix=".out", dir=root.parent
    )
    os.close(fd)
    output_path = Path(name)

    stage_marks: list[dict[str, Any]] = []
    tracing = {"on": False}

    def mark(stage: str) -> None:
        if tracing["on"]:
            current, peak = tracemalloc.get_traced_memory()
        else:
            current, peak = 0, 0
        stage_marks.append(
            {
                "stage": stage,
                "trace_current": current,
                "trace_peak": peak,
                "vm_hwm_kb": scale_harness.read_vm()[1],
            }
        )
        # RFC 7.1: each seam records the peak since the previous seam.
        if tracing["on"]:
            tracemalloc.reset_peak()

    def wrap(module, name: str, stage: str, *, always: bool = False) -> None:
        original = getattr(module, name)

        if always:

            def wrapped(*args, **kwargs):
                try:
                    return original(*args, **kwargs)
                finally:
                    mark(stage)

        else:

            def wrapped(*args, **kwargs):
                value = original(*args, **kwargs)
                mark(stage)
                return value

        setattr(module, name, wrapped)

    # ``_author`` calls its own imported binding, and a refusal raises inside
    # the core, so this seam is marked in a finally for both cases.
    wrap(workspace_module, "_load_workspace_core", "core", always=True)
    wrap(cli_module, "_load_workspace_core", "core", always=True)
    wrap(index_module, "_index_members", "stream")
    for attribute, stage in (
        ("_build_graph_core", "graph"),
        ("_run_member_checks_core", "check"),
        ("_claim_states_core", "state"),
        # The delivered residual path calls the public adapters, not the cores.
        ("build_graph", "graph"),
        ("run_member_checks", "check"),
        ("claim_states", "state"),
    ):
        wrap(cli_module, attribute, stage)
    # The indexed routes call the CLI's imported ``_report_data_core``; the
    # residual ``report --baseline`` path reaches it through the consumers
    # module's ``report_data`` adapter.
    wrap(cli_module, "_report_data_core", "projection")
    wrap(consumers_module, "_report_data_core", "projection")
    # The streamed detail route calls the private body in the consumers module;
    # it emits every member and claim row before it returns the graph.
    wrap(consumers_module, "_graph_detail_body", "graph")

    import builtins

    emission = {"started": False}

    def note_emission() -> None:
        if not emission["started"]:
            emission["started"] = True
            mark("before_emit")

    real_print_json = cli_module._print_json

    def print_json(data):
        note_emission()
        return real_print_json(data)

    cli_module._print_json = print_json
    real_print = builtins.print

    def printing(*args, **kwargs):
        note_emission()
        return real_print(*args, **kwargs)

    builtins.print = printing

    def arm_operation() -> int:
        _root, path, document, member_map = workspace_module._load_workspace_core(
            run_root
        )
        loaded = LoadedWorkspace(
            root=_root, path=path, document=document, members=member_map
        )
        indexes = None
        if "stream" in arms:
            indexes = index_module._index_members(loaded.root, loaded.members)
        graph = None
        if "graph" in arms:
            graph = cli_module._build_graph_core(loaded.document, indexes)
        checks = None
        if "check" in arms:
            checks = cli_module._run_member_checks_core(loaded.root, indexes)
        states = None
        if "state" in arms:
            states = cli_module._claim_states_core(
                loaded.document,
                indexes,
                graph,
                checks["findings"],
                checks.get("failed", frozenset()),
            )
        if "projection" in arms:
            cli_module._report_data_core(
                loaded.document, indexes, graph, states, checks
            )
        return 0

    def operation() -> int:
        from runevidence.rungraph_cli import main

        saved = sys.stdout
        sink = open(output_path, "w", encoding="utf-8")

        class _Sink:
            """The route's text layer; the first write is the before_emit seam."""

            def __init__(self, handle) -> None:
                self._handle = handle

            def write(self, text):
                note_emission()
                return self._handle.write(text)

            def flush(self):
                return self._handle.flush()

            def __getattr__(self, name):
                return getattr(self._handle, name)

        sys.stdout = _Sink(sink)
        if trace:
            tracemalloc.start()
            tracing["on"] = True
        try:
            if arms == ["full"]:
                code = main(arguments)
                mark("after_emit")
            else:
                code = arm_operation()
        finally:
            tracing["on"] = False
            if trace:
                tracemalloc.stop()
            sys.stdout = saved
            sink.close()
        return code

    def describe(code: int) -> dict[str, Any]:
        output_bytes = output_path.stat().st_size
        output_sha256 = hashlib.sha256(output_path.read_bytes()).hexdigest()
        output_path.unlink(missing_ok=True)
        if route == "author" and run_root != root:
            shutil.rmtree(run_root, ignore_errors=True)
        return {
            **counters,
            "route": route,
            "members": members,
            "arms": arms,
            "exit_code": code,
            "output_bytes": output_bytes,
            "output_sha256": output_sha256,
            "stages": stage_marks,
            "source_root": imported_package_file(),
        }

    return Plan(operation, describe)


def _prepare_full_set_base(spec: dict[str, Any]) -> Plan:
    """One full-set base row on the delivered ``c699c12`` CLI.

    The base predates ``_workspace_index``, the shared cores and the phase
    seams, so this vector imports only ``rungraph_cli``, ``workspace`` and
    ``manifest``. It wraps the two delivered counter points, runs exactly one
    delivered route and records raw stdout, stderr and (for ``author``) the
    written document so a head parity child can be compared byte for byte.

    ``spec["source_root"]`` is checked against the package that actually
    imported, in addition to the delivered ``wrong-source-root`` guard. The
    parent asserts ``spec["expected_base_head"]`` before writing the spec.
    """
    import tracemalloc

    from runevidence import manifest as manifest_module
    from runevidence import rungraph_cli as cli_module
    from runevidence import workspace as workspace_module

    root = Path(spec["root"]).resolve()
    route = spec["route"]
    members = spec.get("members")
    trace = bool(spec.get("trace", True))
    declared_source = spec.get("source_root")
    expected_base_head = spec.get("expected_base_head")

    requested = Path(declared_source).resolve() if declared_source else None
    imported = Path(imported_package_file()).resolve()
    if requested is not None and not imported.is_relative_to(requested / "src"):
        raise RuntimeError(
            f"imported package {imported} is not under the declared source "
            f"root {requested / 'src'}"
        )

    counters = {
        "read_member_manifest": 0,
        "parse_manifest_source": 0,
    }
    real_read = workspace_module.read_member_manifest
    real_parse = manifest_module.parse_manifest_source

    def read_member_manifest(*args, **kwargs):
        counters["read_member_manifest"] += 1
        return real_read(*args, **kwargs)

    def parse_manifest_source(*args, **kwargs):
        counters["parse_manifest_source"] += 1
        return real_parse(*args, **kwargs)

    workspace_module.read_member_manifest = read_member_manifest
    manifest_module.parse_manifest_source = parse_manifest_source
    # Route modules that bound either name at import time (``workspace_graph``
    # binds ``read_member_manifest``) must see the wrapper too. This touches
    # only already-imported modules; it never imports a head-only module.
    for name, module in list(sys.modules.items()):
        if not name.startswith("runevidence"):
            continue
        if getattr(module, "read_member_manifest", None) is real_read:
            module.read_member_manifest = read_member_manifest
        if getattr(module, "parse_manifest_source", None) is real_parse:
            module.parse_manifest_source = parse_manifest_source

    run_root = root
    if route == "author":
        # ``patch`` writes the document; measure a private copy so the shared
        # fixture is never mutated. Base and head parity children use distinct
        # sibling copies made from the same bytes.
        suffix = spec.get("copy_suffix", "base")
        run_root = root.parent / f"full-set-{suffix}-author-{root.name}"
        if run_root.exists():
            shutil.rmtree(run_root)
        shutil.copytree(root, run_root)

    payload_path = None
    expected_sha = None
    if route == "author":
        expected_sha = hashlib.sha256(
            (run_root / WORKSPACE_FILENAME).read_bytes()
        ).hexdigest()
        payload_path = run_root / "patch.json"
        payload_path.write_text(
            json.dumps(
                {
                    "format": "rungraph-patch",
                    "version": "0.1",
                    "expected_sha256": expected_sha,
                    "operations": [
                        {
                            "op": "add-claim",
                            "claim": {"id": "c-measured", "claim": "measured claim"},
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

    if route == "validate":
        arguments = ["validate", str(run_root), "--json"]
    elif route == "report":
        arguments = ["report", str(run_root), "--json"]
    elif route == "impact":
        arguments = [
            "impact",
            str(run_root),
            "--from",
            spec.get("source", "result:m00000#result-0"),
        ]
    elif route == "graph":
        arguments = ["graph", str(run_root)]
    elif route == "author":
        arguments = [
            "patch",
            str(run_root),
            "--file",
            str(payload_path),
            "--expected-sha256",
            str(expected_sha),
        ]
    else:
        raise ValueError(f"full-set base route must be known, not {route!r}")

    out_fd, out_name = tempfile.mkstemp(
        prefix=f"full-set-base-{root.name}-{route}-", suffix=".out", dir=root.parent
    )
    os.close(out_fd)
    err_fd, err_name = tempfile.mkstemp(
        prefix=f"full-set-base-{root.name}-{route}-", suffix=".err", dir=root.parent
    )
    os.close(err_fd)
    stdout_path = Path(out_name)
    stderr_path = Path(err_name)

    def operation() -> int:
        from runevidence.rungraph_cli import main

        saved_out, saved_err = sys.stdout, sys.stderr
        out_sink = open(stdout_path, "w", encoding="utf-8")
        err_sink = open(stderr_path, "w", encoding="utf-8")
        sys.stdout = out_sink
        sys.stderr = err_sink
        if trace:
            tracemalloc.start()
        try:
            return main(arguments)
        finally:
            if trace:
                tracemalloc.stop()
            sys.stdout = saved_out
            sys.stderr = saved_err
            out_sink.close()
            err_sink.close()

    def describe(code: int) -> dict[str, Any]:
        stdout_bytes = stdout_path.read_bytes()
        stderr_bytes = stderr_path.read_bytes()
        stdout_path.unlink(missing_ok=True)
        stderr_path.unlink(missing_ok=True)
        document_sha256 = None
        document_bytes = None
        if route == "author":
            document = (run_root / WORKSPACE_FILENAME).read_bytes()
            document_sha256 = hashlib.sha256(document).hexdigest()
            document_bytes = len(document)
            shutil.rmtree(run_root, ignore_errors=True)
        return {
            **counters,
            "route": route,
            "members": members,
            "exit_code": code,
            "output_bytes": len(stdout_bytes),
            "stdout_bytes": len(stdout_bytes),
            "stderr_bytes": len(stderr_bytes),
            "stdout_sha256": hashlib.sha256(stdout_bytes).hexdigest(),
            "stderr_sha256": hashlib.sha256(stderr_bytes).hexdigest(),
            "document_sha256": document_sha256,
            "document_bytes": document_bytes,
            # ``c699c12`` reads the workspace document inline; it has no
            # ``_read_document`` seam, so this is absent, never a fake zero.
            "document_reads": None,
            "source_root": str(imported),
            "declared_source_root": str(requested) if requested else "",
            "expected_base_head": expected_base_head,
        }

    return Plan(operation, describe)


_PREPARE: dict[str, Callable[[dict[str, Any]], Plan]] = {
    "v1_check": _prepare_v1_check,
    "v1_adapter": _prepare_v1_adapter,
    "v2_tb_accept": _prepare_csv,
    "v2_tb_refuse": _prepare_v2_tb_refuse,
    "v2_csv_accept": _prepare_csv,
    "v2_csv_refuse": _prepare_csv,
    "v3_load": _prepare_workspace_load,
    "v3_members": _prepare_workspace_members,
    "v3_doc_load": _prepare_workspace_load,
    "v3_claims": _prepare_workspace_claims,
    "v4_tags": _prepare_tag_inventory,
    "contract_sleep": _prepare_contract_sleep,
    "discover_boundary": _prepare_discover,
    "discover_fan": _prepare_discover,
    "discover_fan_reference": _prepare_discover_reference,
    "fingerprint_500k": _prepare_fingerprint,
    "fingerprint_195k_compare": _prepare_fingerprint_compare,
    "fingerprint_depth_480": _prepare_fingerprint_depth,
    "explain_100k": _prepare_explain,
    "declared_discover": _prepare_declared_discover,
    "declared_probe": _prepare_declared_probe,
    "declared_db": _prepare_declared_db,
    "row_route": _prepare_row_route,
    "full_set": _prepare_full_set,
    "full_set_base": _prepare_full_set_base,
}


def prepare(spec: dict[str, Any]) -> Plan:
    vector = spec["vector"]
    try:
        builder = _PREPARE[vector]
    except KeyError:
        raise ValueError(f"unknown scale vector {vector!r}") from None
    return builder(spec)


# --- probes ----------------------------------------------------------------


def _probe_reset_proof(spec: dict[str, Any]) -> dict[str, Any]:
    import mmap

    import runevidence  # noqa: F401 - project code is imported before the fixture

    size = 64 * 1024 * 1024
    page = 4096
    before_rss, _before_peak = scale_harness.read_vm()
    mapping = mmap.mmap(-1, size)
    try:
        for offset in range(0, size, page):
            mapping[offset] = 1
        touched_rss, _touched_peak = scale_harness.read_vm()
    finally:
        mapping.close()
    stale_rss, stale_peak = scale_harness.read_vm()
    stale_gap_kb = stale_peak - stale_rss
    rss_fall_kb = touched_rss - stale_rss
    scale_harness.reset_peak()
    reset_rss, reset_peak = scale_harness.read_vm()
    reset_gap_kb = abs(reset_peak - reset_rss)
    return {
        "stale_gap_kb": stale_gap_kb,
        "rss_fall_kb": rss_fall_kb,
        "reset_gap_kb": reset_gap_kb,
        "touched_rss_kb": touched_rss,
        "before_rss_kb": before_rss,
        "stale_rss_kb": stale_rss,
    }


def _probe_discover_last_manifest(spec: dict[str, Any]) -> dict[str, Any]:
    """Sample VmRSS before and after the loop-reference release, in process."""
    import weakref

    from runevidence import workspace as workspace_module

    root = Path(spec["root"])
    source_bytes = int(spec["source_bytes"])
    build_discover_last_manifest(root, source_bytes)
    expected_loads = sum(1 for _ in root.rglob("runevidence.json"))
    real_load = workspace_module.load_manifest
    real_lstat = os.lstat
    references: list[Any] = []
    state: dict[str, Any] = {
        "control_rss_kb": None,
        "released_rss_kb": None,
        "last_load_alive": None,
    }

    def tracked(path):
        loaded = real_load(path)
        references.append(weakref.ref(loaded))
        # The loop variable still holds this load, so this is the pre-release
        # resident size at the stop of the member loop.
        rss, _peak = scale_harness.read_vm()
        state["control_rss_kb"] = rss
        return loaded

    def probing_lstat(path, *args, **kwargs):
        if (
            state["released_rss_kb"] is None
            and len(references) >= expected_loads
            and os.fspath(path).endswith("runevidence.json")
        ):
            # The duplicate pass is the first lstat after the member loop, so
            # the loop reference must be gone by now.
            state["last_load_alive"] = references[-1]() is not None
            rss, _peak = scale_harness.read_vm()
            state["released_rss_kb"] = rss
        return real_lstat(path, *args, **kwargs)

    workspace_module.load_manifest = tracked
    os.lstat = probing_lstat
    try:
        result = discover(root)
    finally:
        os.lstat = real_lstat
        workspace_module.load_manifest = real_load
    if state["released_rss_kb"] is None:
        raise AssertionError("the duplicate pass did not sample the release")
    return {
        **state,
        "source_bytes": source_bytes,
        "errors": len(result.errors),
    }


_PROBES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "reset_proof": _probe_reset_proof,
    "discover_last_manifest": _probe_discover_last_manifest,
}


def run_probe(spec: dict[str, Any]) -> dict[str, Any]:
    probe = spec["probe"]
    try:
        builder = _PROBES[probe]
    except KeyError:
        raise ValueError(f"unknown scale probe {probe!r}") from None
    return builder(spec)
