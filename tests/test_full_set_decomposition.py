"""Full-set decomposition: differential, completeness and retention suite.

The design is ``docs/full-set-decomposition-rfc.md``. This module is the
default-suite proof of sections 3, 4, 6 and 7. It asserts raw bytes, ordered
I/O traces, load counts, index fields, release at parse entry and a fixed-N
``tracemalloc`` band. It never asserts a memory budget.

Each differential row runs the head CLI in a fresh child and the pinned
``c699c12`` CLI in a second fresh child at the same absolute fixture path. The
base is materialized by CI and exported through
``RUNEVIDENCE_DIFF_BASE_FULL_SET``; the base SHA is pinned here and the CI step
asserts the worktree HEAD before any child runs. A set but invalid path fails;
only an unset variable skips locally.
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
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Callable

import pytest

import runevidence
import runevidence._workspace_index as index_module
import runevidence.rungraph_cli as cli_module
import runevidence.workspace as workspace_module
import runevidence.workspace_consumers as consumers_module
import runevidence.workspace_graph as graph_module
from runevidence._workspace_index import (
    _MemberIndex,
    _index_members,
    _member_index,
    _model_views,
)
from runevidence.models import RelationshipType
from runevidence.workspace import (
    LoadedWorkspace,
    WORKSPACE_FILENAME,
    load_workspace,
)
from runevidence.workspace_consumers import graph_data, report_data
from runevidence.workspace_graph import (
    _build_graph_core,
    _claim_states_core,
    _run_member_checks_core,
    build_graph,
    claim_states,
    run_member_checks,
)

REPO = Path(__file__).resolve().parents[1]
HEAD_SRC = REPO / "src"
BASE_COMMIT = "c699c1277def97aa15eba313b0901631b5f376f8"
BASE_ENV = "RUNEVIDENCE_DIFF_BASE_FULL_SET"
TRACE_ENV = "RUNEVIDENCE_FULL_SET_TRACE"
MISMATCH_ENV = "RUNEVIDENCE_FULL_SET_MISMATCH"
DOCUMENT_ENV = "RUNEVIDENCE_FULL_SET_DOCUMENT"
PIN_BAND_BYTES = 8 * 1024 * 1024
INDEX_FIELDS = [
    "member_id",
    "path",
    "error",
    "readable",
    "schema_version",
    "digest",
    "project",
    "runs",
    "artifacts",
    "results",
    "evidence",
    "relationships",
    "objects",
    "duplicates",
]


# --- fixture builders ------------------------------------------------------


def _manifest_document(index: int, *, run_without_name: bool = False) -> dict:
    runs = [{"id": "r0", "name": "Run"}]
    if run_without_name:
        runs.append({"id": "r1"})
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": runs,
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


def _rich_manifest(index: int) -> dict:
    return {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r0", "name": "Run"}, {"id": "r1"}],
        "artifacts": [
            {"id": "a0", "path": "data.txt", "run_id": "r0"},
            {"id": "a1", "path": "data.txt"},
        ],
        "results": [
            {
                "id": "x0",
                "run_id": "r0",
                "name": "loss",
                "value": 1.0,
                "artifact_id": "a0",
            },
            {"id": "x1", "run_id": "r1", "name": "acc", "value": 0.5},
            {
                "id": "x2",
                "run_id": "r0",
                "name": "aux",
                "value": 2.0,
                "artifact_id": "a1",
            },
        ],
        "evidence": [
            {
                "id": "e0",
                "claim": "loss is low",
                "supports": ["x0", "a0", "r0"],
                "contradicts": ["x1"],
            },
            {"id": "e1", "claim": "acc is high", "supports": ["x1"]},
        ],
        "relationships": [
            {"source": "a0", "target": "a1", "type": "derived_from"},
            {"source": "a0", "target": "r0", "type": "input_to"},
            {"source": "x2", "target": "a0", "type": "reported_in"},
        ],
    }


def _rich(root: Path, count: int = 6) -> None:
    documents = [_rich_manifest(index) for index in range(count)]
    _write_workspace(root, _linear_entries(count), documents)
    for index in range(count):
        (root / f"member-{index:05d}" / "data.txt").write_text("data\n", encoding="utf-8")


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


def _one_member(root: Path) -> None:
    _basic(root, 1)


def _empty_members(root: Path) -> None:
    _write_workspace(root, [], [])


def _zero_byte(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / WORKSPACE_FILENAME).write_bytes(b"")


def _missing_manifest(root: Path) -> None:
    _basic(root)
    (root / "member-00003" / "runevidence.json").unlink()


def _baseline_variant(root: Path, base: Path, variant: str, count: int = 4) -> None:
    """Copy the basic target into ``base`` and apply one baseline variant."""
    entries = _linear_entries(count)
    documents = [_manifest_document(index) for index in range(count)]
    if variant == "identical":
        _write_workspace(base, entries, documents)
    elif variant == "changed":
        changed = [_manifest_document(index) for index in range(count)]
        changed[2]["results"][0]["value"] = 99.0
        _write_workspace(base, entries, changed)
    elif variant == "re-keyed":
        rekeyed = [
            {"id": f"b{index:05d}", "path": f"member-{index:05d}"}
            for index in range(count)
        ]
        _write_workspace(base, rekeyed, documents)
    elif variant == "re-pathed":
        repathed = [
            {"id": f"m{index:05d}", "path": f"base-{index:05d}"}
            for index in range(count)
        ]
        _write_workspace(base, repathed, documents)
    elif variant == "baseline-missing":
        missing = [_manifest_document(index) for index in range(count)]
        missing[2] = "{not json"
        _write_workspace(base, entries, missing)
    else:  # pragma: no cover - parametrization is closed
        raise AssertionError(variant)


def _baseline_fixture(variant: str) -> Callable[[Path], None]:
    def build(root: Path) -> None:
        _basic(root, 4)
        _baseline_variant(root, root / "baseline", variant)

    return build


def _baseline_deep_metadata(depth: int = 300) -> dict:
    nested: dict = {"x": 1}
    for _ in range(depth):
        nested = {"n": nested}
    return nested


def _baseline_edge(root: Path, variant: str) -> None:
    """One small edge shape for the streamed baseline rows."""

    def manifest(index: int, *, value: float = 1.0, metadata: dict | None = None) -> dict:
        document = _manifest_document(index)
        document["results"][0]["value"] = value
        if metadata is not None:
            document["project"]["metadata"] = metadata
        return document

    base = root / "baseline"
    if variant == "added":
        _write_workspace(root, [{"id": "m0", "path": "a"}], [manifest(0)])
        _write_workspace(base, [], [])
    elif variant == "removed":
        _write_workspace(root, [{"id": "m0", "path": "a"}], [manifest(0)])
        _write_workspace(
            base,
            [{"id": f"b{index}", "path": f"b{index}"} for index in range(4)],
            [manifest(index) for index in range(4)],
        )
    elif variant == "target-invalid":
        _write_workspace(root, [{"id": "m0", "path": "a"}], ["{not json"])
        _write_workspace(base, [{"id": "m0", "path": "a"}], [manifest(2)])
    elif variant == "two-to-one":
        _write_workspace(
            root,
            [{"id": "m0", "path": "a"}, {"id": "x0", "path": "b"}],
            [manifest(0), manifest(1)],
        )
        _write_workspace(base, [{"id": "m0", "path": "b"}], [manifest(0)])
    elif variant == "reordered":
        _write_workspace(
            root,
            [{"id": "m0", "path": "a"}, {"id": "m1", "path": "b"}],
            [manifest(0), manifest(1)],
        )
        _write_workspace(
            base,
            [{"id": "m1", "path": "b"}, {"id": "m0", "path": "a"}],
            [manifest(1), manifest(0)],
        )
    elif variant == "format-only":
        _write_workspace(
            root,
            [{"id": "m0", "path": "a"}],
            [manifest(0, metadata={"b": 1, "a": True})],
        )
        _write_workspace(
            base,
            [{"id": "m0", "path": "a"}],
            [manifest(0, metadata={"a": 1, "b": 1.0})],
        )
    elif variant == "metadata-change":
        _write_workspace(
            root, [{"id": "m0", "path": "a"}], [manifest(0, metadata={"a": 1})]
        )
        _write_workspace(
            base, [{"id": "m0", "path": "a"}], [manifest(0, metadata={"a": 2})]
        )
    elif variant == "document-error":
        _write_workspace(root, [{"id": "m0", "path": "a"}], [manifest(0)])
        base.mkdir()
        (base / WORKSPACE_FILENAME).write_bytes(b"{not json")
    elif variant == "absent":
        _write_workspace(root, [{"id": "m0", "path": "a"}], [manifest(0)])
    elif variant == "baseline-missing":
        _write_workspace(root, [{"id": "m0", "path": "a"}], [manifest(0)])
        _write_workspace(base, [{"id": "m0", "path": "a"}], ["{not json"])
    elif variant == "four-object":
        document = manifest(0)
        document["evidence"] = [
            {"id": "e0", "claim": "loss is low", "supports": ["loss-0", "r0"]}
        ]
        _write_workspace(root, [{"id": "m0", "path": "a"}], [document])
        _write_workspace(base, [{"id": "m0", "path": "a"}], [document])
    else:  # pragma: no cover - parametrization is closed
        raise AssertionError(variant)


def _baseline_edge_fixture(variant: str) -> Callable[[Path], None]:
    def build(root: Path) -> None:
        _baseline_edge(root, variant)

    return build


def _baseline_deep_fixture(reversed_order: bool) -> Callable[[Path], None]:
    """Two members, one with deep metadata on the project object."""

    def build(root: Path) -> None:
        deep = _manifest_document(0)
        deep["project"]["metadata"] = _baseline_deep_metadata()
        good = _manifest_document(1)
        if reversed_order:
            target = [("m0", "a", deep), ("m1", "b", good)]
            base = [("m1", "b", good), ("m0", "a", deep)]
        else:
            target = [("m0", "a", deep), ("m1", "b", good)]
            base = [("m0", "a", deep), ("m1", "b", good)]
        _write_workspace(
            root,
            [{"id": member_id, "path": path} for member_id, path, _ in target],
            [document for _, _, document in target],
        )
        _write_workspace(
            root / "baseline",
            [{"id": member_id, "path": path} for member_id, path, _ in base],
            [document for _, _, document in base],
        )

    return build


def _document_sha(root: Path) -> str:
    return hashlib.sha256((root / WORKSPACE_FILENAME).read_bytes()).hexdigest()


def _author_payload(root: Path, name: str, payload: dict) -> Path:
    path = root / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _patch_payload(root: Path, name: str, operations: list) -> Path:
    return _author_payload(
        root,
        name,
        {
            "format": "rungraph-patch",
            "version": "0.1",
            "expected_sha256": _document_sha(root),
            "operations": operations,
        },
    )


def _author_add_member_fixture(root: Path, *, dry_run: bool) -> None:
    _basic(root)
    (root / "extra").mkdir()
    (root / "extra" / "runevidence.json").write_bytes(
        _document_bytes(_manifest_document(9))
    )


def _author_patch_claim(root: Path, *, dry_run: bool) -> None:
    _basic(root)
    _patch_payload(
        root,
        "payload.json",
        [{"op": "add-claim", "claim": {"id": "c9", "claim": "added claim"}}],
    )


def _author_claim_file(root: Path, *, dry_run: bool) -> None:
    _basic(root)
    _author_payload(root, "payload.json", {"id": "c9", "claim": "added claim"})


def _author_relationship_file(root: Path, *, dry_run: bool) -> None:
    _basic(root)
    _author_payload(
        root,
        "payload.json",
        {
            "id": "rel9",
            "type": "derived_from",
            "source": {"member": "m00000", "id": "loss-0"},
            "target": {"member": "m00000", "id": "r0"},
        },
    )


def _author_bad_format(root: Path, *, dry_run: bool) -> None:
    _basic(root)
    _author_payload(root, "payload.json", {"format": "nope", "version": "0.1"})


def _author_empty_ops(root: Path, *, dry_run: bool) -> None:
    _basic(root)
    _patch_payload(root, "payload.json", [])


def _author_stale(root: Path, *, dry_run: bool) -> None:
    _basic(root)
    _author_payload(
        root,
        "payload.json",
        {
            "format": "rungraph-patch",
            "version": "0.1",
            "expected_sha256": "0" * 64,
            "operations": [
                {"op": "add-claim", "claim": {"id": "c9", "claim": "added claim"}}
            ],
        },
    )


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


def _snapshot(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            files[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return files


def _reset(root: Path) -> None:
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)


@dataclass(frozen=True)
class Result:
    returncode: int
    stdout: bytes
    stderr: bytes
    counts: dict
    before: dict[str, str]
    after: dict[str, str]
    document: bytes | None
    tree: str


def _invoke(
    source_root: Path,
    arguments: list[str],
    *,
    root: Path,
    trace_path: Path,
    mismatch: Path | None = None,
) -> Result:
    if trace_path.exists():
        trace_path.unlink()
    environment = _environment(source_root)
    environment[TRACE_ENV] = str(trace_path)
    environment[DOCUMENT_ENV] = str(root / WORKSPACE_FILENAME)
    if mismatch is not None:
        environment[MISMATCH_ENV] = str(mismatch)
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
        json.loads(trace_path.read_text(encoding="utf-8"))
        if trace_path.exists()
        else {}
    )
    document_path = root / WORKSPACE_FILENAME
    document = document_path.read_bytes() if document_path.is_file() else None
    return Result(
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        counts=counts,
        before={},
        after=_snapshot(root),
        document=document,
        tree=_tree_hash(root),
    )


def _run(
    scenario: "Scenario",
    source_root: Path,
    directory: Path,
    *,
    label: str,
    mismatch_member: str | None = None,
) -> Result:
    root = directory / "fixture"
    _reset(root)
    scenario.build(root)
    before = _snapshot(root)
    mismatch = None
    if mismatch_member is not None:
        mismatch = root / f"member-{mismatch_member}" / "runevidence.json"
    result = _invoke(
        source_root,
        scenario.arguments(root),
        root=root,
        trace_path=directory / f"trace-{label}-{scenario.name}.json",
        mismatch=mismatch,
    )
    return Result(
        returncode=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
        counts=result.counts,
        before=before,
        after=result.after,
        document=result.document,
        tree=result.tree,
    )


# --- the pinned base -------------------------------------------------------


def _git(*arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(REPO), *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )


@pytest.fixture(scope="session")
def base_root() -> Path:
    value = os.environ.get(BASE_ENV)
    if not value:
        pytest.skip(f"{BASE_ENV} is unset; the base-source arm runs in CI")
    root = Path(value)
    assert root.is_dir(), f"{BASE_ENV}={value!r} is not a directory"
    resolved = _git("-C", str(root), "rev-parse", "HEAD")
    assert resolved.returncode == 0, resolved.stderr
    assert resolved.stdout.strip() == BASE_COMMIT, (
        f"base HEAD {resolved.stdout.strip()} is not {BASE_COMMIT}"
    )
    return root.resolve()


# --- scenarios -------------------------------------------------------------


@dataclass(frozen=True)
class Scenario:
    name: str
    build: Callable[[Path], None]
    arguments: Callable[[Path], list[str]]
    members: int
    route: str
    head_reads: int | None = None
    head_parses: int | None = None
    head_documents: int | None = None
    head_projections: int | None = None
    head_projection_rows: int | None = None
    target_reads: int | None = None
    target_parses: int | None = None
    baseline_reads: int | None = None
    baseline_parses: int | None = None
    # sha256 of stdout with the per-run fixture baseline path normalised;
    # see _stdout_sha256 below.
    stdout_sha256: str | None = None
    base_reads: int | None = None
    check_reads: int | None = None
    trace: str = "exact"
    tree: str = "unchanged"


def _author_scenarios() -> list[Scenario]:
    rows: list[Scenario] = []
    for label, builder in (
        ("patch-claim", _author_patch_claim),
        ("member-add", _author_add_member_fixture),
        ("claim-add", _author_claim_file),
        ("relationship-add", _author_relationship_file),
    ):
        for dry_run in (False, True):
            suffix = "dry" if dry_run else "write"
            if label == "patch-claim":
                arguments = lambda root, dry=dry_run: [
                    "patch", str(root), "--file", str(root / "payload.json"),
                    *(["--dry-run"] if dry else []),
                ]
            elif label == "member-add":
                arguments = lambda root, dry=dry_run: [
                    "member", "add", str(root), "--id", "extra", "--path", "extra",
                    "--expected-sha256", _document_sha(root),
                    *(["--dry-run"] if dry else []),
                ]
            elif label == "claim-add":
                arguments = lambda root, dry=dry_run: [
                    "claim", "add", str(root), "--file", str(root / "payload.json"),
                    "--expected-sha256", _document_sha(root),
                    *(["--dry-run"] if dry else []),
                ]
            else:
                arguments = lambda root, dry=dry_run: [
                    "relationship", "add", str(root),
                    "--file", str(root / "payload.json"),
                    "--expected-sha256", _document_sha(root),
                    *(["--dry-run"] if dry else []),
                ]
            rows.append(
                Scenario(
                    f"author-{label}-{suffix}",
                    lambda path, build=builder: build(path, dry_run=False),
                    arguments,
                    6,
                    "author",
                    head_reads=7 if label == "member-add" else 6,
                    head_parses=7 if label == "member-add" else 6,
                    head_documents=2 if dry_run else 3,
                    base_reads=13 if label == "member-add" else None,
                    trace="author",
                    tree="unchanged" if dry_run else "document",
                )
            )
    rows.extend(
        [
            Scenario(
                "author-bad-format",
                lambda path: _author_bad_format(path, dry_run=True),
                lambda root: ["patch", str(root), "--file", str(root / "payload.json")],
                6,
                "author-refusal",
                head_reads=0,
                head_parses=0,
                head_documents=0,
                base_reads=0,
                trace="author",
            ),
            Scenario(
                "author-empty-operations",
                lambda path: _author_empty_ops(path, dry_run=True),
                lambda root: ["patch", str(root), "--file", str(root / "payload.json")],
                6,
                "author-refusal",
                head_reads=0,
                head_parses=0,
                head_documents=1,
                base_reads=6,
                trace="author",
            ),
            Scenario(
                "author-stale",
                lambda path: _author_stale(path, dry_run=True),
                lambda root: ["patch", str(root), "--file", str(root / "payload.json")],
                6,
                "author-refusal",
                head_reads=0,
                head_parses=0,
                head_documents=2,
                base_reads=6,
                trace="author",
            ),
        ]
    )
    return rows


def _scenarios() -> list[Scenario]:
    rows: list[Scenario] = []
    # validate and report flag matrix
    for name, arguments in (
        ("validate-text", lambda root: ["validate", str(root)]),
        ("validate-json", lambda root: ["validate", str(root), "--json"]),
        ("validate-strict", lambda root: ["validate", str(root), "--strict"]),
        (
            "validate-directory",
            lambda root: ["validate", str(root), "--directory-artifacts"],
        ),
        ("validate-strict-json", lambda root: ["validate", str(root), "--strict", "--json"]),
        ("report-text", lambda root: ["report", str(root)]),
        ("report-json", lambda root: ["report", str(root), "--json"]),
        ("report-markdown", lambda root: ["report", str(root), "--markdown"]),
        ("report-strict", lambda root: ["report", str(root), "--strict"]),
        (
            "report-directory",
            lambda root: ["report", str(root), "--directory-artifacts"],
        ),
    ):
        rows.append(
            Scenario(
                name,
                lambda path: _basic(path, 6),
                arguments,
                6,
                "validate" if name.startswith("validate") else "report",
                head_reads=12,
                head_parses=12,
                head_documents=1,
            )
        )
    # impact
    rows.append(
        Scenario(
            "impact-resolving",
            lambda path: _basic(path, 6),
            lambda root: [
                "impact", str(root), "--from", "result:m00000#loss-0"
            ],
            6,
            "impact",
            head_reads=12,
            head_parses=12,
            head_documents=1,
        )
    )
    rows.append(
        Scenario(
            "impact-unresolved",
            lambda path: _basic(path, 6),
            lambda root: ["impact", str(root), "--from", "result:ghost#x"],
            6,
            "impact",
            head_reads=12,
            head_parses=12,
            head_documents=1,
        )
    )
    # graph
    for name, arguments in (
        ("graph-json", lambda root: ["graph", str(root)]),
        ("graph-dot", lambda root: ["graph", str(root), "--format", "dot"]),
        (
            "graph-json-fail",
            lambda root: ["graph", str(root), "--fail-on-unresolved"],
        ),
        (
            "graph-dot-fail",
            lambda root: ["graph", str(root), "--format", "dot", "--fail-on-unresolved"],
        ),
        (
            "graph-dot-detail",
            lambda root: ["graph", str(root), "--format", "dot", "--detail"],
        ),
        (
            "graph-json-detail",
            lambda root: ["graph", str(root), "--detail"],
        ),
    ):
        detail = name == "graph-json-detail"
        rows.append(
            Scenario(
                name,
                lambda path: _basic(path, 6),
                arguments,
                6,
                "graph-detail" if detail else "graph",
                head_reads=6,
                head_parses=6,
                head_documents=1,
                trace="prefix",
            )
        )
    # five baseline fixtures on the streamed baseline path
    baseline_stdout_sha256 = {
        "identical": "7efbfe2dce5c3143b916a5dab3550aa7298c52c4e42b52e0ee06adcdf0e3a1c8",
    }
    for variant, projections in (
        ("identical", 8),
        ("changed", 8),
        ("re-keyed", 8),
        ("re-pathed", 8),
        ("baseline-missing", 7),
    ):
        rows.append(
            Scenario(
                f"report-baseline-{variant}",
                _baseline_fixture(variant),
                lambda root: [
                    "report", str(root), "--json", "--baseline",
                    str(root / "baseline"),
                ],
                4,
                "report-baseline",
                head_reads=12,
                head_parses=12,
                head_documents=2,
                head_projections=projections,
                target_reads=8,
                target_parses=8,
                baseline_reads=4,
                baseline_parses=4,
                stdout_sha256=baseline_stdout_sha256.get(variant),
            )
        )
    # the four output formats on the identical pair
    format_stdout_sha256 = {
        "text": "41cd11fde781e1e98cd03c1b49224b1ea1783c30af2c9eda8c450c23bad50657",
        "markdown": "0fed224ca163ab88a67cb056e27250fd7ee9790bd36b716213f0d69211abfff1",
        "strict": "7efbfe2dce5c3143b916a5dab3550aa7298c52c4e42b52e0ee06adcdf0e3a1c8",
    }
    for name, flags in (
        ("text", []),
        ("markdown", ["--markdown"]),
        ("strict", ["--json", "--strict"]),
    ):
        rows.append(
            Scenario(
                f"report-baseline-identical-{name}",
                _baseline_fixture("identical"),
                lambda root, flags=flags: [
                    "report", str(root), *flags, "--baseline",
                    str(root / "baseline"),
                ],
                4,
                "report-baseline",
                head_reads=12,
                head_parses=12,
                head_documents=2,
                head_projections=8,
                stdout_sha256=format_stdout_sha256[name],
            )
        )
    # the streamed baseline edge shapes
    for variant, reads, parses, documents, projections in (
        ("added", 2, 2, 2, 0),
        ("removed", 6, 6, 2, 0),
        ("target-invalid", 2, 2, 2, 1),
        ("two-to-one", 5, 5, 2, 4),
        ("reordered", 6, 6, 2, 4),
        ("format-only", 3, 3, 2, 2),
        ("metadata-change", 3, 3, 2, 2),
        ("document-error", 2, 2, 2, 0),
        ("absent", 2, 2, 1, 0),
        ("baseline-missing", 3, 3, 2, 1),
    ):
        rows.append(
            Scenario(
                f"report-baseline-edge-{variant}",
                _baseline_edge_fixture(variant),
                lambda root: [
                    "report", str(root), "--json", "--baseline",
                    str(root / "baseline"),
                ],
                1,
                "report-baseline",
                head_reads=reads,
                head_parses=parses,
                head_documents=documents,
                head_projections=projections,
            )
        )
    # the four-object projection control: one target and one identical baseline
    # member with project, run, result and evidence, eight rows in total
    rows.append(
        Scenario(
            "report-baseline-edge-four-object",
            _baseline_edge_fixture("four-object"),
            lambda root: [
                "report", str(root), "--json", "--baseline",
                str(root / "baseline"),
            ],
            1,
            "report-baseline",
            head_reads=3,
            head_parses=3,
            head_documents=2,
            head_projections=2,
            head_projection_rows=8,
        )
    )
    # claims-rich and failed/duplicate shapes
    rows.extend(
        [
            Scenario(
                "claims-rich-validate",
                _claims_rich,
                lambda root: ["validate", str(root), "--json"],
                4,
                "validate",
                head_reads=7,
                head_parses=7,
                head_documents=1,
                check_reads=3,
            ),
            Scenario(
                "claims-rich-graph",
                _claims_rich,
                lambda root: ["graph", str(root)],
                4,
                "graph",
                head_reads=4,
                head_parses=4,
                head_documents=1,
                check_reads=3,
                trace="prefix",
            ),
            Scenario(
                "claims-rich-dot",
                _claims_rich,
                lambda root: ["graph", str(root), "--format", "dot", "--fail-on-unresolved"],
                4,
                "graph",
                head_reads=4,
                head_parses=4,
                head_documents=1,
                check_reads=3,
                trace="prefix",
            ),
            Scenario(
                "claims-rich-report",
                _claims_rich,
                lambda root: ["report", str(root), "--json"],
                4,
                "report",
                head_reads=7,
                head_parses=7,
                head_documents=1,
                check_reads=3,
            ),
            Scenario(
                "failed-duplicate-validate",
                _failed_duplicate,
                lambda root: ["validate", str(root)],
                5,
                "validate",
                head_reads=9,
                head_parses=9,
                head_documents=1,
                check_reads=4,
            ),
            Scenario(
                "failed-duplicate-report",
                _failed_duplicate,
                lambda root: ["report", str(root), "--json"],
                5,
                "report",
                head_reads=9,
                head_parses=9,
                head_documents=1,
                check_reads=4,
            ),
            Scenario(
                "failed-duplicate-graph",
                _failed_duplicate,
                lambda root: ["graph", str(root)],
                5,
                "graph",
                head_reads=5,
                head_parses=5,
                head_documents=1,
                check_reads=4,
                trace="prefix",
            ),
            Scenario(
                "rich-object-graph",
                lambda path: _rich(path, 6),
                lambda root: ["graph", str(root)],
                6,
                "graph",
                head_reads=6,
                head_parses=6,
                head_documents=1,
                trace="prefix",
            ),
            Scenario(
                "one-member-validate",
                _one_member,
                lambda root: ["validate", str(root)],
                1,
                "validate",
                head_reads=2,
                head_parses=2,
                head_documents=1,
            ),
            Scenario(
                "empty-members",
                _empty_members,
                lambda root: ["validate", str(root), "--json"],
                0,
                "validate",
                head_reads=0,
                head_parses=0,
                head_documents=1,
            ),
            Scenario(
                "zero-byte-document",
                _zero_byte,
                lambda root: ["validate", str(root), "--json"],
                0,
                "validate",
                head_reads=0,
                head_parses=0,
                head_documents=1,
            ),
            Scenario(
                "missing-manifest",
                _missing_manifest,
                lambda root: ["validate", str(root), "--json"],
                6,
                "validate",
                head_reads=0,
                head_parses=0,
                head_documents=1,
            ),
        ]
    )
    rows.extend(_author_scenarios())
    return rows


SCENARIOS = _scenarios()
SCENARIO_BY_NAME = {item.name: item for item in SCENARIOS}


@pytest.fixture(scope="session")
def head_for(tmp_path_factory):
    cache: dict[str, tuple[Result, Path]] = {}

    def run(scenario: Scenario) -> tuple[Result, Path]:
        if scenario.name not in cache:
            directory = tmp_path_factory.mktemp(f"full-set-head-{scenario.name}")
            cache[scenario.name] = (
                _run(scenario, REPO, directory, label="head"),
                directory,
            )
        return cache[scenario.name]

    return run


@pytest.fixture(scope="session")
def base_for(head_for, base_root):
    """Run the pinned base at the same absolute fixture path as the head."""
    cache: dict[str, tuple[Result, Path]] = {}

    def run(scenario: Scenario) -> tuple[Result, Path]:
        if scenario.name not in cache:
            _, directory = head_for(scenario)
            cache[scenario.name] = (
                _run(scenario, base_root, directory, label="base"),
                directory,
            )
        return cache[scenario.name]

    return run


def _side_counts(result: Result, directory: Path) -> tuple[int, int, int, int]:
    """Target and baseline read/parse counts from the ordered trace.

    The fixture root is ``directory / "fixture"`` and the baseline document
    lives at ``<fixture>/baseline``. A trace path under the baseline root is a
    baseline event; every other path is a target event.
    """
    baseline_root = (directory / "fixture" / "baseline").resolve()
    target_reads = target_parses = baseline_reads = baseline_parses = 0
    for kind, path in result.counts.get("trace", []):
        if kind not in ("read_member_manifest", "parse_manifest_source"):
            continue
        try:
            resolved = Path(path).resolve()
        except (TypeError, OSError, ValueError):
            continue
        side = resolved == baseline_root or resolved.is_relative_to(baseline_root)
        if kind == "read_member_manifest":
            if side:
                baseline_reads += 1
            else:
                target_reads += 1
        elif side:
            baseline_parses += 1
        else:
            target_parses += 1
    return target_reads, target_parses, baseline_reads, baseline_parses


def _stdout_sha256(result: Result, directory: Path) -> str:
    """The stdout digest with the per-run fixture path and line endings normalised.

    The text report prints the absolute baseline path, which changes with the
    pytest temporary directory, so that path is replaced by a stable token
    before hashing. CPython's Windows text layer also rewrites every ``\\n`` to
    ``\\r\\n``, so the digest normalises CRLF on Windows, as the single-pass
    rows do. The JSON and markdown cells carry no baseline path.
    """
    payload = result.stdout
    if os.name == "nt":
        payload = payload.replace(b"\r\n", b"\n")
    baseline_root = directory / "fixture" / "baseline"
    for candidate in {os.fspath(baseline_root), os.fspath(baseline_root.resolve())}:
        payload = payload.replace(candidate.encode(), b"<baseline>")
    return hashlib.sha256(payload).hexdigest()


def _assert_tree(result: Result, scenario: Scenario) -> None:
    """The fixture tree is unchanged, or changes in ``rungraph.json`` only."""
    if scenario.tree == "document":
        assert set(result.after) == set(result.before), scenario.name
        document = WORKSPACE_FILENAME
        assert result.after[document] != result.before[document], scenario.name
        assert all(
            result.after[key] == value
            for key, value in result.before.items()
            if key != document
        ), scenario.name
    else:
        assert result.after == result.before, scenario.name


@pytest.mark.parametrize(
    "scenario", SCENARIOS, ids=[item.name for item in SCENARIOS]
)
def test_head_rows_match_the_pinned_base(
    scenario: Scenario, base_root: Path, head_for, base_for
):
    """Raw stdout, stderr, exit, ordered trace and tree bytes match the base."""
    head, _head_dir = head_for(scenario)
    base, _base_dir = base_for(scenario)

    assert head.returncode == base.returncode, scenario.name
    assert head.stdout == base.stdout, scenario.name
    assert head.stderr == base.stderr, scenario.name

    assert Path(head.counts["package_file"]).is_relative_to(HEAD_SRC.resolve())
    assert Path(base.counts["package_file"]).is_relative_to(
        (base_root / "src").resolve()
    )
    assert head.counts["package_file"] != base.counts["package_file"]

    if scenario.head_reads is not None:
        assert head.counts["read_member_manifest"] == scenario.head_reads, scenario.name
    if scenario.head_parses is not None:
        assert head.counts["parse_manifest_source"] == scenario.head_parses, scenario.name
    if scenario.head_documents is not None:
        assert head.counts["document_reads"] == scenario.head_documents, scenario.name
    if scenario.head_projections is not None:
        assert head.counts["projection_calls"] == scenario.head_projections, scenario.name
        assert base.counts["projection_calls"] == scenario.head_projections, scenario.name
    if scenario.head_projection_rows is not None:
        assert head.counts["projection_rows"] == scenario.head_projection_rows, scenario.name
        assert base.counts["projection_rows"] == scenario.head_projection_rows, scenario.name
    if scenario.target_reads is not None:
        expected_side = (
            scenario.target_reads,
            scenario.target_parses,
            scenario.baseline_reads,
            scenario.baseline_parses,
        )
        assert _side_counts(head, _head_dir) == expected_side, scenario.name
        assert _side_counts(base, _base_dir) == expected_side, scenario.name
    if scenario.stdout_sha256 is not None:
        assert _stdout_sha256(head, _head_dir) == scenario.stdout_sha256, scenario.name

    if scenario.trace == "exact":
        assert head.counts["trace"] == base.counts["trace"], scenario.name
    elif scenario.trace == "prefix":
        check_reads = (
            scenario.check_reads
            if scenario.check_reads is not None
            else scenario.members
        )
        assert base.counts["read_member_manifest"] == (
            head.counts["read_member_manifest"] + check_reads
        ), scenario.name
        assert head.counts["trace"] == base.counts["trace"][
            : len(head.counts["trace"])
        ], scenario.name
    else:
        # _author: the first loaded member set is dropped on the head. The
        # success rows read N on the head against 2N on the base; the refusal
        # rows take the empty-operations and stale paths to 0 member reads.
        if scenario.base_reads is not None:
            assert base.counts["read_member_manifest"] == scenario.base_reads, scenario.name
        else:
            assert head.counts["read_member_manifest"] * 2 == base.counts[
                "read_member_manifest"
            ], scenario.name
        # The head traces the document seam only; the base also counts the
        # delivered save_workspace re-read, so the refusal rows pin the order.

    _assert_tree(head, scenario)
    _assert_tree(base, scenario)
    if scenario.tree == "document":
        assert head.document is not None
        assert head.document == base.document, scenario.name
    else:
        assert head.tree == base.tree, scenario.name


BASELINE_EDGE_ROWS = (
    ("added", [{"id": "m0", "status": "added"}], [], 0),
    ("removed", [{"id": "m0", "status": "added"}], ["b0", "b1", "b2", "b3"], 0),
    (
        "target-invalid",
        [
            {
                "id": "m0",
                "status": "unchanged",
                "schema_changed": True,
                "added": [],
                "removed": [
                    ["project", "p"],
                    ["result", "loss-2"],
                    ["run", "r0"],
                ],
                "changed": [],
            }
        ],
        [],
        1,
    ),
    (
        "two-to-one",
        [
            {
                "id": "m0",
                "status": "re-pathed",
                "schema_changed": False,
                "added": [],
                "removed": [],
                "changed": [],
            },
            {
                "id": "x0",
                "status": "re-keyed",
                "schema_changed": False,
                "added": [["result", "loss-1"]],
                "removed": [["result", "loss-0"]],
                "changed": [],
            },
        ],
        [],
        0,
    ),
    (
        "reordered",
        [
            {
                "id": "m0",
                "status": "unchanged",
                "schema_changed": False,
                "added": [],
                "removed": [],
                "changed": [],
            },
            {
                "id": "m1",
                "status": "unchanged",
                "schema_changed": False,
                "added": [],
                "removed": [],
                "changed": [],
            },
        ],
        [],
        0,
    ),
    (
        "format-only",
        [
            {
                "id": "m0",
                "status": "unchanged",
                "schema_changed": False,
                "added": [],
                "removed": [],
                "changed": [],
            }
        ],
        [],
        0,
    ),
    (
        "metadata-change",
        [
            {
                "id": "m0",
                "status": "unchanged",
                "schema_changed": False,
                "added": [],
                "removed": [],
                "changed": [["project", "p"]],
            }
        ],
        [],
        0,
    ),
    ("document-error", [{"id": "m0", "status": "added"}], [], 0),
    ("absent", [{"id": "m0", "status": "added"}], [], 0),
    (
        "baseline-missing",
        [{"id": "m0", "status": "baseline-missing"}],
        [],
        0,
    ),
    (
        "four-object",
        [
            {
                "id": "m0",
                "status": "unchanged",
                "schema_changed": False,
                "added": [],
                "removed": [],
                "changed": [],
            }
        ],
        [],
        0,
    ),
)


@pytest.mark.parametrize(
    "variant,members,removed_members,exit_code",
    BASELINE_EDGE_ROWS,
    ids=[row[0] for row in BASELINE_EDGE_ROWS],
)
def test_report_baseline_edge_rows(
    variant: str,
    members: list[dict],
    removed_members: list[str],
    exit_code: int,
    tmp_path: Path,
):
    """The buffered rows carry the delivered status, keys and exit."""
    root = tmp_path / "fixture"
    _reset(root)
    _baseline_edge(root, variant)
    result = _invoke(
        REPO,
        ["report", str(root), "--json", "--baseline", str(root / "baseline")],
        root=root,
        trace_path=tmp_path / f"trace-{variant}.json",
    )
    assert result.returncode == exit_code
    baseline = json.loads(result.stdout)["baseline"]
    assert baseline["members"] == members
    assert baseline["removed_members"] == removed_members


# --- digest mismatch between the index and the check pass ------------------


def _digest_basic(root: Path) -> None:
    _basic(root, 6)


def _digest_impact(root: Path) -> None:
    _rich(root, 6)


DIGEST_ROUTES = (
    ("validate", _digest_basic, lambda root: ["validate", str(root), "--json"], 1),
    ("report", _digest_basic, lambda root: ["report", str(root), "--json"], 1),
    (
        "impact",
        _digest_impact,
        lambda root: ["impact", str(root), "--from", "result:m00002#x0"],
        0,
    ),
    ("graph", _digest_basic, lambda root: ["graph", str(root)], 0),
    ("graph-dot", _digest_basic, lambda root: ["graph", str(root), "--format", "dot"], 0),
    ("graph-detail", _digest_basic, lambda root: ["graph", str(root), "--detail"], 0),
)


@pytest.mark.parametrize(
    "name,build,arguments,expected_exit",
    DIGEST_ROUTES,
    ids=[item[0] for item in DIGEST_ROUTES],
)
def test_digest_mismatch_between_the_index_and_check(
    name: str,
    build: Callable[[Path], None],
    arguments: Callable[[Path], list[str]],
    expected_exit: int,
    base_root: Path,
    tmp_path: Path,
):
    """A manifest changes between the index pass and the check pass."""
    scenario = Scenario(
        f"digest-{name}",
        build,
        arguments,
        6,
        "graph-detail" if name == "graph-detail" else "validate",
        trace="prefix" if name in ("graph", "graph-dot", "graph-detail") else "exact",
        tree="mutated",
    )
    directory = tmp_path / "row"
    directory.mkdir()
    head = _run(
        scenario,
        REPO,
        directory,
        label="head",
        mismatch_member="00002",
    )
    base = _run(
        scenario,
        base_root,
        directory,
        label="base",
        mismatch_member="00002",
    )
    assert head.returncode == expected_exit, (name, head.returncode, head.stdout)
    assert head.returncode == base.returncode, name
    assert head.stdout == base.stdout, name
    assert head.stderr == base.stderr, name
    if name in ("validate", "report"):
        assert b"manifest changed after the workspace loaded; re-run" in head.stdout
        assert b"member-check-failed" in head.stdout
    elif name == "impact":
        assert b"at-risk" in head.stdout
    else:
        assert b"member-check-failed" not in head.stdout
    if name in ("graph", "graph-dot", "graph-detail"):
        assert head.counts["read_member_manifest"] == 6
        assert base.counts["read_member_manifest"] == 12
        assert head.counts["trace"] == base.counts["trace"][: len(head.counts["trace"])]
    else:
        assert head.counts["trace"] == base.counts["trace"]


# --- completeness ----------------------------------------------------------


def _completeness_fixture(root: Path) -> None:
    entries = _linear_entries(4)
    documents: list = [
        _rich_manifest(0),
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
    ]
    _write_workspace(root, entries, documents)
    (root / "member-00000" / "data.txt").write_text("data\n", encoding="utf-8")


def _first_kind_labels(view) -> dict[tuple[str, str], str]:
    labels: dict[tuple[str, str], str] = {}
    labels[("project", view.project[0])] = view.project[1]
    for identifier, label in view.runs:
        labels.setdefault(("run", identifier), label)
    for identifier, _run_id, label in view.artifacts:
        labels.setdefault(("artifact", identifier), label)
    for identifier, _run_id, _artifact_id, label in view.results:
        labels.setdefault(("result", identifier), label)
    for identifier, _claim, _supports, _contradicts in view.evidence:
        labels.setdefault(("evidence", identifier), identifier)
    return labels


def test_completeness_pins_every_index_field(tmp_path: Path):
    root = tmp_path / "fixture"
    _reset(root)
    _completeness_fixture(root)

    _, _, document, members = workspace_module._load_workspace_core(root)
    indexes = _index_members(root, members)
    loaded = load_workspace(root)
    model_views = _model_views(loaded)

    assert [item.name for item in fields(_MemberIndex)] == INDEX_FIELDS

    view = indexes["m00000"]
    assert view.member_id == "m00000"
    assert view.path == "member-00000"
    assert view.error is None
    assert view.readable is True
    assert view.schema_version == "0.2"
    source, digest = workspace_module.read_member_manifest(
        root, members["m00000"]
    )
    assert view.digest == digest
    assert view.project == ("p", "P")
    assert view.runs == (("r0", "Run"), ("r1", None))
    assert view.artifacts == (("a0", "r0", "a0"), ("a1", None, "a1"))
    assert view.results == (
        ("x0", "r0", "a0", "loss"),
        ("x1", "r1", None, "acc"),
        ("x2", "r0", "a1", "aux"),
    )
    assert view.evidence == (
        ("e0", "loss is low", ("x0", "a0", "r0"), ("x1",)),
        ("e1", "acc is high", ("x1",), ()),
    )
    assert [entry[2] for entry in view.relationships] == [
        RelationshipType.derived_from,
        RelationshipType.input_to,
        RelationshipType.reported_in,
    ]
    assert all(
        type(entry[2]) is RelationshipType for entry in view.relationships
    )
    assert view.objects == (
        ("p", "project"),
        ("r0", "run"),
        ("r1", "run"),
        ("a0", "artifact"),
        ("a1", "artifact"),
        ("x0", "result"),
        ("x1", "result"),
        ("x2", "result"),
        ("e0", "evidence"),
        ("e1", "evidence"),
    )
    assert view.duplicates == frozenset()
    # The label always comes from the first occurrence per kind. A present
    # None run name stays None; an evidence label is its id.
    labels = _first_kind_labels(view)
    assert labels[("run", "r1")] is None
    assert labels[("evidence", "e0")] == "e0"
    for identifier, kind in view.objects:
        assert (kind, identifier) in labels

    # The model adapter derives the identical view, so the two cannot drift.
    assert model_views == indexes

    empty = indexes["m00003"]
    assert empty.readable is True
    assert empty.readable is not None
    assert empty.project == ("p", "P")
    assert empty.runs == ()
    assert empty.artifacts == ()
    assert empty.results == ()
    assert empty.evidence == ()
    assert empty.relationships == ()
    # The manifest always carries a project, so the object map is that one
    # entry; the per-kind collections are empty and readable stays True.
    assert empty.objects == (("p", "project"),)
    assert empty.duplicates == frozenset()

    ambiguous = indexes["m00002"]
    assert ambiguous.readable is True
    assert ambiguous.duplicates == frozenset({"dupe"})
    assert ambiguous.objects.index(("dupe", "result")) == 2

    failed = indexes["m00001"]
    assert failed.readable is None
    assert failed.error and "Could not read manifest as UTF-8 JSON" in failed.error
    assert failed.project is None
    assert failed.schema_version is None
    assert failed.digest is None
    assert failed.runs == ()
    assert failed.artifacts == ()
    assert failed.results == ()
    assert failed.evidence == ()
    assert failed.relationships == ()
    assert failed.objects == ()
    assert failed.duplicates == frozenset()

    # The unreadable failed.add arm: no report, no findings entry.
    checks = _run_member_checks_core(root, indexes)
    assert "m00001" in checks["failed"]
    assert "m00001" not in checks["findings"]
    assert "m00001" not in checks["reports"]
    data = consumers_module._report_data_core(
        document, indexes, _build_graph_core(document, indexes), [], checks
    )
    row = next(item for item in data["members"] if item["id"] == "m00001")
    assert row["schema_version"] is None
    assert row["load_error"]
    assert row["counts"] == {"error": 0, "warning": 0}
    assert row["findings"] == []


def test_graph_context_and_unresolved_keep_delivered_order(tmp_path: Path):
    root = tmp_path / "fixture"
    _reset(root)
    _claims_rich(root)
    _, _, document, members = workspace_module._load_workspace_core(root)
    indexes = _index_members(root, members)
    graph = _build_graph_core(document, indexes)

    assert graph.context == [
        {
            "source": "claim:study#c1",
            "target": "run:m00000#r0",
            "relation": "supports",
        },
        {
            "source": "claim:study#c1",
            "target": "run:m00000#r0",
            "relation": "contradicts",
        },
    ]
    assert graph.unresolved == [
        "unresolved:m00001#x",
        "unresolved:m00002#dupe",
        "unresolved:ghost#x",
        "claim:study#nope",
        "unresolved:m00003#x",
    ]
    assert graph.ambiguous_members == {"m00002"}


def test_the_graph_skip_is_idempotent(tmp_path: Path):
    """graph_data after the graph alone equals graph_data after checks and states."""
    root = tmp_path / "fixture"
    _reset(root)
    _claims_rich(root)
    _, _, document, members = workspace_module._load_workspace_core(root)
    indexes = _index_members(root, members)
    loaded = LoadedWorkspace(
        root=root,
        path=root / WORKSPACE_FILENAME,
        document=document,
        members=members,
    )

    graph = _build_graph_core(document, indexes)
    after_graph = graph_data(loaded, graph)
    checks = _run_member_checks_core(root, indexes)
    states = _claim_states_core(
        document, indexes, graph, checks["findings"], checks["failed"]
    )
    after_states = graph_data(loaded, graph)
    assert after_states == after_graph
    assert states
    assert graph.unresolved
    assert graph.ambiguous_members == {"m00002"}


def test_model_adapters_are_thin_and_private(tmp_path: Path):
    root = tmp_path / "fixture"
    _reset(root)
    _claims_rich(root)
    loaded = load_workspace(root)

    assert build_graph(loaded) == _build_graph_core(
        loaded.document, _model_views(loaded)
    )
    graph = build_graph(loaded)
    checks = run_member_checks(loaded)
    assert checks == _run_member_checks_core(loaded.root, _model_views(loaded))
    assert claim_states(loaded, graph, checks["findings"], checks["failed"]) == (
        _claim_states_core(
            loaded.document,
            _model_views(loaded),
            graph,
            checks["findings"],
            checks["failed"],
        )
    )
    assert report_data(loaded, graph, [], checks) == (
        consumers_module._report_data_core(
            loaded.document, _model_views(loaded), graph, [], checks
        )
    )


# --- retention pins --------------------------------------------------------


_PIN_CHILD = r"""
import gc
import json
import os
import sys
import tracemalloc
import weakref
from pathlib import Path

