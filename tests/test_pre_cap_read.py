"""The pre-cap document read: one bounded seam and the folded save read.

The design is ``docs/pre-cap-read-rfc.md``. This module is the default-suite
proof of its section 8 rows: the seam's first-read hint, the 64 KiB growth
loop, the one ``len(data) > MAX`` decision, the save fold, the six recorded
public outcomes and the eleven mutation pairings. The real-cap, 1 GiB and
sustained one-byte rows are ``scale`` and opt in through
``RUNEVIDENCE_SCALE_PRE_CAP_READ=1``.

Every fixture is fixed: the sparse NUL sizes, the 969-byte document and the
one-byte fake are deterministic, so no row uses an RNG.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import inspect
import json
import os
import subprocess
import sys
import threading
import tracemalloc
from pathlib import Path

import pytest

import runevidence
from runevidence import workspace
from runevidence.rungraph_cli import main
from runevidence.workspace import (
    MAX_WORKSPACE_BYTES,
    Workspace,
    WorkspaceError,
    _load_workspace_core,
    _read_document,
    apply_patch,
    canonical_document,
    load_workspace,
    save_workspace,
)

CAP = MAX_WORKSPACE_BYTES
REFUSAL = f"workspace document is larger than {CAP} bytes"
REPO = Path(__file__).resolve().parents[1]
SCALE_ENV = "RUNEVIDENCE_SCALE_PRE_CAP_READ"
scale_only = pytest.mark.skipif(
    os.environ.get(SCALE_ENV) != "1",
    reason=f"set {SCALE_ENV}=1 to run the real-cap pre-cap read rows",
)
linux_only = pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="the /proc and RLIMIT_AS rows are Linux only",
)
posix_only = pytest.mark.skipif(
    os.name == "nt", reason="the FIFO and errno rows are POSIX only"
)

MANIFEST = {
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


# --- fixtures --------------------------------------------------------------


def _document(path: str = "a", **overrides) -> dict:
    document = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "w",
        "name": "w",
        "members": [{"id": "a", "path": path}],
    }
    document.update(overrides)
    return document


def _write_manifest(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "runevidence.json"
    path.write_text(json.dumps(MANIFEST), encoding="utf-8")
    return path


def _canonical(document: dict) -> bytes:
    return canonical_document(Workspace.model_validate(document))


def _sized_document(target: int) -> tuple[Workspace, bytes]:
    """A one-member workspace whose canonical encoding is exactly ``target``."""
    document = _document(description="")
    base = len(_canonical(document))
    padding = target - base
    assert padding >= 0, (base, target)
    document["description"] = "x" * padding
    model = Workspace.model_validate(document)
    data = canonical_document(model)
    assert len(data) == target
    return model, data


def _workspace_root(tmp_path: Path) -> tuple[Path, bytes, str]:
    root = tmp_path / "root"
    root.mkdir()
    _write_manifest(root / "a")
    data = _canonical(_document())
    (root / "rungraph.json").write_bytes(data)
    return root, data, hashlib.sha256(data).hexdigest()


def _patch_file(tmp_path: Path, sha: str | None) -> Path:
    patch: dict = {
        "format": "rungraph-patch",
        "version": "0.1",
        "operations": [{"op": "set-workspace", "description": "w"}],
    }
    if sha is not None:
        patch["expected_sha256"] = sha
    path = tmp_path / "patch.json"
    path.write_text(json.dumps(patch), encoding="utf-8")
    return path


def _truncate(path: Path, size: int) -> Path:
    with path.open("wb") as handle:
        handle.truncate(size)
    return path


# --- handles ---------------------------------------------------------------


class _RecordingHandle:
    """A file-object proxy that records every requested read count."""

    def __init__(self, handle, requests: list[int]):
        self._handle = handle
        self.requests = requests
        self.returned = 0

    def read(self, size=-1):
        self.requests.append(size)
        chunk = self._handle.read(size)
        self.returned += len(chunk)
        return chunk

    def readinto(self, buffer):
        self.requests.append(len(buffer))
        count = self._handle.readinto(buffer)
        self.returned += count
        return count

    def __getattr__(self, name):
        return getattr(self._handle, name)

    def __enter__(self):
        self._handle.__enter__()
        return self

    def __exit__(self, *exc):
        return self._handle.__exit__(*exc)


class _ShortReader:
    """A real handle that returns at most ``limit`` bytes per read."""

    def __init__(self, handle, limit: int = 1):
        self._handle = handle
        self._limit = limit
        self.offset = 0

    def read(self, size=-1):
        if size is None or size < 0:
            requested = self._limit
        else:
            requested = min(size, self._limit)
        chunk = self._handle.read(requested)
        self.offset += len(chunk)
        return chunk

    def readinto(self, buffer):
        requested = min(len(buffer), self._limit)
        staging = bytearray(requested)
        count = self._handle.readinto(staging)
        buffer[:count] = staging[:count]
        self.offset += count
        return count

    def __getattr__(self, name):
        return getattr(self._handle, name)

    def __enter__(self):
        self._handle.__enter__()
        return self

    def __exit__(self, *exc):
        return self._handle.__exit__(*exc)


def _wrap_open(monkeypatch, target: Path, factory):
    """Patch ``Path.open`` to return ``factory(real)`` for one target only."""
    real_open = Path.open

    def spy(self, *args, **kwargs):
        real = real_open(self, *args, **kwargs)
        return factory(real)

    monkeypatch.setattr(Path, "open", spy)


# --- row 1: small-document tracemalloc ------------------------------------


def test_small_document_peak_is_the_eof_read_not_the_document(tmp_path):
    root, _, _ = _workspace_root(tmp_path)
    path = root / "rungraph.json"
    _, data = _sized_document(969)
    path.write_bytes(data)

    tracemalloc.start()
    try:
        returned = _read_document(path)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert len(returned) == 969
    assert returned == data
    assert peak < 1024 * 1024, peak


# --- row 2: the named bands stay green ------------------------------------
#
# ``tests/test_full_set_decomposition.py::test_fixed_n_peak_is_the_single_manifest_transient``
# and ``tests/test_row_route_streamed_load.py::test_fixed_n_peak_is_the_single_manifest_transient``
# are the named bands. The verification run records them; an unconditional
# MAX + 1 allocation fails both and the small-document row above.


# --- row 3: the exact read request list -----------------------------------


def test_read_count_spy_pins_the_exact_request_list(tmp_path, monkeypatch):
    root, _, _ = _workspace_root(tmp_path)
    path = root / "rungraph.json"
    _truncate(path, CAP + 1)
    requests: list[int] = []
    recorders: list[_RecordingHandle] = []

    def factory(real):
        recorder = _RecordingHandle(real, requests)
        recorders.append(recorder)
        return recorder

    _wrap_open(monkeypatch, path, factory)
    with pytest.raises(WorkspaceError) as refused:
        # The direct call is the killing row for a seam with no refusal: the
        # loader's defensive check would mask the same mutation.
        _read_document(path)

    assert str(refused.value) == REFUSAL
    assert requests == [CAP + 1], "the exact request list does not match"
    assert all(size <= CAP + 1 for size in requests)
    assert recorders[0].returned == CAP + 1


def test_read_count_spy_pins_the_at_cap_and_short_request_lists(tmp_path, monkeypatch):
    root, _, _ = _workspace_root(tmp_path)
    path = root / "rungraph.json"

    _truncate(path, CAP)
    requests: list[int] = []
    recorders: list[_RecordingHandle] = []

    def at_cap_factory(real):
        recorder = _RecordingHandle(real, requests)
        recorders.append(recorder)
        return recorder

    _wrap_open(monkeypatch, path, at_cap_factory)
    returned = _read_document(path)
    assert len(returned) == CAP
    # The first read asks for cap + 1 and returns the cap; the at-cap file
    # then needs one byte to prove EOF, and the seam returns that head directly.
    assert requests == [CAP + 1, 1]
    assert recorders[0].returned == CAP

    monkeypatch.undo()
    _, data = _sized_document(969)
    path.write_bytes(data)
    requests = []
    recorders = []

    def short_factory(real):
        recorder = _RecordingHandle(real, requests)
        recorders.append(recorder)
        return recorder

    _wrap_open(monkeypatch, path, short_factory)
    returned = _read_document(path)
    assert returned == data
    assert requests == [970, 64 * 1024]
    assert recorders[0].returned == 969


def test_a_source_longer_than_the_cap_is_never_read_past_the_budget(tmp_path, monkeypatch):
    root, _, _ = _workspace_root(tmp_path)
    path = root / "rungraph.json"
    _truncate(path, CAP + 4096)
    requests: list[int] = []
    recorders: list[_RecordingHandle] = []

    def factory(real):
        recorder = _RecordingHandle(real, requests)
        recorders.append(recorder)
        return recorder

    _wrap_open(monkeypatch, path, factory)
    with pytest.raises(WorkspaceError) as refused:
        _read_document(path)

    assert str(refused.value) == REFUSAL
    assert requests == [CAP + 1], "the exact request list does not match"
    assert recorders[0].returned == CAP + 1


# --- row 4: the boundary at a monkeypatched small cap ---------------------


def test_boundary_at_a_monkeypatched_small_cap(tmp_path, monkeypatch):
    cap = 400
    root = tmp_path / "root"
    root.mkdir()
    _write_manifest(root / "a")
    path = root / "rungraph.json"
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", 10**9)

    for target in (cap - 1, cap):
        model, data = _sized_document(target)
        path.write_bytes(data)
        monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)

        _, _, document, _ = _load_workspace_core(root)
        assert document.id == model.id
        loaded = load_workspace(root)
        patch = {
            "format": "rungraph-patch",
            "version": "0.1",
            "expected_sha256": hashlib.sha256(data).hexdigest(),
            "operations": [
                {"op": "set-workspace", "description": document.description or ""}
            ],
        }
        result = apply_patch(loaded, patch, dry_run=True)
        assert canonical_document(result) == data
        assert path.read_bytes() == data
        monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", 10**9)

    _, data = _sized_document(cap + 1)
    path.write_bytes(data)
    loaded = load_workspace(root)
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)

    with pytest.raises(WorkspaceError) as refused:
        _load_workspace_core(root)
    assert str(refused.value) == f"workspace document is larger than {cap} bytes"

    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": hashlib.sha256(data).hexdigest(),
        "operations": [{"op": "set-workspace", "description": "w"}],
    }
    with pytest.raises(WorkspaceError) as refused:
        apply_patch(loaded, patch, dry_run=True)
    assert str(refused.value) == f"workspace document is larger than {cap} bytes"
    assert path.read_bytes() == data


# --- row 5: the route envelopes -------------------------------------------


READ_REFUSAL = (
    b"{\n"
    b'  "format": "rungraph-error",\n'
    b'  "version": "0.1",\n'
    b'  "command": "%s",\n'
    b'  "error": {\n'
    b'    "code": "workspace",\n'
    b'    "message": "workspace document is larger than 16777216 bytes"\n'
    b"  },\n"
    b'  "exit_code": 2\n'
    b"}\n"
)


def _lf(data: bytes) -> bytes:
    """Normalize a child's Windows text-layer CRLF for a literal byte check."""
    return data.replace(b"\r\n", b"\n")


