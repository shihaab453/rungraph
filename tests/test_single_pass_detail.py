"""Single-pass ``graph --detail``: differential, contract and memory suite.

The design is ``docs/single-pass-detail-rfc.md``. This module is the
default-suite proof of sections 3, 4 and 6 plus the opt-in memory rows of
section 5. It compares raw stdout, stderr, exit, node and edge order and the
first-read snapshot against the pinned ``c699c12`` CLI, pins the non-write
mid-stream, capped-stdout write- and flush-failure and broken-pipe contracts, and
records memory rows without asserting a bound.

The mid-stream contract is scoped by the 2026-12-02 erratum in the design. A
non-write unhandled failure after the first byte keeps the partial document,
prints a stderr traceback, exits ``1`` and appends no error envelope. A failed
stdout write or flush is the write-failure case: the partial prefix and the
traceback stay, no envelope is appended, and the observed exit is ``120`` on
CPython 3.12 (never ``1``), because CPython retries the failed flush during
shutdown. Exit ``1`` is not promised for a failed stdout.

Each differential row runs the head CLI in a fresh child and the pinned base
CLI in a second fresh child at the same absolute fixture path. The base is
materialized by CI and exported through ``RUNEVIDENCE_DIFF_BASE_FULL_SET``; the
base SHA is pinned here. A set but invalid path fails; only an unset variable
skips locally.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

import runevidence.workspace as workspace_module
import runevidence.workspace_consumers as consumers_module
from runevidence.workspace import WORKSPACE_FILENAME, load_workspace
from runevidence.workspace_consumers import _graph_detail_stream
from runevidence.workspace_graph import build_graph

import scale_harness as harness
import scale_vectors as vectors
from scale_vectors import scale_fixtures  # noqa: F401 - pytest fixture

REPO = Path(__file__).resolve().parents[1]
HEAD_SRC = REPO / "src"
BASE_COMMIT = "c699c1277def97aa15eba313b0901631b5f376f8"
BASE_ENV = "RUNEVIDENCE_DIFF_BASE_FULL_SET"
TRACE_ENV = "RUNEVIDENCE_FULL_SET_TRACE"
MISMATCH_ENV = "RUNEVIDENCE_FULL_SET_MISMATCH"
MUTATE_ENV = "RUNEVIDENCE_FULL_SET_MUTATE_AFTER_FIRST"
DOCUMENT_ENV = "RUNEVIDENCE_FULL_SET_DOCUMENT"
INJECT_ENV = "RUNEVIDENCE_SINGLE_PASS_INJECT"
INJECT_AFTER_ENV = "RUNEVIDENCE_SINGLE_PASS_INJECT_AFTER"
SINGLE_PASS_ENV = "RUNEVIDENCE_SCALE_SINGLE_PASS"
SINGLE_PASS_REASON = f"set {SINGLE_PASS_ENV}=1 to run the single-pass scale rows"
single_pass = pytest.mark.skipif(
    os.environ.get(SINGLE_PASS_ENV) != "1", reason=SINGLE_PASS_REASON
)
posix_capped_stdout = pytest.mark.skipif(
    os.name != "posix",
    reason=(
        "the capped-stdout write-failure row needs POSIX RLIMIT_FSIZE; "
        "Windows has no per-file size cap that raises a write OSError"
    ),
)
posix_broken_pipe = pytest.mark.skipif(
    os.name != "posix",
    reason=(
        "Windows has no SIGPIPE; the delivered broken-pipe exit is POSIX pipe "
        "semantics"
    ),
)
CAPPED_STDOUT_LIMIT = 16_384
# A one-member detail document is 1,787 bytes, so it fits the TextIOWrapper
# buffer. At 600 bytes the row writes succeed into the buffer and the explicit
# route flush is the first failure, which is the shutdown-flush case.
SMALL_CAPPED_STDOUT_LIMIT = 600

ENVELOPE_KEYS = [
    "format",
    "version",
    "detail",
    "nodes",
    "edges",
    "context",
    "cycles",
    "unresolved",
    "exit_code",
]

# The measured LF-normalized byte counts of docs/single-pass-detail-rfc.md
# section 2. Windows text-layer CRLF is normalized only for literal checks.
EXPECTED_BYTES = {
    "basic6": 9_842,
    "cli-route": 5_984,
    "heavy-1": 361_840,
    "heavy-5": 1_808_496,
    "heavy-100": 36_166_576,
    "heavy-padded-100": 6_045_676,
    "rich-3": 502_601,
    "claims-rich": 8_091,
    "failed-duplicate": 4_250,
}


# --- fixture builders ------------------------------------------------------


def _manifest_document(index: int, *, schema: str = "0.2") -> dict:
    return {
        "schema_version": schema,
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


def _document_bytes(document: dict) -> bytes:
    return json.dumps(document, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _write_workspace(
    root: Path,
    entries: list[dict],
    documents: list[dict | bytes | str | None],
    *,
    claims: list[dict] | None = None,
    relationships: list[dict] | None = None,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    members = []
    for entry, document in zip(entries, documents):
        folder = root / entry["path"]
        folder.mkdir(parents=True, exist_ok=True)
        if document is None:
            (folder / "runevidence.json").unlink(missing_ok=True)
        elif isinstance(document, bytes):
            (folder / "runevidence.json").write_bytes(document)
        elif isinstance(document, str):
            (folder / "runevidence.json").write_text(document, encoding="utf-8")
        else:
            (folder / "runevidence.json").write_bytes(_document_bytes(document))
        members.append({key: entry[key] for key in ("id", "path") if key in entry})
    payload: dict = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": members,
    }
    if claims is not None:
        payload["claims"] = claims
    if relationships is not None:
        payload["relationships"] = relationships
    (root / WORKSPACE_FILENAME).write_bytes(_document_bytes(payload))


def _linear_entries(count: int) -> list[dict]:
    return [
        {"id": f"m{index:05d}", "path": f"member-{index:05d}"}
        for index in range(count)
    ]


def _basic(root: Path, count: int = 6) -> None:
    _write_workspace(
        root,
        _linear_entries(count),
        [_manifest_document(index) for index in range(count)],
    )


def _cli_route_fixture(root: Path) -> None:
    """The delivered tests/test_rungraph_cli.py:357 fixture, written directly."""
    manifest = {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "p"},
        "runs": [{"id": "r"}],
        "artifacts": [
            {"id": "data", "path": "data.csv", "sha256": "0" * 64, "size_bytes": 1}
        ],
        "results": [{"id": "acc", "run_id": "r", "name": "accuracy", "value": 0.9}],
        "evidence": [
            {"id": "claim", "claim": "data is intact", "supports": ["data"], "contradicts": []}
        ],
    }
    _write_workspace(
        root,
        [{"id": "prov-a", "path": "a"}, {"id": "prov-b", "path": "b"}],
        [manifest, manifest],
    )


def _claims_rich(root: Path) -> None:
    entries = _linear_entries(4)
    documents: list = [
        _manifest_document(0),
        "{not json",
        {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [{"id": "r0", "name": "Run"}],
            "results": [
                {"id": "dupe", "run_id": "r0", "name": "a", "value": 1.0},
                {"id": "dupe", "run_id": "r0", "name": "b", "value": 2.0},
            ],
        },
        {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [],
            "results": [],
        },
    ]
    claims = [
        {
            "id": "c1",
            "claim": "chain one",
            "supports": [
                {"member": "m00000", "id": "loss-0"},
                {"member": "m00000", "id": "r0"},
                {"member": "m00001", "id": "x"},
                {"member": "m00002", "id": "dupe"},
                {"member": "ghost", "id": "x"},
                {"claim": "c2"},
            ],
            "contradicts": [{"claim": "c3"}, {"member": "m00000", "id": "r0"}],
        },
        {"id": "c2", "claim": "chain two", "supports": [{"claim": "c1"}]},
        {"id": "c3", "claim": "unknown", "supports": [{"claim": "nope"}]},
        {
            "id": "c4",
            "claim": "empty member",
            "supports": [{"member": "m00003", "id": "x"}],
        },
    ]
    relationships = [
        {
            "id": "rel1",
            "type": "derived_from",
            "source": {"claim": "c1"},
            "target": {"member": "m00000", "id": "loss-0"},
        },
        {
            "id": "rel2",
            "type": "derived_from",
            "source": {"member": "m00001", "id": "x"},
            "target": {"claim": "c2"},
        },
        {
            "id": "rel3",
            "type": "derived_from",
            "source": {"member": "m00002", "id": "dupe"},
            "target": {"member": "m00000", "id": "loss-0"},
        },
        {
            "id": "rel4",
            "type": "derived_from",
            "source": {"member": "ghost", "id": "x"},
            "target": {"member": "m00000", "id": "loss-0"},
        },
    ]
    _write_workspace(root, entries, documents, claims=claims, relationships=relationships)


def _failed_duplicate(root: Path) -> None:
    entries = _linear_entries(5)
    documents: list = [
        _manifest_document(0),
        "{not json",
        {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [{"id": "r0", "name": "Run"}],
            "results": [
                {"id": "dupe", "run_id": "r0", "name": "a", "value": 1.0},
                {"id": "dupe", "run_id": "r0", "name": "b", "value": 2.0},
            ],
        },
        {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [],
            "artifacts": [],
            "results": [],
            "evidence": [],
            "relationships": [],
        },
        _manifest_document(4),
    ]
    _write_workspace(root, entries, documents)


def _read_failure(root: Path) -> None:
    """A readable first member, then a manifest over MAX_FILE_BYTES."""
    _write_workspace(root, _linear_entries(2), [_manifest_document(0), None])
    big = root / "member-00001" / "runevidence.json"
    with big.open("wb") as handle:
        handle.write(b"{" + b" " * (50 * 1024 * 1024))


def _reset(root: Path) -> None:
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)


# --- the child -------------------------------------------------------------


_CHILD = r"""
import sys

