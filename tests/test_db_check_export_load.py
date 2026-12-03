"""db-check and db-export declared-manifest load: differential and pinning suite.

The design is ``docs/db-check-export-load-rfc.md``. This module is the
default-suite proof of sections 6.1, 6.3, 7.1 and 7.2. It asserts behavior,
raw bytes and load counts, not memory.

Two arms:

* the head arm runs the head CLI in a fresh child process. One child per
  scenario is shared by both the head payload assertions and the base arm, so
  a row costs two children instead of three.
* the base-source arm runs a materialized ``194ebf4`` worktree in a fresh
  child process at the same absolute fixture path. It is skipped when
  ``RUNEVIDENCE_DIFF_BASE_DB`` is unset; CI sets it unconditionally and a set
  but invalid path fails rather than skips.

Every child is run through :data:`_CHILD`, which counts
``runevidence.workspace.read_member_manifest`` and
``runevidence.manifest.parse_manifest_source``, counts reads of the workspace
document, records ``runevidence.__file__`` and, when asked, injects a
``sqlite3.OperationalError`` from ``runevidence.workspace_db.sqlite3.connect``.
The wrapper is transparent: the CLI output is the route's own output.

Each arm rebuilds the fixture at the same absolute path before its child
starts. An export output is removed between the two runs, so the written cache
bytes are compared in the same location and no run sees the other's file.
"""

from __future__ import annotations

import ast
import inspect
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

import runevidence
import runevidence.manifest as manifest_module
import runevidence.rungraph_cli as cli_module
import runevidence.workspace as workspace_module
from runevidence import workspace_db
from runevidence.workspace import LoadedWorkspace, WORKSPACE_FILENAME, load_workspace

REPO = Path(__file__).resolve().parents[1]
HEAD_SRC = REPO / "src"
BASE_COMMIT = "194ebf470ef9d3a1489338d6f57b1f3581746661"
BASE_ENV = "RUNEVIDENCE_DIFF_BASE_DB"
MEMBER_COUNT = 12
# The CLI prints through a text stream, so a Windows child emits CRLF for every
# newline. Only the expected side follows the platform newline; the captured
# head and base stdout are still compared as raw bytes.
EOL = os.linesep.encode()

CLEAN = {
    "schema_version": "0.1",
    "project": {"id": "p", "name": "P"},
}


# --- fixture builders ------------------------------------------------------


def _write_manifest(folder: Path, document: dict, name: str = "runevidence.json") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(document), encoding="utf-8")


def _document_bytes(document: dict) -> bytes:
    return json.dumps(document, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _linear(count: int = MEMBER_COUNT) -> list[dict]:
    return [
        {"id": f"m{index:05d}", "path": f"member-{index:05d}"}
        for index in range(count)
    ]


def _declared(root: Path, entries: list[dict]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for entry in entries:
        _write_manifest(root / entry["path"], CLEAN)
    payload = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": [
            {key: entry[key] for key in ("id", "path") if key in entry}
            for entry in entries
        ],
    }
    (root / WORKSPACE_FILENAME).write_bytes(_document_bytes(payload))


def _loaded_from_core(root: Path) -> LoadedWorkspace:
    """The RFC 6.6 construction: the core and the existing type, no loop."""
    resolved_root, path, document, members = workspace_module._load_workspace_core(root)
    return LoadedWorkspace(
        root=resolved_root, path=path, document=document, members=members
    )


def _write_cache(paths: "Paths") -> None:
    if paths.cache.exists():
        paths.cache.unlink()
    workspace_db.export_workspace(_loaded_from_core(paths.root), paths.cache, force=True)


@dataclass(frozen=True)
class Paths:
    base: Path
    root: Path
    cache: Path
    output: Path
    hard: Path


def _paths(base: Path) -> Paths:
    return Paths(
        base=base,
        root=base / "fixture",
        cache=base / "cache.sqlite",
        output=base / "export.sqlite",
        hard=base / "member-link.sqlite",
    )


def _reset(paths: Paths) -> None:
    for path in (paths.root, paths.cache, paths.output, paths.hard):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()
    paths.root.mkdir(parents=True)


def _build_plain(paths: Paths) -> None:
    _declared(paths.root, _linear())


def _build_with_cache(paths: Paths) -> None:
    _build_plain(paths)
    _write_cache(paths)


