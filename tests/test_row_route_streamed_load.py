"""Row-route streamed load: differential, counter and release-pin suite.

The design is ``docs/row-route-streamed-load-rfc.md``. This module is the
default-suite proof of sections 4, 6 and 7. It asserts raw bytes, ordered I/O
traces, load counts, release at parse entry and a fixed-N tracemalloc band. It
never asserts a memory budget; the opt-in ``VmHWM`` rows live in
``tests/test_scale_memory.py``.

Each differential row runs the head CLI in a fresh child and the pinned
``194ebf4`` CLI in a second fresh child at the same absolute fixture path. The
base is materialized by CI and exported through ``RUNEVIDENCE_DIFF_BASE_DB``.
A set but invalid path fails; only an unset variable skips locally.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import shutil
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
import runevidence.workspace_consumers as consumers_module
from runevidence.locator_profiles import MAX_FILE_BYTES
from runevidence.workspace import LoadedWorkspace, WORKSPACE_FILENAME, load_workspace

REPO = Path(__file__).resolve().parents[1]
HEAD_SRC = REPO / "src"
BASE_COMMIT = "194ebf470ef9d3a1489338d6f57b1f3581746661"
RFC_HEAD = "239103726594bf3ec7b64f27d4dfa7029e5e1084"
BASE_ENV = "RUNEVIDENCE_DIFF_BASE_DB"
EOL = os.linesep.encode()
PIN_BAND_BYTES = 8 * 1024 * 1024
TRACE_FUNCTIONS = ("read_member_manifest", "parse_manifest_source", "load_manifest")


# --- fixture builders ------------------------------------------------------


def _manifest_document(
    index: int, *, stepped: bool = True, large: bool = False, payload: int = 0
):
    results = [
        {"id": "loss-a", "run_id": "run-a", "name": "loss", "value": 1.0 + index},
        {"id": "loss-b", "run_id": "run-b", "name": "loss", "value": 2.0 + index},
        {"id": "acc-a", "run_id": "run-a", "name": "accuracy", "value": 0.5 + index / 100},
        {"id": "status-a", "run_id": "run-a", "name": "status", "value": "ok"},
        {"id": "optional-a", "run_id": "run-a", "name": "optional", "value": None},
    ]
    if stepped:
        results.extend(
            [
                {"id": "loss3-a", "run_id": "run-a", "name": "loss @ 3", "value": 3.0 + index},
                {"id": "loss5-a", "run_id": "run-a", "name": "loss @ 5", "value": 5.0 + index},
            ]
        )
    if index == 0:
        results.extend(
            [
                {"id": "dup-a", "run_id": "run-a", "name": "dup", "value": 1},
                {"id": "dup-b", "run_id": "run-a", "name": "dup", "value": 2},
            ]
        )
    if large:
        results.extend(
            {
                "id": f"big-{position:05d}",
                "run_id": "run-a",
                "name": "loss",
                "value": float(position),
            }
            for position in range(2_000)
        )
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [
            {
                "id": "run-a",
                "name": "Run A",
                "params": {"lr": 0.1 + index / 100, "note": "n" * 80},
                "conditions": {"evaluation_split": "test"},
                "metadata": {
                    "mlflow": {
                        "run_id": f"ml-{index:05d}",
                        "experiment_id": "e1",
                        "experiment_name": "E",
                    },
                    "wandb": {"run_id": f"wb-{index:05d}", "summary": "s"},
                    "sacred": {"status": "COMPLETED"},
                    "blob": "x" * payload,
                },
            },
            {"id": "run-b", "name": "Run B", "params": {}},
        ],
        "results": results,
    }


def _document_bytes(document: dict) -> bytes:
    return json.dumps(document, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _write_workspace(root: Path, entries: list[dict], documents: list[dict]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    members = []
    for entry, document in zip(entries, documents):
        member_id = entry["id"]
        relative = entry["path"]
        folder = root / relative
        folder.mkdir(parents=True, exist_ok=True)
        (folder / entry.get("manifest", "runevidence.json")).write_bytes(
            _document_bytes(document)
        )
        members.append({key: entry[key] for key in ("id", "path") if key in entry})
    payload = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": members,
    }
    (root / WORKSPACE_FILENAME).write_bytes(_document_bytes(payload))


def _rows_fixture(
    root: Path,
    count: int = 6,
    *,
    large_first: bool = False,
    payload: int = 0,
) -> None:
    entries = [
        {"id": f"m{index:05d}", "path": f"member-{index:05d}"} for index in range(count)
    ]
    documents = [
        _manifest_document(
            index,
            large=large_first and index == 0,
            payload=payload,
        )
        for index in range(count)
    ]
    _write_workspace(root, entries, documents)


def _compare_fixture(root: Path, count: int) -> None:
    entries = [
        {"id": f"m{index:05d}", "path": f"member-{index:05d}"} for index in range(count)
    ]
    documents = [
        {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [
                {
                    "id": "run-a",
                    "name": "Run A",
                    "conditions": {"evaluation_split": "test"},
                }
            ],
            "results": [
                {
                    "id": "loss",
                    "run_id": "run-a",
                    "name": "loss",
                    "value": float(index),
                }
            ],
        }
        for index in range(count)
    ]
    _write_workspace(root, entries, documents)


def _build_missing(root: Path) -> None:
    _rows_fixture(root)
    (root / "member-00003" / "runevidence.json").unlink()


def _build_invalid(root: Path) -> None:
    _rows_fixture(root)
    (root / "member-00003" / "runevidence.json").write_bytes(b"{not json")


def _build_over_cap(root: Path) -> None:
    _rows_fixture(root)
    path = root / "member-00003" / "runevidence.json"
    with path.open("wb") as handle:
        handle.truncate(MAX_FILE_BYTES + 1)


# --- subprocess plumbing ---------------------------------------------------


_CHILD = r"""
import gc
import json
import os
import pathlib
import sys
import tracemalloc
import weakref
from pathlib import Path

