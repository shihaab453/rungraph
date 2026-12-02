"""Full-set base comparator arm (opt-in, ``scale`` marker).

The design is ``progress/FULL-SET-BASE-ARM-PLAN-2026-12-02.md``. This module is
test-only: it runs the delivered ``c699c12`` CLI from a separate source root and
pairs those base medians with the frozen head record. It never changes ``src``,
the caps or a finding.

Opt in with all three environment variables::

    RUNEVIDENCE_SCALE_FULL_SET=1
    RUNEVIDENCE_SCALE_FULL_SET_BASE=1
    RUNEVIDENCE_SCALE_SOURCE_ROOT=/path/to/the/c699c12/worktree

The base HEAD is pinned and asserted before the first child. Without the base
source root the rows skip cleanly; a wrong checkout fails rather than falling
back to the head tree.

Rows, each one fresh ``sys.executable`` child with one operation:

* 30 admission base runs: five routes times 250/1,000 members times three runs
  on ``heavy``, with ``tracemalloc`` on because the head record is instrumented;
* 30 record-only ``heavy-padded`` context runs on the same cells;
* 10 plain, tracer-off base runs (one per route and member count), recorded and
  never used for admission;
* 10 head parity children at 250/1,000 (one per route and member count),
  recording raw stdout, stderr, exit and the ``author`` document hash;
* the control, near-cap and rich-object context rows.

The admission decision is computed only from the frozen pre-run head values in
section 7 of the plan plus the new base medians. The new head parity children
supply bytes, never a memory value.
"""

from __future__ import annotations

import os
import platform
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from statistics import median

import pytest

import scale_harness as harness
import scale_vectors as vectors
from scale_vectors import scale_fixtures  # noqa: F401 - pytest fixture
from test_scale_memory import (
    FULL_SET_BAND_FLOOR_MB,
    full_set_band,
    full_set_head_below_base,
)

REPO = Path(__file__).resolve().parents[1]

BASE_ENV = "RUNEVIDENCE_SCALE_FULL_SET_BASE"
FULL_SET_ENV = "RUNEVIDENCE_SCALE_FULL_SET"
SMOKE_ENV = "RUNEVIDENCE_SCALE_FULL_SET_BASE_SMOKE"
RECORD_ENV = "RUNEVIDENCE_SCALE_FULL_SET_BASE_RECORD"

BASE_COMMIT = "c699c1277def97aa15eba313b0901631b5f376f8"
BASE_TREE = "c699c12"
HEAD_TREE = "7820c8c"

FULL_SET_ROUTES = ("validate", "report", "impact", "graph", "author")
MEMBER_COUNTS = (250, 1_000)
BASE_RUNS = 3

# Section 7 of the frozen plan. These are copied exactly and are never
# recomputed from the new head parity children.
FULL_SET_HEAD_VALUES = {
    ("validate", 250): (10.977, 6.859, 0.015),
    ("validate", 1_000): (22.734, 21.730, 0.011),
    ("report", 250): (11.016, 6.859, 0.008),
    ("report", 1_000): (22.738, 21.781, 0.093),
    ("impact", 250): (11.012, 5.035, 0.094),
    ("impact", 1_000): (21.137, 16.414, 0.105),
    ("graph", 250): (9.555, 8.555, 0.011),
    ("graph", 1_000): (32.238, 31.871, 0.090),
    ("author", 250): (10.281, 3.184, 0.703),
    ("author", 1_000): (16.367, 10.621, 0.105),
}

pytestmark = [
    pytest.mark.scale,
    pytest.mark.skipif(
        platform.system() != "Linux", reason=harness.LINUX_ONLY_REASON
    ),
    pytest.mark.skipif(
        os.environ.get(FULL_SET_ENV) != "1",
        reason=f"set {FULL_SET_ENV}=1 to run the full-set scale rows",
    ),
    pytest.mark.skipif(
        os.environ.get(BASE_ENV) != "1",
        reason=f"set {BASE_ENV}=1 to run the full-set base comparator arm",
    ),
]


# --- fixtures --------------------------------------------------------------


