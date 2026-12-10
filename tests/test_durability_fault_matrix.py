"""Fail every filesystem call the durability staged write makes.

This module pins the fixed writer contract of
``scripts/check_durability_mutations.py``: a stage created exclusively beside
the target and filled through its own descriptor, a staged rename, and a cleanup
that closes the descriptor before it removes the stage name and never replaces
the error that stopped the write. Each node injects one failure into the real
writer, on its own fresh tree, and then asserts the whole contract.

Every node proves the same invariants. The error that comes out is the error
injected, or the file system's own, never a second failure from the cleanup. For
a failure before the rename the target's bytes, inode, mode and mtime are the
ones it had before the call. No stage sibling is left behind, except when the
removal is itself refused: then one exact-shape sibling remains for the startup
sweep, which the node then runs and checks. No descriptor the call opened is
still open. No recovery record is left, except a record write whose failure
lands after its own rename, where the complete record is the committed result
and the node proves a later run reads it without restoring anything.

The matrix covers ``_write_atomic``: the exclusive open and the flags it passes,
a name already planted at the stage path (both a file and a symlink), the fill,
the fsync, the mode call, the close that runs and fails, the rename before and
after it returns, and the cleanup removal both as an injected error and as a real
permission refusal. It covers ``_write_record`` as well: the ``mkstemp``, its
staged temporary's fill, its flush, its fsync, the record directory's fsync, and
its rename before and after. Two nodes drive the fill failure and the refused
cleanup through ``_mutate`` so the mutation site's record and active state are
pinned, not just the bare writer's.

Activation. The fixed contract is not in every tree this suite runs on. A
module-level, behavioural probe drives only ``_write_atomic``, the writer under
test, and classifies its shape into exactly three outcomes:

* ``descriptor``: the writer asks the OS to open a stage sibling through
  ``module.os.open``, so every node runs. The probe deliberately does not gate
  on the refusal succeeding: gating there would turn a weakened create, such as
  a dropped ``O_EXCL``, into a skip instead of the failure these nodes exist to
  produce.
* ``direct write``: the writer fills the stage by writing through its path, so
  a symlink planted at that path is followed and the outside file receives the
  bytes. That is the known pre-fix shape, and the module skips with a reason
  that names the unfixed direct write.
* ``unrecognised``: neither signal appears, such as an exclusive create through
  ``Path.open`` with ``xb`` or a writer that raises before it opens anything.
  The module raises at import with a message saying the writer shape is
  unrecognised and the matrix cannot verify it, so a refactor cannot silently
  disarm these nodes.

Renaming a harness helper cannot switch an expectation, because the probe reads
behaviour, not names, and it never branches per node. It creates and removes a
private directory in the user's runtime directory, or ``/dev/shm`` where that is
absent, so it never touches the checkout, the system temp or the harness's
recovery record.

The descriptor check compares the numbers open in this process. A leak that
reused a number another open already held would be invisible to it, so a clean
comparison is a strong signal, not a proof that every descriptor was closed. The
checks that need a real permission refusal skip under root, and the module is
POSIX only because it enumerates ``/proc/self/fd``; each skip names its reason.
"""

from __future__ import annotations

import base64
import errno
import importlib.util
import json
import os
import shutil
import stat
import sys
import tempfile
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
UNTOUCHED = b"outside bytes\n"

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
    "record-flush",
    "record-fsync",
    "record-directory-fsync",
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


def _probe_root() -> Path:
    """Return a private directory outside the checkout and the system temp.

    The runtime directory is per-user and volatile, and ``/dev/shm`` is the
    POSIX stand-in, so the probe never writes beside the tree or into the temp
    directory the harness resolves its recovery record from.
    """
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    for base in filter(None, (runtime, "/dev/shm")):
        candidate = Path(base)
        if candidate.is_dir() and os.access(candidate, os.W_OK):
            return Path(
                tempfile.mkdtemp(prefix="durability-stage-probe-", dir=candidate)
            )
    raise AssertionError(
        "no private runtime directory for the stage create probe: neither "
        "XDG_RUNTIME_DIR nor /dev/shm is a writable directory"
    )