import runevidence
import runevidence.manifest as manifest_module
from runevidence.models import Manifest

mode = os.environ.get("FULL_SET_PIN_MODE", "route")
root = Path(os.environ["FULL_SET_PIN_ROOT"])
arguments = json.loads(os.environ.get("FULL_SET_PIN_ARGS", "[]"))
index_parses = int(os.environ.get("FULL_SET_PIN_INDEX_PARSES", "0"))
baseline_start = int(os.environ.get("FULL_SET_PIN_BASELINE_START", "0"))
large = os.environ.get("FULL_SET_PIN_LARGE")
state = {
    "entry_live": [],
    "index_alive": [],
    "baseline_alive": [],
    "baseline_after": [],
    "refs": [],
    "index_refs": [],
    "trac_parse_peak": None,
    "trac_route_peak": None,
    "trac_retain_peak": None,
    "trac_retain_count": 0,
}
real_parse = manifest_module.parse_manifest_source


def _live():
    return [obj for obj in gc.get_objects() if isinstance(obj, Manifest)]


def _index_alive():
    return sum(1 for ref in state["index_refs"] if ref() is not None)


def parse(path, source):
    state["entry_live"].append(len(_live()))
    state["index_alive"].append(_index_alive())
    state["baseline_alive"].append(
        sum(1 for ref in state["refs"][baseline_start:] if ref() is not None)
    )
    loaded = real_parse(path, source)
    if len(state["refs"]) < index_parses:
        state["index_refs"].append(weakref.ref(loaded.manifest))
    state["refs"].append(weakref.ref(loaded.manifest))
    state["baseline_after"].append(
        sum(1 for ref in state["refs"][baseline_start:] if ref() is not None)
    )
    return loaded