counts = {
    "rmm": 0,
    "pms": 0,
    "lm": 0,
    "trace": [],
    "entry_live": [],
    "refs_alive_after": None,
    "trac_parse_peak": None,
    "trac_route_peak": None,
    "trac_retain_peak": None,
    "trac_retain_count": 0,
    "alias_params": None,
    "alias_metadata": None,
    "alias_summaries": None,
}

import runevidence
import runevidence.manifest as manifest_module
import runevidence.rungraph_cli as cli_module
import runevidence.workspace as workspace_module
import runevidence.workspace_consumers as consumers_module
from runevidence.models import Manifest

counts["package_file"] = str(Path(runevidence.__file__).resolve())
_real_read = workspace_module.read_member_manifest
_real_parse = manifest_module.parse_manifest_source
_real_load = manifest_module.load_manifest
_refs = []
_pin = os.environ.get("RUNEVIDENCE_ROW_PIN") == "1"
_memory = os.environ.get("RUNEVIDENCE_ROW_TRACEMALLOC") == "1"
_large = os.environ.get("RUNEVIDENCE_ROW_LARGE_MANIFEST")
_retain = os.environ.get("RUNEVIDENCE_ROW_RETAIN_ROOT")
_alias = os.environ.get("RUNEVIDENCE_ROW_ALIAS") == "1"


def _live_manifests():
    return [obj for obj in gc.get_objects() if isinstance(obj, Manifest)]


if _memory and _large:
    source = Path(_large).read_bytes()
    tracemalloc.start()
    _loaded = _real_parse(Path(_large), source)
    _current, counts["trac_parse_peak"] = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    del _loaded, source


def _counted_read(root, item):
    counts["rmm"] += 1
    counts["trace"].append(["read_member_manifest", os.fspath(item.manifest_path)])
    return _real_read(root, item)


def _counted_parse(path, source):
    counts["pms"] += 1
    counts["trace"].append(["parse_manifest_source", os.fspath(path)])
    if _pin:
        counts["entry_live"].append(len(_live_manifests()))
    loaded = _real_parse(path, source)
    if _pin:
        _refs.append(weakref.ref(loaded.manifest))
    return loaded


def _counted_load(path):
    counts["lm"] += 1
    counts["trace"].append(["load_manifest", os.fspath(path)])
    return _real_load(path)


workspace_module.read_member_manifest = _counted_read
manifest_module.parse_manifest_source = _counted_parse
manifest_module.load_manifest = _counted_load

if os.environ.get("RUNEVIDENCE_ROW_FORBID_LOAD") == "1":

    def _forbidden(target):
        raise RuntimeError("the row route called load_workspace")

    cli_module.load_workspace = _forbidden

if _pin:
    gc.disable()

if _alias:
    _alias_root = Path(os.environ["RUNEVIDENCE_ROW_ROOT"])
    _alias_root, _alias_path, _alias_document, _alias_members = (
        workspace_module._load_workspace_core(_alias_root)
    )
    _alias_entries = []
    _alias_refs = []

    def _alias_parse(path, source):
        counts["entry_live"].append(len(_live_manifests()))
        loaded = _real_parse(path, source)
        run = loaded.manifest.runs[0]
        _alias_entries.append((run.params, run.metadata))
        _alias_refs.append(weakref.ref(loaded.manifest))
        return loaded

    manifest_module.parse_manifest_source = _alias_parse
    gc.disable()
    _alias_envelope = consumers_module._runs_streamed(
        _alias_root, _alias_members, include_metadata=True, include_summaries=True
    )
    gc.enable()
    _alias_rows = _alias_envelope["runs"]
    counts["refs_alive_after"] = sum(1 for ref in _alias_refs if ref() is not None)
    counts["alias_params"] = any(
        row["params"] is params
        for row in _alias_rows
        if row.get("params")
        for params, _metadata in _alias_entries
    )
    counts["alias_metadata"] = any(
        row.get("metadata") is metadata
        for row in _alias_rows
        for _params, metadata in _alias_entries
    )
    counts["alias_summaries"] = any(row.get("summaries") for row in _alias_rows)
    _code = 0