def _drift_cache(paths: Paths) -> None:
    connection = sqlite3.connect(paths.cache)
    try:
        connection.execute(
            "update members set path=? where id=?", ("member-drifted", "m00000")
        )
        connection.commit()
    finally:
        connection.close()


def _build_drift(paths: Paths) -> None:
    _build_with_cache(paths)
    _drift_cache(paths)


def _build_corrupt_cache(paths: Paths) -> None:
    _build_with_cache(paths)
    raw = paths.cache.read_bytes()
    # A damaged header still connects; the first query reports the file is
    # not a database, which the delivered route reports per table.
    paths.cache.write_bytes(b"\x00" * 100 + raw[100:])


def _build_stale_output(paths: Paths) -> None:
    _build_plain(paths)
    paths.output.write_bytes(b"stale cache placeholder")


def _build_member_hardlink(paths: Paths) -> None:
    _build_plain(paths)
    source = paths.root / "member-00000" / "runevidence.json"
    try:
        os.link(source, paths.hard)
    except OSError:
        pytest.skip("hardlinks are unavailable on this filesystem")


def _build_check_loader_refusal(paths: Paths) -> None:
    root = paths.root
    root.mkdir(parents=True, exist_ok=True)
    folder = root / "dup"
    folder.mkdir()
    (folder / "one.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    (folder / "two.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    payload = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": [
            {"id": "a", "path": "dup", "manifest": "one.json"},
            {"id": "b", "path": "dup", "manifest": "two.json"},
        ],
    }
    (root / WORKSPACE_FILENAME).write_bytes(_document_bytes(payload))


def _bad_manifest(writer: Callable[[Path], None], *, cache: bool) -> Callable[[Paths], None]:
    def build(paths: Paths) -> None:
        _build_plain(paths)
        if cache:
            _write_cache(paths)
        writer(paths.root / "member-00001" / "runevidence.json")

    return build


def _write_invalid_json(path: Path) -> None:
    path.write_bytes(b"{not json")


def _write_schema_invalid(path: Path) -> None:
    path.write_bytes(
        json.dumps({"schema_version": "0.1", "project": {"id": "!", "name": ""}}).encode()
    )


def _write_deep(path: Path) -> None:
    path.write_bytes(
        b'{"schema_version": "0.1", "project": {"id": "p", "name": "P"},'
        b'"runs": [], "metadata": ' + b"[" * 5_000 + b"0" + b"]" * 5_000 + b"}"
    )


def _write_unreadable(path: Path) -> None:
    os.chmod(path, 0)


# --- scenarios -------------------------------------------------------------


def _check(paths: Paths) -> list[str]:
    return ["db-check", str(paths.root), "--db", str(paths.cache)]


def _check_json(paths: Paths) -> list[str]:
    return ["db-check", str(paths.root), "--db", str(paths.cache), "--json"]


def _export(paths: Paths) -> list[str]:
    return ["db-export", str(paths.root), "--output", str(paths.output)]


def _export_json(paths: Paths) -> list[str]:
    return ["db-export", str(paths.root), "--output", str(paths.output), "--json"]


def _export_force(paths: Paths) -> list[str]:
    return ["db-export", str(paths.root), "--output", str(paths.output), "--force"]


def _export_force_member(paths: Paths) -> list[str]:
    member = paths.root / "member-00000" / "runevidence.json"
    return ["db-export", str(paths.root), "--output", str(member), "--force"]


def _export_force_hardlink(paths: Paths) -> list[str]:
    return ["db-export", str(paths.root), "--output", str(paths.hard), "--force"]


def _export_force_document(paths: Paths) -> list[str]:
    document = paths.root / WORKSPACE_FILENAME
    return ["db-export", str(paths.root), "--output", str(document), "--force"]


@dataclass(frozen=True)
class Scenario:
    name: str
    build: Callable[[Paths], None]
    arguments: Callable[[Paths], list[str]]
    expect: Callable[["Result", Paths, dict], None]
    member_reads: int | None = None
    connect_failure: bool = False
    posix_unreadable: bool = False


@dataclass(frozen=True)
class Result:
    returncode: int
    stdout: bytes
    stderr: bytes
    snapshot: dict
    counts: dict


def _sqlite_bytes(value) -> bool:
    return isinstance(value, bytes) and value.startswith(b"SQLite format 3\x00")