@pytest.fixture(scope="session")
def base_root() -> Path:
    """The pinned ``c699c12`` checkout, asserted before any child starts."""
    value = os.environ.get(harness.SOURCE_ROOT_ENV)
    if not value:
        pytest.skip(
            f"{harness.SOURCE_ROOT_ENV} is unset; point it at the c699c12 "
            "worktree to run the base comparator arm"
        )
    root = Path(value)
    assert root.is_dir(), f"{harness.SOURCE_ROOT_ENV}={value!r} is not a directory"
    resolved = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert resolved.returncode == 0, resolved.stderr
    assert resolved.stdout.strip() == BASE_COMMIT, (
        f"base source root {root} is at {resolved.stdout.strip()!r}, not "
        f"{BASE_COMMIT!r}; refusing a wrong or stale checkout"
    )
    return root


@pytest.fixture(scope="session")
def full_set_base_record() -> list[dict]:
    return []


@contextmanager
def _source_root(root: Path | None):
    """Temporarily point the delivered child environment at one source tree."""
    previous = os.environ.get(harness.SOURCE_ROOT_ENV)
    try:
        if root is None:
            os.environ.pop(harness.SOURCE_ROOT_ENV, None)
        else:
            os.environ[harness.SOURCE_ROOT_ENV] = str(root)
        yield
    finally:
        if previous is None:
            os.environ.pop(harness.SOURCE_ROOT_ENV, None)
        else:
            os.environ[harness.SOURCE_ROOT_ENV] = previous


# --- records ---------------------------------------------------------------


def _record_path() -> Path | None:
    value = os.environ.get(RECORD_ENV)
    return Path(value) if value else None


def _append(records: list[dict], record: dict) -> dict:
    records.append(record)
    path = _record_path()
    if path is not None:
        import json

        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def _failed_record(
    exc: BaseException,
    *,
    kind: str,
    route: str,
    fixture: str,
    members: int,
    run: int,
    mode: str,
    tree: str,
    base_head: str,
    source_root: Path | str | None,
    fixture_path: Path,
) -> dict:
    payload = getattr(exc, "payload", None) or {}
    message = str(exc)
    match = re.search(r"child exited (\d+)", message)
    exit_code = int(match.group(1)) if match else payload.get("exit_code")
    signal = "timeout" if "exceeded its" in message else payload.get("signal")
    return {
        "kind": kind,
        "route": route,
        "fixture": fixture,
        "members": members,
        "run": run,
        "mode": mode,
        "tree": tree,
        "base_head": base_head,
        "source_root": str(source_root) if source_root else "",
        "declared_source_root": str(source_root) if source_root else "",
        "imported_package": payload.get("imported_package"),
        "fixture_path": str(fixture_path),
        "exit_code": exit_code,
        "signal": signal,
        "peak_kb": None,
        "baseline_kb": None,
        "delta_mb": None,
        "reset_gap_kb": None,
        "seconds": None,
        "output_bytes": None,
        "stdout_bytes": None,
        "stderr_bytes": None,
        "stdout_sha256": None,
        "stderr_sha256": None,
        "read_member_manifest": None,
        "parse_manifest_source": None,
        "document_reads": None,
        "document_sha256": None,
        "document_bytes": None,
        "outcome": "failed",
        "error": message,
        "payload": payload,
    }


def _row_record(
    report: dict,
    *,
    kind: str,
    route: str,
    fixture: str,
    members: int,
    run: int,
    mode: str,
    tree: str,
    base_head: str,
    fixture_path: Path,
) -> dict:
    facts = report["facts"]
    return {
        "kind": kind,
        "route": route,
        "fixture": fixture,
        "members": members,
        "run": run,
        "mode": mode,
        "tree": tree,
        "base_head": base_head,
        "source_root": facts["source_root"],
        "declared_source_root": facts.get("declared_source_root", ""),
        "imported_package": facts["source_root"],
        "fixture_path": str(fixture_path),
        "exit_code": facts["exit_code"],
        "signal": 0,
        "peak_kb": report["peak_kb"],
        "baseline_kb": report["baseline_kb"],
        "delta_mb": report["delta_mb"],
        "reset_gap_kb": report["reset_gap_kb"],
        "seconds": report["seconds"],
        "output_bytes": facts["output_bytes"],
        "stdout_bytes": facts["stdout_bytes"],
        "stderr_bytes": facts["stderr_bytes"],
        "stdout_sha256": facts["stdout_sha256"],
        "stderr_sha256": facts["stderr_sha256"],
        "read_member_manifest": facts["read_member_manifest"],
        "parse_manifest_source": facts["parse_manifest_source"],
        "document_reads": facts["document_reads"],
        "document_sha256": facts.get("document_sha256"),
        "document_bytes": facts.get("document_bytes"),
        "outcome": "ok",
        "error": None,
        "payload": None,
    }