@pytest.fixture(scope="module")
def over_cap_root(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("pre-cap-route-envelope")
    _truncate(root / "rungraph.json", CAP + 1)
    return root


@pytest.mark.parametrize(
    ("args", "command"),
    [
        (("validate", "--json"), "validate"),
        (("graph", "--format", "json"), "graph"),
        (("report", "--json"), "report"),
    ],
)
def test_the_three_route_envelopes_are_unchanged(over_cap_root, args, command):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "runevidence.rungraph_cli",
            *args,
            str(over_cap_root),
        ],
        capture_output=True,
    )
    assert result.returncode == 2
    assert _lf(result.stdout) == READ_REFUSAL % command.encode()
    assert result.stderr == b""


def test_the_cli_discover_row_keeps_its_envelope(over_cap_root):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "runevidence.rungraph_cli",
            "discover",
            str(over_cap_root),
            "--json",
        ],
        capture_output=True,
    )
    payload = json.loads(result.stdout)
    assert result.returncode == 2
    assert payload["format"] == "rungraph-discover"
    assert payload["errors"] == [REFUSAL]
    assert payload["exit_code"] == 2
    assert result.stderr == b""


# --- row 6: the loader's defensive check ----------------------------------


def test_the_loader_still_refuses_a_seam_that_returns_cap_plus_one(tmp_path, monkeypatch):
    root, _, _ = _workspace_root(tmp_path)
    monkeypatch.setattr(
        workspace, "_read_document", lambda path: b"x" * (CAP + 1)
    )
    with pytest.raises(WorkspaceError) as refused:
        _load_workspace_core(root)
    assert str(refused.value) == REFUSAL