import full_set_child_bootstrap as bootstrap

counts = bootstrap.install()
try:
    import runevidence.rungraph_cli as cli_module

    _code = cli_module.main(sys.argv[1:])
finally:
    bootstrap.finish(counts)
raise SystemExit(_code)
"""


_INJECT_CHILD = r"""
import os
import sys

import full_set_child_bootstrap as bootstrap

counts = bootstrap.install()
mode = os.environ.get("RUNEVIDENCE_SINGLE_PASS_INJECT", "")
after = int(os.environ.get("RUNEVIDENCE_SINGLE_PASS_INJECT_AFTER", "9"))
state = {"calls": 0, "delivered": 0}


def boom():
    if mode == "workspace":
        from runevidence.workspace import WorkspaceError

        raise WorkspaceError("injected detail-stream failure")
    raise RuntimeError("injected mid-stream failure")


import runevidence.workspace_consumers as consumers

real = getattr(consumers, "_node_detail_from", None)
if real is not None:

    def wrapped(manifest, document, node, lookup=None):
        state["calls"] += 1
        if state["calls"] > after:
            boom()
        return real(manifest, document, node, lookup)

    consumers._node_detail_from = wrapped
else:
    # Capture the delivered function before rebinding it. Calling
    # ``consumers._node_detail`` inside ``wrapped`` would reach this wrapper
    # again and recurse to the call threshold instead of the real base body.
    real = getattr(consumers, "_node_detail", None)
    assert real is not None, "the base has no _node_detail to inject into"

    def wrapped(loaded, node):
        state["calls"] += 1
        if state["calls"] > after:
            boom()
        result = real(loaded, node)
        state["delivered"] += 1
        return result

    consumers._node_detail = wrapped