manifest_module.parse_manifest_source = parse

if large:
    source = Path(large).read_bytes()
    tracemalloc.start()
    loaded = real_parse(Path(large), source)
    _current, state["trac_parse_peak"] = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    del loaded, source

if mode == "retain":
    kept = []
    tracemalloc.start()
    for path in sorted(root.glob("*/runevidence.json")):
        source = path.read_bytes()
        kept.append(real_parse(path, source))
    _current, state["trac_retain_peak"] = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    state["trac_retain_count"] = len(kept)
    _code = 0
elif mode == "positive":
    import runevidence.workspace as workspace_module
    gc.disable()
    _positive_loaded = workspace_module.load_workspace(root)
    gc.enable()
    _code = 0
else:
    gc.disable()
    if os.environ.get("FULL_SET_PIN_TRACEMALLOC") == "1":
        tracemalloc.start()
    import runevidence.rungraph_cli as cli_module
    _code = cli_module.main(arguments)
    if os.environ.get("FULL_SET_PIN_TRACEMALLOC") == "1":
        _current, state["trac_route_peak"] = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    gc.enable()

state["refs_alive_after"] = sum(1 for ref in state["refs"] if ref() is not None)
state["index_alive_after"] = _index_alive()
state["package_file"] = str(Path(runevidence.__file__).resolve())
_path = os.environ.get("FULL_SET_PIN_COUNT_FILE")
if _path:
    payload = {
        key: value
        for key, value in state.items()
        if key not in ("refs", "index_refs")
    }
    Path(_path).write_text(json.dumps(payload), encoding="utf-8")