# --- row 7: patch pre-lock and the shrink case ----------------------------


def test_patch_pre_lock_refuses_before_the_sha_and_writes_nothing(
    tmp_path, monkeypatch, capsys
):
    root, data, sha = _workspace_root(tmp_path)
    loaded = load_workspace(root)
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", len(data))
    grown = data + b" "
    (root / "rungraph.json").write_bytes(grown)
    reads: list[str] = []
    real_read = workspace.read_member_manifest

    def counted_read(*args, **kwargs):
        reads.append("member")
        return real_read(*args, **kwargs)

    monkeypatch.setattr(workspace, "read_member_manifest", counted_read)
    opened: list[Path] = []
    real_open = Path.open

    def spy_open(self, *args, **kwargs):
        opened.append(Path(self))
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", spy_open)
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "operations": [{"op": "set-workspace", "description": "w"}],
    }

    with pytest.raises(WorkspaceError) as refused:
        apply_patch(loaded, patch)
    assert str(refused.value) == f"workspace document is larger than {len(data)} bytes"
    assert reads == []
    assert (root / "rungraph.json").read_bytes() == grown
    assert not [target for target in opened if ".tmp-" in target.name]

    patch_file = _patch_file(tmp_path, None)
    capsys.readouterr()
    assert main(["patch", str(root), "--file", str(patch_file), "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "patch"
    assert payload["error"]["code"] == "refused"
    assert payload["error"]["message"] == (
        f"workspace document is larger than {len(data)} bytes"
    )
    assert (root / "rungraph.json").read_bytes() == grown


def test_patch_dry_run_refuses_an_over_cap_document_before_any_plan(
    tmp_path, monkeypatch, capsys
):
    root, data, sha = _workspace_root(tmp_path)
    loaded = load_workspace(root)
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", len(data))
    (root / "rungraph.json").write_bytes(data + b" ")
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": sha,
        "operations": [{"op": "set-workspace", "description": "w"}],
    }
    with pytest.raises(WorkspaceError) as refused:
        apply_patch(loaded, patch, dry_run=True)
    assert str(refused.value) == (
        f"workspace document is larger than {len(data)} bytes"
    )
    patch_file = _patch_file(tmp_path, sha)

    capsys.readouterr()
    assert (
        main(["patch", str(root), "--file", str(patch_file), "--dry-run", "--json"])
        == 2
    )
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["command"] == "patch"
    assert payload["error"]["code"] == "refused"
    assert payload["error"]["message"] == (
        f"workspace document is larger than {len(data)} bytes"
    )
    assert "Would apply" not in out
    assert (root / "rungraph.json").read_bytes() == data + b" "


def test_a_shrinking_patch_refuses_at_the_read(tmp_path, monkeypatch):
    root, data, sha = _workspace_root(tmp_path)
    loaded = load_workspace(root)
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", len(data))
    (root / "rungraph.json").write_bytes(data + b" ")
    applied: list[str] = []
    real_apply = workspace._apply_operation

    def counted_apply(*args, **kwargs):
        applied.append("operation")
        return real_apply(*args, **kwargs)

    monkeypatch.setattr(workspace, "_apply_operation", counted_apply)
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": hashlib.sha256(data + b" ").hexdigest(),
        "operations": [{"op": "set-workspace", "description": ""}],
    }
    with pytest.raises(WorkspaceError) as refused:
        apply_patch(loaded, patch)
    assert str(refused.value) == f"workspace document is larger than {len(data)} bytes"
    assert applied == []
    assert (root / "rungraph.json").read_bytes() == data + b" "


# --- row 8: the growth injection points -----------------------------------


def test_an_in_cap_stale_document_with_an_oversized_result_stays_stale(
    tmp_path, monkeypatch
):
    """Pairing 11: bypassing the under-lock stale compare must fail here.

    The on-disk document is in cap at both reads, but it changes between the
    initial read and the under-lock read. The proposed result is over the cap.
    The stale compare must win, so a mutant that drops it falls through to the
    save-time size refusal and fails the stale assertion.
    """
    root, data, sha = _workspace_root(tmp_path)
    loaded = load_workspace(root)
    cap = len(data) + 64
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)
    stale = data.replace(b'"name": "w"', b'"name": "x"')
    assert stale != data and len(stale) <= cap
    path = root / "rungraph.json"
    real_validate = workspace._validate_refs

    def making_stale(*args, **kwargs):
        real_validate(*args, **kwargs)
        path.write_bytes(stale)

    monkeypatch.setattr(workspace, "_validate_refs", making_stale)
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": sha,
        "operations": [{"op": "set-workspace", "description": "x" * (cap + 32)}],
    }
    with pytest.raises(WorkspaceError) as refused:
        apply_patch(loaded, patch)
    assert str(refused.value) == "stale workspace document; retry"
    assert path.read_bytes() == stale


def test_growth_before_apply_patch_refuses_at_the_initial_read(tmp_path, monkeypatch):
    root, data, sha = _workspace_root(tmp_path)
    loaded = load_workspace(root)
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", len(data))
    grown = data + b" "
    (root / "rungraph.json").write_bytes(grown)

    with pytest.raises(WorkspaceError) as refused:
        apply_patch(loaded, {"format": "rungraph-patch", "version": "0.1",
                             "expected_sha256": sha,
                             "operations": [{"op": "set-workspace", "description": "w"}]})
    assert str(refused.value) == f"workspace document is larger than {len(data)} bytes"
    assert (root / "rungraph.json").read_bytes() == grown


def test_growth_after_the_initial_read_refuses_at_the_under_lock_read(
    tmp_path, monkeypatch
):
    root, data, sha = _workspace_root(tmp_path)
    loaded = load_workspace(root)
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", len(data))
    path = root / "rungraph.json"
    real_validate = workspace._validate_refs

    def growing_validate(*args, **kwargs):
        real_validate(*args, **kwargs)
        path.write_bytes(path.read_bytes() + b" ")

    monkeypatch.setattr(workspace, "_validate_refs", growing_validate)
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": sha,
        "operations": [{"op": "set-workspace", "description": "w"}],
    }
    with pytest.raises(WorkspaceError) as refused:
        apply_patch(loaded, patch)
    assert str(refused.value) == f"workspace document is larger than {len(data)} bytes"
    assert path.read_bytes() == data + b" "