try:
    import runevidence.rungraph_cli as cli_module

    _code = cli_module.main(sys.argv[1:])
finally:
    counts["node_detail_calls"] = state["calls"]
    counts["node_detail_delivered"] = state["delivered"]
    bootstrap.finish(counts)
raise SystemExit(_code)
"""


def _environment(source_root: Path) -> dict[str, str]:
    environment = dict(os.environ)
    existing = environment.get("PYTHONPATH")
    parts = [
        str(source_root / "src"),
        str(REPO / "tests"),
        str(source_root / "packages" / "runevidence-tensorboard" / "src"),
    ]
    if existing:
        parts.append(existing)
    environment["PYTHONPATH"] = os.pathsep.join(parts)
    return environment


def _snapshot(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            files[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return files


@dataclass(frozen=True)
class Result:
    returncode: int
    stdout: bytes
    stderr: bytes
    counts: dict
    before: dict[str, str]
    after: dict[str, str]


def _invoke(
    source_root: Path,
    arguments: list[str],
    *,
    root: Path,
    trace_path: Path,
    mismatch: Path | None = None,
    mutate: Path | None = None,
    timeout: float = 300,
) -> Result:
    if trace_path.exists():
        trace_path.unlink()
    environment = _environment(source_root)
    environment[TRACE_ENV] = str(trace_path)
    environment[DOCUMENT_ENV] = str(root / WORKSPACE_FILENAME)
    if mismatch is not None:
        environment[MISMATCH_ENV] = str(mismatch)
    if mutate is not None:
        environment[MUTATE_ENV] = str(mutate)
    completed = subprocess.run(
        [sys.executable, "-c", _CHILD, *arguments],
        cwd=str(root.parent),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )
    counts = (
        json.loads(trace_path.read_text(encoding="utf-8"))
        if trace_path.exists()
        else {}
    )
    return Result(
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        counts=counts,
        before={},
        after={},
    )


def _pair(
    build: Callable[[Path], None],
    arguments: Callable[[Path], list[str]],
    directory: Path,
    *,
    mismatch_member: str | None = None,
    mutate_member: str | None = None,
) -> tuple[Result, Result]:
    head_update = {}
    base_update = {}
    root = directory / "fixture"
    _reset(root)
    build(root)
    if mismatch_member is not None:
        head_update["mismatch"] = root / f"member-{mismatch_member}" / "runevidence.json"
    if mutate_member is not None:
        head_update["mutate"] = root / f"member-{mutate_member}" / "runevidence.json"
    before_head = _snapshot(root)
    head = _invoke(
        REPO,
        arguments(root),
        root=root,
        trace_path=directory / "trace-head.json",
        **head_update,
    )
    after_head = _snapshot(root)
    _reset(root)
    build(root)
    if mismatch_member is not None:
        base_update["mismatch"] = root / f"member-{mismatch_member}" / "runevidence.json"
    if mutate_member is not None:
        base_update["mutate"] = root / f"member-{mutate_member}" / "runevidence.json"
    before_base = _snapshot(root)
    base = _invoke(
        _base_root(),
        arguments(root),
        root=root,
        trace_path=directory / "trace-base.json",
        **base_update,
    )
    after_base = _snapshot(root)
    return (
        Result(head.returncode, head.stdout, head.stderr, head.counts, before_head, after_head),
        Result(base.returncode, base.stdout, base.stderr, base.counts, before_base, after_base),
    )


# --- the pinned base -------------------------------------------------------


def _git_root() -> Path | None:
    value = os.environ.get(BASE_ENV)
    if not value:
        return None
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
    assert resolved.stdout.strip() == BASE_COMMIT, (
        f"base HEAD {resolved.stdout.strip()} is not {BASE_COMMIT}"
    )
    return root.resolve()


@pytest.fixture(scope="session")
def base_root() -> Path:
    root = _git_root()
    if root is None:
        pytest.skip(f"{BASE_ENV} is unset; the base-source arm runs in CI")
    return root


def _base_root() -> Path:
    root = _git_root()
    if root is None:
        pytest.skip(f"{BASE_ENV} is unset; the base-source arm runs in CI")
    return root


# --- shared assertions -----------------------------------------------------


def _assert_equal(head: Result, base: Result) -> dict:
    assert head.returncode == base.returncode
    assert head.stdout == base.stdout
    assert head.stderr == base.stderr
    return json.loads(head.stdout)


def _lf(data: bytes, windows: bool | None = None) -> bytes:
    """Normalize the child's Windows text-layer CRLF for literal byte checks.

    CPython's Windows ``TextIOWrapper`` translates every ``\\n`` the child
    writes to ``\\r\\n``, on both the head and the pinned base. Head-vs-base
    equality stays raw; only literal LF counts and prefixes normalize. Pass
    ``windows`` explicitly to exercise the branch off Windows.
    """
    if windows is None:
        windows = os.name == "nt"
    if windows:
        return data.replace(b"\r\n", b"\n")
    assert b"\r" not in data, "POSIX output must not contain CR"
    return data


def test_the_lf_helper_normalizes_windows_crlf_and_rejects_it_on_posix():
    """The Windows text-layer branch runs in the default Linux suite."""
    crlf = b'{\r\n  "format": "rungraph-graph"\r\n}'
    lf = b'{\n  "format": "rungraph-graph"\n}'
    assert _lf(crlf, windows=True) == lf
    assert _lf(lf, windows=False) == lf
    with pytest.raises(AssertionError, match="must not contain CR"):
        _lf(crlf, windows=False)
    if os.name == "nt":
        assert _lf(crlf) == lf
    else:
        assert _lf(lf) == lf


def _assert_first_read_snapshot(head: Result, base: Result) -> None:
    assert head.counts["first_read_sha256"] == base.counts["first_read_sha256"]
    assert head.counts["first_digest"] == base.counts["first_digest"]
    for path, digest in head.counts["parser_source_sha256"].items():
        assert head.counts["first_read_sha256"][path] == digest, path


def _assert_envelope(payload: dict) -> None:
    assert list(payload) == ENVELOPE_KEYS
    assert payload["format"] == "rungraph-graph"
    assert payload["version"] == "0.1"
    assert payload["detail"] is True


def _assert_order_matches_the_model(root: Path, payload: dict) -> None:
    loaded = load_workspace(root)
    graph = build_graph(loaded)
    assert [node["id"] for node in payload["nodes"]] == list(graph.nodes)
    assert [
        (edge["source"], edge["target"], edge["relation"], edge["origin"])
        for edge in payload["edges"]
    ] == [
        (edge.source, edge.target, edge.relation, edge.origin) for edge in graph.edges
    ]
    assert payload["context"] == graph.context
    assert payload["cycles"] == graph.cycles
    assert payload["unresolved"] == graph.unresolved


# --- differential cells ----------------------------------------------------


DIFFERENTIAL_CELLS = (
    ("basic6", lambda root: _basic(root, 6)),
    ("cli-route", _cli_route_fixture),
    ("heavy-1", lambda root: vectors.build_full_set_heavy(root, 1)),
    ("heavy-5", lambda root: vectors.build_full_set_heavy(root, 5)),
    ("heavy-100", lambda root: vectors.build_full_set_heavy(root, 100)),
    ("heavy-padded-100", lambda root: vectors.build_full_set_heavy_padded(root, 100)),
    ("rich-3", lambda root: vectors.build_full_set_rich(root, 3)),
    ("claims-rich", _claims_rich),
    ("failed-duplicate", _failed_duplicate),
)
SMALL_CELLS = {"basic6", "cli-route", "claims-rich", "failed-duplicate", "rich-3"}


@pytest.mark.parametrize(
    "name,build", DIFFERENTIAL_CELLS, ids=[item[0] for item in DIFFERENTIAL_CELLS]
)
def test_the_detail_route_matches_the_pinned_base(
    name: str, build: Callable[[Path], None], base_root: Path, tmp_path: Path
):
    """Raw stdout, stderr, exit, order and the first-read snapshot match."""
    head, base = _pair(
        build, lambda root: ["graph", str(root), "--detail"], tmp_path
    )
    payload = _assert_equal(head, base)
    assert len(_lf(head.stdout)) == EXPECTED_BYTES[name], (
        name,
        len(_lf(head.stdout)),
    )
    _assert_envelope(payload)
    _assert_first_read_snapshot(head, base)
    if name in SMALL_CELLS:
        _assert_order_matches_the_model(tmp_path / "fixture", payload)
    assert head.after == head.before, name
    assert base.after == base.before, name


def test_the_basic_cell_reads_and_parses_once_per_member(
    base_root: Path, tmp_path: Path
):
    """Six members: 6 reads and 6 parses on the head, 12 and 12 on the base."""
    head, base = _pair(_basic, lambda root: ["graph", str(root), "--detail"], tmp_path)
    _assert_equal(head, base)
    assert head.counts["read_member_manifest"] == 6
    assert head.counts["parse_manifest_source"] == 6
    assert head.counts["document_reads"] == 1
    assert base.counts["read_member_manifest"] == 12
    assert base.counts["parse_manifest_source"] == 12
    assert base.counts["document_reads"] == 1
    assert len(head.counts["trace"]) == 13
    assert len(base.counts["trace"]) == 25
    assert head.counts["trace"] == base.counts["trace"][:13]


def test_the_read_failure_after_a_good_member_matches(base_root: Path, tmp_path: Path):
    """An over-cap manifest after a good member: failed node, no data, exit 0."""
    head, base = _pair(_read_failure, lambda root: ["graph", str(root), "--detail"], tmp_path)
    payload = _assert_equal(head, base)
    assert head.returncode == 0
    assert head.stderr == b""
    failed = next(node for node in payload["nodes"] if node["id"] == "member:m00001")
    assert "data" not in failed
    assert failed["kind"] == "member"
    assert head.counts["read_member_manifest"] == 2
    assert head.counts["parse_manifest_source"] == 1
    assert head.after == head.before
    assert base.after == base.before


def test_the_inert_second_read_digest_cell(base_root: Path, tmp_path: Path):
    """The delivered second-read hook never fires on the head's single read."""
    head, base = _pair(
        _basic,
        lambda root: ["graph", str(root), "--detail"],
        tmp_path,
        mismatch_member="00002",
    )
    payload = _assert_equal(head, base)
    target = str(tmp_path / "fixture" / "member-00002" / "runevidence.json")
    assert head.counts["reads_by_path"][target] == 1
    assert base.counts["reads_by_path"][target] == 2
    assert head.after == head.before
    assert base.after != base.before
    assert len(_lf(head.stdout)) == EXPECTED_BYTES["basic6"]
    assert payload["detail"] is True


