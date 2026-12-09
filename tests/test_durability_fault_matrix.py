"""Fail every filesystem call the durability staged write makes.

The staged write used to carry its own open, fill, flush, close, rename and
cleanup by hand, and the cleanup order was wrong: it removed the stage name
before it released the stage descriptor, so a removal the file system refused
left the descriptor open. The interrupt nodes exercised a bytecode boundary, not
a refused system call, and a node that replaces one call at a time was never
written, so the ordering passed a closed review gate. This module is that
matrix: each node injects the failure it names into the staged write, on its own
fresh tree, and then asserts the writer's whole contract. The two cleanup nodes
also make the removal itself fail, because the ordering defect only appears when
the cleanup cannot remove the name.

Every node proves the same invariants. The error that comes out is the error
injected, or the file system's own, never a second failure from the cleanup that
replaced it. For a failure before the rename the target's bytes, inode, mode and
mtime are the ones it had before the call. No stage sibling is left behind,
except when the removal is itself refused: then one exact-shape sibling remains
for the startup sweep, which the node then runs and checks. No descriptor the
call opened is still open. No recovery record is left, except a record write
whose failure lands after its own rename, where the complete record is the
committed result and the node proves it is complete. The module's active path,
original bytes and record state are clear.

The matrix covers ``_write_atomic``: the exclusive open, the fill, the fsync,
the mode call, the close that runs and fails, the rename before and after it
returns, and the cleanup removal both as an injected error and as a real
permission refusal. It covers ``_write_record`` as well: the ``mkstemp``, its
staged temporary's fill, its fsync, and its rename before and after. Two nodes
drive the same failures through ``_mutate`` so the mutation site's record and
active state are pinned, not just the bare writer's.

This tree is the pre-fix tree: its staged write fills through ``Path.write_bytes``
and has no fsync or close of its own, and its one cleanup unlink is unguarded.
The nodes therefore pick the call that exists at run time. A fill, fsync or close
failure is injected through ``Path.write_bytes`` where the writer has no separate
call, and the two cleanup-refusal nodes pin the guarded-cleanup contract where
the writer has one and the documented unguarded behaviour here. The fixed tree,
whose staged write opens and fills through a descriptor, runs every injection
against its own call. Both trees must stay green, because the fixed writer is the
one this matrix will live with.

The module loads the harness by path the way the recovery module does, points
its repository root and temp directory at each test's ``tmp_path``, and never
touches the real tree or the real system temp. It is POSIX only because the
descriptor check enumerates ``/proc/self/fd`` and the permission node needs a
directory mode the operating system enforces; on a platform where either is
impossible the node says so in its skip reason.
"""

from __future__ import annotations

import errno
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DURABILITY = ROOT / "scripts" / "check_durability_mutations.py"

POSIX_ONLY = pytest.mark.skipif(
    os.name != "posix", reason="the durability harness is POSIX only"
)
FD_TABLE = Path("/proc/self/fd")
FD_PROBE = pytest.mark.skipif(
    not FD_TABLE.is_dir(),
    reason="no /proc/self/fd, so open descriptors cannot be counted here",
)

ORIGINAL = b"alpha\nbeta\n"
MUTATED = b"ALPHA\ngamma\n"

WRITE_CALLS = (
    "exclusive-open",
    "fill-write",
    "stage-fsync",
    "stage-fchmod",
    "stage-close",
    "replace-before",
    "replace-after",
    "cleanup-unlink-injected",
    "cleanup-unlink-permission",
)
RECORD_CALLS = (
    "record-mkstemp",
    "record-fill",
    "record-fsync",
    "record-replace-before",
    "record-replace-after",
)