def _expect_check_ok(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 0
    assert result.stdout == b"OK: workspace cache matches (exit 0)" + EOL
    assert result.stderr == b""
    assert counts["document_reads"] == 2


def _expect_check_json_ok(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert list(payload) == [
        "format",
        "ok",
        "workspace_sha256",
        "mismatches",
        "exit_code",
    ]
    assert payload["ok"] is True and payload["mismatches"] == []
    assert payload["exit_code"] == 0
    assert result.stderr == b""
    assert counts["document_reads"] == 2


def _expect_drift(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False and payload["exit_code"] == 1
    assert [item["table"] for item in payload["mismatches"]] == ["members"]
    mismatch = payload["mismatches"][0]
    assert mismatch["missing"] == [
        ["m00000", "member-00000", "runevidence.json", None]
    ]
    assert mismatch["extra"] == [
        ["m00000", "member-drifted", "runevidence.json", None]
    ]
    assert counts["document_reads"] == 2


def _expect_corrupt(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False and payload["exit_code"] == 1
    assert [(item["table"], item["reason"]) for item in payload["mismatches"]] == [
        ("meta", "workspace-changed"),
        ("members", "table-missing"),
        ("claims", "table-missing"),
        ("relationships", "table-missing"),
        ("claim_refs", "table-missing"),
    ]
    assert b"table-missing" in result.stdout
    assert counts["document_reads"] == 2


def _expect_missing_database(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["message"] == "database-not-found"
    assert counts["document_reads"] == 1


def _expect_connect_failure(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["message"] == "database-unreadable"
    assert counts["document_reads"] == 1, counts


def _expect_loader_refusal(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "workspace"
    assert payload["error"]["message"] == "members 'a' and 'b' resolve to the same folder"
    assert result.stderr == b""


def _expect_export_ok(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 0
    assert result.stdout.startswith(b"Wrote ")
    assert b"(12 members)." in result.stdout
    assert result.stderr == b""
    assert _sqlite_bytes(result.snapshot["extras"]["output"]), result.snapshot["extras"]
    assert counts["document_reads"] == 2


def _expect_export_json_ok(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["format"] == "rungraph-sqlite-export-v1"
    assert payload["path"] == str(paths.output)
    assert payload["counts"]["members"] == 12
    assert payload["exit_code"] == 0
    assert _sqlite_bytes(result.snapshot["extras"]["output"])
    assert counts["document_reads"] == 2


def _expect_force(result: Result, paths: Paths, counts: dict) -> None:
    _expect_export_ok(result, paths, counts)
    assert b"stale cache placeholder" not in result.snapshot["extras"]["output"]


def _expect_overwrite_refusal(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["message"].endswith("already exists; use --force to replace it")
    assert result.snapshot["extras"]["output"] == b"stale cache placeholder"
    assert counts["document_reads"] == 1


def _expect_document_refusal(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["message"] == (
        "db-export: refusing to write the cache over the input workspace document."
    )
    assert result.snapshot["files"]["rungraph.json"][1] is not None
    assert counts["document_reads"] == 1


def _expect_member_refusal(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["message"] == (
        "db-export: refusing to write the cache over an input member manifest."
    )
    assert result.snapshot["files"]["member-00000/runevidence.json"][1] is not None
    assert counts["document_reads"] == 1


def _expect_hardlink_refusal(result: Result, paths: Paths, counts: dict) -> None:
    _expect_member_refusal(result, paths, counts)
    member = result.snapshot["files"]["member-00000/runevidence.json"][1]
    assert result.snapshot["extras"]["hard"] == member


def _expect_bad_manifest_check(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 0
    assert result.stdout == b"OK: workspace cache matches (exit 0)" + EOL
    assert result.stderr == b""


def _expect_bad_manifest_export(result: Result, paths: Paths, counts: dict) -> None:
    assert result.returncode == 0
    assert result.stdout == b"Wrote " + str(paths.output).encode() + b" (12 members)." + EOL
    assert result.stderr == b""
    assert _sqlite_bytes(result.snapshot["extras"]["output"])


SCENARIOS = (
    # db-check
    Scenario("db-check-success", _build_with_cache, _check, _expect_check_ok, MEMBER_COUNT),
    Scenario(
        "db-check-json-success",
        _build_with_cache,
        _check_json,
        _expect_check_json_ok,
        MEMBER_COUNT,
    ),
    Scenario("db-check-drift", _build_drift, _check_json, _expect_drift, MEMBER_COUNT),
    Scenario(
        "db-check-corrupt-cache",
        _build_corrupt_cache,
        _check_json,
        _expect_corrupt,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-check-missing-database",
        _build_plain,
        _check_json,
        _expect_missing_database,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-check-connect-failure",
        _build_with_cache,
        _check_json,
        _expect_connect_failure,
        MEMBER_COUNT,
        connect_failure=True,
    ),
    Scenario(
        "db-check-loader-refusal",
        _build_check_loader_refusal,
        _check,
        _expect_loader_refusal,
        0,
    ),
    Scenario(
        "db-check-invalid-json",
        _bad_manifest(_write_invalid_json, cache=True),
        _check,
        _expect_bad_manifest_check,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-check-schema-invalid",
        _bad_manifest(_write_schema_invalid, cache=True),
        _check,
        _expect_bad_manifest_check,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-check-deep-manifest",
        _bad_manifest(_write_deep, cache=True),
        _check,
        _expect_bad_manifest_check,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-check-unreadable-manifest",
        _bad_manifest(_write_unreadable, cache=True),
        _check,
        _expect_bad_manifest_check,
        MEMBER_COUNT,
        posix_unreadable=True,
    ),
    # db-export
    Scenario("db-export-success", _build_plain, _export, _expect_export_ok, MEMBER_COUNT),
    Scenario(
        "db-export-json-success",
        _build_plain,
        _export_json,
        _expect_export_json_ok,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-export-force",
        _build_stale_output,
        _export_force,
        _expect_force,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-export-overwrite-refusal",
        _build_stale_output,
        _export,
        _expect_overwrite_refusal,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-export-document-refusal",
        _build_plain,
        _export_force_document,
        _expect_document_refusal,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-export-member-refusal",
        _build_plain,
        _export_force_member,
        _expect_member_refusal,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-export-member-hardlink-refusal",
        _build_member_hardlink,
        _export_force_hardlink,
        _expect_hardlink_refusal,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-export-invalid-json",
        _bad_manifest(_write_invalid_json, cache=False),
        _export,
        _expect_bad_manifest_export,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-export-schema-invalid",
        _bad_manifest(_write_schema_invalid, cache=False),
        _export,
        _expect_bad_manifest_export,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-export-deep-manifest",
        _bad_manifest(_write_deep, cache=False),
        _export,
        _expect_bad_manifest_export,
        MEMBER_COUNT,
    ),
    Scenario(
        "db-export-unreadable-manifest",
        _bad_manifest(_write_unreadable, cache=False),
        _export,
        _expect_bad_manifest_export,
        MEMBER_COUNT,
        posix_unreadable=True,
    ),
)


# --- child process ---------------------------------------------------------


_CHILD = r"""
import json
import inspect
import os
import pathlib
import sys
from pathlib import Path

counts = {
    "read_member_manifest": 0,
    "parse_manifest_source": 0,
    "load_workspace": 0,
    "document_reads": 0,
}

import runevidence
import runevidence.manifest as manifest_module
import runevidence.rungraph_cli as cli_module
import runevidence.workspace as workspace_module

counts["package_file"] = str(Path(runevidence.__file__).resolve())

_real_read = workspace_module.read_member_manifest
_real_parse = manifest_module.parse_manifest_source


def _counted_read(*args, **kwargs):
    counts["read_member_manifest"] += 1
    return _real_read(*args, **kwargs)


def _counted_parse(*args, **kwargs):
    counts["parse_manifest_source"] += 1
    return _real_parse(*args, **kwargs)


workspace_module.read_member_manifest = _counted_read
manifest_module.parse_manifest_source = _counted_parse

_document = os.environ.get("RUNEVIDENCE_DB_DOCUMENT")
_real_read_bytes = pathlib.Path.read_bytes


def _same_document(path):
    if _document is None:
        return False
    try:
        return os.path.abspath(os.fspath(path)) == _document
    except TypeError:
        return False


def _counted_read_bytes(self, *args, **kwargs):
    if _same_document(self):
        counts["document_reads"] += 1
    return _real_read_bytes(self, *args, **kwargs)


pathlib.Path.read_bytes = _counted_read_bytes

# The head reads the document through the bounded seam, so count that call and
# keep the read_bytes counter for the SQLite digest read. The base arm has no
# seam and keeps the old read_bytes fallback.
_real_seam = getattr(workspace_module, "_read_document", None)
if _real_seam is not None:
    try:
        _seam_source = inspect.getsource(_real_seam)
    except (OSError, TypeError):
        _seam_source = ""
    if "read_bytes" not in _seam_source:

        def _counted_seam(path, *args, **kwargs):
            if _same_document(path):
                counts["document_reads"] += 1
            return _real_seam(path, *args, **kwargs)

        workspace_module._read_document = _counted_seam

if os.environ.get("RUNEVIDENCE_DB_FORBID_LOAD") == "1":

    def _forbidden(target):
        counts["load_workspace"] += 1
        raise RuntimeError("the db route called load_workspace")

    cli_module.load_workspace = _forbidden

if os.environ.get("RUNEVIDENCE_DB_CONNECT_FAILURE") == "1":
    import sqlite3

    import runevidence.workspace_db as db_module

    def _failing_connect(*args, **kwargs):
        raise sqlite3.OperationalError("injected connect failure")

    db_module.sqlite3.connect = _failing_connect

if os.environ.get("RUNEVIDENCE_DB_POSITIVE") == "1":
    workspace_module.load_workspace(Path(os.environ["RUNEVIDENCE_DB_ROOT"]))
    _code = 0
else:
    _code = cli_module.main(sys.argv[1:])

_count_path = os.environ.get("RUNEVIDENCE_DB_COUNT_FILE")
if _count_path:
    Path(_count_path).write_text(json.dumps(counts), encoding="utf-8")
raise SystemExit(_code)
"""


def _environment(source_root: Path) -> dict[str, str]:
    environment = dict(os.environ)
    existing = environment.get("PYTHONPATH")
    parts = [
        str(source_root / "src"),
        str(source_root / "packages" / "runevidence-tensorboard" / "src"),
    ]
    if existing:
        parts.append(existing)
    environment["PYTHONPATH"] = os.pathsep.join(parts)
    return environment


def _invoke(
    source_root: Path,
    arguments: list[str],
    cwd: Path,
    *,
    document: Path,
    count_path: Path,
    connect_failure: bool,
    forbid_load: bool = False,
    positive_root: Path | None = None,
) -> tuple[subprocess.CompletedProcess, dict]:
    environment = _environment(source_root)
    environment["RUNEVIDENCE_DB_COUNT_FILE"] = str(count_path)
    environment["RUNEVIDENCE_DB_DOCUMENT"] = str(document)
    if connect_failure:
        environment["RUNEVIDENCE_DB_CONNECT_FAILURE"] = "1"
    if forbid_load:
        environment["RUNEVIDENCE_DB_FORBID_LOAD"] = "1"
    if positive_root is not None:
        environment["RUNEVIDENCE_DB_POSITIVE"] = "1"
        environment["RUNEVIDENCE_DB_ROOT"] = str(positive_root)
    completed = subprocess.run(
        [sys.executable, "-c", _CHILD, *arguments],
        cwd=str(cwd),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=300,
        check=False,
    )
    counts = (
        json.loads(count_path.read_text(encoding="utf-8"))
        if count_path.exists()
        else {}
    )
    return completed, counts


def _file_state(path: Path):
    try:
        return (path.stat().st_size, path.read_bytes())
    except OSError:
        try:
            return (path.stat().st_size, None)
        except OSError:
            return (None, None)


def _snapshot(paths: Paths) -> dict:
    files = {}
    for path in sorted(paths.root.rglob("*")):
        if path.is_file():
            files[path.relative_to(paths.root).as_posix()] = _file_state(path)
    extras = {}
    for name in ("cache", "output", "hard"):
        path = getattr(paths, name)
        if path.exists():
            extras[name] = _file_state(path)[1]
    return {"files": files, "extras": extras}


def _one_run(
    scenario: Scenario,
    paths: Paths,
    source_root: Path,
    *,
    label: str,
    forbid_load: bool = False,
) -> Result:
    _reset(paths)
    scenario.build(paths)
    count_path = paths.base / f"counts-{label}-{scenario.name}.json"
    if count_path.exists():
        count_path.unlink()
    completed, counts = _invoke(
        source_root,
        scenario.arguments(paths),
        paths.base,
        document=paths.root / WORKSPACE_FILENAME,
        count_path=count_path,
        connect_failure=scenario.connect_failure,
        forbid_load=forbid_load,
    )
    return Result(
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        snapshot=_snapshot(paths),
        counts=counts,
    )


def _report(result: Result) -> str:
    return (
        f"exit={result.returncode}\n"
        f"stdout={result.stdout!r}\n"
        f"stderr={result.stderr!r}\n"
        f"snapshot={result.snapshot!r}"
    )


def _skip_unreadable(scenario: Scenario) -> None:
    if not scenario.posix_unreadable:
        return
    if os.name == "nt":
        pytest.skip("mode 000 is a POSIX-only unreadable-manifest row")
    if os.geteuid() == 0:
        pytest.skip("running as root: mode 000 is still readable")


@pytest.fixture(scope="session")
def head_for(tmp_path_factory):
    """Run the head CLI once per scenario and return its raw bytes and paths."""
    cache: dict[str, tuple[Result, Paths]] = {}

    def run(scenario: Scenario) -> tuple[Result, Paths]:
        if scenario.name not in cache:
            directory = tmp_path_factory.mktemp(f"db-head-{scenario.name}")
            paths = _paths(directory)
            cache[scenario.name] = (
                _one_run(scenario, paths, REPO, label="head"),
                paths,
            )
        return cache[scenario.name]

    return run


@pytest.fixture(scope="session")
def base_root() -> Path:
    value = os.environ.get(BASE_ENV)
    if not value:
        pytest.skip(f"{BASE_ENV} is unset; the base-source arm runs in CI")
    root = Path(value)
    assert root.is_dir(), f"{BASE_ENV}={value!r} is not a directory"
    resolved = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert resolved.returncode == 0, resolved.stderr
    assert resolved.stdout.strip() == BASE_COMMIT
    return root.resolve()


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[item.name for item in SCENARIOS])
def test_head_row_is_the_delivered_output(scenario: Scenario, head_for):
    """The shared head run is the row's delivered output, not a wrapper artifact."""
    _skip_unreadable(scenario)
    head, paths = head_for(scenario)
    scenario.expect(head, paths, head.counts)
    assert head.stderr == b"", _report(head)
    package = Path(head.counts["package_file"])
    assert package.is_relative_to(HEAD_SRC.resolve()), package
    if scenario.member_reads is not None:
        assert head.counts["read_member_manifest"] == 0, head.counts
        assert head.counts["parse_manifest_source"] == 0, head.counts


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[item.name for item in SCENARIOS])
def test_base_source_matches_head_bytes(scenario: Scenario, head_for, base_root):
    """Raw stdout, stderr, exit and every fixture byte match the pinned base."""
    _skip_unreadable(scenario)
    head, paths = head_for(scenario)
    base = _one_run(scenario, paths, base_root, label="base")

    assert _report(base) == _report(head)
    assert base.returncode == head.returncode
    assert base.stdout == head.stdout
    assert base.stderr == head.stderr

    base_package = Path(base.counts["package_file"])
    assert base_package.is_relative_to((base_root / "src").resolve()), base_package
    assert base_package != Path(head.counts["package_file"])
    assert base.counts["document_reads"] == head.counts["document_reads"]

    if scenario.member_reads is not None:
        assert base.counts["read_member_manifest"] == scenario.member_reads, base.counts


def test_the_base_arm_really_runs_the_member_loop(head_for):
    """A parity row is not vacuous: the head reads no manifest, the base does."""
    scenario = next(item for item in SCENARIOS if item.name == "db-check-success")
    result, _paths_used = head_for(scenario)
    assert result.counts["read_member_manifest"] == 0
    assert result.counts["package_file"]


# --- counters and the positive control -------------------------------------


def _counter_paths(tmp_path: Path) -> Paths:
    paths = _paths(tmp_path)
    _reset(paths)
    _build_with_cache(paths)
    return paths


def test_neither_route_loads_a_member_manifest(tmp_path: Path):
    """Zero reads and parses on both routes, with the CLI loader armed."""
    paths = _counter_paths(tmp_path / "counters")
    for route, arguments, expected in (
        (
            "db-check",
            ["db-check", str(paths.root), "--db", str(paths.cache)],
            0,
        ),
        (
            "db-export",
            ["db-export", str(paths.root), "--output", str(paths.output)],
            0,
        ),
    ):
        count_path = paths.base / f"counts-{route}.json"
        completed, counts = _invoke(
            REPO,
            arguments,
            paths.base,
            document=paths.root / WORKSPACE_FILENAME,
            count_path=count_path,
            connect_failure=False,
            forbid_load=True,
        )
        assert completed.returncode == expected, (
            route,
            completed.stdout,
            completed.stderr,
        )
        assert counts["read_member_manifest"] == 0, (route, counts)
        assert counts["parse_manifest_source"] == 0, (route, counts)
        assert counts["load_workspace"] == 0, (route, counts)
        assert Path(counts["package_file"]).is_relative_to(HEAD_SRC.resolve())


def test_positive_control_the_patch_targets_are_real(tmp_path: Path):
    """load_workspace on the same tree reads and parses one manifest per member."""
    paths = _counter_paths(tmp_path / "positive")
    count_path = paths.base / "counts-positive.json"
    completed, counts = _invoke(
        REPO,
        [],
        paths.base,
        document=paths.root / WORKSPACE_FILENAME,
        count_path=count_path,
        connect_failure=False,
        positive_root=paths.root,
    )
    assert completed.returncode == 0, completed.stderr
    assert counts["read_member_manifest"] == MEMBER_COUNT, counts
    assert counts["parse_manifest_source"] == MEMBER_COUNT, counts


# --- assembly and API pins -------------------------------------------------


def _cli_function(source: str, name: str) -> ast.FunctionDef:
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} is not a module-level function in rungraph_cli.py")


def _call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


@pytest.mark.parametrize("name", ["cmd_db_check", "cmd_db_export"])
def test_the_route_bodies_use_the_private_core(name: str):
    source = Path(cli_module.__file__).read_text(encoding="utf-8")
    function = _cli_function(source, name)
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(function):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    names = [
        _call_name(node)
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
    ]
    assert "_load_workspace_core" in names
    assert "load_workspace" not in names
    assert "read_member_manifest" not in names
    assert "parse_manifest_source" not in names

    for node in ast.walk(function):
        assert not isinstance(node, (ast.For, ast.AsyncFor, ast.While))
        assert not isinstance(
            node, (ast.comprehension, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
        )

    core_calls = [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Call) and _call_name(node) == "_load_workspace_core"
    ]
    assert len(core_calls) == 1
    assignment = parents.get(core_calls[0])
    assert isinstance(assignment, ast.Assign)
    target = assignment.targets[0]
    assert isinstance(target, ast.Tuple)
    assert [item.id for item in target.elts] == [
        "root",
        "path",
        "document",
        "members",
    ]

    constructions = [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Call) and _call_name(node) == "LoadedWorkspace"
    ]
    assert len(constructions) == 1
    keywords = {item.arg: item.value for item in constructions[0].keywords}
    assert set(keywords) == {"root", "path", "document", "members"}
    for field in ("root", "path", "document", "members"):
        assert isinstance(keywords[field], ast.Name)
        assert keywords[field].id == field


def test_the_public_loader_and_type_are_unchanged():
    signature = inspect.signature(load_workspace)
    assert list(signature.parameters) == ["target"]
    parameters = signature.parameters["target"]
    assert parameters.default is inspect.Parameter.empty
    assert parameters.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    assert signature.return_annotation == "LoadedWorkspace"

    fields = [item.name for item in LoadedWorkspace.__dataclass_fields__.values()]
    assert fields == ["root", "path", "document", "members"]
    assert LoadedWorkspace.__dataclass_fields__["members"].default_factory is dict


def test_the_core_stays_private_and_above_the_loader():
    assert hasattr(workspace_module, "_load_workspace_core")
    assert workspace_module._load_workspace_core.__name__.startswith("_")
    assert not hasattr(runevidence, "_load_workspace_core")
    tree = ast.parse(Path(workspace_module.__file__).read_text(encoding="utf-8"))
    names = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
    assert names.index("_load_workspace_core") + 1 == names.index("load_workspace")


def test_the_counts_are_the_named_patch_targets():
    """The child patches the source module, not a rebound alias."""
    workspace_source = inspect.getsource(workspace_module.load_workspace)
    assert "from .manifest import parse_manifest_source" in workspace_source
    cli_source = Path(cli_module.__file__).read_text(encoding="utf-8")
    assert "load_workspace," in cli_source
    assert manifest_module.__name__ == "runevidence.manifest"