def test_growth_under_the_lock_refuses_and_releases_the_lock(tmp_path, monkeypatch):
    root, data, sha = _workspace_root(tmp_path)
    loaded = load_workspace(root)
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", len(data))
    path = root / "rungraph.json"
    real_lock = workspace.workspace_lock

    @contextlib.contextmanager
    def growing_lock(target):
        with real_lock(target) as value:
            path.write_bytes(path.read_bytes() + b" ")
            yield value

    monkeypatch.setattr(workspace, "workspace_lock", growing_lock)
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": sha,
        "operations": [{"op": "set-workspace", "description": "w"}],
    }
    with pytest.raises(WorkspaceError) as refused:
        apply_patch(loaded, patch)
    assert str(refused.value) == f"workspace document is larger than {len(data)} bytes"
    assert path.read_bytes() == data + b" "

    monkeypatch.setattr(workspace, "workspace_lock", real_lock)
    with real_lock(root):
        pass


# --- row 10: short reads coalesce in the accumulator ----------------------


def test_short_reads_are_coalesced_and_the_offset_is_pinned(tmp_path):
    _, data = _sized_document(500)
    path = tmp_path / "rungraph.json"
    path.write_bytes(data)
    real_open = Path.open
    readers: list[_ShortReader] = []

    def short_open(self, *args, **kwargs):
        reader = _ShortReader(real_open(self, *args, **kwargs), limit=1)
        readers.append(reader)
        return reader

    original = Path.open
    Path.open = short_open
    try:
        returned = _read_document(path)
    finally:
        Path.open = original

    assert returned == data
    assert len(returned) == 500
    assert readers[0].offset == 500


def test_growth_after_the_fstat_hint_is_caught_by_the_loop(tmp_path, monkeypatch):
    _, data = _sized_document(500)
    path = tmp_path / "rungraph.json"
    path.write_bytes(data)
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", len(data) + 10)
    real_open = Path.open
    grown = b"x" * 100

    class GrowingReader:
        def __init__(self, handle):
            self._handle = handle
            self._grew = False

        def read(self, size=-1):
            chunk = self._handle.read(size)
            if not self._grew:
                self._grew = True
                with real_open(path, "ab") as extra:
                    extra.write(grown)
            return chunk

        def readinto(self, buffer):
            count = self._handle.readinto(buffer)
            if not self._grew:
                self._grew = True
                with real_open(path, "ab") as extra:
                    extra.write(grown)
            return count

        def __getattr__(self, name):
            return getattr(self._handle, name)

        def __enter__(self):
            self._handle.__enter__()
            return self

        def __exit__(self, *exc):
            return self._handle.__exit__(*exc)

    def growing_open(self, *args, **kwargs):
        return GrowingReader(real_open(self, *args, **kwargs))

    monkeypatch.setattr(Path, "open", growing_open)
    with pytest.raises(WorkspaceError) as refused:
        _read_document(path)
    assert str(refused.value) == (
        f"workspace document is larger than {len(data) + 10} bytes"
    )
    assert path.stat().st_size == len(data) + len(grown)


# --- row 11: the FIFO pair, the writer error and the one-byte writer ------


def _start_writer(fifo: Path, total: int, *, one_byte: bool = False):
    outcome: dict = {}

    def run():
        try:
            fd = os.open(fifo, os.O_WRONLY)
            try:
                if one_byte:
                    for _ in range(total):
                        os.write(fd, b"z")
                else:
                    block = b"z" * 65536
                    written = 0
                    while written < total:
                        count = min(len(block), total - written)
                        os.write(fd, block[:count])
                        written += count
            finally:
                os.close(fd)
        except OSError as exc:
            outcome["errno"] = exc.errno

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, outcome


@posix_only
def test_fifo_at_cap_succeeds_when_the_writer_closes(tmp_path):
    fifo = tmp_path / "doc.fifo"
    os.mkfifo(fifo)
    thread, outcome = _start_writer(fifo, CAP)
    data = _read_document(fifo)
    thread.join(timeout=120)
    assert not thread.is_alive()
    assert "errno" not in outcome, outcome
    assert len(data) == CAP
    assert data[:4] == b"zzzz" and data[-4:] == b"zzzz"


@posix_only
def test_fifo_at_cap_plus_one_refuses_before_the_writer_closes(tmp_path):
    fifo = tmp_path / "doc.fifo"
    os.mkfifo(fifo)
    written = threading.Event()
    release = threading.Event()
    writer_outcome: dict = {}

    def writer():
        try:
            fd = os.open(fifo, os.O_WRONLY)
            try:
                block = b"z" * 65536
                remaining = CAP + 1
                while remaining:
                    count = min(len(block), remaining)
                    os.write(fd, block[:count])
                    remaining -= count
                written.set()
                # Stay open so a seam that asks for one more byte blocks here
                # instead of seeing EOF after the writer closes.
                writer_outcome["held"] = release.wait(timeout=120)
            finally:
                os.close(fd)
        except OSError as exc:
            writer_outcome["errno"] = exc.errno

    writer_thread = threading.Thread(target=writer, daemon=True)
    writer_thread.start()
    refusal: dict = {}

    def reader():
        try:
            _read_document(fifo)
        except BaseException as exc:  # noqa: BLE001 - the row asserts the type
            refusal["error"] = exc

    reader_thread = threading.Thread(target=reader, daemon=True)
    reader_thread.start()
    reader_thread.join(timeout=30)
    blocked = reader_thread.is_alive()
    writer_was_open = writer_thread.is_alive()
    try:
        assert writer_was_open, "the writer closed before the reader refused"
        assert written.wait(timeout=30)
        assert not blocked, (
            "the reader did not refuse while the writer stayed open; it waited "
            "for a byte past cap + 1"
        )
        error = refusal.get("error")
        assert isinstance(error, WorkspaceError), refusal
        assert str(error) == REFUSAL
    finally:
        release.set()
        reader_thread.join(timeout=120)
        writer_thread.join(timeout=120)
    assert writer_outcome.get("held") is True, writer_outcome


@posix_only
def test_a_long_fifo_stream_gets_epipe_where_the_delivered_read_drains(tmp_path):
    fifo = tmp_path / "doc.fifo"
    os.mkfifo(fifo)
    total = 2 * CAP + 2

    thread, outcome = _start_writer(fifo, total)
    with pytest.raises(WorkspaceError) as refused:
        _read_document(fifo)
    assert str(refused.value) == REFUSAL
    thread.join(timeout=120)
    assert not thread.is_alive()
    assert outcome.get("errno") == errno.EPIPE, outcome

    thread, outcome = _start_writer(fifo, total)
    data = fifo.read_bytes()
    thread.join(timeout=120)
    assert not thread.is_alive()
    assert "errno" not in outcome, outcome
    assert len(data) == total