def test_the_replacement_first_read_mutation_cell(base_root: Path, tmp_path: Path):
    """Mutating after the first read: both sides emit the pre-mutation snapshot."""
    head, base = _pair(
        _basic,
        lambda root: ["graph", str(root), "--detail"],
        tmp_path,
        mutate_member="00002",
    )
    _assert_equal(head, base)
    target = str(tmp_path / "fixture" / "member-00002" / "runevidence.json")
    assert head.counts["reads_by_path"][target] == 1
    assert base.counts["reads_by_path"][target] == 2
    assert head.counts["first_digest"][target] == head.before[
        "member-00002/runevidence.json"
    ]
    assert head.counts["parser_source_sha256"][target] == head.counts[
        "first_read_sha256"
    ][target]
    assert head.counts["parser_source_sha256"][target] == head.before[
        "member-00002/runevidence.json"
    ]
    assert head.after != head.before
    assert base.after != base.before
    assert b'"value": 2.0' in head.stdout
    assert b'"value": 9.0' not in head.stdout
    assert len(_lf(head.stdout)) == EXPECTED_BYTES["basic6"]


def test_detail_json_fail_on_unresolved_and_empty_tail_arrays(
    base_root: Path, tmp_path: Path
):
    """Exit 1 and exit_code last; empty context, cycles and unresolved are []."""
    head, base = _pair(
        _claims_rich,
        lambda root: ["graph", str(root), "--detail", "--fail-on-unresolved"],
        tmp_path,
    )
    payload = _assert_equal(head, base)
    assert head.returncode == 1
    _assert_envelope(payload)
    assert payload["exit_code"] == 1
    assert payload["detail"] is True
    assert head.stdout.endswith(b"\n")
    assert list(payload)[-1] == "exit_code"

    head, base = _pair(_basic, lambda root: ["graph", str(root), "--detail"], tmp_path)
    payload = _assert_equal(head, base)
    assert payload["context"] == []
    assert payload["cycles"] == []
    assert payload["unresolved"] == []
    assert payload["exit_code"] == 0


