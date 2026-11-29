"""Read-only scalar tag inventory across installed adapters.

The route resolves an installed adapter, asks it for a bounded inventory of
supported scalar tags with their entry counts, validates the returned
envelope, then prints one listing or one fixed refusal. Core derives every
public total from the adapter's rows, so a total can never disagree with what
is printed, and it owns every public text.

Nothing here reads or writes a manifest, takes the writer lock, or opens a file
for writing: the only outputs are stdout and stderr.
"""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path
from typing import Any, TextIO

from .adapters import get_adapter
from .checks.files import MAX_SCAN_DEPTH, MAX_SCAN_DIRECTORIES, MAX_SCAN_FILES
from .tag_filter import MAX_PATTERN_POINTS

#: The success document's fixed identifiers.
FORMAT = "runevidence-adapter-tags-v1"
VERSION = "0.1"

#: The only admitted row kind.
KIND = "scalar"

#: Bounds on one validated envelope (RFC section 6.2).
MAX_ROWS = 10_000
MAX_EVENT_FILES = 1_024
MAX_TAG_BYTES = 4_096
MAX_COUNT = 2_000_000
MAX_TOTAL_COUNT = 2_000_000
MAX_DISTINCT_TAG_BYTES = 16 * 1024 * 1024

EXIT_OK = 0
EXIT_INVALID = 2

EMPTY_TEXT = "no scalar tags were found"

#: The five codes core decides for itself.
CORE_CODES = (
    "INVALID_ARGUMENTS",
    "NOT_A_DIRECTORY",
    "UNKNOWN_ADAPTER",
    "ADAPTER_UNSUPPORTED",
    "INVALID_ADAPTER_RESULT",
)

#: The fifteen codes an adapter may return.
ADAPTER_CODES = (
    "ADAPTER_INCOMPATIBLE",
    "SCAN_LIMIT",
    "PATH_UNREPRESENTABLE",
    "TOO_MANY_EVENT_FILES",
    "EVENT_PATH_LIMIT",
    "NO_FILES",
    "EVENT_PATH_BACKSLASH",
    "FILE_OVER_CAP",
    "EVENT_PROFILE",
    "TAG_UNREPRESENTABLE",
    "TOTAL_READ_OVER_CAP",
    "ENTRY_LIMIT",
    "TAG_BYTE_SCAN_LIMIT",
    "ROW_LIMIT",
    "RETAINED_BYTE_LIMIT",
)

#: The closed set of codes the route can report.
CODES = frozenset(CORE_CODES + ADAPTER_CODES)

#: One fixed sentence per code. Every refusal ends in the same promise.
TEXTS = {
    "INVALID_ARGUMENTS": "the arguments are not valid; nothing was written",
    "NOT_A_DIRECTORY": "the path is not a folder; nothing was written",
    "UNKNOWN_ADAPTER": "the adapter is not installed; nothing was written",
    "ADAPTER_UNSUPPORTED": (
        "the adapter does not support tag inventory; nothing was written"
    ),
    "ADAPTER_INCOMPATIBLE": (
        "the adapter and core versions are incompatible; nothing was written"
    ),
    "SCAN_LIMIT": (
        f"the folder tree exceeds the {MAX_SCAN_DEPTH}-depth, "
        f"{MAX_SCAN_DIRECTORIES}-folder or {MAX_SCAN_FILES}-entry scan limit; "
        "nothing was written"
    ),
    "PATH_UNREPRESENTABLE": "a path is not valid UTF-8; nothing was written",
    "TOO_MANY_EVENT_FILES": (
        "more than 1,024 event files were found; nothing was written"
    ),
    "EVENT_PATH_LIMIT": (
        "the event paths exceed the 16 MiB retained path limit; nothing was written"
    ),
    "NO_FILES": (
        "no files to record: the folder is empty or holds only the manifest; "
        "nothing was written"
    ),
    "EVENT_PATH_BACKSLASH": "an event path contains a backslash; nothing was written",
    "FILE_OVER_CAP": (
        "the event file exceeds the 128 MiB TensorBoard limit; nothing was written"
    ),
    "EVENT_PROFILE": (
        "the event file does not satisfy the strict TensorBoard profile; "
        "nothing was written"
    ),
    "TAG_UNREPRESENTABLE": (
        "a scalar tag cannot be represented in schema 0.5; nothing was written"
    ),
    "TOTAL_READ_OVER_CAP": (
        "the event files exceed the 512 MiB total read limit; nothing was written"
    ),
    "ENTRY_LIMIT": (
        "the scalar scan exceeds the 2,000,000-entry limit; nothing was written"
    ),
    "TAG_BYTE_SCAN_LIMIT": (
        "the scalar scan exceeds the 64 MiB tag-byte limit; nothing was written"
    ),
    "ROW_LIMIT": (
        "the scalar inventory exceeds the 10,000-tag limit; nothing was written"
    ),
    "RETAINED_BYTE_LIMIT": (
        "the scalar inventory exceeds the 16 MiB distinct tag-byte limit; "
        "nothing was written"
    ),
    "INVALID_ADAPTER_RESULT": (
        "the adapter did not return a valid tag inventory; nothing was written"
    ),
}