def _load_harness():
    """Load the harness by path, registering it so its module state resolves."""
    spec = importlib.util.spec_from_file_location(
        "durability_fault_matrix", DURABILITY
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["durability_fault_matrix"] = module
    spec.loader.exec_module(module)
    return module


def _isolate(module, tmp_path, monkeypatch):
    """Point the harness at this test's repository root and temp directory."""
    root = tmp_path / "repo"
    scratch = tmp_path / "scratch"
    root.mkdir()
    scratch.mkdir()
    monkeypatch.setattr(module, "REPO_ROOT", root)
    monkeypatch.setattr(module.tempfile, "tempdir", str(scratch))
    monkeypatch.delenv("DURABILITY_MUTATION_KILL_AFTER_WRITE", raising=False)
    return root, scratch


def _descriptor_writer(module):
    """True when the staged write owns its own descriptor, as the fix does."""
    return callable(getattr(module, "_fill_stage", None))


def _matches_stage(module, target: Path, value: object) -> bool:
    """Return True when ``value`` names the stage sibling of ``target``."""
    try:
        name = Path(value).name
    except TypeError:
        return False
    return bool(
        module._stage_name_pattern(target).fullmatch(name)
        and Path(value).parent == target.parent
    )


def _in_record_directory(value: object, scratch: Path) -> bool:
    """Return True when ``value`` is an entry of the record's directory."""
    try:
        return Path(value).parent == scratch
    except TypeError:
        return False


def _open_fds() -> set[int]:
    """Return the numbers currently open in this process."""
    return {int(name) for name in os.listdir(FD_TABLE) if name.isdigit()}


def _fd_target(descriptor: int) -> str:
    """Return what the kernel says ``descriptor`` points at, best effort."""
    try:
        return os.readlink(FD_TABLE / str(descriptor))
    except OSError:
        return "<unknown>"


def _is_stage_fd(module, target: Path, descriptor: int) -> bool:
    """Return True when ``descriptor`` still names the stage of ``target``."""
    return _matches_stage(module, target, _fd_target(descriptor).split(" (deleted)")[0])


def _snapshot(path: Path) -> tuple[bytes, int, int, int]:
    """Return the bytes, inode, mode and mtime a target must keep."""
    status = path.stat()
    return (
        path.read_bytes(),
        status.st_ino,
        stat.S_IMODE(status.st_mode),
        status.st_mtime_ns,
    )


def _siblings(module, target: Path) -> list[Path]:
    """Return exactly the entries that match ``target``'s stage name shape."""
    pattern = module._stage_name_pattern(target)
    return sorted(
        entry for entry in target.parent.iterdir() if pattern.fullmatch(entry.name)
    )


def _assert_clean(
    module,
    target: Path,
    scratch: Path,
    before: tuple[bytes, int, int, int],
    before_fds: set[int],
):
    """Assert the writer left no target change, sibling, fd or record."""
    after = _snapshot(target)
    assert after == before
    assert _siblings(module, target) == []
    assert _open_fds() - before_fds == set()
    assert not module._record_path().exists()
    assert list(scratch.iterdir()) == []
    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None


def _one_shot(monkeypatch, owner, name: str, fired: dict, factory, key="error"):
    """Replace ``owner.name`` for one call, then delegate to the real one.

    ``factory(real, args, kwargs)`` performs the injected failure. The wrapper
    records the exception it raises under ``key`` so a node can require the very
    same error to come out, and a second call, such as the mutation site's
    restore, runs the real call.
    """
    real = getattr(owner, name)

    def wrapper(*args, **kwargs):
        if fired.get(key) is not None:
            return real(*args, **kwargs)
        try:
            return factory(real, args, kwargs)
        except BaseException as error:
            fired[key] = error
            raise

    monkeypatch.setattr(owner, name, wrapper)
    return real


def _raise(error: OSError):
    """Return a factory that raises ``error`` without calling the real call."""

    def factory(real, args, kwargs):
        raise error

    return factory


def _install_path_write(monkeypatch, module, target, error, phase, fired):
    """Inject into the pre-fix writer's single ``Path.write_bytes`` call."""
    real = Path.write_bytes

    def wrapper(self, data):
        if fired.get("error") is not None or not _matches_stage(
            module, target, self
        ):
            return real(self, data)
        try:
            if phase == "open":
                raise error
            if phase == "half":
                real(self, data[: len(data) // 2])
                raise error
            real(self, data)
            raise error
        except BaseException as injected:
            fired["error"] = injected
            raise

    monkeypatch.setattr(Path, "write_bytes", wrapper)


def _install_write_call(module, monkeypatch, target: Path, call: str, fired: dict):
    """Inject the one failure ``call`` names into ``_write_atomic``."""
    descriptor_writer = _descriptor_writer(module)

    if call == "exclusive-open":
        error = PermissionError(errno.EACCES, "injected stage create refusal")
        if not descriptor_writer:
            _install_path_write(
                monkeypatch, module, target, error, "open", fired
            )
            return
        _one_shot(
            monkeypatch,
            module.os,
            "open",
            fired,
            lambda real, args, kwargs: (
                _raise(error)(real, args, kwargs)
                if _matches_stage(module, target, args[0])
                else real(*args, **kwargs)
            ),
        )
        return

    if call == "fill-write":
        error = OSError(errno.ENOSPC, "injected stage fill failure")
        if descriptor_writer:
            _one_shot(
                monkeypatch,
                module.os,
                "write",
                fired,
                lambda real, args, kwargs: (
                    _raise(error)(real, args, kwargs)
                    if _is_stage_fd(module, target, args[0])
                    else real(*args, **kwargs)
                ),
            )
        else:
            _install_path_write(monkeypatch, module, target, error, "half", fired)
        return

    if call == "stage-fsync":
        error = OSError(errno.EIO, "injected stage fsync failure")
        if descriptor_writer:
            _one_shot(
                monkeypatch,
                module.os,
                "fsync",
                fired,
                lambda real, args, kwargs: (
                    _raise(error)(real, args, kwargs)
                    if _is_stage_fd(module, target, args[0])
                    else real(*args, **kwargs)
                ),
            )
        else:
            _install_path_write(monkeypatch, module, target, error, "full", fired)
        return

    if call == "stage-fchmod":
        error = PermissionError(errno.EACCES, "injected stage mode failure")
        _install_mode_failure(module, monkeypatch, target, error, fired)
        return

    if call == "stage-close":
        error = OSError(errno.EIO, "injected stage close failure")
        if descriptor_writer:

            def close_then_fail(real, args, kwargs):
                if _is_stage_fd(module, target, args[0]):
                    real(*args, **kwargs)
                    raise error
                return real(*args, **kwargs)

            _one_shot(monkeypatch, module.os, "close", fired, close_then_fail)
        else:
            _install_path_write(monkeypatch, module, target, error, "full", fired)
        return

    if call == "replace-before":
        error = PermissionError(errno.EACCES, "injected rename refusal")
        _one_shot(
            monkeypatch,
            module.os,
            "replace",
            fired,
            lambda real, args, kwargs: (
                _raise(error)(real, args, kwargs)
                if _matches_stage(module, target, args[0])
                else real(*args, **kwargs)
            ),
        )
        return

    if call == "replace-after":
        error = OSError(errno.EIO, "injected failure after the rename")

        def replace_then_fail(real, args, kwargs):
            if _matches_stage(module, target, args[0]):
                real(*args, **kwargs)
                raise error
            return real(*args, **kwargs)

        _one_shot(monkeypatch, module.os, "replace", fired, replace_then_fail)
        return

    if call == "cleanup-unlink-injected":
        original = PermissionError(errno.EACCES, "injected stage mode refusal")
        cleanup = PermissionError(errno.EACCES, "injected cleanup refusal")
        fired["cleanup"] = cleanup
        _install_mode_failure(module, monkeypatch, target, original, fired)
        _one_shot(
            monkeypatch,
            Path,
            "unlink",
            fired,
            lambda real, args, kwargs: (
                _raise(cleanup)(real, args, kwargs)
                if _matches_stage(module, target, args[0])
                else real(*args, **kwargs)
            ),
            key="cleanup-fired",
        )
        return

    if call == "cleanup-unlink-permission":
        original = PermissionError(errno.EACCES, "injected stage mode refusal")

        def make_unwritable(real, args, kwargs):
            os.chmod(target.parent, 0o500)
            raise original

        if descriptor_writer:
            _one_shot(
                monkeypatch,
                module.os,
                "fchmod",
                fired,
                lambda real, args, kwargs: (
                    make_unwritable(real, args, kwargs)
                    if _is_stage_fd(module, target, args[0])
                    else real(*args, **kwargs)
                ),
            )
        else:
            _one_shot(
                monkeypatch,
                module.os,
                "chmod",
                fired,
                lambda real, args, kwargs: (
                    make_unwritable(real, args, kwargs)
                    if _matches_stage(module, target, args[0])
                    else real(*args, **kwargs)
                ),
            )
        return

    raise AssertionError(f"unknown write call {call}")


def _install_mode_failure(module, monkeypatch, target, error, fired):
    """Fail the stage's mode call, which the guarded cleanup then handles."""
    if _descriptor_writer(module):
        _one_shot(
            monkeypatch,
            module.os,
            "fchmod",
            fired,
            lambda real, args, kwargs: (
                _raise(error)(real, args, kwargs)
                if _is_stage_fd(module, target, args[0])
                else real(*args, **kwargs)
            ),
        )
    else:
        _one_shot(
            monkeypatch,
            module.os,
            "chmod",
            fired,
            lambda real, args, kwargs: (
                _raise(error)(real, args, kwargs)
                if _matches_stage(module, target, args[0])
                else real(*args, **kwargs)
            ),
        )


def _prepare_write(module, monkeypatch, tmp_path):
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake_test.py"
    target.write_bytes(ORIGINAL)
    target.chmod(0o640)
    module.TEST = Path(target.name)
    module.SOURCE = Path("unused_source.py")
    return scratch, target


@POSIX_ONLY
@FD_PROBE
@pytest.mark.parametrize("call", WRITE_CALLS)
def test_one_failure_at_a_staged_write_call_leaves_a_clean_tree(
    call, tmp_path, monkeypatch, capsys
):
    """Fail exactly one call of the staged write and prove the contract."""
    module = _load_harness()
    if call == "cleanup-unlink-permission" and os.geteuid() == 0:
        pytest.skip(
            "running as root cannot produce a real permission-refused removal: "
            "the OS lets root unlink inside a read-only directory"
        )
    scratch, target = _prepare_write(module, monkeypatch, tmp_path)
    before = _snapshot(target)
    before_fds = _open_fds()
    parent_mode = stat.S_IMODE(target.parent.stat().st_mode)
    fired: dict = {}
    _install_write_call(module, monkeypatch, target, call, fired)
    assert "error" not in fired  # the injection is installed, not yet fired

    try:
        with pytest.raises(OSError) as caught:
            module._write_atomic(target, MUTATED)
    finally:
        if call == "cleanup-unlink-permission":
            os.chmod(target.parent, parent_mode)

    error = caught.value
    if call in {"cleanup-unlink-injected", "cleanup-unlink-permission"}:
        # The leaked stage descriptor is the defect this matrix was written for,
        # so its own assertion runs before the error identity below.
        assert _open_fds() - before_fds == set()
    if call == "cleanup-unlink-injected":
        if _descriptor_writer(module):
            assert error is fired["error"]
        else:
            # This tree's single cleanup unlink is unguarded, so its own
            # refusal is what escapes; the fixed writer keeps the first error.
            assert error is fired["cleanup"]
        assert len(_siblings(module, target)) == 1
    elif call == "cleanup-unlink-permission":
        assert isinstance(error, PermissionError)
        assert error.errno == errno.EACCES
        if _descriptor_writer(module):
            assert error is fired["error"]
        else:
            assert error is not fired["error"]
        assert len(_siblings(module, target)) == 1
    else:
        assert error is fired["error"]

    if call == "replace-after":
        assert target.read_bytes() == MUTATED
        assert stat.S_IMODE(target.stat().st_mode) == before[2]
        assert target.stat().st_ino != before[1]
        assert _siblings(module, target) == []
        assert _open_fds() - before_fds == set()
        assert not module._record_path().exists()
        assert list(scratch.iterdir()) == []
    elif call in {"cleanup-unlink-injected", "cleanup-unlink-permission"}:
        assert _snapshot(target) == before
        assert _open_fds() - before_fds == set()
        assert not module._record_path().exists()
        assert list(scratch.iterdir()) == []
    else:
        _assert_clean(module, target, scratch, before, before_fds)

    if call in {"cleanup-unlink-injected", "cleanup-unlink-permission"}:
        leftover = _siblings(module, target)
        assert len(leftover) == 1
        module._sweep_stage_temporaries()
        output = capsys.readouterr().out
        assert f"removed stale stage temporary {leftover[0]}" in output
        assert not leftover[0].exists()
        assert _siblings(module, target) == []

    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None


def _install_record_call(module, monkeypatch, record: Path, call: str, fired: dict):
    """Inject the one failure ``call`` names into ``_write_record``."""
    scratch = record.parent

    if call == "record-mkstemp":
        error = OSError(errno.ENOSPC, "injected record temporary failure")
        _one_shot(
            monkeypatch,
            module.tempfile,
            "mkstemp",
            fired,
            _raise(error),
        )
        return

    if call == "record-fill":
        error = OSError(errno.ENOSPC, "injected record fill failure")
        real_fdopen = module.os.fdopen

        def fdopen_wrapper(*args, **kwargs):
            handle = real_fdopen(*args, **kwargs)
            return _FailingHandle(handle, fired, error)

        monkeypatch.setattr(module.os, "fdopen", fdopen_wrapper)
        return

    if call == "record-fsync":
        error = OSError(errno.EIO, "injected record fsync failure")
        _one_shot(
            monkeypatch,
            module.os,
            "fsync",
            fired,
            lambda real, args, kwargs: (
                _raise(error)(real, args, kwargs)
                if _in_record_directory(_fd_target(args[0]), scratch)
                else real(*args, **kwargs)
            ),
        )
        return

    if call == "record-replace-before":
        error = PermissionError(errno.EACCES, "injected record rename refusal")
        _one_shot(
            monkeypatch,
            module.os,
            "replace",
            fired,
            lambda real, args, kwargs: (
                _raise(error)(real, args, kwargs)
                if _in_record_directory(args[0], scratch)
                else real(*args, **kwargs)
            ),
        )
        return

    if call == "record-replace-after":
        error = OSError(errno.EIO, "injected failure after the record rename")

        def replace_then_fail(real, args, kwargs):
            if _in_record_directory(args[0], scratch):
                real(*args, **kwargs)
                raise error
            return real(*args, **kwargs)

        _one_shot(monkeypatch, module.os, "replace", fired, replace_then_fail)
        return

    raise AssertionError(f"unknown record call {call}")


class _FailingHandle:
    """A record temporary handle whose first write dies part way through."""

    def __init__(self, handle, fired: dict, error: OSError):
        self._handle = handle
        self._fired = fired
        self._error = error

    def __enter__(self):
        self._handle.__enter__()
        return self

    def __exit__(self, *args):
        return self._handle.__exit__(*args)

    def write(self, data):
        if "error" not in self._fired:
            self._handle.write(data[: len(data) // 2])
            self._fired["error"] = self._error
            raise self._error
        return self._handle.write(data)

    def flush(self):
        return self._handle.flush()

    def fileno(self):
        return self._handle.fileno()


@POSIX_ONLY
@FD_PROBE
@pytest.mark.parametrize("call", RECORD_CALLS)
def test_one_failure_at_the_record_write_leaves_a_clean_tree(
    call, tmp_path, monkeypatch
):
    """Fail exactly one call of the record write and prove its contract."""
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    record = module._record_path()
    before_fds = _open_fds()
    fired: dict = {}
    _install_record_call(module, monkeypatch, record, call, fired)

    with pytest.raises(OSError) as caught:
        module._write_record(record, Path("fake_test.py"), ORIGINAL, MUTATED)

    assert caught.value is fired["error"]
    if call == "record-replace-after":
        # The rename is the commit point, so the complete record is the
        # documented result of a failure after it.
        assert record.exists()
        assert list(scratch.iterdir()) == [record]
        payload = json.loads(record.read_text(encoding="utf-8"))
        assert payload["root"] == str(root)
        assert payload["files"][0]["path"] == "fake_test.py"
    else:
        assert not record.exists()
        assert list(scratch.iterdir()) == []
    assert _open_fds() - before_fds == set()
    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None


def _prepare_mutation(module, monkeypatch, tmp_path):
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    target.chmod(0o640)
    # The sweep reads the parents of ``TEST`` and ``SOURCE`` only, so the
    # mutation target stands in as ``TEST`` to make its own leftover sweepable.
    monkeypatch.setattr(module, "TEST", Path("fake.txt"))
    monkeypatch.setattr(module, "SOURCE", Path("unused_source.py"))
    monkeypatch.setattr(
        module,
        "MUTATIONS",
        (
            (
                "test: the fake line changes",
                Path("fake.txt"),
                0,
                "alpha\nbeta",
                "ALPHA\ngamma",
                "assert fake_value == 1",
            ),
        ),
    )
    return scratch, target


@POSIX_ONLY
@FD_PROBE
def test_a_fill_failure_at_the_mutation_site_clears_the_record(
    tmp_path, monkeypatch
):
    """A staged write that dies mid fill must leave no record or active state."""
    module = _load_harness()
    scratch, target = _prepare_mutation(module, monkeypatch, tmp_path)
    before = _snapshot(target)
    before_fds = _open_fds()
    fired: dict = {}
    _install_write_call(module, monkeypatch, target, "fill-write", fired)

    mutation = module.MUTATIONS[0]
    with pytest.raises(OSError) as caught:
        module._mutate(mutation, sys.executable, scratch / "pycache", 1)

    assert caught.value is fired["error"]
    assert target.read_bytes() == before[0]
    assert stat.S_IMODE(target.stat().st_mode) == before[2]
    assert _siblings(module, target) == []
    assert _open_fds() - before_fds == set()
    assert not module._record_path().exists()
    assert list(scratch.iterdir()) == []
    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None


@POSIX_ONLY
@FD_PROBE
def test_a_refused_cleanup_at_the_mutation_site_clears_the_record(
    tmp_path, monkeypatch
):
    """A refused cleanup must not keep the record or the active state."""
    module = _load_harness()
    scratch, target = _prepare_mutation(module, monkeypatch, tmp_path)
    before_fds = _open_fds()
    fired: dict = {}
    _install_write_call(
        module, monkeypatch, target, "cleanup-unlink-injected", fired
    )

    mutation = module.MUTATIONS[0]
    with pytest.raises(OSError) as caught:
        module._mutate(mutation, sys.executable, scratch / "pycache", 1)

    if _descriptor_writer(module):
        assert caught.value is fired["error"]
    else:
        assert caught.value is fired["cleanup"]
    assert target.read_bytes() == ORIGINAL
    assert _open_fds() - before_fds == set()
    assert not module._record_path().exists()
    assert list(scratch.iterdir()) == []
    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None

    leftover = _siblings(module, target)
    assert len(leftover) == 1
    module._sweep_stage_temporaries()
    assert not leftover[0].exists()
    assert _siblings(module, target) == []