@posix_only
def test_a_one_byte_fifo_writer_gets_the_same_epipe(tmp_path, monkeypatch):
    # The writer behavior is the pin, so a small cap keeps this row cheap; the
    # real-cap one-byte stream is the opt-in tracemalloc and RLIMIT_AS pair.
    cap = 64 * 1024
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)
    fifo = tmp_path / "doc.fifo"
    os.mkfifo(fifo)
    thread, outcome = _start_writer(fifo, 2 * cap + 2, one_byte=True)
    with pytest.raises(WorkspaceError) as refused:
        _read_document(fifo)
    assert str(refused.value) == f"workspace document is larger than {cap} bytes"
    thread.join(timeout=120)
    assert not thread.is_alive()
    assert outcome.get("errno") == errno.EPIPE, outcome


# --- row 12: injected mid-read errors -------------------------------------


class _SizedReader:
    """A handle that honors every requested size and fails only past ``prefix``.

    The fake returns at most the requested count, so a seam that asks for one
    byte beyond the prefix reaches the injected error instead of receiving the
    whole prefix in one oversized reply.
    """

    def __init__(self, prefix: bytes, error: OSError):
        self._prefix = prefix
        self._error = error
        self.position = 0
        self.overrun = False
        self.requests: list[int] = []
        self.fd = os.open(os.devnull, os.O_RDONLY)

    def _take(self, size: int) -> bytes:
        if size <= 0:
            return b""
        if self.position >= len(self._prefix):
            self.overrun = True
            raise self._error
        end = min(len(self._prefix), self.position + size)
        chunk = self._prefix[self.position:end]
        self.position = end
        return chunk

    def read(self, size=-1):
        if size is None or size < 0:
            size = len(self._prefix) - self.position
        self.requests.append(size)
        return self._take(size)

    def readinto(self, buffer):
        self.requests.append(len(buffer))
        chunk = self._take(len(buffer))
        buffer[: len(chunk)] = chunk
        return len(chunk)

    def fileno(self):
        return self.fd

    def close(self):
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def test_a_mid_read_error_before_the_limit_keeps_cannot_read(tmp_path, monkeypatch):
    root, _, _ = _workspace_root(tmp_path)
    path = root / "rungraph.json"
    reader = _SizedReader(b"{\"format\":", OSError(5, "injected mid-read failure"))
    monkeypatch.setattr(Path, "open", lambda self, *a, **k: reader)

    with pytest.raises(WorkspaceError) as refused:
        _load_workspace_core(path)
    assert str(refused.value) == (
        f"cannot read {path}: injected mid-read failure"
    )
    assert reader.overrun is True


def test_an_error_after_the_limit_is_never_reached(tmp_path, monkeypatch):
    root, _, _ = _workspace_root(tmp_path)
    path = root / "rungraph.json"
    reader = _SizedReader(b"x" * (CAP + 1), OSError(5, "never reached"))
    monkeypatch.setattr(Path, "open", lambda self, *a, **k: reader)

    with pytest.raises(WorkspaceError) as refused:
        _read_document(path)
    assert str(refused.value) == REFUSAL
    # The failing read is the one past the prefix. The seam stops at CAP + 1,
    # so it is never called; this is not a count of fake-specific calls.
    assert reader.overrun is False
    assert reader.position == CAP + 1
    assert all(size <= CAP + 1 for size in reader.requests)


# --- row 13: the save fold ------------------------------------------------


def _save_fixture(tmp_path: Path) -> tuple[Workspace, bytes, Path]:
    model, data = _sized_document(400)
    path = tmp_path / "rungraph.json"
    path.write_bytes(b"placeholder")
    return model, data, path


def test_save_fold_equal_shorter_and_longer(tmp_path):
    model, data, path = _save_fixture(tmp_path)

    path.write_bytes(data)
    save_workspace(model, path, data)
    assert path.read_bytes() == data

    path.write_bytes(data[:10])
    with pytest.raises(WorkspaceError) as stale:
        save_workspace(model, path, data)
    assert str(stale.value) == "stale workspace document; retry"

    path.write_bytes(data + b"!")
    with pytest.raises(WorkspaceError) as stale:
        save_workspace(model, path, data)
    assert str(stale.value) == "stale workspace document; retry"


def test_save_fold_swallows_an_open_error_and_keeps_the_stale_text(tmp_path, monkeypatch):
    model, data, path = _save_fixture(tmp_path)
    real_open = Path.open

    def failing_open(self, *args, **kwargs):
        if Path(self) == path and args and args[0] == "rb":
            raise OSError(errno.EACCES, "injected open failure")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", failing_open)
    save_workspace(model, path, b"")
    assert path.read_bytes() == data

    with pytest.raises(WorkspaceError) as stale:
        save_workspace(model, path, b"x")
    assert str(stale.value) == "stale workspace document; retry"


def test_save_fold_reads_by_the_on_disk_size_hint_not_the_expected_size(
    tmp_path, monkeypatch
):
    model, data, path = _save_fixture(tmp_path)
    expected = data[:20]
    requests: list[int] = []
    real_open = Path.open

    def spy_open(self, *args, **kwargs):
        real = real_open(self, *args, **kwargs)
        if Path(self) == path and args and args[0] == "rb":
            return _RecordingHandle(real, requests)
        return real

    monkeypatch.setattr(Path, "open", spy_open)

    path.write_bytes(data)
    with pytest.raises(WorkspaceError) as stale:
        save_workspace(model, path, expected)
    assert str(stale.value) == "stale workspace document; retry"
    assert requests[0] == min(len(expected) + 1, path.stat().st_size + 1)
    assert requests[0] == len(expected) + 1

    requests.clear()
    path.write_bytes(data[:10])
    with pytest.raises(WorkspaceError) as stale:
        save_workspace(model, path, data)
    assert str(stale.value) == "stale workspace document; retry"
    assert requests[0] == min(len(data) + 1, 10 + 1)
    assert requests[0] == 11
    assert requests[0] < len(data) + 1