WRITER_SHAPE_DESCRIPTOR = "descriptor"
WRITER_SHAPE_DIRECT = "direct-write"
WRITER_SHAPE_UNRECOGNISED = "unrecognised"


def _probe_writer_shape() -> str:
    """Classify the writer by behaviour, never by a helper's name.

    The probe drives ``_write_atomic`` against a private target and watches two
    signals. A sibling opened through ``module.os.open`` with ``O_CREAT`` is the
    descriptor shape. A stage written through its path is caught by patching
    ``Path.write_bytes``, which plants a symlink to an outside file at the exact
    path the writer is about to write, so the known pre-fix shape follows the
    link and the outside file receives the bytes. Neither signal means the shape
    is unrecognised. The refusal itself is never a condition: a weakened create
    must reach the nodes and fail there, not turn into a skip.
    """
    module = _load_harness()
    workspace = _probe_root()
    try:
        target = workspace / "probe.txt"
        victim = workspace / "outside.txt"
        target.write_bytes(b"probe original\n")
        victim.write_bytes(b"probe outside\n")
        real_os = module.os
        real_write_bytes = Path.write_bytes
        opened: list[Path] = []
        planted: list[Path] = []

        class _WatchingOS:
            """The harness's ``os``, recording a created sibling open."""

            def __getattr__(self, name: str):
                return getattr(real_os, name)

            def open(self, path, flags, mode=0o777):
                candidate = Path(path)
                if (
                    flags & os.O_CREAT
                    and candidate != target
                    and candidate.parent == target.parent
                ):
                    opened.append(candidate)
                return real_os.open(path, flags, mode)

        def planting_write_bytes(self, data, *args, **kwargs):
            stage = Path(self)
            if stage != target and stage.parent == target.parent:
                if stage.exists() or stage.is_symlink():
                    stage.unlink()
                os.symlink(victim, stage)
                planted.append(stage)
            return real_write_bytes(self, data, *args, **kwargs)

        module.os = _WatchingOS()
        Path.write_bytes = planting_write_bytes
        try:
            module._write_atomic(target, b"probe mutated\n")
        except Exception:  # noqa: BLE001 - either shape may refuse here
            pass
        finally:
            Path.write_bytes = real_write_bytes
            module.os = real_os

        if opened:
            return WRITER_SHAPE_DESCRIPTOR
        if planted and victim.read_bytes() == b"probe mutated\n":
            return WRITER_SHAPE_DIRECT
        return WRITER_SHAPE_UNRECOGNISED
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


_POSIX_ENVIRONMENT = os.name == "posix" and FD_TABLE.is_dir()
if _POSIX_ENVIRONMENT:
    WRITER_SHAPE = _probe_writer_shape()
    if WRITER_SHAPE == WRITER_SHAPE_UNRECOGNISED:
        raise RuntimeError(
            "the durability writer shape is unrecognised and the matrix cannot "
            "verify it: the probe saw no descriptor stage create and no followed "
            "direct write, so a refactor must not disarm this module silently"
        )
else:
    WRITER_SHAPE = None

pytestmark = pytest.mark.skipif(
    _POSIX_ENVIRONMENT and WRITER_SHAPE == WRITER_SHAPE_DIRECT,
    reason=(
        "the writer still fills its stage by writing through the stage path, the "
        "unfixed direct write, so the exclusive stage create this matrix pins is "
        "absent"
    ),
)


def _in_record_directory(value: object, scratch: Path) -> bool:
    """Return True when ``value`` is an entry of the record's directory."""
    try:
        return Path(value).parent == scratch
    except TypeError:
        return False


def _is_record_directory_fd(descriptor: int, scratch: Path) -> bool:
    """Return True when ``descriptor`` is the record's own directory."""
    try:
        return Path(_fd_target(descriptor)).resolve() == scratch.resolve()
    except OSError:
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
    """Assert the writer left no target change, sibling, fd or record.

    The descriptor comparison is by number, so a leak that reused a number
    another open already held would not show here; a clean set is a strong
    signal, not a proof of closure.
    """
    after = _snapshot(target)
    assert after == before
    assert _siblings(module, target) == []
    assert _open_fds() - before_fds == set()
    assert not module._record_path().exists()
    assert list(scratch.iterdir()) == []
    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None