# --- mid-stream, capped-stdout and broken-pipe contract -------------------


def _injected(
    source_root: Path,
    root: Path,
    directory: Path,
    *,
    mode: str,
    after: int,
    label: str,
) -> subprocess.CompletedProcess:
    environment = _environment(source_root)
    environment[INJECT_ENV] = mode
    environment[INJECT_AFTER_ENV] = str(after)
    environment[TRACE_ENV] = str(directory / f"trace-{label}.json")
    environment[DOCUMENT_ENV] = str(root / WORKSPACE_FILENAME)
    return subprocess.run(
        [sys.executable, "-c", _INJECT_CHILD, "graph", str(root), "--detail"],
        cwd=str(root.parent),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )


def test_a_mid_stream_failure_keeps_partial_stdout_and_no_envelope(tmp_path: Path):
    """A non-write failure on the third member: two member rows, exit 1, no envelope.

    The RFC injects the failure on the third member after two complete member
    blocks. This fixture calls ``_basic(root, 6)`` and injects on the third
    member's first node, so the prefix carries exactly two member rows. The
    LF-normalized byte count on this fixture is 1,553; the exact bytes are
    fixture-specific and are not the RFC's 2,177, which came from a different
    fixture.
    """
    root = tmp_path / "fixture"
    _reset(root)
    _basic(root, 6)
    head = _injected(REPO, root, tmp_path, mode="runtime", after=6, label="head")
    assert head.returncode == 1
    assert head.stdout
    assert b'"format": "rungraph-graph"' in head.stdout
    assert _lf(head.stdout).count(b'"kind": "member"') == 2
    assert len(_lf(head.stdout)) == 1_553
    assert not head.stdout.endswith(b"}\n")
    with pytest.raises(json.JSONDecodeError):
        json.loads(head.stdout)
    assert b"Traceback (most recent call last)" in head.stderr
    assert b'"format": "rungraph-error"' not in head.stdout

    base = _injected(_base_root(), root, tmp_path, mode="runtime", after=6, label="base")
    assert base.returncode == 1
    assert base.stdout == b""
    assert b"Traceback (most recent call last)" in base.stderr
    assert b'"format": "rungraph-error"' not in base.stdout
    # The base wrapper must reach the delivered ``_node_detail`` on every call
    # before the injected threshold. A recursive wrapper would deliver none and
    # still exit 1 with no bytes, so this count is the actual fix proof.
    base_trace = json.loads(
        (tmp_path / "trace-base.json").read_text(encoding="utf-8")
    )
    assert base_trace["node_detail_calls"] == 7
    assert base_trace["node_detail_delivered"] == 6