def test_save_fold_on_a_one_gib_on_disk_file_reads_small_and_refuses_stale(
    tmp_path, monkeypatch
):
    model, data, _ = _save_fixture(tmp_path)
    path = tmp_path / "big.json"
    _truncate(path, 1 << 30)
    expected = b"tiny"
    requests: list[int] = []
    real_open = Path.open

    def spy_open(self, *args, **kwargs):
        real = real_open(self, *args, **kwargs)
        if Path(self) == path and args and args[0] == "rb":
            return _RecordingHandle(real, requests)
        return real

    monkeypatch.setattr(Path, "open", spy_open)
    with pytest.raises(WorkspaceError) as stale:
        save_workspace(model, path, expected)
    assert str(stale.value) == "stale workspace document; retry"
    assert requests == [len(expected) + 1]


def _delivered_save_workspace(document: Workspace, path: Path, expected_bytes) -> None:
    """The true base ``41671ca`` save fold, verbatim, to contrast the outcomes.

    The base reads the whole file with ``path.read_bytes()``. Only the fold is
    reproduced here. The staging and replace lines are the delivered ones, so
    the delivered side runs a complete save and writes the file instead of only
    exercising a fake's ``read``.
    """
    data = canonical_document(document)
    if expected_bytes is not None:
        try:
            current = path.read_bytes()
        except OSError:
            current = b""
        if current != expected_bytes:
            raise WorkspaceError("stale workspace document; retry")
    staging = path.with_name(f".{path.name}.tmp-delivered-{os.getpid()}")
    try:
        with staging.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staging, path)
    finally:
        try:
            staging.unlink()
        except OSError:
            pass


class _OneByteThenError:
    """One byte for the first request, whatever its size, then ``OSError``.

    ``read_bytes()`` asks once with no size, receives the byte and never
    reaches the later error, so the base saves. The bounded fold asks again
    after the first byte, reaches the error, swallows it and refuses stale.
    """

    def __init__(self):
        self.calls: list[int] = []
        self.served = False
        self.fd = os.open(os.devnull, os.O_RDONLY)

    def _next(self) -> bytes:
        if not self.served:
            self.served = True
            return b"y"
        raise OSError(5, "injected after one byte")

    def read(self, size=-1):
        self.calls.append(-1 if size is None else size)
        return self._next()

    def readinto(self, buffer):
        self.calls.append(len(buffer))
        chunk = self._next()
        buffer[: len(chunk)] = chunk
        return len(chunk)

    def fileno(self):
        return self.fd

    def close(self):
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_save_fold_fifth_outcome_one_byte_then_oserror_with_expected_byte(
    tmp_path, monkeypatch
):
    model, data, _ = _save_fixture(tmp_path)
    path = tmp_path / "rungraph.json"
    expected = b"y"
    real_open = Path.open

    delivered_reader = _OneByteThenError()

    def delivered_open(self, *args, **kwargs):
        mode = args[0] if args else kwargs.get("mode")
        if Path(self) == path and mode == "rb":
            return delivered_reader
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", delivered_open)
    _delivered_save_workspace(model, path, expected)
    with real_open(path, "rb") as handle:
        assert handle.read() == data
    # The base asks once, with no size, and never reaches the later error.
    assert delivered_reader.calls == [-1]

    monkeypatch.setattr(Path, "open", real_open)
    folded_reader = _OneByteThenError()

    def folded_open(self, *args, **kwargs):
        mode = args[0] if args else kwargs.get("mode")
        if Path(self) == path and mode == "rb":
            return folded_reader
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", folded_open)
    with pytest.raises(WorkspaceError) as stale:
        save_workspace(model, path, expected)
    assert str(stale.value) == "stale workspace document; retry"
    # The fold asks by the on-disk hint (devnull reports 0, so one byte),
    # then asks again and reaches the injected error.
    assert folded_reader.calls[0] == 1
    assert len(folded_reader.calls) >= 2


CHILD_SAVE_LIMIT = r"""
import json
import os
import resource
import sys
from pathlib import Path

sys.setrecursionlimit(10000)
resource.setrlimit(resource.RLIMIT_AS, (700000 * 1024, 700000 * 1024))
from runevidence import workspace

root = Path(sys.argv[1])
path = root / "big.json"
with path.open("wb") as handle:
    handle.truncate(1 << 30)
model = workspace.Workspace.model_validate({
    "format": "rungraph-workspace", "version": "0.1", "id": "w", "name": "w",
    "members": [{"id": "a", "path": "a"}],
})
try:
    path.read_bytes()
except MemoryError:
    delivered = "MemoryError"
else:
    delivered = "read"
try:
    workspace.save_workspace(model, path, b"tiny")
except workspace.WorkspaceError as exc:
    folded = str(exc)
else:
    folded = "saved"
print(json.dumps({"delivered": delivered, "folded": folded}))
"""