def _run_base(
    scale_fixtures,
    records: list[dict],
    name: str,
    root: Path,
    *,
    base_root: Path,
    route: str,
    fixture: str,
    members: int,
    run: int,
    trace: bool,
    prepare_budget_s: float,
    operation_deadline_s: float,
    allow_oom: bool = False,
    expected_exit: int | None = 0,
) -> dict:
    mode = "instrumented" if trace else "plain"
    spec = {
        "vector": "full_set_base",
        "root": str(root),
        "route": route,
        "members": members,
        "trace": trace,
        "operation_deadline_s": operation_deadline_s,
        "source_root": str(base_root),
        "expected_base_head": BASE_COMMIT,
        "copy_suffix": f"base-{fixture}-{members}-r{run}",
    }
    prepare_deadline = time.monotonic() + prepare_budget_s
    spec_path = scale_fixtures.write_spec(f"base-{name}", spec)
    try:
        with _source_root(base_root):
            report = harness.run_child(
                spec_path, prepare_deadline, operation_deadline_s
            )
    except harness.ScaleUnavailable as exc:
        if os.environ.get(harness.REQUIRED_ENV) == "1":
            pytest.fail(
                f"scale measurement unavailable under {harness.REQUIRED_ENV}=1: {exc}"
            )
        pytest.skip(f"scale measurement unavailable: {exc}")
    except (harness.ScaleFailure, harness.PrepareDeadlineExceeded) as exc:
        record = _append(
            records,
            _failed_record(
                exc,
                kind="base",
                route=route,
                fixture=fixture,
                members=members,
                run=run,
                mode=mode,
                tree=HEAD_TREE,
                base_head=BASE_TREE,
                source_root=base_root,
                fixture_path=root,
            ),
        )
        print(
            f"full-set-base {fixture} {route} m={members} run={run} "
            f"{mode}: FAILED ({record['error']})"
        )
        if allow_oom and isinstance(exc, harness.ScaleFailure):
            oom = harness.memory_failure(exc)
            if oom is not None:
                record["outcome"] = "oom"
                record["exit_code"] = oom["exit_code"]
                record["error"] = oom["error"]
                print(
                    f"full-set-base {fixture} {route} m={members} run={run}: "
                    f"recorded OOM residual (child exit {oom['exit_code']})"
                )
                return record
        raise
    record = _append(
        records,
        _row_record(
            report,
            kind="base",
            route=route,
            fixture=fixture,
            members=members,
            run=run,
            mode=mode,
            tree=HEAD_TREE,
            base_head=BASE_TREE,
            fixture_path=root,
        ),
    )
    if expected_exit is not None and record["exit_code"] != expected_exit:
        # A route that exits nonzero is a failed row, not a skip and not a
        # usable comparator. The table records the route exit.
        record["outcome"] = "failed"
        record["error"] = (
            f"route exited {record['exit_code']}, expected {expected_exit}"
        )
    print(
        f"full-set-base {fixture} {route} m={members} run={run} {mode}: "
        f"delta {record['delta_mb']:.3f} MiB, {record['seconds']:.1f} s, "
        f"exit {record['exit_code']}, out {record['output_bytes']} B, "
        f"reads {record['read_member_manifest']}, "
        f"parses {record['parse_manifest_source']}, "
        f"source {record['source_root']}"
    )
    return record