class _Refused(Exception):
    """One refusal code travelling out of envelope validation."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _is_int(value: object) -> bool:
    """A real integer: ``bool`` is an ``int`` subclass and is not admitted."""

    return isinstance(value, int) and not isinstance(value, bool)


def _refused(code: str) -> dict:
    return {"status": "refused", "code": code}


def text_for(code: str) -> str:
    """The fixed sentence for ``code``; unknown codes are never echoed."""

    return TEXTS.get(code, TEXTS["INVALID_ADAPTER_RESULT"])


def validate_envelope(value: Any) -> tuple[list[tuple[bytes, int]], int]:
    """Validate an adapter envelope and return its rows and event-file count.

    The order is fixed (RFC section 6.2): status, then a refused code, then the
    row count before any row is examined, then ``event_files``, then each row,
    then the distinct tag-byte sum. Every violation raises ``_Refused``.
    """

    if not isinstance(value, dict):
        raise _Refused("INVALID_ADAPTER_RESULT")
    status = value.get("status")
    if not isinstance(status, str) or status not in ("ok", "refused"):
        raise _Refused("INVALID_ADAPTER_RESULT")
    if status == "refused":
        code = value.get("code")
        if not isinstance(code, str) or code not in ADAPTER_CODES:
            raise _Refused("INVALID_ADAPTER_RESULT")
        raise _Refused(code)

    rows = value.get("rows")
    if not isinstance(rows, list):
        raise _Refused("INVALID_ADAPTER_RESULT")
    if len(rows) > MAX_ROWS:
        raise _Refused("INVALID_ADAPTER_RESULT")
    event_files = value.get("event_files")
    if not _is_int(event_files) or not 0 <= event_files <= MAX_EVENT_FILES:
        raise _Refused("INVALID_ADAPTER_RESULT")
    if rows and event_files == 0:
        raise _Refused("INVALID_ADAPTER_RESULT")

    validated: list[tuple[bytes, int]] = []
    seen: set[bytes] = set()
    total_count = 0
    total_bytes = 0
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise _Refused("INVALID_ADAPTER_RESULT")
        tag, count = row
        if not isinstance(tag, bytes) or not 1 <= len(tag) <= MAX_TAG_BYTES:
            raise _Refused("INVALID_ADAPTER_RESULT")
        try:
            tag.decode("utf-8")
        except UnicodeDecodeError:
            raise _Refused("INVALID_ADAPTER_RESULT") from None
        if not _is_int(count) or not 1 <= count <= MAX_COUNT:
            raise _Refused("INVALID_ADAPTER_RESULT")
        total_count += count
        if total_count > MAX_TOTAL_COUNT:
            raise _Refused("INVALID_ADAPTER_RESULT")
        if tag in seen:
            raise _Refused("INVALID_ADAPTER_RESULT")
        seen.add(tag)
        total_bytes += len(tag)
        if total_bytes > MAX_DISTINCT_TAG_BYTES:
            raise _Refused("INVALID_ADAPTER_RESULT")
        validated.append((tag, count))
    return validated, event_files


def pattern_for(tag: str) -> str | None:
    """A literal ``--tags`` pattern for ``tag``, or ``None`` when it cannot exist.

    ``\\``, ``*`` and ``?`` are escaped; every other code point is literal. A
    tag over the pattern budget, or one containing U+0000 that argv cannot
    carry, has no exact literal pattern.
    """

    if len(tag) > MAX_PATTERN_POINTS or "\x00" in tag:
        return None
    escaped = []
    for char in tag:
        if char in "\\*?":
            escaped.append("\\")
        escaped.append(char)
    return "".join(escaped)


def row_document(tag: bytes, count: int) -> dict:
    """One row of the JSON document, derived from one validated row."""

    text = tag.decode("utf-8")
    return {"tag": text, "kind": KIND, "count": count, "pattern": pattern_for(text)}


def inventory(path: object, adapter_name: str) -> dict:
    """Resolve the route and return either validated rows or one refusal.

    The order is fixed: the path, then the adapter, then the adapter's
    optional method, and only then any work inside the adapter. The adapter
    never sees a caller that has not passed all three checks first.
    """

    try:
        root = Path(path)
    except (TypeError, ValueError):
        return _refused("NOT_A_DIRECTORY")
    try:
        is_dir = root.is_dir()
    except (OSError, ValueError):
        is_dir = False
    if not is_dir:
        return _refused("NOT_A_DIRECTORY")

    try:
        adapter = get_adapter(adapter_name)
    except Exception:
        return _refused("UNKNOWN_ADAPTER")

    try:
        method = getattr(adapter, "_tag_inventory", None)
    except Exception:
        return _refused("ADAPTER_UNSUPPORTED")
    if not callable(method):
        return _refused("ADAPTER_UNSUPPORTED")
    try:
        inspect.signature(method).bind(root)
    except (TypeError, ValueError):
        return _refused("ADAPTER_UNSUPPORTED")

    try:
        envelope = method(root)
    except Exception:
        return _refused("INVALID_ADAPTER_RESULT")

    try:
        rows, event_files = validate_envelope(envelope)
    except _Refused as exc:
        return _refused(exc.code)
    return {"status": "ok", "rows": rows, "event_files": event_files}


def _write_refusal(code: str, as_json: bool, out: TextIO, err: TextIO) -> int:
    text = text_for(code)
    if as_json:
        document = {
            "format": FORMAT,
            "version": VERSION,
            "ok": False,
            "code": code,
            "error": text,
            "exit_code": EXIT_INVALID,
        }
        print(
            json.dumps(document, indent=2, ensure_ascii=True, allow_nan=False),
            file=out,
        )
    else:
        print(f"ERROR: {text}", file=err)
    return EXIT_INVALID


def _write_text_success(rows: list[tuple[bytes, int]], out: TextIO) -> None:
    if not rows:
        print(EMPTY_TEXT, file=out)
        return
    for tag, count in sorted(rows, key=lambda row: row[0]):
        escaped = json.dumps(tag.decode("utf-8"), ensure_ascii=True)
        print(f"{escaped} {count}", file=out)


def _write_json_success(
    rows: list[tuple[bytes, int]],
    adapter_name: str,
    event_files: int,
    out: TextIO,
) -> None:
    ordered = sorted(rows, key=lambda row: row[0])
    entries = 0
    tag_bytes = 0
    for tag, count in ordered:
        entries += count
        tag_bytes += len(tag)
    out.write("{\n")
    out.write(f'  "format": {json.dumps(FORMAT)},\n')
    out.write(f'  "version": {json.dumps(VERSION)},\n')
    out.write(f'  "adapter": {json.dumps(adapter_name, ensure_ascii=True)},\n')
    out.write('  "rows": [')
    for index, (tag, count) in enumerate(ordered):
        out.write("\n    " if index == 0 else ",\n    ")
        out.write(
            json.dumps(row_document(tag, count), ensure_ascii=True, allow_nan=False)
        )
    out.write("],\n" if not ordered else "\n  ],\n")
    totals = {
        "tags": len(ordered),
        "entries": entries,
        "tag_bytes": tag_bytes,
        "event_files": event_files,
    }
    out.write(f'  "totals": {json.dumps(totals, allow_nan=False)},\n')
    out.write(f'  "exit_code": {EXIT_OK}\n')
    out.write("}\n")


def report(result: dict, adapter_name: str, *, as_json: bool,
           out: TextIO, err: TextIO) -> int:
    """Render one inventory outcome and return its exit code."""

    if result["status"] != "ok":
        return _write_refusal(result["code"], as_json, out, err)
    if as_json:
        _write_json_success(
            result["rows"], adapter_name, result["event_files"], out
        )
    else:
        _write_text_success(result["rows"], out)
    return EXIT_OK


def run(
    path: object,
    adapter_name: str,
    *,
    as_json: bool = False,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    """The route driver: one inventory attempt, one rendering, one exit code."""

    stdout = sys.stdout if out is None else out
    stderr = sys.stderr if err is None else err
    result = inventory(path, adapter_name)
    return report(result, adapter_name, as_json=as_json, out=stdout, err=stderr)


def refuse(code: str, *, as_json: bool = False) -> int:
    """Report a refusal decided before the driver runs, such as bad arguments."""

    return _write_refusal(code, as_json, sys.stdout, sys.stderr)