def _assert_complete_record(record: Path, root: Path, relative: Path):
    """Assert the record carries exactly the payload the writer was given."""
    payload = json.loads(record.read_text(encoding="utf-8"))
    assert set(payload) == {"root", "files"}
    assert payload["root"] == str(root)
    assert len(payload["files"]) == 1
    entry = payload["files"][0]
    assert set(entry) == {"path", "original", "mutated"}
    assert entry["path"] == relative.as_posix()
    assert entry["original"] == base64.b64encode(ORIGINAL).decode("ascii")
    assert entry["mutated"] == base64.b64encode(MUTATED).decode("ascii")
    assert base64.b64decode(entry["original"]) == ORIGINAL
    assert base64.b64decode(entry["mutated"]) == MUTATED


def _record_temporaries(record: Path) -> list[Path]:
    """Return the record's own temporaries beside it, wherever it resolves.

    The parent comes from the harness's own record path, so the check follows
    the record into the system temp directory or into the Git directory beside
    the run lock instead of assuming either.
    """
    prefix = f"{record.name}."
    return sorted(
        entry
        for entry in record.parent.iterdir()
        if entry.name.startswith(prefix)
    )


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


def _install_write_call(module, monkeypatch, target: Path, call: str, fired: dict):
    """Inject the one failure ``call`` names into ``_write_atomic``."""
    if call == "exclusive-open":
        error = PermissionError(errno.EACCES, "injected stage create refusal")

        def create_then_fail(real, args, kwargs):
            if _matches_stage(module, target, args[0]):
                fired["stage"] = args[0]
                fired["flags"] = args[1]
                raise error
            return real(*args, **kwargs)

        _one_shot(monkeypatch, module.os, "open", fired, create_then_fail)
        return

    if call == "fill-write":
        error = OSError(errno.ENOSPC, "injected stage fill failure")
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
        return

    if call == "stage-fsync":
        error = OSError(errno.EIO, "injected stage fsync failure")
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
        return

    if call == "stage-fchmod":
        error = PermissionError(errno.EACCES, "injected stage mode failure")
        _install_mode_failure(module, monkeypatch, target, error, fired)
        return

    if call == "stage-close":
        error = OSError(errno.EIO, "injected stage close failure")

        def close_then_fail(real, args, kwargs):
            if _is_stage_fd(module, target, args[0]):
                real(*args, **kwargs)
                raise error
            return real(*args, **kwargs)

        _one_shot(monkeypatch, module.os, "close", fired, close_then_fail)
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
        return

    raise AssertionError(f"unknown write call {call}")


def _install_mode_failure(module, monkeypatch, target, error, fired):
    """Fail the stage's mode call, which the guarded cleanup then handles."""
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
    assert error is fired["error"]
    if call == "exclusive-open":
        # The stage is created exclusively: a name already at the stage path
        # can never be opened, followed or truncated.
        assert _matches_stage(module, target, fired["stage"])
        flags = fired["flags"]
        assert flags & os.O_CREAT
        assert flags & os.O_EXCL
        assert flags & os.O_NOFOLLOW
    elif call == "cleanup-unlink-injected":
        assert fired.get("cleanup-fired") is not None
        assert len(_siblings(module, target)) == 1
    elif call == "cleanup-unlink-permission":
        assert isinstance(error, PermissionError)
        assert error.errno == errno.EACCES
        assert len(_siblings(module, target)) == 1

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