def _run_head_parity(
    scale_fixtures,
    records: list[dict],
    name: str,
    root: Path,
    *,
    route: str,
    fixture: str,
    members: int,
    prepare_budget_s: float,
    operation_deadline_s: float,
) -> dict:
    spec = {
        "vector": "full_set_base",
        "root": str(root),
        "route": route,
        "members": members,
        "trace": False,
        "operation_deadline_s": operation_deadline_s,
        "source_root": str(REPO),
        "copy_suffix": f"head-{fixture}-{members}",
    }
    prepare_deadline = time.monotonic() + prepare_budget_s
    spec_path = scale_fixtures.write_spec(f"head-parity-{name}", spec)
    try:
        with _source_root(None):
            report = harness.run_child(
                spec_path, prepare_deadline, operation_deadline_s
            )
    except (harness.ScaleFailure, harness.PrepareDeadlineExceeded) as exc:
        record = _append(
            records,
            _failed_record(
                exc,
                kind="parity",
                route=route,
                fixture=fixture,
                members=members,
                run=0,
                mode="plain",
                tree=HEAD_TREE,
                base_head=BASE_TREE,
                source_root=REPO,
                fixture_path=root,
            ),
        )
        print(
            f"full-set-parity head {route} m={members}: FAILED "
            f"({record['error']})"
        )
        return record
    record = _append(
        records,
        _row_record(
            report,
            kind="parity",
            route=route,
            fixture=fixture,
            members=members,
            run=0,
            mode="plain",
            tree=HEAD_TREE,
            base_head=BASE_TREE,
            fixture_path=root,
        ),
    )
    print(
        f"full-set-parity head {route} m={members}: exit {record['exit_code']}, "
        f"stdout {record['stdout_sha256'][:12]}, "
        f"stderr {record['stderr_sha256'][:12]}, "
        f"doc {str(record['document_sha256'])[:12]}"
    )
    return record


# --- measurement rows ------------------------------------------------------