@linux_only
def test_save_fold_fifth_outcome_crash_becomes_stale_under_the_address_limit(tmp_path):
    result = subprocess.run(
        [sys.executable, "-c", CHILD_SAVE_LIMIT, str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=str(REPO),
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["delivered"] == "MemoryError"
    assert payload["folded"] == "stale workspace document; retry"


CHILD_SAVE_SHORT_FILE = r"""
import json
import resource
import sys
from pathlib import Path

from runevidence import workspace

root = Path(sys.argv[1])
path = root / "short.json"
assert path.stat().st_size == 290
model = workspace.Workspace.model_validate({
    "format": "rungraph-workspace", "version": "0.1", "id": "w", "name": "w",
    "members": [{"id": "a", "path": "a"}],
})
expected = b"e" * (67 * 1024 * 1024)


def vm_kib():
    with open("/proc/self/status", encoding="ascii") as handle:
        for line in handle:
            if line.startswith("VmSize:"):
                return int(line.split()[1])
    raise RuntimeError("VmSize missing")


current = vm_kib()
limit = (current + 24 * 1024) * 1024
resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
try:
    workspace.save_workspace(model, path, expected)
except MemoryError:
    outcome = "MemoryError"
except workspace.WorkspaceError as exc:
    outcome = str(exc)
else:
    outcome = "saved"
print(json.dumps({"outcome": outcome, "headroom_kib": 24 * 1024}))
"""


@linux_only
@pytest.mark.scale
@scale_only
def test_a_short_file_against_a_large_expected_refuses_stale_under_headroom(tmp_path):
    # Pre-create the fixture before the constrained child starts, matching the
    # 16 MiB headroom fixtures; the child must not write after the limit is set.
    (tmp_path / "short.json").write_bytes(b"x" * 290)
    result = subprocess.run(
        [sys.executable, "-c", CHILD_SAVE_SHORT_FILE, str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=str(REPO),
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["outcome"] == "stale workspace document; retry"
    assert "MemoryError" not in payload["outcome"]


# --- row 14: sustained one-byte reads under tracemalloc -------------------


CHILD_SHORT_READ = r"""
import contextlib
import io
import json
import os
import sys
import tracemalloc
from pathlib import Path

import runevidence.rungraph_cli as cli

CAP = {cap}
root = Path(sys.argv[1])
target = root / "rungraph.json"
fd = os.open(os.devnull, os.O_RDONLY)


class Fake:
    def __init__(self):
        self.sent = 0

    def read(self, size=-1):
        if self.sent >= CAP + 1:
            return b""
        self.sent += 1
        return b"x"

    def readinto(self, buffer):
        if self.sent >= CAP + 1:
            return 0
        self.sent += 1
        buffer[0] = 0x78
        return 1

    def fileno(self):
        return fd

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        os.close(fd)
        return False


real_open = Path.open


def fake_open(self, *args, **kwargs):
    if Path(self) == target:
        return Fake()
    return real_open(self, *args, **kwargs)


Path.open = fake_open
tracemalloc.start()
buffer = io.StringIO()
with contextlib.redirect_stdout(buffer):
    code = cli.main(["validate", str(root), "--json"])
peak = tracemalloc.get_traced_memory()[1]
tracemalloc.stop()
print(json.dumps({{"code": code, "peak": peak, "out": buffer.getvalue()}}))
"""


@pytest.mark.scale
@scale_only
def test_sustained_one_byte_reads_stay_under_two_caps(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "rungraph.json").write_bytes(b"")
    script = CHILD_SHORT_READ.format(cap=CAP)
    result = subprocess.run(
        [sys.executable, "-c", script, str(root)],
        capture_output=True,
        text=True,
        cwd=str(REPO),
        timeout=600,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["code"] == 2
    assert REFUSAL in payload["out"]
    assert "MemoryError" not in payload["out"]
    assert "Traceback" not in payload["out"]
    assert payload["peak"] < 2 * CAP, payload["peak"]

# --- row 15: sustained one-byte reads under RLIMIT_AS --------------------


CHILD_SHORT_READ_LIMIT = r"""
import contextlib
import io
import json
import os
import resource
import sys
from pathlib import Path

import runevidence.rungraph_cli as cli

CAP = {cap}
root = Path(sys.argv[1])
target = root / "rungraph.json"
fd = os.open(os.devnull, os.O_RDONLY)


class Fake:
    def __init__(self):
        self.sent = 0

    def read(self, size=-1):
        if self.sent >= CAP + 1:
            return b""
        self.sent += 1
        return b"x"

    def readinto(self, buffer):
        if self.sent >= CAP + 1:
            return 0
        self.sent += 1
        buffer[0] = 0x78
        return 1

    def fileno(self):
        return fd

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        os.close(fd)
        return False


real_open = Path.open


def fake_open(self, *args, **kwargs):
    if Path(self) == target:
        return Fake()
    return real_open(self, *args, **kwargs)


def hwm():
    with open("/proc/self/status", encoding="ascii") as handle:
        for line in handle:
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    raise RuntimeError("VmHWM missing")


with open("/proc/self/clear_refs", "w", encoding="ascii") as handle:
    handle.write("5")
baseline = hwm()
resource.setrlimit(resource.RLIMIT_AS, (700000 * 1024, 700000 * 1024))
Path.open = fake_open
buffer = io.StringIO()
with contextlib.redirect_stdout(buffer):
    code = cli.main(["validate", str(root), "--json"])
peak = hwm() - baseline
print(json.dumps({{"code": code, "delta_kib": peak, "out": buffer.getvalue()}}))
"""


@linux_only
@pytest.mark.scale
@scale_only
def test_sustained_one_byte_reads_refuse_under_the_address_limit(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "rungraph.json").write_bytes(b"")
    script = CHILD_SHORT_READ_LIMIT.format(cap=CAP)
    result = subprocess.run(
        [sys.executable, "-c", script, str(root)],
        capture_output=True,
        text=True,
        cwd=str(REPO),
        timeout=600,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["code"] == 2
    assert REFUSAL in payload["out"]
    assert "MemoryError" not in payload["out"]
    assert "Traceback" not in payload["out"]
    assert payload["delta_kib"] < 2 * (CAP // 1024), payload["delta_kib"]


# --- row 17: the 1 GiB document under the address limit ------------------


CHILD_ONE_GIB = r"""
import contextlib
import io
import json
import resource
import sys
from pathlib import Path

import runevidence.rungraph_cli as cli

root = Path(sys.argv[1])
resource.setrlimit(resource.RLIMIT_AS, (700000 * 1024, 700000 * 1024))
buffer = io.StringIO()
with contextlib.redirect_stdout(buffer):
    code = cli.main(["validate", str(root), "--json"])
print(json.dumps({"code": code, "out": buffer.getvalue()}))
"""


@linux_only
@pytest.mark.scale
@scale_only
def test_a_one_gib_document_refuses_under_the_address_limit(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    _truncate(root / "rungraph.json", 1 << 30)
    result = subprocess.run(
        [sys.executable, "-c", CHILD_ONE_GIB, str(root)],
        capture_output=True,
        text=True,
        cwd=str(REPO),
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["code"] == 2
    document = json.loads(payload["out"])
    assert document["format"] == "rungraph-error"
    assert document["command"] == "validate"
    assert document["error"]["code"] == "workspace"
    assert document["error"]["message"] == REFUSAL
    assert document["exit_code"] == 2
    assert "MemoryError" not in payload["out"]
    assert "Traceback" not in payload["out"]


# --- row 17b: the cap + 1 refusal under a 24 MiB headroom -----------------


CHILD_CAP_PLUS_ONE_HEADROOM = r"""
import contextlib
import io
import json
import resource
import sys
from pathlib import Path

import runevidence.rungraph_cli as cli

root = Path(sys.argv[1])


def vm_kib():
    with open("/proc/self/status", encoding="ascii") as handle:
        for line in handle:
            if line.startswith("VmSize:"):
                return int(line.split()[1])
    raise RuntimeError("VmSize missing")


current = vm_kib()
limit = (current + 24 * 1024) * 1024
resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
buffer = io.StringIO()
with contextlib.redirect_stdout(buffer):
    code = cli.main(["validate", str(root), "--json"])
print(json.dumps({"code": code, "out": buffer.getvalue(),
                  "headroom_kib": 24 * 1024}))
"""


@linux_only
@pytest.mark.scale
@scale_only
def test_a_cap_plus_one_document_refuses_under_a_24_mib_headroom(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    _truncate(root / "rungraph.json", CAP + 1)
    result = subprocess.run(
        [sys.executable, "-c", CHILD_CAP_PLUS_ONE_HEADROOM, str(root)],
        capture_output=True,
        text=True,
        cwd=str(REPO),
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["code"] == 2
    document = json.loads(payload["out"])
    assert document["error"]["message"] == REFUSAL
    assert document["error"]["code"] == "workspace"
    assert document["exit_code"] == 2
    assert "MemoryError" not in payload["out"]
    assert "Traceback" not in payload["out"]


CHILD_AT_CAP_SHA_HEADROOM = r"""
import json
import resource
import sys
from pathlib import Path

from runevidence import workspace

root = Path(sys.argv[1])
path = root / "rungraph.json"
assert path.stat().st_size == workspace.MAX_WORKSPACE_BYTES
model = workspace.Workspace.model_validate({
    "format": "rungraph-workspace", "version": "0.1", "id": "w", "name": "w",
    "members": [{"id": "a", "path": "a"}],
})
loaded = workspace.LoadedWorkspace(root=root, path=path, document=model)


def vm_kib():
    with open("/proc/self/status", encoding="ascii") as handle:
        for line in handle:
            if line.startswith("VmSize:"):
                return int(line.split()[1])
    raise RuntimeError("VmSize missing")


current = vm_kib()
limit = (current + 24 * 1024) * 1024
resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
try:
    workspace.apply_patch(
        loaded,
        {
            "format": "rungraph-patch", "version": "0.1",
            "operations": [{"op": "set-workspace", "description": "w"}],
        },
    )
except MemoryError:
    outcome = "MemoryError"
except workspace.WorkspaceError as exc:
    outcome = str(exc)
else:
    outcome = "applied"
print(json.dumps({"outcome": outcome, "headroom_kib": 24 * 1024,
                  "path_bytes": path.stat().st_size}))
"""


@linux_only
@pytest.mark.scale
@scale_only
def test_an_at_cap_direct_apply_patch_gets_the_sha_requirement_under_headroom(
    tmp_path,
):
    root = tmp_path / "root"
    root.mkdir()
    # Pre-create the fixture before the constrained child starts; the child
    # must not serialize a 16 MiB document after the limit is set.
    _truncate(root / "rungraph.json", CAP)
    result = subprocess.run(
        [sys.executable, "-c", CHILD_AT_CAP_SHA_HEADROOM, str(root)],
        capture_output=True,
        text=True,
        cwd=str(REPO),
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["outcome"] == (
        "expected_sha256 is required when the workspace document exists"
    )
    assert payload["path_bytes"] == CAP


CHILD_GROWTH_HEADROOM = r"""
import json
import os
import resource
import sys
from pathlib import Path

from runevidence import workspace

CAP = workspace.MAX_WORKSPACE_BYTES
root = Path(sys.argv[1])
path = root / "rungraph.json"
assert path.stat().st_size == CAP
model = workspace.Workspace.model_validate({
    "format": "rungraph-workspace", "version": "0.1", "id": "w", "name": "w",
    "members": [{"id": "a", "path": "a"}],
})
loaded = workspace.LoadedWorkspace(root=root, path=path, document=model)


class GrowingReader:
    # Grow the file to cap + 1 after the seam's first read returns.

    def __init__(self, handle, target):
        self._handle = handle
        self._target = target
        self._reads = 0

    def read(self, size=-1):
        chunk = self._handle.read(size)
        self._reads += 1
        if self._reads == 1:
            fd = os.open(self._target, os.O_WRONLY)
            try:
                os.ftruncate(fd, CAP + 1)
            finally:
                os.close(fd)
        return chunk

    def __getattr__(self, name):
        return getattr(self._handle, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._handle.close()
        return False


real_open = Path.open


def growing_open(self, *args, **kwargs):
    handle = real_open(self, *args, **kwargs)
    if Path(self) == path:
        return GrowingReader(handle, path)
    return handle


Path.open = growing_open


def vm_kib():
    with open("/proc/self/status", encoding="ascii") as handle:
        for line in handle:
            if line.startswith("VmSize:"):
                return int(line.split()[1])
    raise RuntimeError("VmSize missing")


current = vm_kib()
limit = (current + 24 * 1024) * 1024
resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
try:
    workspace.apply_patch(
        loaded,
        {
            "format": "rungraph-patch", "version": "0.1",
            "expected_sha256": "0" * 64,
            "operations": [{"op": "set-workspace", "description": "w"}],
        },
    )
except MemoryError:
    outcome = "MemoryError"
except workspace.WorkspaceError as exc:
    outcome = str(exc)
else:
    outcome = "applied"
print(json.dumps({"outcome": outcome, "headroom_kib": 24 * 1024,
                  "file_bytes": path.stat().st_size}))
"""


@linux_only
@pytest.mark.scale
@scale_only
def test_a_document_that_grows_from_cap_to_cap_plus_one_refuses_under_headroom(
    tmp_path,
):
    root = tmp_path / "root"
    root.mkdir()
    _truncate(root / "rungraph.json", CAP)
    result = subprocess.run(
        [sys.executable, "-c", CHILD_GROWTH_HEADROOM, str(root)],
        capture_output=True,
        text=True,
        cwd=str(REPO),
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["outcome"] == REFUSAL
    assert "MemoryError" not in payload["outcome"]
    assert payload["file_bytes"] == CAP + 1


# --- row 16: the pins -----------------------------------------------------


def test_the_seam_signature_and_chunk_constant_are_pinned():
    assert list(inspect.signature(_read_document).parameters) == ["path"]
    assert workspace._READ_CHUNK_BYTES == 64 * 1024
    assert not hasattr(runevidence, "_read_document")
    assert not hasattr(runevidence, "_READ_CHUNK_BYTES")


# --- row 18: determinism --------------------------------------------------


def test_the_fixed_fixtures_are_deterministic(tmp_path):
    _, first = _sized_document(969)
    _, second = _sized_document(969)
    assert first == second
    left = tmp_path / "left.json"
    right = tmp_path / "right.json"
    _truncate(left, CAP + 1)
    _truncate(right, CAP + 1)
    assert left.stat().st_size == right.stat().st_size == CAP + 1