def test_a_workspace_error_after_the_first_byte_is_reraises(tmp_path: Path):
    """cmd_graph turns a post-byte WorkspaceError into a RuntimeError."""
    root = tmp_path / "fixture"
    _reset(root)
    _basic(root, 6)
    head = _injected(REPO, root, tmp_path, mode="workspace", after=0, label="head")
    assert head.returncode == 1
    assert _lf(head.stdout) == b'{\n  "format": "rungraph-graph",\n  "version": "0.1",\n  "detail": true,\n  "nodes": ['
    assert b"detail stream failed after output began" in head.stderr
    assert b"Traceback (most recent call last)" in head.stderr
    assert b'"format": "rungraph-error"' not in head.stdout


@posix_capped_stdout
def test_a_capped_stdout_write_failure_keeps_partial_stdout_and_no_envelope(
    tmp_path: Path,
):
    """A failed row write: partial JSON, stderr traceback, no envelope, exit 120.

    The 2026-12-02 erratum scopes exit ``1`` to non-write failures. Under a
    16,384-byte stdout cap the row write raises ``OSError`` (EFBIG), so the
    partial prefix and the traceback stay, no error envelope is appended, and
    the observed exit is ``120`` on CPython 3.12, not ``1``.
    """
    import resource

    root = tmp_path / "fixture"
    _reset(root)
    _basic(root, 20)
    output = tmp_path / "capped-stdout.json"

    def cap_stdout() -> None:
        resource.setrlimit(
            resource.RLIMIT_FSIZE, (CAPPED_STDOUT_LIMIT, CAPPED_STDOUT_LIMIT)
        )

    with output.open("wb") as stream:
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "runevidence.rungraph_cli",
                "graph",
                str(root),
                "--detail",
            ],
            cwd=str(root.parent),
            env=_environment(REPO),
            stdout=stream,
            stderr=subprocess.PIPE,
            preexec_fn=cap_stdout,
            timeout=120,
            check=False,
        )

    partial = output.read_bytes()
    stderr = completed.stderr
    assert partial, "the capped stdout keeps a non-empty partial prefix"
    assert len(partial) == CAPPED_STDOUT_LIMIT, len(partial)
    assert partial.startswith(b'{\n  "format": "rungraph-graph"')
    assert not partial.endswith(b"}\n")
    with pytest.raises(json.JSONDecodeError):
        json.loads(partial)
    assert b"Traceback (most recent call last)" in stderr
    assert b"OSError" in stderr
    assert b"File too large" in stderr
    assert b'"format": "rungraph-error"' not in partial
    # CPython 3.12 reports the shutdown flush retry as 120. Older CPythons
    # surface the propagated write OSError with their own nonzero code; the
    # scoped contract promises the observed nonzero, never exit 1 on 3.12.
    if sys.version_info[:2] == (3, 12):
        assert completed.returncode == 120
        assert completed.returncode != 1
    else:
        assert completed.returncode != 0


@posix_capped_stdout
def test_a_capped_stdout_flush_failure_keeps_partial_stdout_and_no_envelope(
    tmp_path: Path,
):
    """A flush-time failure: the route flush surfaces the OSError with a traceback.

    A one-member detail document is 1,787 bytes, so it fits the
    ``TextIOWrapper`` buffer. Under a 600-byte stdout cap every row write
    succeeds into the buffer and the first failure is the explicit route flush
    after the closing brace. Without that flush the failure would land in
    CPython's interpreter-shutdown flush, where stderr carries only
    ``Exception ignored in`` and the ``OSError``, not a full traceback.
    """
    import resource

    root = tmp_path / "fixture"
    _reset(root)
    _basic(root, 1)
    output = tmp_path / "capped-flush-stdout.json"

    def cap_stdout() -> None:
        resource.setrlimit(
            resource.RLIMIT_FSIZE,
            (SMALL_CAPPED_STDOUT_LIMIT, SMALL_CAPPED_STDOUT_LIMIT),
        )

    with output.open("wb") as stream:
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "runevidence.rungraph_cli",
                "graph",
                str(root),
                "--detail",
            ],
            cwd=str(root.parent),
            env=_environment(REPO),
            stdout=stream,
            stderr=subprocess.PIPE,
            preexec_fn=cap_stdout,
            timeout=120,
            check=False,
        )

    partial = output.read_bytes()
    stderr = completed.stderr
    assert len(partial) == SMALL_CAPPED_STDOUT_LIMIT, len(partial)
    assert partial.startswith(b'{\n  "format": "rungraph-graph"')
    assert not partial.endswith(b"}\n")
    with pytest.raises(json.JSONDecodeError):
        json.loads(partial)
    assert b"Traceback (most recent call last)" in stderr
    assert b"OSError" in stderr
    assert b"File too large" in stderr
    assert b'"format": "rungraph-error"' not in partial
    if sys.version_info[:2] == (3, 12):
        assert completed.returncode == 120
        assert completed.returncode != 1
    else:
        assert completed.returncode != 0