elif os.environ.get("RUNEVIDENCE_ROW_POSITIVE") == "1":
    workspace_module.load_workspace(Path(os.environ["RUNEVIDENCE_ROW_ROOT"]))
    _code = 0
elif _retain:
    # Negative control: keep every parsed model in one list, the retention
    # shape the fixed-N band must reject.
    _kept = []
    tracemalloc.start()
    for _path in sorted(Path(_retain).glob("*/runevidence.json")):
        _source = _path.read_bytes()
        _kept.append(_real_parse(_path, _source))
    _current, counts["trac_retain_peak"] = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    counts["trac_retain_count"] = len(_kept)
    _code = 0
else:
    if _memory:
        tracemalloc.start()
    _code = cli_module.main(sys.argv[1:])
    if _memory:
        _current, counts["trac_route_peak"] = tracemalloc.get_traced_memory()
        tracemalloc.stop()

if _pin:
    counts["refs_alive_after"] = sum(1 for ref in _refs if ref() is not None)
    gc.enable()

_count_path = os.environ.get("RUNEVIDENCE_ROW_COUNT_FILE")
if _count_path:
    Path(_count_path).write_text(
        json.dumps(counts, separators=(",", ":")), encoding="utf-8"
    )
raise SystemExit(_code)
"""


def _environment(source_root: Path) -> dict[str, str]:
    environment = dict(os.environ)
    existing = environment.get("PYTHONPATH")
    parts = [
        str(source_root / "src"),
        str(source_root / "packages" / "runevidence-tensorboard" / "src"),
        str(source_root / "tests"),
    ]
    if existing:
        parts.append(existing)
    environment["PYTHONPATH"] = os.pathsep.join(parts)
    return environment


@dataclass(frozen=True)
class Result:
    returncode: int
    stdout: bytes
    stderr: bytes
    counts: dict
    tree: str


def _tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(relative)
        if path.is_dir():
            digest.update(b"/d")
        elif path.is_file():
            digest.update(b"/f")
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
    return digest.hexdigest()


def _reset(root: Path) -> None:
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)


def _invoke(
    source_root: Path,
    arguments: list[str],
    *,
    root: Path,
    count_path: Path,
    forbid_load: bool = False,
    pin: bool = False,
    memory: bool = False,
    large: Path | None = None,
    positive: bool = False,
    retain_root: Path | None = None,
    alias: bool = False,
) -> Result:
    if count_path.exists():
        count_path.unlink()
    environment = _environment(source_root)
    environment["RUNEVIDENCE_ROW_COUNT_FILE"] = str(count_path)
    if forbid_load:
        environment["RUNEVIDENCE_ROW_FORBID_LOAD"] = "1"
    if pin:
        environment["RUNEVIDENCE_ROW_PIN"] = "1"
    if memory:
        environment["RUNEVIDENCE_ROW_TRACEMALLOC"] = "1"
    if large is not None:
        environment["RUNEVIDENCE_ROW_LARGE_MANIFEST"] = str(large)
    if positive:
        environment["RUNEVIDENCE_ROW_POSITIVE"] = "1"
        environment["RUNEVIDENCE_ROW_ROOT"] = str(root)
    if retain_root is not None:
        environment["RUNEVIDENCE_ROW_RETAIN_ROOT"] = str(retain_root)
    if alias:
        environment["RUNEVIDENCE_ROW_ALIAS"] = "1"
        environment["RUNEVIDENCE_ROW_ROOT"] = str(root)
    completed = subprocess.run(
        [sys.executable, "-c", _CHILD, *arguments],
        cwd=str(root.parent),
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
    return Result(
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        counts=counts,
        tree=_tree_hash(root),
    )


def _run_row(
    build: Callable[[Path], None],
    arguments: Callable[[Path], list[str]],
    source_root: Path,
    directory: Path,
    *,
    label: str,
    forbid_load: bool,
    pin: bool = False,
    memory: bool = False,
    large: Path | None = None,
) -> Result:
    root = directory / "fixture"
    _reset(root)
    build(root)
    before = _tree_hash(root)
    result = _invoke(
        source_root,
        arguments(root),
        root=root,
        count_path=directory / f"counts-{label}.json",
        forbid_load=forbid_load,
        pin=pin,
        memory=memory,
        large=large,
    )
    assert result.tree == before, f"the fixture tree changed during {label}"
    return result


# --- provenance and the pinned base ----------------------------------------


def _git(*arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(REPO), *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )


def _ensure_commit(commit: str) -> None:
    exists = _git("cat-file", "-e", f"{commit}^{{commit}}")
    if exists.returncode == 0:
        return
    _git("fetch", "--no-tags", "--depth=1", "origin", commit)
    assert _git("cat-file", "-e", f"{commit}^{{commit}}").returncode == 0, commit


def _function_source(source: str, name: str) -> str:
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(source, node) or ""
    raise AssertionError(f"{name} is not a module-level function")


def _provenance_commit() -> str:
    """Return ``194ebf4`` when its row-route code equals the RFC head."""
    _ensure_commit(BASE_COMMIT)
    _ensure_commit(RFC_HEAD)
    for path in (
        "src/runevidence/workspace_consumers.py",
        "src/runevidence/run_inventory.py",
        "src/runevidence/run_comparability.py",
    ):
        old = _git("show", f"{BASE_COMMIT}:{path}")
        new = _git("show", f"{RFC_HEAD}:{path}")
        if old.returncode != 0 or new.returncode != 0 or old.stdout != new.stdout:
            return RFC_HEAD
    old_cli = _git("show", f"{BASE_COMMIT}:src/runevidence/rungraph_cli.py")
    new_cli = _git("show", f"{RFC_HEAD}:src/runevidence/rungraph_cli.py")
    if old_cli.returncode != 0 or new_cli.returncode != 0:
        return RFC_HEAD
    for name in (
        "cmd_compare",
        "cmd_matrix",
        "cmd_runs",
        "cmd_stats",
        "cmd_leaderboard",
    ):
        if _function_source(old_cli.stdout, name) != _function_source(new_cli.stdout, name):
            return RFC_HEAD
    return BASE_COMMIT


@pytest.fixture(scope="session")
def base_root() -> Path:
    value = os.environ.get(BASE_ENV)
    if not value:
        pytest.skip(f"{BASE_ENV} is unset; the base-source arm runs in CI")
    root = Path(value)
    assert root.is_dir(), f"{BASE_ENV}={value!r} is not a directory"
    resolved = _git("-C", str(root), "rev-parse", "HEAD")
    assert resolved.returncode == 0, resolved.stderr
    expected = _provenance_commit()
    assert resolved.stdout.strip() == expected, (
        f"base HEAD {resolved.stdout.strip()} is not {expected}"
    )
    return root.resolve()


# --- scenarios -------------------------------------------------------------


@dataclass(frozen=True)
class Scenario:
    name: str
    build: Callable[[Path], None]
    arguments: Callable[[Path], list[str]]
    reads: int
    parses: int
    loads: int = 0


SCENARIO_ROWS = 6
COMPARE_ROWS = 50
COMPARE_OVER = 51


def _scenarios() -> tuple[Scenario, ...]:
    rows = lambda root: ["runs", str(root)]
    compare = lambda root: ["compare", str(root), "--metric", "loss"]
    latest_compare = lambda root: ["compare", str(root), "--metric", "loss", "--latest"]
    matrix = lambda root: ["matrix", str(root)]
    latest_matrix = lambda root: ["matrix", str(root), "--latest"]
    stats = lambda root: ["stats", str(root)]
    latest_stats = lambda root: ["stats", str(root), "--latest"]
    leaderboard = lambda root: ["leaderboard", str(root), "--metric", "loss", "--direction", "max"]
    leaderboard_min = lambda root: ["leaderboard", str(root), "--metric", "loss", "--direction", "min"]
    latest_leaderboard = lambda root: [
        "leaderboard", str(root), "--metric", "loss", "--direction", "max", "--latest"
    ]
    run_member = lambda root, *flags: ["runs", str(root), "--member", "m00002", *flags]
    rows_fixture = lambda path: _rows_fixture(path, SCENARIO_ROWS)
    scenarios = [
        Scenario("compare-text", rows_fixture, lambda root: compare(root) + ["--text"], SCENARIO_ROWS, SCENARIO_ROWS + 132, 132),
        Scenario("compare-json-run", rows_fixture, lambda root: compare(root) + ["--run", "m00001#run-a", "--json"], SCENARIO_ROWS, SCENARIO_ROWS, 0),
        Scenario("compare-latest", rows_fixture, lambda root: latest_compare(root) + ["--json"], SCENARIO_ROWS, SCENARIO_ROWS + 132, 132),
        Scenario("compare-latest-text", rows_fixture, lambda root: latest_compare(root) + ["--text"], SCENARIO_ROWS, SCENARIO_ROWS + 132, 132),
        Scenario("matrix-text", rows_fixture, lambda root: matrix(root) + ["--text"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("matrix-json", rows_fixture, lambda root: matrix(root) + ["--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("matrix-latest", rows_fixture, lambda root: latest_matrix(root) + ["--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("matrix-latest-text", rows_fixture, lambda root: latest_matrix(root) + ["--text"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("stats-text", rows_fixture, lambda root: stats(root) + ["--text"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("stats-json-metric", rows_fixture, lambda root: stats(root) + ["--metric", "loss", "--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("stats-latest", rows_fixture, lambda root: latest_stats(root) + ["--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("stats-latest-text", rows_fixture, lambda root: latest_stats(root) + ["--text"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("leaderboard-text", rows_fixture, lambda root: leaderboard(root) + ["--text"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("leaderboard-json", rows_fixture, lambda root: leaderboard(root) + ["--top", "3", "--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("leaderboard-min", rows_fixture, lambda root: leaderboard_min(root) + ["--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("leaderboard-latest", rows_fixture, lambda root: latest_leaderboard(root) + ["--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("leaderboard-latest-text", rows_fixture, lambda root: latest_leaderboard(root) + ["--text"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-text", rows_fixture, lambda root: rows(root), SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-json", rows_fixture, lambda root: rows(root) + ["--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-member", rows_fixture, lambda root: run_member(root), SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-member-json", rows_fixture, lambda root: run_member(root, "--json"), SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-member-metadata", rows_fixture, lambda root: run_member(root, "--metadata"), SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-member-summaries", rows_fixture, lambda root: run_member(root, "--summaries"), SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-member-unknown", rows_fixture, lambda root: rows(root) + ["--member", "nope"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-member-unknown-json", rows_fixture, lambda root: rows(root) + ["--member", "nope", "--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-metadata", rows_fixture, lambda root: rows(root) + ["--metadata"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-summaries", rows_fixture, lambda root: rows(root) + ["--summaries", "--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-summaries-text", rows_fixture, lambda root: rows(root) + ["--summaries"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario("runs-metadata-json", rows_fixture, lambda root: rows(root) + ["--metadata", "--json"], SCENARIO_ROWS, SCENARIO_ROWS),
        Scenario(
            "compare-50",
            lambda path: _compare_fixture(path, COMPARE_ROWS),
            lambda root: compare(root) + ["--json"],
            COMPARE_ROWS,
            COMPARE_ROWS + 2 * (COMPARE_ROWS * (COMPARE_ROWS - 1) // 2),
            2 * (COMPARE_ROWS * (COMPARE_ROWS - 1) // 2),
        ),
        Scenario(
            "compare-51",
            lambda path: _compare_fixture(path, COMPARE_OVER),
            lambda root: compare(root) + ["--json"],
            COMPARE_OVER,
            COMPARE_OVER,
            0,
        ),
    ]
    return tuple(scenarios)


SCENARIOS = _scenarios()


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[item.name for item in SCENARIOS])
def test_every_row_matches_the_pinned_base(
    scenario: Scenario, base_root: Path, tmp_path: Path
):
    """Raw stdout, stderr, exit, ordered traces and tree bytes match 194ebf4."""
    directory = tmp_path / scenario.name
    directory.mkdir()
    head = _run_row(
        scenario.build,
        scenario.arguments,
        REPO,
        directory,
        label="head",
        forbid_load=True,
    )
    base = _run_row(
        scenario.build,
        scenario.arguments,
        base_root,
        directory,
        label="base",
        forbid_load=False,
    )

    assert head.returncode == base.returncode, scenario.name
    assert head.stdout == base.stdout, scenario.name
    assert head.stderr == base.stderr, scenario.name
    assert head.tree == base.tree, scenario.name

    assert head.counts["rmm"] == scenario.reads, (scenario.name, head.counts["rmm"])
    assert head.counts["pms"] == scenario.parses, (scenario.name, head.counts["pms"])
    assert head.counts["lm"] == scenario.loads, (scenario.name, head.counts["lm"])

    assert head.counts["rmm"] == base.counts["rmm"], scenario.name
    assert head.counts["pms"] == base.counts["pms"], scenario.name
    assert head.counts["lm"] == base.counts["lm"], scenario.name
    assert head.counts["trace"] == base.counts["trace"], scenario.name

    assert Path(head.counts["package_file"]).is_relative_to(HEAD_SRC.resolve())
    assert Path(base.counts["package_file"]).is_relative_to((base_root / "src").resolve())
    assert head.counts["package_file"] != base.counts["package_file"]


def test_compare_50_and_51_boundary(tmp_path: Path):
    """The 50-row arm pairs, the 51st row short-circuits before a pair load."""
    directory = tmp_path / "boundary"
    directory.mkdir()
    for count, pairs in ((50, 1_225), (51, 0)):
        records = _run_row(
            lambda path, number=count: _compare_fixture(path, number),
            lambda path: ["compare", str(path), "--metric", "loss", "--json"],
            REPO,
            directory,
            label=f"boundary-{count}",
            forbid_load=True,
        )
        payload = json.loads(records.stdout)
        if count == 50:
            assert len(payload["comparability"]) == pairs
            assert all("baseline" in pair for pair in payload["comparability"])
        else:
            assert payload["comparability"] == [
                {"conditions": "unavailable: too-many-pairs"}
            ]


# --- counters and the positive control -------------------------------------


def test_counters_are_the_named_patch_targets(tmp_path: Path):
    """N reads and N parses per route; zero pair loads outside compare."""
    root = tmp_path / "fixture"
    _reset(root)
    _rows_fixture(root, SCENARIO_ROWS)
    for name, arguments in (
        ("matrix", ["matrix", str(root)]),
        ("stats", ["stats", str(root)]),
        ("leaderboard", ["leaderboard", str(root), "--metric", "loss", "--direction", "max"]),
        ("runs", ["runs", str(root)]),
    ):
        result = _invoke(
            REPO,
            arguments,
            root=root,
            count_path=tmp_path / f"counts-{name}.json",
            forbid_load=True,
        )
        assert result.returncode == 0, (name, result.stderr)
        assert result.counts["rmm"] == SCENARIO_ROWS, (name, result.counts)
        assert result.counts["pms"] == SCENARIO_ROWS, (name, result.counts)
        assert result.counts["lm"] == 0, (name, result.counts)

    result = _invoke(
        REPO,
        ["runs", str(root), "--member", "nope"],
        root=root,
        count_path=tmp_path / "counts-unknown.json",
        forbid_load=True,
    )
    assert result.returncode == 2
    assert result.counts["rmm"] == SCENARIO_ROWS
    assert result.counts["pms"] == SCENARIO_ROWS


def test_positive_control_the_patch_targets_are_real(tmp_path: Path):
    """load_workspace on the same fixture reads and parses one manifest per member."""
    root = tmp_path / "fixture"
    _reset(root)
    _rows_fixture(root, SCENARIO_ROWS)
    result = _invoke(
        REPO,
        [],
        root=root,
        count_path=tmp_path / "counts-positive.json",
        positive=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.counts["rmm"] == SCENARIO_ROWS
    assert result.counts["pms"] == SCENARIO_ROWS


# --- the between-member release pin ----------------------------------------


PIN_ROUTES = (
    ("compare", lambda root: ["compare", str(root), "--metric", "loss"], True),
    ("matrix", lambda root: ["matrix", str(root)], False),
    ("runs", lambda root: ["runs", str(root), "--metadata", "--summaries", "--json"], False),
    ("stats", lambda root: ["stats", str(root)], False),
    (
        "leaderboard",
        lambda root: ["leaderboard", str(root), "--metric", "loss", "--direction", "max"],
        False,
    ),
)


@pytest.mark.parametrize(
    "route,arguments,pair_phase", PIN_ROUTES, ids=[item[0] for item in PIN_ROUTES]
)
def test_streamed_routes_release_before_the_next_parse(
    route: str,
    arguments: Callable[[Path], list[str]],
    pair_phase: bool,
    tmp_path: Path,
):
    """Zero earlier Manifest referents at every stream parse entry, gc disabled."""
    root = tmp_path / "fixture"
    _reset(root)
    _rows_fixture(root, SCENARIO_ROWS)
    result = _invoke(
        REPO,
        arguments(root),
        root=root,
        count_path=tmp_path / f"counts-pin-{route}.json",
        forbid_load=True,
        pin=True,
    )
    assert result.returncode == 0, (route, result.stderr)
    live = result.counts["entry_live"]
    assert live[:SCENARIO_ROWS] == [0] * SCENARIO_ROWS, (route, live)
    if pair_phase:
        pair_entries = live[SCENARIO_ROWS:]
        assert pair_entries, (route, live)
        for index, count in enumerate(pair_entries):
            expected = 1 if index % 2 else 0
            assert count == expected, (route, index, count, expected, live[:20])
    else:
        assert live == [0] * SCENARIO_ROWS, (route, live)
    assert result.counts["refs_alive_after"] == 0, (route, result.counts)


def test_runs_rows_keep_the_alias_after_the_manifest_dies(tmp_path):
    """A runs row holds params and metadata by reference while the model is dead."""
    root = tmp_path / "fixture"
    _reset(root)
    _rows_fixture(root, SCENARIO_ROWS)
    result = _invoke(
        REPO,
        ["runs", str(root), "--metadata", "--summaries", "--json"],
        root=root,
        count_path=tmp_path / "counts-alias.json",
        forbid_load=True,
        alias=True,
    )
    assert result.returncode == 0, result.stderr
    counts = result.counts
    assert counts["entry_live"] == [0] * SCENARIO_ROWS, counts["entry_live"]
    assert counts["refs_alive_after"] == 0, counts
    assert counts["alias_params"] is True, counts
    assert counts["alias_metadata"] is True, counts
    assert counts["alias_summaries"] is True, counts


def test_compare_target_parse_holds_one_baseline(tmp_path: Path):
    """Each compare target parse sees exactly one baseline; stream entries see zero."""
    root = tmp_path / "fixture"
    _reset(root)
    _rows_fixture(root, SCENARIO_ROWS)
    result = _invoke(
        REPO,
        ["compare", str(root), "--metric", "loss"],
        root=root,
        count_path=tmp_path / "counts-pin-compare.json",
        forbid_load=True,
        pin=True,
    )
    assert result.returncode == 0, result.stderr
    live = result.counts["entry_live"]
    assert live[:SCENARIO_ROWS] == [0] * SCENARIO_ROWS, live
    pair_entries = live[SCENARIO_ROWS:]
    assert pair_entries, live
    for index, count in enumerate(pair_entries):
        expected = 1 if index % 2 else 0
        assert count == expected, (index, count, expected, live[:20])
    assert result.counts["refs_alive_after"] == 0, result.counts


def test_the_release_pin_can_fail(tmp_path: Path):
    """The load_workspace control keeps a live referent at the second parse."""
    root = tmp_path / "fixture"
    _reset(root)
    _rows_fixture(root, SCENARIO_ROWS)
    result = _invoke(
        REPO,
        [],
        root=root,
        count_path=tmp_path / "counts-pin-control.json",
        positive=True,
        pin=True,
    )
    assert result.returncode == 0, result.stderr
    live = result.counts["entry_live"]
    assert live[0] == 0, live
    assert live[1] >= 1, live


# --- fixed-N tracemalloc band ----------------------------------------------


def _memory_row(root: Path, directory: Path, label: str, large: Path) -> dict:
    result = _invoke(
        REPO,
        ["stats", str(root), "--json"],
        root=root,
        count_path=directory / f"counts-{label}.json",
        forbid_load=True,
        memory=True,
        large=large,
    )
    assert result.returncode == 0, result.stderr
    return result.counts


def test_fixed_n_peak_is_the_single_manifest_transient(tmp_path: Path):
    """Every member carries the large manifest, yet only one parse is live."""
    large_root = tmp_path / "large"
    _reset(large_root)
    members = 8
    _rows_fixture(large_root, members, payload=2_500_000)
    large = large_root / "member-00000" / "runevidence.json"

    counts = _memory_row(large_root, tmp_path, "fixed-n", large)
    parse_peak = counts["trac_parse_peak"]
    route_peak = counts["trac_route_peak"]
    assert parse_peak and route_peak
    band = max(parse_peak + PIN_BAND_BYTES, 2 * parse_peak)
    assert route_peak <= band, (route_peak, parse_peak, band)

    # Negative control: the same band must reject a stream that keeps every
    # model in one list, which retention of N large manifests would do.
    retained = _invoke(
        REPO,
        ["stats", str(large_root), "--json"],
        root=large_root,
        count_path=tmp_path / "counts-retain.json",
        forbid_load=True,
        retain_root=large_root,
    )
    assert retained.returncode == 0, retained.stderr
    assert retained.counts["trac_retain_count"] == members, retained.counts
    assert retained.counts["trac_retain_peak"] > band, retained.counts

    wide_root = tmp_path / "wide"
    _reset(wide_root)
    _rows_fixture(wide_root, 40, large_first=True)
    wide = _memory_row(wide_root, tmp_path, "fixed-n-wide", large)
    wide_band = max(counts["trac_route_peak"] + PIN_BAND_BYTES, 2 * counts["trac_route_peak"])
    assert wide["trac_route_peak"] <= wide_band, (wide, counts)


# --- failing members -------------------------------------------------------


FAILING = (
    ("missing", _build_missing, 0, 0),
    ("invalid", _build_invalid, SCENARIO_ROWS, SCENARIO_ROWS),
    ("over-cap", _build_over_cap, SCENARIO_ROWS, SCENARIO_ROWS - 1),
)


@pytest.mark.parametrize("route,arguments", [
    ("compare", lambda root: ["compare", str(root), "--metric", "loss"]),
    ("matrix", lambda root: ["matrix", str(root)]),
    ("stats", lambda root: ["stats", str(root)]),
    ("leaderboard", lambda root: ["leaderboard", str(root), "--metric", "loss", "--direction", "max"]),
    ("runs", lambda root: ["runs", str(root)]),
])
@pytest.mark.parametrize("name,build,reads,stream_parses", FAILING, ids=[item[0] for item in FAILING])
def test_failing_member_rows(
    route: str,
    arguments: Callable[[Path], list[str]],
    name: str,
    build: Callable[[Path], None],
    reads: int,
    stream_parses: int,
    base_root: Path,
    tmp_path: Path,
):
    """Missing, invalid and over-cap members match the base in bytes and trace."""
    mode = "missing" if name == "missing" else "invalid" if name == "invalid" else "over-cap"
    directory = tmp_path / f"{route}-{mode}"
    directory.mkdir()
    head = _run_row(build, arguments, REPO, directory, label="head", forbid_load=True)
    base = _run_row(build, arguments, base_root, directory, label="base", forbid_load=False)
    assert head.returncode == base.returncode, (route, mode)
    assert head.stdout == base.stdout, (route, mode)
    assert head.stderr == base.stderr, (route, mode)
    assert head.counts["rmm"] == reads, (route, mode, head.counts)
    expected_parses = stream_parses
    expected_loads = 0
    if route == "compare" and reads:
        valid = SCENARIO_ROWS - (0 if name == "missing" else 1)
        rows = 2 * valid
        pairs = rows * (rows - 1) // 2
        expected_loads = 2 * pairs
        expected_parses = stream_parses + 2 * pairs
    assert head.counts["pms"] == expected_parses, (route, mode, head.counts)
    assert head.counts["lm"] == expected_loads, (route, mode, head.counts)
    assert head.counts["trace"] == base.counts["trace"], (route, mode)
    if mode == "missing":
        assert head.counts["rmm"] == 0
        assert head.returncode == 2
        assert b"does not exist" in head.stdout
    else:
        assert head.returncode == 0


# --- assembly pins ---------------------------------------------------------


def _module_source() -> str:
    return Path(consumers_module.__file__).read_text(encoding="utf-8")


def _calls(node: ast.AST, name: str) -> list[ast.Call]:
    found = []
    for item in ast.walk(node):
        if isinstance(item, ast.Call):
            function = item.func
            if isinstance(function, ast.Name) and function.id == name:
                found.append(item)
            elif isinstance(function, ast.Attribute) and function.attr == name:
                found.append(item)
    return found


def _function(source: str, name: str) -> ast.FunctionDef:
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(name)


def test_one_latest_rows_call_site_is_the_row_seam():
    source = _module_source()
    finalize = _function(source, "_finalize_rows")
    assert len(_calls(finalize, "_latest_rows")) == 1
    assert len(_calls(ast.parse(source), "_latest_rows")) == 1
    for name in (
        "_manifest_rows",
        "_stream_rows",
        "_compare_streamed",
        "_matrix_streamed",
        "_stats_streamed",
        "_leaderboard_streamed",
        "_runs_streamed",
    ):
        assert not _calls(_function(source, name), "_latest_rows"), name
    for name in (
        "value_rows",
        "compare_data",
        "matrix_data",
        "stats_data",
        "leaderboard_data",
        "runs_data",
    ):
        assert not _calls(_function(source, name), "_latest_rows"), name


def test_every_streamed_route_shares_the_row_builder_and_seam():
    source = _module_source()
    for name in ("value_rows", "_stream_rows"):
        assert len(_calls(_function(source, name), "_manifest_rows")) == 1, name
    for name in (
        "_compare_streamed",
        "_matrix_streamed",
        "_stats_streamed",
        "_leaderboard_streamed",
    ):
        assert len(_calls(_function(source, name), "_finalize_rows")) == 1, name
    assert len(_calls(_function(source, "_runs_streamed"), "_finalize_rows")) == 0


def _mentions_manifest_directly(node: ast.AST) -> bool:
    """True when a container or name stores the model itself, not a row copy."""
    if isinstance(node, ast.Name):
        return node.id == "manifest"
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(_mentions_manifest_directly(item) for item in node.elts)
    if isinstance(node, ast.Dict):
        return any(_mentions_manifest_directly(value) for value in node.values)
    return False


def test_runs_stream_keeps_no_manifest_in_a_container():
    """The runs stream drops the model each iteration and never stores it."""
    source = _module_source()
    function = _function(source, "_runs_streamed")
    storing = {"append", "extend", "insert", "add", "update", "setdefault"}
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else getattr(node.func, "attr", "")
            )
            if name in storing:
                for argument in node.args:
                    assert not _mentions_manifest_directly(argument), ast.dump(node)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            assert not _mentions_manifest_directly(node.value), ast.dump(node)
        if isinstance(node, ast.Return) and node.value is not None:
            assert not _mentions_manifest_directly(node.value), ast.dump(node)
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            assert not _mentions_manifest_directly(node.value), ast.dump(node)
    loops = [node for node in ast.walk(function) if isinstance(node, ast.For)]
    assert any(
        isinstance(loop.iter, ast.Call)
        and isinstance(loop.iter.func, ast.Name)
        and loop.iter.func.id == "_streamed_manifests"
        for loop in loops
    ), ast.dump(function)
    deletes = [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Delete)
        and any(
            isinstance(target, ast.Name) and target.id == "manifest"
            for target in node.targets
        )
    ]
    assert deletes, "the runs stream must drop the model each iteration"


@pytest.mark.parametrize(
    "name,private",
    [
        ("cmd_compare", "_compare_streamed"),
        ("cmd_matrix", "_matrix_streamed"),
        ("cmd_runs", "_runs_streamed"),
        ("cmd_stats", "_stats_streamed"),
        ("cmd_leaderboard", "_leaderboard_streamed"),
    ],
)
def test_the_cli_route_calls_the_private_stream(name: str, private: str):
    source = Path(cli_module.__file__).read_text(encoding="utf-8")
    function = _function(source, name)
    names = [call.func.id for call in _calls(function, "_load_workspace_core")]
    assert len(names) == 1, name
    assert len(_calls(function, private)) == 1, (name, private)
    assert not _calls(function, "load_workspace"), name
    assert not _calls(function, "read_member_manifest"), name
    assert not _calls(function, "parse_manifest_source"), name
    assert not _calls(function, "_streamed_manifests"), name


def test_the_public_loader_and_type_are_unchanged():
    signature = inspect.signature(load_workspace)
    assert list(signature.parameters) == ["target"]
    assert signature.parameters["target"].default is inspect.Parameter.empty
    assert signature.return_annotation == "LoadedWorkspace"

    fields = [item.name for item in LoadedWorkspace.__dataclass_fields__.values()]
    assert fields == ["root", "path", "document", "members"]
    assert LoadedWorkspace.__dataclass_fields__["members"].default_factory is dict


def test_the_core_stays_private_and_unexported():
    assert hasattr(workspace_module, "_load_workspace_core")
    assert workspace_module._load_workspace_core.__name__.startswith("_")
    assert not hasattr(runevidence, "_load_workspace_core")