@POSIX_ONLY
@FD_PROBE
def test_a_short_stage_fill_is_written_to_the_last_byte(tmp_path, monkeypatch):
    """A short write in the stage fill is retried until no byte is left.

    The fill loop is what keeps a partial ``os.write`` from truncating the
    staged bytes. The first write returns a real short count and the later ones
    run normally, so the node requires the loop to call again with the
    remainder, the stage name to hold the whole payload before the rename, the
    renamed target to hold it afterwards, and the call to return normally. A
    fill that issues one write leaves both the stage and the target truncated,
    and the target assertion below is the one that fails.
    """
    module = _load_harness()
    scratch, target = _prepare_write(module, monkeypatch, tmp_path)
    before_fds = _open_fds()
    real_write = module.os.write
    real_replace = module.os.replace
    written: list[bytes] = []
    staged: dict[str, bytes] = {}

    def short_first_write(descriptor, data):
        if not _is_stage_fd(module, target, descriptor):
            return real_write(descriptor, data)
        chunk = data[: len(data) // 2] if not written else data
        count = real_write(descriptor, chunk)
        written.append(chunk[:count])
        return count

    def capture_stage(source, destination):
        if _matches_stage(module, target, source):
            staged["bytes"] = Path(source).read_bytes()
        return real_replace(source, destination)

    monkeypatch.setattr(module.os, "write", short_first_write)
    monkeypatch.setattr(module.os, "replace", capture_stage)

    module._write_atomic(target, MUTATED)

    assert target.read_bytes() == MUTATED
    assert staged.get("bytes") == MUTATED
    assert len(written) >= 2
    assert written[0] == MUTATED[: len(MUTATED) // 2]
    assert b"".join(written) == MUTATED
    assert _siblings(module, target) == []
    assert _open_fds() - before_fds == set()
    assert not module._record_path().exists()
    assert list(scratch.iterdir()) == []
    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None


@POSIX_ONLY
@FD_PROBE
def test_a_close_that_released_the_number_is_not_closed_again(
    tmp_path, monkeypatch
):
    """An interrupt after the stage close must not close that number twice.

    The stage close can release the descriptor number and still be interrupted:
    the call runs, the number is gone, and the interrupt lands before the
    ``try`` can see a return. The failed-close flag is only set by an ``OSError``
    from the call, so on this path it stays clear and the cleanup's decision
    rests on the ``fstat`` probe. The number is already released, so the probe
    must answer closed and the cleanup must not call ``close`` again, where a
    number another open in this process has since reused could be closed in its
    place.

    The wrapper closes the stage descriptor for real and then raises
    ``KeyboardInterrupt``, which is exactly the state the probe answers. The
    node counts the close attempts on that one number: a probe forced to claim
    the number is open makes the cleanup call ``close`` a second time and the
    count below becomes two. It also requires ``fstat`` on the number to report
    ``EBADF``, the target to keep its bytes, inode, mode and mtime, and no stage
    sibling, descriptor or recovery record to survive.
    """
    module = _load_harness()
    scratch, target = _prepare_write(module, monkeypatch, tmp_path)
    before = _snapshot(target)
    before_fds = _open_fds()
    real_open = module.os.open
    real_close = module.os.close
    stage_numbers: list[int] = []
    attempts: list[int] = []

    def recording_open(path, flags, mode=0o777):
        descriptor = real_open(path, flags, mode)
        if _matches_stage(module, target, path):
            stage_numbers.append(descriptor)
        return descriptor

    def close_then_interrupt(descriptor):
        if descriptor not in stage_numbers:
            return real_close(descriptor)
        attempts.append(descriptor)
        real_close(descriptor)
        raise KeyboardInterrupt("simulated interrupt after the stage close")

    monkeypatch.setattr(module.os, "open", recording_open)
    monkeypatch.setattr(module.os, "close", close_then_interrupt)

    with pytest.raises(KeyboardInterrupt):
        module._write_atomic(target, MUTATED)

    assert len(stage_numbers) == 1
    descriptor = stage_numbers[0]
    assert attempts == [descriptor]
    with pytest.raises(OSError) as caught:
        os.fstat(descriptor)
    assert caught.value.errno == errno.EBADF
    assert _snapshot(target) == before
    assert _siblings(module, target) == []
    assert _open_fds() - before_fds == set()
    assert not module._record_path().exists()
    assert list(scratch.iterdir()) == []
    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None


@POSIX_ONLY
@FD_PROBE
@pytest.mark.parametrize("planted", ["file", "symlink"])
def test_a_name_already_at_the_stage_path_is_refused(planted, tmp_path, monkeypatch):
    """A file or symlink planted at the stage name is refused, untouched.

    The node plants the name inside the writer's own open call, so the plant
    lands at the exact stage path the writer asks for, whatever the serial. It
    then requires the harness's ``StageExistsError`` refusal: with the old
    direct write the plant was followed, the outside file received the mutated
    bytes and the target became the link, so those assertions are the ones that
    bite.
    """
    module = _load_harness()
    scratch, target = _prepare_write(module, monkeypatch, tmp_path)
    before = _snapshot(target)
    victim = tmp_path / "outside.txt"
    victim.write_bytes(UNTOUCHED)
    before_fds = _open_fds()
    real_open = module.os.open
    stages: list[Path] = []

    def planting_open(path, flags, mode=0o777):
        stage = Path(path)
        if _matches_stage(module, target, stage):
            if planted == "symlink":
                os.symlink(victim, stage)
            else:
                stage.write_bytes(b"planted\n")
            stages.append(stage)
        return real_open(path, flags, mode)

    monkeypatch.setattr(module.os, "open", planting_open)

    with pytest.raises(module.StageExistsError) as caught:
        module._write_atomic(target, MUTATED)

    assert len(stages) == 1
    stage = stages[0]
    assert f"the stage path {stage} already exists" in str(caught.value)
    assert "inspect it by hand" in str(caught.value)
    # The exploit this node pins comes first: the plant is not written through.
    assert stage.exists()
    if planted == "symlink":
        assert stage.is_symlink()
        assert os.readlink(stage) == str(victim)
        assert victim.read_bytes() == UNTOUCHED
    else:
        assert not stage.is_symlink()
        assert stage.read_bytes() == b"planted\n"
    assert not target.is_symlink()
    assert _snapshot(target) == before
    assert _siblings(module, target) == [stage]
    assert _open_fds() - before_fds == set()
    assert not module._record_path().exists()
    assert list(scratch.iterdir()) == []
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

    if call == "record-flush":
        error = OSError(errno.EIO, "injected record flush failure")
        real_fdopen = module.os.fdopen

        def fdopen_wrapper(*args, **kwargs):
            handle = real_fdopen(*args, **kwargs)
            return _FailingFlushHandle(handle, fired, error)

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

    if call == "record-directory-fsync":
        error = OSError(errno.EIO, "injected record directory fsync failure")
        _one_shot(
            monkeypatch,
            module.os,
            "fsync",
            fired,
            lambda real, args, kwargs: (
                _raise(error)(real, args, kwargs)
                if _is_record_directory_fd(args[0], scratch)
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


class _FailingFlushHandle:
    """A record temporary handle whose flush dies after the bytes are written."""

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
        return self._handle.write(data)

    def flush(self):
        if "error" not in self._fired:
            self._fired["error"] = self._error
            raise self._error
        return self._handle.flush()

    def fileno(self):
        return self._handle.fileno()


@POSIX_ONLY
@FD_PROBE
@pytest.mark.parametrize("call", RECORD_CALLS)
def test_one_failure_at_the_record_write_leaves_a_clean_tree(
    call, tmp_path, monkeypatch, capsys
):
    """Fail exactly one call of the record write and prove its contract."""
    module = _load_harness()
    root, _scratch = _isolate(module, tmp_path, monkeypatch)
    relative = Path("fake_test.py")
    target = root / relative
    target.write_bytes(ORIGINAL)
    record = module._record_path()
    before = _snapshot(target)
    before_fds = _open_fds()
    fired: dict = {}
    _install_record_call(module, monkeypatch, record, call, fired)

    with pytest.raises(OSError) as caught:
        module._write_record(record, relative, ORIGINAL, MUTATED)

    assert caught.value is fired["error"]
    assert _snapshot(target) == before
    if call == "record-replace-after":
        # The rename is the commit point, so the complete record is the
        # documented result of a failure after it.
        assert record.exists()
        assert _record_temporaries(record) == []
        _assert_complete_record(record, root, relative)
    elif call == "record-directory-fsync":
        # The rename committed before the directory fsync failed, so the record
        # that remains must be the complete one, and a later run must read it,
        # find the target untouched, restore nothing and clear it.
        assert record.exists()
        assert _record_temporaries(record) == []
        _assert_complete_record(record, root, relative)
        assert module._recover(record) is True
        assert capsys.readouterr().out == ""
        assert not record.exists()
        assert _record_temporaries(record) == []
    else:
        assert not record.exists()
        assert _record_temporaries(record) == []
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

    # The refused cleanup keeps the first error and closes the descriptor.
    assert _open_fds() - before_fds == set()
    assert caught.value is fired["error"]
    assert target.read_bytes() == ORIGINAL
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