@pytest.mark.parametrize("run", range(BASE_RUNS))
@pytest.mark.parametrize("members", MEMBER_COUNTS)
@pytest.mark.parametrize("route", FULL_SET_ROUTES)
def test_full_set_base_heavy(
    scale_fixtures, base_root, full_set_base_record, members, route, run
):
    """Thirty admission runs: five routes, two member counts, three fresh children."""
    root = scale_fixtures.discover_root(
        f"full-set-heavy-{members}",
        lambda path: vectors.build_full_set_heavy(path, members),
    )
    record = _run_base(
        scale_fixtures,
        full_set_base_record,
        f"heavy-{members}-{route}-r{run}",
        root,
        base_root=base_root,
        route=route,
        fixture="heavy",
        members=members,
        run=run,
        trace=True,
        prepare_budget_s=900,
        operation_deadline_s=300 if members == 1_000 else 120,
    )
    assert record["outcome"] == "ok", record
    assert record["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, record
    assert record["peak_kb"] >= record["baseline_kb"] - harness.RESET_TOLERANCE_KB
    assert record["exit_code"] == 0, record
    assert Path(record["source_root"]).is_relative_to(
        (base_root / "src").resolve()
    ), record
    assert record["seconds"] <= (300 if members == 1_000 else 120), record


@pytest.mark.parametrize("run", range(BASE_RUNS))
@pytest.mark.parametrize("members", MEMBER_COUNTS)
@pytest.mark.parametrize("route", FULL_SET_ROUTES)
def test_full_set_base_heavy_padded(
    scale_fixtures, base_root, full_set_base_record, members, route, run
):
    """Thirty record-only padded context runs; never an admission input."""
    root = scale_fixtures.discover_root(
        f"full-set-heavy-padded-{members}",
        lambda path: vectors.build_full_set_heavy_padded(path, members),
    )
    record = _run_base(
        scale_fixtures,
        full_set_base_record,
        f"padded-{members}-{route}-r{run}",
        root,
        base_root=base_root,
        route=route,
        fixture="heavy-padded",
        members=members,
        run=run,
        trace=True,
        prepare_budget_s=900,
        operation_deadline_s=300 if members == 1_000 else 120,
    )
    assert record["outcome"] == "ok", record
    assert record["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, record
    assert record["exit_code"] == 0, record


@pytest.mark.parametrize("members", MEMBER_COUNTS)
@pytest.mark.parametrize("route", FULL_SET_ROUTES)
def test_full_set_base_plain(
    scale_fixtures, base_root, full_set_base_record, members, route
):
    """One tracer-off run per cell; recorded separately, never admission."""
    root = scale_fixtures.discover_root(
        f"full-set-heavy-{members}",
        lambda path: vectors.build_full_set_heavy(path, members),
    )
    record = _run_base(
        scale_fixtures,
        full_set_base_record,
        f"plain-{members}-{route}",
        root,
        base_root=base_root,
        route=route,
        fixture="heavy",
        members=members,
        run=0,
        trace=False,
        prepare_budget_s=900,
        operation_deadline_s=300 if members == 1_000 else 120,
    )
    assert record["outcome"] == "ok", record
    assert record["exit_code"] == 0, record


@pytest.mark.parametrize("members", MEMBER_COUNTS)
@pytest.mark.parametrize("route", FULL_SET_ROUTES)
def test_full_set_base_head_parity(
    scale_fixtures, base_root, full_set_base_record, members, route
):
    """One head child per route and member count at the same absolute path."""
    root = scale_fixtures.discover_root(
        f"full-set-heavy-{members}",
        lambda path: vectors.build_full_set_heavy(path, members),
    )
    base = _base_reference(
        scale_fixtures,
        full_set_base_record,
        root,
        base_root=base_root,
        route=route,
        members=members,
    )
    head = _run_head_parity(
        scale_fixtures,
        full_set_base_record,
        f"{members}-{route}",
        root,
        route=route,
        fixture="heavy",
        members=members,
        prepare_budget_s=900,
        operation_deadline_s=300 if members == 1_000 else 120,
    )
    verdict = _parity_verdict(base, head, route)
    print(f"full-set-parity {route} m={members}: {verdict}")
    assert head["outcome"] in {"ok", "failed"}, head
    if base is not None and base["outcome"] == "ok" and head["outcome"] == "ok":
        # A mismatch is a residual, not an apparatus failure, so it is
        # recorded in the table and asserted only by the smoke row.
        pass


def _base_reference(
    scale_fixtures,
    records: list[dict],
    root: Path,
    *,
    base_root: Path,
    route: str,
    members: int,
) -> dict | None:
    for record in records:
        if (
            record["kind"] == "base"
            and record["fixture"] == "heavy"
            and record["mode"] == "instrumented"
            and record["route"] == route
            and record["members"] == members
            and record["outcome"] == "ok"
        ):
            return record
    try:
        return _run_base(
            scale_fixtures,
            records,
            f"parity-reference-{members}-{route}",
            root,
            base_root=base_root,
            route=route,
            fixture="heavy",
            members=members,
            run=0,
            trace=True,
            prepare_budget_s=900,
            operation_deadline_s=300 if members == 1_000 else 120,
        )
    except (harness.ScaleFailure, harness.PrepareDeadlineExceeded):
        return None


def _parity_verdict(base: dict | None, head: dict, route: str) -> str:
    if base is None or base["outcome"] != "ok":
        return "residual: base failed"
    if head["outcome"] != "ok":
        return "residual: head failed"
    if (
        base["exit_code"] != head["exit_code"]
        or base["stdout_sha256"] != head["stdout_sha256"]
        or base["stderr_sha256"] != head["stderr_sha256"]
    ):
        return "residual: parity"
    if route == "author" and base["document_sha256"] != head["document_sha256"]:
        return "residual: parity"
    return "ok"


# --- context rows ----------------------------------------------------------


CONTROL_ROWS = (
    ("one-member", vectors.build_full_set_one_member, "validate", 1, False),
    ("empty-members", vectors.build_full_set_empty_members, "validate", 0, True),
    ("zero-byte", vectors.build_full_set_zero_byte, "validate", 0, True),
)


@pytest.mark.parametrize(
    "name,builder,route,members,refused",
    CONTROL_ROWS,
    ids=[item[0] for item in CONTROL_ROWS],
)
def test_full_set_base_controls(
    scale_fixtures, base_root, full_set_base_record, name, builder, route, members, refused
):
    """The one-member and two empty-document controls must match head bytes."""
    root = scale_fixtures.discover_root(f"full-set-{name}", builder)
    base = _run_base(
        scale_fixtures,
        full_set_base_record,
        f"control-{name}",
        root,
        base_root=base_root,
        route=route,
        fixture=name,
        members=members,
        run=0,
        trace=True,
        prepare_budget_s=120,
        operation_deadline_s=120,
        expected_exit=2 if refused else 0,
    )
    head = _run_head_parity(
        scale_fixtures,
        full_set_base_record,
        f"control-{name}",
        root,
        route=route,
        fixture=name,
        members=members,
        prepare_budget_s=120,
        operation_deadline_s=120,
    )
    assert base["outcome"] == "ok", base
    assert head["outcome"] == "ok", head
    assert base["exit_code"] == (2 if refused else 0), base
    assert head["exit_code"] == base["exit_code"], head
    assert head["stdout_sha256"] == base["stdout_sha256"], (head, base)
    assert head["stderr_sha256"] == base["stderr_sha256"], (head, base)


@pytest.mark.parametrize("route", ["validate", "graph"])
def test_full_set_base_near_cap(
    scale_fixtures, base_root, full_set_base_record, route
):
    """Near-cap rows are record-only; a graph OOM is a recorded failed row."""
    root = scale_fixtures.discover_root(
        "full-set-near-cap", vectors.build_full_set_near_cap
    )
    record = _run_base(
        scale_fixtures,
        full_set_base_record,
        f"near-cap-{route}",
        root,
        base_root=base_root,
        route=route,
        fixture="near-cap",
        members=2,
        run=0,
        trace=True,
        prepare_budget_s=120,
        operation_deadline_s=120,
        allow_oom=route == "graph",
        expected_exit=0 if route == "validate" else None,
    )
    if route == "validate":
        assert record["outcome"] == "ok", record
        assert record["exit_code"] == 0, record
    else:
        assert record["outcome"] in {"ok", "oom"}, record


@pytest.mark.parametrize("route", ["validate", "report", "graph"])
def test_full_set_base_rich_object(
    scale_fixtures, base_root, full_set_base_record, route
):
    """Rich-object context: many objects, little metadata; record-only."""
    root = scale_fixtures.discover_root(
        "full-set-rich-3", lambda path: vectors.build_full_set_rich(path, 3)
    )
    record = _run_base(
        scale_fixtures,
        full_set_base_record,
        f"rich-{route}",
        root,
        base_root=base_root,
        route=route,
        fixture="rich",
        members=3,
        run=0,
        trace=True,
        prepare_budget_s=120,
        operation_deadline_s=120,
    )
    assert record["outcome"] == "ok", record
    assert record["exit_code"] == 0, record


# --- smoke -----------------------------------------------------------------


@pytest.mark.skipif(
    os.environ.get(SMOKE_ENV) != "1",
    reason=f"set {SMOKE_ENV}=1 for the local one-route smoke",
)
def test_full_set_base_smoke_validate_250(
    scale_fixtures, base_root, full_set_base_record
):
    """Local smoke: one base child and one head parity row at 250 members."""
    root = scale_fixtures.discover_root(
        "full-set-heavy-250",
        lambda path: vectors.build_full_set_heavy(path, 250),
    )
    base = _run_base(
        scale_fixtures,
        full_set_base_record,
        "smoke-validate-250",
        root,
        base_root=base_root,
        route="validate",
        fixture="heavy",
        members=250,
        run=0,
        trace=True,
        prepare_budget_s=900,
        operation_deadline_s=120,
    )
    head = _run_head_parity(
        scale_fixtures,
        full_set_base_record,
        "smoke-validate-250",
        root,
        route="validate",
        fixture="heavy",
        members=250,
        prepare_budget_s=900,
        operation_deadline_s=120,
    )
    assert base["outcome"] == "ok", base
    assert head["outcome"] == "ok", head
    assert base["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, base
    assert Path(base["source_root"]).is_relative_to((base_root / "src").resolve())
    assert base["exit_code"] == 0, base
    assert _parity_verdict(base, head, "validate") == "ok", (base, head)
    assert base["stdout_sha256"] == head["stdout_sha256"], (base, head)
    assert base["stderr_sha256"] == head["stderr_sha256"], (base, head)


# --- the record ------------------------------------------------------------


def _cell(
    records: list[dict],
    *,
    fixture: str,
    route: str,
    members: int,
    mode: str = "instrumented",
) -> list[dict]:
    return sorted(
        [
            record
            for record in records
            if record["kind"] == "base"
            and record["fixture"] == fixture
            and record["route"] == route
            and record["members"] == members
            and record["mode"] == mode
        ],
        key=lambda record: record["run"],
    )


def _run_values(cell: list[dict], run: int, key: str, digits: int | None = None) -> str:
    for record in cell:
        if record["run"] != run:
            continue
        if record["outcome"] != "ok":
            return record["outcome"]
        value = record.get(key)
        if value is None:
            return "-"
        if digits is not None:
            return f"{value:.{digits}f}"
        return str(value)
    return "-"


def _ok_values(cell: list[dict], key: str) -> list[float]:
    return [
        record[key]
        for record in cell
        if record["outcome"] == "ok" and record.get(key) is not None
    ]


def _print_cell_table(records: list[dict], fixture: str, title: str) -> None:
    print()
    print(title)
    header = (
        "route   m     r0      r1      r2      median  spread  exit  "
        "seconds       out bytes           reads        parses       fixture  status"
    )
    print(header)
    for route in FULL_SET_ROUTES:
        for members in MEMBER_COUNTS:
            cell = _cell(
                records, fixture=fixture, route=route, members=members
            )
            deltas = _ok_values(cell, "delta_mb")
            runs = [_run_values(cell, run, "delta_mb", 3) for run in range(BASE_RUNS)]
            med = f"{median(deltas):.3f}" if deltas else "-"
            spread = f"{max(deltas) - min(deltas):.3f}" if deltas else "-"
            exits = [_run_values(cell, run, "exit_code") for run in range(BASE_RUNS)]
            seconds = [
                _run_values(cell, run, "seconds", 1) for run in range(BASE_RUNS)
            ]
            outputs = [
                _run_values(cell, run, "output_bytes") for run in range(BASE_RUNS)
            ]
            reads = [
                _run_values(cell, run, "read_member_manifest")
                for run in range(BASE_RUNS)
            ]
            parses = [
                _run_values(cell, run, "parse_manifest_source")
                for run in range(BASE_RUNS)
            ]
            path = next(
                (record["fixture_path"] for record in cell if record.get("fixture_path")),
                "-",
            )
            status = (
                "ok"
                if len(cell) == BASE_RUNS
                and all(record["outcome"] == "ok" for record in cell)
                else "failed"
            )
            print(
                f"{route:<7} {members:<5} "
                f"{runs[0]:<7} {runs[1]:<7} {runs[2]:<7} "
                f"{med:<7} {spread:<7} "
                f"{','.join(exits):<5} {','.join(seconds):<12} "
                f"{','.join(outputs):<19} {','.join(reads):<12} "
                f"{','.join(parses):<12} {path}  {status}"
            )


def _parity_cell(
    records: list[dict], *, route: str, members: int
) -> tuple[dict | None, dict | None]:
    base = None
    head = None
    for record in records:
        if record["kind"] == "parity" and record["route"] == route and record["members"] == members:
            head = record
        if (
            record["kind"] == "base"
            and record["mode"] == "instrumented"
            and record["fixture"] == "heavy"
            and record["route"] == route
            and record["members"] == members
            and record["run"] == 0
        ):
            base = record
    return base, head


def _print_pairing(records: list[dict]) -> None:
    print()
    print("Pairing table (head values copied from the frozen plan, never recomputed)")
    print(
        "route   m     H_head  P_head  P_spread  band_thr  H_base  base_spread  "
        "H_head<H_base  band   parity  verdict"
    )
    for route in FULL_SET_ROUTES:
        for members in MEMBER_COUNTS:
            head_heavy, head_padded, padded_spread = FULL_SET_HEAD_VALUES[
                (route, members)
            ]
            threshold = max(
                head_padded + max(padded_spread, FULL_SET_BAND_FLOOR_MB),
                2.0 * head_padded,
            )
            base_cell = _cell(
                records, fixture="heavy", route=route, members=members
            )
            base_values = _ok_values(base_cell, "delta_mb")
            h_base = median(base_values) if base_values else None
            base_spread = (
                max(base_values) - min(base_values) if base_values else None
            )
            below = (
                full_set_head_below_base(head_heavy, h_base)
                if h_base is not None
                else False
            )
            band = full_set_band(head_heavy, head_padded, padded_spread)
            base, head = _parity_cell(records, route=route, members=members)
            parity = _parity_verdict(base, head, route) if head is not None else "missing"
            if len(base_values) != BASE_RUNS:
                verdict = "residual: base failed"
            elif parity != "ok":
                verdict = "residual: parity"
            elif not band:
                verdict = "residual: band"
            elif not below:
                verdict = "residual: head-above-base"
            else:
                verdict = "admitted"
            print(
                f"{route:<7} {members:<5} "
                f"{head_heavy:<7.3f} {head_padded:<7.3f} {padded_spread:<9.3f} "
                f"{threshold:<9.3f} "
                f"{(f'{h_base:.3f}' if h_base is not None else '-'):<7} "
                f"{(f'{base_spread:.3f}' if base_spread is not None else '-'):<12} "
                f"{str(below):<14} {str(band):<6} {parity:<7} {verdict}"
            )


def _print_parity(records: list[dict]) -> None:
    print()
    print("Parity table (base run 0 against one fresh head child)")
    print(
        "route   m     base_stdout   head_stdout   stdout_eq  stderr_eq  exit_eq  "
        "base_doc      head_doc      doc_eq  verdict"
    )
    for route in FULL_SET_ROUTES:
        for members in MEMBER_COUNTS:
            base, head = _parity_cell(records, route=route, members=members)
            verdict = _parity_verdict(base, head, route) if head is not None else "missing"

            def short(value):
                return str(value)[:12] if value else "-"

            ready = base is not None and head is not None
            stdout_eq = (
                base["stdout_sha256"] == head["stdout_sha256"] if ready else "-"
            )
            stderr_eq = (
                base["stderr_sha256"] == head["stderr_sha256"] if ready else "-"
            )
            exit_eq = base["exit_code"] == head["exit_code"] if ready else "-"
            doc_eq = (
                base["document_sha256"] == head["document_sha256"]
                if ready and route == "author"
                else "-"
            )
            print(
                f"{route:<7} {members:<5} "
                f"{short(base and base['stdout_sha256']):<13} "
                f"{short(head and head['stdout_sha256']):<13} "
                f"{str(stdout_eq):<10} {str(stderr_eq):<10} {str(exit_eq):<8} "
                f"{short(base and base['document_sha256']):<13} "
                f"{short(head and head['document_sha256']):<13} "
                f"{str(doc_eq):<7} {verdict}"
            )


def test_full_set_base_record_tables(base_root, full_set_base_record):
    """Print the 30-cell, padded, pairing and parity tables."""
    records = full_set_base_record
    print()
    print(
        f"full-set base arm: tree {HEAD_TREE}, base {BASE_TREE}, "
        f"{sum(1 for record in records if record['kind'] == 'base')} base rows, "
        f"{sum(1 for record in records if record['kind'] == 'parity')} parity rows"
    )
    _print_cell_table(
        records,
        "heavy",
        "Base heavy table (instrumented, admission input; 5 routes x 2 counts x 3 runs)",
    )
    _print_cell_table(
        records,
        "heavy-padded",
        "Base heavy-padded table (instrumented, record-only context)",
    )
    _print_pairing(records)
    _print_parity(records)