def _read_exactly(handle, count: int) -> bytes:
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = os.read(handle.fileno(), remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


@posix_broken_pipe
def test_broken_pipe_is_sigpipe_on_both_sides(base_root: Path, tmp_path: Path):
    """heavy 100 into a 4,096-byte reader: SIGPIPE, 141, empty stderr."""
    root = tmp_path / "fixture"
    _reset(root)
    vectors.build_full_set_heavy(root, 100)
    for source_root, label in ((REPO, "head"), (base_root, "base")):
        environment = _environment(source_root)
        process = subprocess.Popen(
            [sys.executable, "-m", "runevidence.rungraph_cli", "graph", str(root), "--detail"],
            cwd=str(root.parent),
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert process.stdout is not None and process.stderr is not None
        captured = _read_exactly(process.stdout, 4096)
        process.stdout.close()
        stderr = process.stderr.read()
        code = process.wait(timeout=60)
        assert len(captured) == 4096, (label, len(captured))
        assert code == -signal.SIGPIPE, (label, code)
        assert stderr == b"", (label, stderr)
        assert b'"format": "rungraph-error"' not in captured, label


# --- the near-cap lookup and the 16,000-result three-way row ---------------


def test_the_16000_result_row_is_byte_identical_three_ways(
    base_root: Path, tmp_path: Path, monkeypatch
):
    """Base scan, head scan (lookup=None) and head lookup emit the same bytes.

    The in-process control writes through an ``io.TextIOWrapper`` over
    ``io.BytesIO`` with ``newline=None``, the same text-layer behavior as
    ``sys.stdout``, so the raw comparison holds on Windows too. No LF
    normalization enters this three-way equality.
    """
    root = tmp_path / "fixture"
    _reset(root)
    vectors.build_full_set_near_cap(root, result_count=16_000)
    head = _invoke(
        REPO,
        ["graph", str(root), "--detail"],
        root=root,
        trace_path=tmp_path / "trace-head.json",
    )
    base = _invoke(
        base_root,
        ["graph", str(root), "--detail"],
        root=root,
        trace_path=tmp_path / "trace-base.json",
    )
    assert head.returncode == base.returncode == 0
    assert head.stdout == base.stdout

    monkeypatch.setattr(consumers_module, "_first_match_lookup", lambda manifest: None)
    raw = io.BytesIO()
    wrapper = io.TextIOWrapper(raw, encoding="utf-8", newline=None)
    with contextlib.redirect_stdout(wrapper):
        _root, _path, document, members = workspace_module._load_workspace_core(root)
        code = _graph_detail_stream(_root, document, members)
    assert code == 0
    wrapper.flush()
    middle = raw.getvalue()
    assert middle == base.stdout == head.stdout


@single_pass
@pytest.mark.scale
def test_the_near_cap_row_completes_with_the_lookup(
    scale_fixtures, base_root: Path
):
    """The head completes near-cap; the base's declared outcome is 0 bytes at 60 s."""
    root = scale_fixtures.discover_root(
        "single-pass-near-cap", vectors.build_full_set_near_cap
    )
    report = _plain_measure(
        scale_fixtures,
        "single-pass-plain-near-cap",
        root,
        members=2,
        trace=False,
        operation_deadline_s=120,
    )
    facts = _record(report, members=2)
    assert facts["output_bytes"] == 507_914_167, facts
    assert report["seconds"] <= 120, report
    print(
        f"single-pass near-cap head: {facts['output_bytes']} B in "
        f"{report['seconds']:.1f} s, delta {report['delta_mb']:.3f} MiB"
    )

    base_path = root.parent / "single-pass-near-cap-base.json"
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        with base_path.open("wb") as handle:
            subprocess.run(
                [sys.executable, "-m", "runevidence.rungraph_cli", "graph", str(root), "--detail"],
                cwd=str(root.parent),
                env=_environment(base_root),
                stdout=handle,
                stderr=subprocess.PIPE,
                timeout=60,
                check=False,
            )
    assert base_path.stat().st_size == 0
    assert time.monotonic() - started >= 60
    print("single-pass near-cap base: 0 B, 60 s deadline, no route exit code")


# --- AST pins --------------------------------------------------------------


def _module_function(module, name: str) -> ast.FunctionDef:
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{module.__name__}.{name} is not a module-level function")


def test_the_detail_body_never_names_or_raises_workspace_error():
    node = _module_function(consumers_module, "_graph_detail_body")
    for item in ast.walk(node):
        if isinstance(item, ast.Name):
            assert item.id != "WorkspaceError"
        if isinstance(item, ast.Attribute):
            assert item.attr != "WorkspaceError"
        if isinstance(item, ast.Constant):
            assert item.value != "WorkspaceError"


def test_the_claim_branch_precedes_the_manifest_none_check():
    node = _module_function(consumers_module, "_node_detail_from")
    claim_index = None
    manifest_index = None
    for index, statement in enumerate(node.body):
        if not isinstance(statement, ast.If):
            continue
        if isinstance(statement.test, ast.Compare):
            left = statement.test.left
            comparators = statement.test.comparators
            if (
                isinstance(left, ast.Attribute)
                and left.attr == "kind"
                and comparators
                and isinstance(comparators[0], ast.Constant)
                and comparators[0].value == "claim"
            ):
                claim_index = index
            if (
                isinstance(left, ast.Name)
                and left.id == "manifest"
                and comparators
                and isinstance(comparators[0], ast.Constant)
                and comparators[0].value is None
            ):
                manifest_index = index
    assert claim_index is not None
    assert manifest_index is not None
    assert claim_index < manifest_index


def test_the_detail_seam_list_is_the_four_stage_route():
    from test_scale_memory import _full_set_stages

    assert _full_set_stages("graph-detail", ("full",)) == [
        "core",
        "before_emit",
        "graph",
        "after_emit",
    ]


# --- opt-in memory rows (section 5) ---------------------------------------


def _plain_measure(
    scale_fixtures,
    name: str,
    root: Path,
    *,
    members: int,
    trace: bool,
    operation_deadline_s: float,
    prepare_budget_s: float = 300,
) -> dict:
    spec = {
        "vector": "full_set",
        "root": str(root),
        "route": "graph-detail",
        "members": members,
        "trace": trace,
        "operation_deadline_s": operation_deadline_s,
    }
    spec_path = scale_fixtures.write_spec(name, spec)
    return harness.run_child(
        spec_path,
        time.monotonic() + prepare_budget_s,
        operation_deadline_s,
    )


def _record(report: dict, *, members: int) -> dict:
    from test_scale_memory import _record_only_full_set

    return _record_only_full_set(
        report, route="graph-detail", members=members, arms=("full",)
    )


MEMORY_HEAVY = (100, 250, 1_000)


@single_pass
@pytest.mark.scale
@pytest.mark.parametrize("members", MEMORY_HEAVY, ids=[str(item) for item in MEMORY_HEAVY])
def test_the_plain_detail_memory_rows(scale_fixtures, members):
    """Fresh-child plain VmHWM rows, tracemalloc off, no peak asserted."""
    root = scale_fixtures.discover_root(
        f"single-pass-heavy-{members}",
        lambda path: vectors.build_full_set_heavy(path, members),
    )
    report = _plain_measure(
        scale_fixtures,
        f"single-pass-plain-heavy-{members}",
        root,
        members=members,
        trace=False,
        operation_deadline_s=300 if members == 1_000 else 120,
    )
    _record(report, members=members)
    assert report["seconds"] <= (300 if members == 1_000 else 120), report


@single_pass
@pytest.mark.scale
def test_the_plain_rich_1000_memory_row(scale_fixtures):
    """The graph-bound rich 1,000 row: about 281.6 MiB, record-only."""
    root = scale_fixtures.discover_root(
        "single-pass-rich-1000", lambda path: vectors.build_full_set_rich(path, 1_000)
    )
    report = _plain_measure(
        scale_fixtures,
        "single-pass-plain-rich-1000",
        root,
        members=1_000,
        trace=False,
        operation_deadline_s=300,
    )
    _record(report, members=1_000)
    assert report["seconds"] <= 300, report


@single_pass
@pytest.mark.scale
def test_the_instrumented_tracemalloc_row_is_separate(scale_fixtures):
    """The delivered instrumented row is recorded apart from the plain table."""
    root = scale_fixtures.discover_root(
        "single-pass-traced-100", lambda path: vectors.build_full_set_heavy(path, 100)
    )
    report = _plain_measure(
        scale_fixtures,
        "single-pass-traced-heavy-100",
        root,
        members=100,
        trace=True,
        operation_deadline_s=120,
    )
    _record(report, members=100)
    print(
        f"single-pass instrumented heavy 100: delta {report['delta_mb']:.3f} MiB, "
        f"{report['seconds']:.1f} s (tracemalloc on, not a plain VmHWM row)"
    )


@single_pass
@pytest.mark.scale
def test_the_declared_rich_10000_row_is_cannot_run(scale_fixtures):
    """The rich 10,000 build is declared cannot-run, never silently skipped."""
    def declared(path):
        raise harness.SessionBuildDeadline(
            "declared cannot-run: the rich 10,000 fixture build exceeds the 300 s "
            "session budget; the arithmetic route is about 2.75 GiB against the "
            "2.38 GiB child ceiling"
        )

    with pytest.raises(harness.SessionBuildDeadline):
        scale_fixtures.discover_root("single-pass-rich-10000", declared)
    print(
        "single-pass rich 10000: declared cannot-run (SessionBuildDeadline), not "
        "attempted; about 2.75 GiB arithmetic"
    )