raise SystemExit(_code)
"""


def _pin_invoke(
    root: Path,
    directory: Path,
    *,
    mode: str = "route",
    arguments: list[str] | None = None,
    index_parses: int = 0,
    baseline_start: int = 0,
    large: Path | None = None,
    memory: bool = False,
    name: str = "pin",
) -> dict:
    count_path = directory / f"counts-{name}.json"
    if count_path.exists():
        count_path.unlink()
    environment = _environment(REPO)
    environment["FULL_SET_PIN_MODE"] = mode
    environment["FULL_SET_PIN_ROOT"] = str(root)
    environment["FULL_SET_PIN_ARGS"] = json.dumps(arguments or [])
    environment["FULL_SET_PIN_INDEX_PARSES"] = str(index_parses)
    environment["FULL_SET_PIN_BASELINE_START"] = str(baseline_start)
    environment["FULL_SET_PIN_COUNT_FILE"] = str(count_path)
    if large is not None:
        environment["FULL_SET_PIN_LARGE"] = str(large)
    if memory:
        environment["FULL_SET_PIN_TRACEMALLOC"] = "1"
    completed = subprocess.run(
        [sys.executable, "-c", _PIN_CHILD],
        cwd=str(directory),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, (name, completed.stderr, completed.stdout)
    return json.loads(count_path.read_text(encoding="utf-8"))


PIN_ROUTES = (
    ("validate", lambda root: ["validate", str(root)]),
    ("report", lambda root: ["report", str(root)]),
    ("impact", lambda root: ["impact", str(root), "--from", "result:m00000#loss-0"]),
    ("graph", lambda root: ["graph", str(root)]),
)


@pytest.mark.parametrize("route,arguments", PIN_ROUTES, ids=[item[0] for item in PIN_ROUTES])
def test_each_indexed_route_releases_before_the_next_parse(
    route: str, arguments: Callable[[Path], list[str]], tmp_path: Path
):
    """Zero earlier models at every index parse entry, gc disabled."""
    root = tmp_path / "fixture"
    _reset(root)
    _basic(root, 6)
    directory = tmp_path / route
    directory.mkdir()
    counts = _pin_invoke(
        root,
        directory,
        arguments=arguments(root),
        index_parses=6,
        name=route,
    )
    assert counts["entry_live"][:6] == [0] * 6, (route, counts["entry_live"])
    assert counts["index_alive"] == [0] * len(counts["index_alive"]), (
        route,
        counts["index_alive"],
    )
    assert counts["index_alive_after"] == 0, (route, counts)
    assert counts["refs_alive_after"] == 0, (route, counts)
    assert Path(counts["package_file"]).is_relative_to(HEAD_SRC.resolve())


def test_the_retention_pin_can_fail(tmp_path: Path):
    """The load_workspace control keeps a live referent at the second parse."""
    root = tmp_path / "fixture"
    _reset(root)
    _basic(root, 6)
    directory = tmp_path / "positive"
    directory.mkdir()
    counts = _pin_invoke(root, directory, mode="positive", name="positive")
    assert counts["entry_live"][0] == 0
    assert counts["entry_live"][1] >= 1
    assert counts["refs_alive_after"] >= 1


def test_report_baseline_releases_each_baseline_manifest(tmp_path: Path):
    """No baseline model is live at a parse entry, at most one after a parse."""
    root = tmp_path / "fixture"
    _reset(root)
    _basic(root, 4)
    _baseline_variant(root, root / "baseline", "identical")
    directory = tmp_path / "baseline"
    directory.mkdir()
    counts = _pin_invoke(
        root,
        directory,
        arguments=["report", str(root), "--baseline", str(root / "baseline")],
        index_parses=8,
        baseline_start=8,
        name="baseline",
    )
    entries = counts["baseline_alive"][8:]
    after = counts["baseline_after"][8:]
    assert entries == [0, 0, 0, 0], counts["baseline_alive"]
    assert after == [1, 1, 1, 1], counts["baseline_after"]
    assert max(after) <= 1, counts["baseline_after"]
    assert counts["refs_alive_after"] == 0, counts


@pytest.mark.parametrize(
    "variant,projections",
    [("identical", 500), ("baseline-missing", 499)],
    ids=["identical", "baseline-missing"],
)
def test_report_baseline_pins_the_250_counters(
    variant: str, projections: int, tmp_path: Path
):
    """2 documents, 2N target and N_b baseline reads, projections by match."""
    root = tmp_path / "fixture"
    _reset(root)
    _basic(root, 250)
    _baseline_variant(root, root / "baseline", variant, count=250)
    result = _invoke(
        REPO,
        ["report", str(root), "--json", "--baseline", str(root / "baseline")],
        root=root,
        trace_path=tmp_path / f"trace-{variant}.json",
    )
    assert result.returncode == 0
    assert result.counts["read_member_manifest"] == 750
    assert result.counts["parse_manifest_source"] == 750
    assert result.counts["document_reads"] == 2
    assert result.counts["projection_calls"] == projections


def _baseline_failure_run(
    fixture: Callable[[Path], None], tmp_path: Path, name: str, source_root: Path
):
    root = tmp_path / name / "fixture"
    _reset(root)
    fixture(root)
    trace = tmp_path / name / f"trace-{name}.json"
    trace.parent.mkdir(parents=True, exist_ok=True)
    return _invoke(
        source_root,
        ["report", str(root), "--json", "--baseline", str(root / "baseline")],
        root=root,
        trace_path=trace,
    )


@pytest.mark.parametrize(
    "reversed_order,head_projections,base_projections",
    [(False, 1, 1), (True, 3, 1)],
    ids=["aligned", "reversed"],
)
def test_report_baseline_projection_failure_order(
    reversed_order: bool,
    head_projections: int,
    base_projections: int,
    base_root: Path,
    tmp_path: Path,
):
    """Serialization ValueError parity on the aligned pair.

    The aligned fixture keeps 1-versus-1 projection attempts. The reversed
    fixture records a projection-attempt-order limitation, not an output
    change: the streamed route attempts three projections because baseline
    declaration order reaches the good pair first, while the delivered route
    attempts one before the deep target raises. Both fail before the first
    output byte, with the same exception and no envelope.
    """
    fixture = _baseline_deep_fixture(reversed_order)
    head = _baseline_failure_run(fixture, tmp_path, "head", REPO)
    base = _baseline_failure_run(fixture, tmp_path, "base", base_root)

    head_error = head.stderr.decode().splitlines()[-1]
    base_error = base.stderr.decode().splitlines()[-1]
    assert head.returncode == 1
    assert base.returncode == 1
    assert head.stdout == b""
    assert base.stdout == b""
    assert head_error == base_error
    assert head_error.startswith("ValueError:")
    assert "depth exceeded" in head_error
    assert head.counts["projection_calls"] == head_projections
    assert base.counts["projection_calls"] == base_projections


def test_fixed_n_peak_is_the_single_manifest_transient(tmp_path: Path):
    """Every member carries the large manifest, yet only one parse is live."""
    large_root = tmp_path / "large"
    _reset(large_root)
    members = 8
    entries = _linear_entries(members)
    documents = []
    for index in range(members):
        document = _manifest_document(index)
        document["runs"][0]["params"] = {"blob": "x" * 2_500_000}
        documents.append(document)
    _write_workspace(large_root, entries, documents)
    large = large_root / "member-00000" / "runevidence.json"

    directory = tmp_path / "memory"
    directory.mkdir()
    counts = _pin_invoke(
        large_root,
        directory,
        arguments=["validate", str(large_root), "--json"],
        index_parses=members,
        large=large,
        memory=True,
        name="fixed-n",
    )
    parse_peak = counts["trac_parse_peak"]
    route_peak = counts["trac_route_peak"]
    assert parse_peak and route_peak
    band = max(parse_peak + PIN_BAND_BYTES, 2 * parse_peak)
    assert route_peak <= band, (route_peak, parse_peak, band)

    retained = _pin_invoke(
        large_root, directory, mode="retain", name="retain"
    )
    assert retained["trac_retain_count"] == members, retained
    assert retained["trac_retain_peak"] > band, retained


# --- AST and public-surface pins ------------------------------------------


PINNED_FUNCTIONS = {
    "workspace_graph": (
        "_build_graph_core",
        "_build_member_block",
        "_build_claim_block",
        "_claim_states_core",
        "_run_member_checks_core",
        "_claim_ref_target",
        "_claim_ref",
        "_member_state",
        "_local_labels",
    ),
    "workspace_consumers": (
        "_report_data_core",
        "_claim_closure_core",
        "_graph_detail_body",
    ),
    "workspace": ("_indexed_loaded",),
    "rungraph_cli": (
        "_index_phases",
        "_validate_phases",
        "_report_phases",
        "_impact_phases",
        "_graph_phases",
    ),
    "_workspace_index": (
        "_member_index",
        "_failed_index",
        "_objects_and_duplicates",
        "_locate",
        "_streamed_indexes",
        "_index_members",
        "_model_views",
    ),
}

READER_NAMES = {
    "read_member_manifest",
    "parse_manifest_source",
    "load_manifest",
    "load_workspace",
}
ALLOWED_READERS = {"_streamed_indexes", "_run_member_checks_core", "_graph_detail_body"}
# ``_streamed_indexes`` reads ``parse_manifest_source(...).manifest``; the
# adapter reads ``LoadedMember.manifest``; the detail body reads
# ``parse_manifest_source(...).manifest`` for its one live model. No other
# pinned function does.
ALLOWED_MANIFEST_ATTRIBUTE = {
    "_streamed_indexes",
    "_model_views",
    "_graph_detail_body",
}


def _module_function(module, name: str) -> ast.FunctionDef:
    source = Path(module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{module.__name__}.{name} is not a module-level function")


def _call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def _pinned_nodes():
    modules = {
        "workspace": workspace_module,
        "workspace_graph": graph_module,
        "workspace_consumers": consumers_module,
        "rungraph_cli": cli_module,
        "_workspace_index": index_module,
    }
    for module_name, names in PINNED_FUNCTIONS.items():
        module = modules[module_name]
        for name in names:
            yield name, _module_function(module, name)


def test_the_cores_and_phases_never_read_a_manifest():
    """Only the stream, the check core, the adapter and the detail body may touch the model."""
    readers: set[str] = set()
    manifest_attributes: set[str] = set()
    for name, node in _pinned_nodes():
        for item in ast.walk(node):
            if isinstance(item, ast.Call):
                called = _call_name(item)
                if called in READER_NAMES:
                    readers.add(name)
            elif isinstance(item, ast.Attribute) and item.attr == "manifest":
                manifest_attributes.add(name)
    assert readers == ALLOWED_READERS, readers
    assert manifest_attributes == ALLOWED_MANIFEST_ATTRIBUTE, manifest_attributes
    assert readers | manifest_attributes == {
        "_streamed_indexes",
        "_run_member_checks_core",
        "_model_views",
        "_graph_detail_body",
    }


def _mentions_manifest_name(node: ast.AST | None) -> bool:
    if isinstance(node, ast.Name):
        return node.id == "Manifest"
    if isinstance(node, ast.Attribute):
        return node.attr == "Manifest"
    if isinstance(node, ast.Constant):
        return node.value == "Manifest"
    return False


def test_the_cores_and_phases_never_construct_a_manifest():
    for name, node in _pinned_nodes():
        for item in ast.walk(node):
            if isinstance(item, ast.Name):
                assert item.id != "Manifest", name
            if isinstance(item, ast.Attribute):
                assert item.attr != "Manifest", name
            if isinstance(item, ast.Call):
                assert _call_name(item) != "Manifest", name
            if isinstance(item, (ast.arg, ast.AnnAssign)):
                assert not _mentions_manifest_name(
                    getattr(item, "annotation", None)
                ), name
            if isinstance(item, ast.FunctionDef):
                assert not _mentions_manifest_name(item.returns), name


def test_the_index_module_is_private_and_unexported():
    assert index_module.__name__ == "runevidence._workspace_index"
    for name in (
        "_MemberIndex",
        "_MemberView",
        "_member_index",
        "_failed_index",
        "_streamed_indexes",
        "_index_members",
        "_model_views",
    ):
        assert not hasattr(runevidence, name), name


def test_the_public_surface_is_unchanged():
    loader = inspect.signature(load_workspace)
    assert list(loader.parameters) == ["target"]
    assert [item.name for item in LoadedWorkspace.__dataclass_fields__.values()] == [
        "root",
        "path",
        "document",
        "members",
    ]
    assert list(inspect.signature(build_graph).parameters) == ["loaded"]
    assert list(inspect.signature(claim_states).parameters) == [
        "loaded",
        "graph",
        "findings_by_member",
        "failed_members",
    ]
    assert list(inspect.signature(run_member_checks).parameters) == [
        "loaded",
        "directory_artifacts",
    ]
    assert list(inspect.signature(report_data).parameters) == [
        "loaded",
        "graph",
        "states",
        "checks",
        "directory_artifacts",
        "baseline_root",
    ]
    core = inspect.signature(workspace_module._load_workspace_core)
    assert list(core.parameters) == ["target"]
    assert hasattr(workspace_module, "_indexed_loaded")
    assert list(inspect.signature(workspace_module._indexed_loaded).parameters) == [
        "target"
    ]
    assert hasattr(workspace_module, "_read_document")
    assert list(inspect.signature(workspace_module._read_document).parameters) == [
        "path"
    ]
    assert not hasattr(runevidence, "_load_workspace_core")
    assert not hasattr(runevidence, "_read_document")


def test_the_oom_residual_record_accepts_only_a_child_memory_error():
    """Only child exit 6 with ``MemoryError`` is the accepted residual record."""
    import scale_harness as harness

    oom = harness.ScaleFailure(
        "child exited 6: MemoryError: ",
        payload={"outcome": "error", "error": "MemoryError: "},
    )
    assert harness.memory_failure(oom) == {
        "outcome": "oom",
        "exit_code": 6,
        "error": "MemoryError: ",
    }
    deadline = harness.ScaleFailure(
        "child exited 6: OperationDeadline: the measured operation exceeded its deadline",
        payload={
            "outcome": "operation-deadline",
            "error": "OperationDeadline: the measured operation exceeded its deadline",
        },
    )
    assert harness.memory_failure(deadline) is None
    wrong_exit = harness.ScaleFailure(
        "child exited 5: MemoryError: ",
        payload={"outcome": "error", "error": "MemoryError: "},
    )
    assert harness.memory_failure(wrong_exit) is None
    no_payload = harness.ScaleFailure("child exceeded its 150.0 s launch timeout")
    assert harness.memory_failure(no_payload) is None


def test_author_early_refusals_drop_the_first_member_set(head_for, base_for):
    """The stale check precedes every member read; refusals read no member."""
    bad = SCENARIO_BY_NAME["author-bad-format"]
    bad_result, _ = head_for(bad)
    bad_base, _ = base_for(bad)
    assert bad_result.counts["document_reads"] == 0
    assert bad_result.counts["read_member_manifest"] == 0
    assert bad_base.counts["read_member_manifest"] == 0

    empty = SCENARIO_BY_NAME["author-empty-operations"]
    empty_result, _ = head_for(empty)
    empty_base, _ = base_for(empty)
    assert empty_result.counts["document_reads"] == 1
    assert empty_result.counts["read_member_manifest"] == 0
    assert empty_base.counts["read_member_manifest"] == 6

    stale = SCENARIO_BY_NAME["author-stale"]
    stale_result, _ = head_for(stale)
    stale_base, _ = base_for(stale)
    assert stale_result.counts["document_reads"] == 2
    assert stale_result.counts["read_member_manifest"] == 0
    assert len(stale_result.counts["trace"]) == 2
    assert all(
        entry[0] == "_read_document" for entry in stale_result.counts["trace"]
    )
    # Base: document, N member reads, document, refusal.
    base_trace = stale_base.counts["trace"]
    assert base_trace[0][0] == "_read_document"
    assert base_trace[-1][0] == "_read_document"
    assert [
        entry[0] for entry in base_trace[1:-1]
    ] == ["read_member_manifest", "parse_manifest_source"] * 6
    assert stale_base.counts["read_member_manifest"] == 6
    # Empty operations: the document is read by the core, never by the patch.
    assert empty_base.counts["trace"][0][0] == "_read_document"
    assert [
        entry[0] for entry in empty_base.counts["trace"][1:]
    ] == ["read_member_manifest", "parse_manifest_source"] * 6


def test_the_baseline_rows_assert_status_and_removed_members(head_for):
    expected = {
        "identical": ("unchanged", []),
        "changed": ("unchanged", []),
        "re-keyed": ("re-keyed", ["b00000", "b00001", "b00002", "b00003"]),
        "re-pathed": ("re-pathed", []),
        "baseline-missing": ("baseline-missing", []),
    }
    for variant, (status, removed) in expected.items():
        scenario = SCENARIO_BY_NAME[f"report-baseline-{variant}"]
        result, _ = head_for(scenario)
        payload = json.loads(result.stdout)
        assert payload["exit_code"] == 0, variant
        assert payload["baseline"]["removed_members"] == removed, variant
        statuses = {member["status"] for member in payload["baseline"]["members"]}
        assert status in statuses, (variant, statuses)
