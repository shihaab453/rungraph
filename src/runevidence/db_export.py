"""Derived read-only SQLite export of one validated manifest.

JSON remains the authority. The database is a disposable query cache: it is
built from the manifest snapshot, never read back by validation, and never
changes a manifest or artifact.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .manifest import LoadedManifest, ManifestLoadError, parse_manifest_source
from .models import MANIFEST_FILENAME, _BACKUP_RE
from .workspace import (
    WORKSPACE_FILENAME,
    Workspace,
    WorkspaceError,
    _no_constants,
    _no_duplicate_keys,
)

FORMAT = "runevidence-db-export-v1"

EXPORT_SYMLINK = "db-export: refusing to write the cache to a symlink."
EXPORT_MANIFEST = "db-export: refusing to write the cache over the input manifest."
EXPORT_NOT_REGULAR = "db-export: refusing to write the cache to a target that is not a regular file."
EXPORT_AUTHORITY = "db-export: refusing to replace an existing authority document."
EXPORT_UNREADABLE = "db-export: refusing to replace an output that cannot be read."
EXPORT_APPEARED = "db-export: the output path appeared after the export started."
EXPORT_CHANGED = "db-export: the output target changed before replacement; nothing was replaced."
EXPORT_WRITE_FAILED = "db-export: the cache could not be written."
EXPORT_UNPROVEN = "db-export: could not confirm the cache was published; inspect the output."
EXPORT_STAGING = (
    "db-export: the staging file changed or could not be verified; "
    "inspect it before retrying."
)

# The largest target the guard reads before it stops proving non-authority: 128
# MiB, the same per-file bound the TensorBoard checks apply. It limits bytes
# read from the target, not peak memory, which decode and validation multiply.
MAX_AUTHORITY_BYTES = 128 * 1024 * 1024
# The prefix read after an over-cap header: the 16 header bytes plus this many.
PREFIX_BYTES = 4096
SQLITE_HEADER = b"SQLite format 3\x00"
_JSON_WHITESPACE = frozenset(b" \t\n\r")
_RECURSION_LINK_BOUND = 32


class NoAbsenceClaim(ValueError):
    """A publish refusal whose run cannot claim that nothing was written.

    Rows 8, 9 and 12 are printed without the ``Nothing was written.`` suffix.
    """


@dataclass(frozen=True)
class TargetIdentity:
    """What the guard observed at the output path, before any publish attempt."""

    existed: bool
    device: int | None = None
    inode: int | None = None
    size: int | None = None
    mtime_ns: int | None = None


def _read(fd: int, count: int) -> bytes:
    """Module-local ``os.read`` seam so a test can fail a read mid-document."""
    return os.read(fd, count)


def _link(staging: Path, output: Path) -> None:
    """Module-local ``os.link`` seam for the new-path publish."""
    os.link(staging, output)


def _lstat(path: Path) -> os.stat_result:
    """Module-local ``os.lstat`` seam; a link is always seen as a link."""
    return os.lstat(path)


def _replace(staging: Path, output: Path) -> None:
    """Module-local ``os.replace`` seam."""
    os.replace(staging, output)


def _before_publish_new() -> None:
    """No-op injection point between the new-path recheck and the link."""


_STAGE_PREFIX = ".runevidence-stage-"
_KNOWN_STAGE_NAMES = (
    "stage.db",
    "stage.db-journal",
    "stage.db-wal",
    "stage.db-shm",
    "payload.json",
    "backup.bak",
)


class _PrivateDirRefused(Exception):
    """A private directory failed its identity, uid or exact-mode check."""


class _PrivateStage:
    """The private staging directory a run created and still owns."""

    def __init__(self, path: Path, fd: int | None, identity: tuple[int, int]) -> None:
        self.path = path
        self.fd = fd
        self.identity = identity
        self.output: Path | None = None
        self.owned = True
        self.creation: tuple[int, int] | None = None


def _stage_mkdtemp(directory: Path) -> str:
    """Module-local ``tempfile.mkdtemp`` seam for the pre-open swap rows."""
    return tempfile.mkdtemp(prefix=_STAGE_PREFIX, dir=directory)


def _stage_open(target: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
    """Module-local ``os.open`` seam for the directory and every private entry."""
    if dir_fd is None:
        return os.open(target, flags, mode)
    return os.open(target, flags, mode, dir_fd=dir_fd)


def _stage_fstat(fd: int) -> os.stat_result:
    """Module-local ``os.fstat`` seam for directory and file identities."""
    return os.fstat(fd)


def _stage_lstat(target: Any, *, dir_fd: int | None = None) -> os.stat_result:
    """Module-local ``os.lstat`` seam for directory and file identities."""
    if dir_fd is None:
        return os.lstat(target)
    return os.lstat(target, dir_fd=dir_fd)


def _stage_unlink(target: Any, *, dir_fd: int | None = None) -> None:
    """Module-local ``os.unlink`` seam for the cleanup names."""
    if dir_fd is None:
        os.unlink(target)
    else:
        os.unlink(target, dir_fd=dir_fd)


def _stage_rmdir(path: Path) -> None:
    """Module-local ``os.rmdir`` seam so a test can count directory removals."""
    os.rmdir(path)


def _stage_close(fd: int) -> None:
    """Module-local ``os.close`` seam so a test can order a close and a text."""
    os.close(fd)


def _stage_fsync(fd: int) -> None:
    """Module-local ``os.fsync`` seam."""
    os.fsync(fd)


def _stage_read(fd: int, count: int) -> bytes:
    """Module-local ``os.read`` seam for the staged and backup readbacks."""
    return os.read(fd, count)


def _stage_write(fd: int, data: bytes) -> int:
    """Module-local ``os.write`` seam for the staged and backup writes."""
    return os.write(fd, data)


def _stage_lseek(fd: int, offset: int, whence: int) -> int:
    """Module-local ``os.lseek`` seam for every readback seek."""
    return os.lseek(fd, offset, whence)


def _before_cleanup(stage: _PrivateStage) -> None:
    """No-op injection point after the run and before the cleanup checks."""


def _private_dir_flags() -> int:
    return (
        os.O_RDONLY
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )


def _exclusive_flags() -> int:
    return (
        os.O_RDWR
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_BINARY", 0)
    )


def _check_private_dir(info: os.stat_result) -> None:
    """Require a directory with a non-zero device and inode pair."""
    if not stat.S_ISDIR(info.st_mode):
        raise _PrivateDirRefused
    if info.st_dev == 0 or info.st_ino == 0:
        raise _PrivateDirRefused


def _private_dir_matches(stage: _PrivateStage) -> bool:
    """True only when the directory name still resolves to the recorded pair.

    The descriptor proves the directory the run opened; this check proves the
    name the publish and the cleanup resolve. A renamed directory with a
    replacement at its name fails here even while the descriptor still matches.
    """
    try:
        info = _stage_lstat(stage.path)
    except OSError:
        return False
    return (info.st_dev, info.st_ino) == stage.identity


def _private_stage(output: Path, write_text: str) -> _PrivateStage:
    """Create and identify one private staging directory.

    The directory is requested at ``0o700`` and identified by a non-zero device
    and inode pair. On POSIX the descriptor, the effective uid and the exact
    owner bits are also required. Any failure is the route's write text and the
    path is left untouched: no ``rmdir`` runs on an unproven directory.
    """
    try:
        raw = _stage_mkdtemp(output.parent)
    except OSError:
        raise ValueError(write_text) from None
    stage = _PrivateStage(Path(raw), None, (0, 0))
    stage.output = output
    try:
        if os.name == "nt":
            info = _stage_lstat(stage.path)
            _check_private_dir(info)
            stage.identity = (info.st_dev, info.st_ino)
        else:
            fd = _stage_open(stage.path, _private_dir_flags())
            stage.fd = fd
            info = _stage_fstat(fd)
            _check_private_dir(info)
            if info.st_uid != os.geteuid():
                raise _PrivateDirRefused
            if (info.st_mode & 0o777) != 0o700:
                raise _PrivateDirRefused
            path_info = _stage_lstat(stage.path)
            _check_private_dir(path_info)
            if (path_info.st_dev, path_info.st_ino) != (info.st_dev, info.st_ino):
                raise _PrivateDirRefused
            stage.identity = (info.st_dev, info.st_ino)
    except (OSError, _PrivateDirRefused):
        if stage.fd is not None:
            fd = stage.fd
            stage.fd = None
            try:
                _stage_close(fd)
            except OSError:
                pass
        raise ValueError(write_text) from None
    return stage


def _stage_path(stage: _PrivateStage, name: str) -> Path:
    return stage.path / name


def _stage_create_entry(stage: _PrivateStage, name: str, mode: int) -> int:
    """Create one fresh entry inside the private directory, exclusively."""
    flags = _exclusive_flags()
    if stage.fd is None:
        return _stage_open(_stage_path(stage, name), flags, mode)
    return _stage_open(name, flags, mode, dir_fd=stage.fd)


def _stage_name_lstat(stage: _PrivateStage, name: str) -> os.stat_result:
    if stage.fd is None:
        return _stage_lstat(_stage_path(stage, name))
    return _stage_lstat(name, dir_fd=stage.fd)


def _stage_name_unlink(stage: _PrivateStage, name: str) -> None:
    if stage.fd is None:
        _stage_unlink(_stage_path(stage, name))
    else:
        _stage_unlink(name, dir_fd=stage.fd)


def _write_all(fd: int, data: bytes) -> None:
    """Write every byte through one descriptor, never trusting a short write."""
    view = memoryview(data)
    while view:
        written = _stage_write(fd, view)
        if written <= 0:
            raise OSError(errno.EIO, "short write")
        view = view[written:]


def _read_exact(fd: int, limit: int) -> bytes:
    """Read up to ``limit`` bytes from the current offset; a short read is short."""
    data = bytearray()
    while len(data) < limit:
        chunk = _stage_read(fd, limit - len(data))
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


def _cleanup_stage(stage: _PrivateStage | None) -> None:
    """Remove the private directory only when its identity is still proven.

    Cleanup never raises: every step catches its own ``OSError``, including
    ``ENOTEMPTY``, and the decided outcome is untouched.
    """
    if stage is None:
        return
    try:
        _before_cleanup(stage)
    except Exception:
        pass
    owned = stage.owned
    if owned:
        try:
            if stage.fd is not None:
                info = _stage_fstat(stage.fd)
                if (info.st_dev, info.st_ino) != stage.identity:
                    owned = False
            path_info = _stage_lstat(stage.path)
            if (path_info.st_dev, path_info.st_ino) != stage.identity:
                owned = False
        except OSError:
            owned = False
    if owned:
        for name in _KNOWN_STAGE_NAMES:
            try:
                _stage_name_unlink(stage, name)
            except OSError:
                pass
    if stage.fd is not None:
        fd = stage.fd
        stage.fd = None
        try:
            _stage_close(fd)
        except OSError:
            pass
    if owned:
        try:
            _stage_rmdir(stage.path)
        except OSError:
            pass


def _is_recursion_failure(exc: BaseException) -> bool:
    """True when a reader's exception chain contains a ``RecursionError``.

    The walk is bounded both by a visited set and by a link count, so a cyclic
    chain cannot hang the guard.
    """
    seen: set[int] = set()
    pending: list[BaseException] = [exc]
    links = 0
    while pending and links <= _RECURSION_LINK_BOUND:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, RecursionError):
            return True
        for link in (current.__cause__, current.__context__):
            if link is not None:
                pending.append(link)
        links += 1
    return False


def _authority_key(name: str) -> str:
    """Fold case and strip the trailing spaces and dots Windows ignores."""
    return name.casefold().rstrip(" .")


_WORKSPACE_AUTHORITY_RE = re.compile(
    r"^" + re.escape(_authority_key(WORKSPACE_FILENAME)) + r"(?:\.bak(?:\.[1-9][0-9]*)?)?$"
)


def _is_authority_name(name: str) -> bool:
    """True for a canonical name or an ``init --force`` backup generation."""
    folded = _authority_key(name)
    if folded == _authority_key(MANIFEST_FILENAME):
        return True
    if _BACKUP_RE.match(folded) is not None:
        return True
    return _WORKSPACE_AUTHORITY_RE.match(folded) is not None


def _prefix_is_authority(prefix: bytes) -> bool:
    """Step 6 of the RFC: only a leading ``{`` or no non-whitespace byte."""
    for byte in prefix:
        if byte in _JSON_WHITESPACE:
            continue
        return byte == 0x7B
    return True


def _read_upto(fd: int, buffer: bytearray, limit: int) -> bool:
    """Append reads until ``limit``; True when EOF arrived first."""
    while len(buffer) < limit:
        chunk = _read(fd, limit - len(buffer))
        if not chunk:
            return True
        buffer.extend(chunk)
    return False


def _read_to_eof_or_cap(fd: int, buffer: bytearray) -> None:
    """Read until EOF or one byte past the cap, never trusting a short read."""
    while len(buffer) <= MAX_AUTHORITY_BYTES:
        chunk = _read(fd, MAX_AUTHORITY_BYTES + 1 - len(buffer))
        if not chunk:
            return
        buffer.extend(chunk)


def _classify_authority(fd: int, output: Path, info: os.stat_result) -> bool:
    """True when the opened bytes are an authority document or cannot be ruled out.

    Every step from the header read onward shares one failure boundary: only a
    reader's "not a document" answer is non-authority, so a read error, an
    allocation failure or a recursion failure fails closed.
    """
    try:
        data = bytearray()
        _read_upto(fd, data, 16)
        if bytes(data) == SQLITE_HEADER:
            return False
        if info.st_size > MAX_AUTHORITY_BYTES:
            reached_eof = _read_upto(fd, data, 16 + PREFIX_BYTES)
            if not reached_eof:
                return _prefix_is_authority(bytes(data))
            fresh = os.fstat(fd)
            if fresh.st_size > MAX_AUTHORITY_BYTES:
                return _prefix_is_authority(bytes(data))
        _read_to_eof_or_cap(fd, data)
        if len(data) > MAX_AUTHORITY_BYTES:
            return _prefix_is_authority(bytes(data))
        payload = bytes(data)
        try:
            parse_manifest_source(output, payload)
            return True
        except ManifestLoadError as exc:
            if _is_recursion_failure(exc):
                return True
        raw = json.loads(
            payload.decode("utf-8"),
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_no_constants,
        )
        Workspace.model_validate(raw)
        return True
    except (MemoryError, RecursionError):
        return True
    except (ManifestLoadError, WorkspaceError, ValueError) as exc:
        return _is_recursion_failure(exc)
    except Exception:
        return True


def _classify_socket_followup(output: Path) -> TargetIdentity:
    """Decide a refused ``ENXIO`` / ``EOPNOTSUPP`` open from one ``lstat``."""
    try:
        info = _lstat(output)
    except FileNotFoundError:
        return TargetIdentity(existed=False)
    except OSError:
        raise ValueError(EXPORT_UNREADABLE) from None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(EXPORT_NOT_REGULAR)
    raise ValueError(EXPORT_UNREADABLE)


def _guard_export_target(output: Path) -> TargetIdentity:
    """Open the output once and refuse rows 5, 6 and 7; else record identity."""
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOCTTY", 0)
    )
    refused_device = getattr(errno, "ENXIO", None)
    unsupported = getattr(errno, "EOPNOTSUPP", None)
    try:
        fd = os.open(output, flags)
    except FileNotFoundError:
        return TargetIdentity(existed=False)
    except NotADirectoryError:
        return TargetIdentity(existed=False)
    except OSError as exc:
        if (
            refused_device is not None and exc.errno == refused_device
        ) or (
            unsupported is not None and exc.errno == unsupported
        ):
            return _classify_socket_followup(output)
        raise ValueError(EXPORT_UNREADABLE) from None
    try:
        try:
            info = os.fstat(fd)
        except OSError:
            raise ValueError(EXPORT_UNREADABLE) from None
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(EXPORT_NOT_REGULAR)
        identity = TargetIdentity(
            existed=True,
            device=info.st_dev,
            inode=info.st_ino,
            size=info.st_size,
            mtime_ns=info.st_mtime_ns,
        )
        if _is_authority_name(output.name):
            raise ValueError(EXPORT_AUTHORITY)
        if _classify_authority(fd, output, info):
            raise ValueError(EXPORT_AUTHORITY)
        return identity
    finally:
        os.close(fd)


def _same_identity(actual: os.stat_result, identity: TargetIdentity) -> bool:
    return (
        actual.st_dev == identity.device
        and actual.st_ino == identity.inode
        and actual.st_size == identity.size
        and actual.st_mtime_ns == identity.mtime_ns
    )


def _recheck_target(output: Path, identity: TargetIdentity) -> None:
    """Rows 8, 9 and 12 decided from one ``lstat`` immediately before publish."""
    try:
        info = _lstat(output)
    except (FileNotFoundError, NotADirectoryError) as exc:
        if not identity.existed:
            return
        if isinstance(exc, FileNotFoundError):
            raise NoAbsenceClaim(EXPORT_CHANGED) from None
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    except OSError:
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    if not identity.existed:
        raise NoAbsenceClaim(EXPORT_APPEARED) from None
    if not stat.S_ISREG(info.st_mode) or not _same_identity(info, identity):
        raise NoAbsenceClaim(EXPORT_CHANGED) from None


def _matches_staging(
    actual: os.stat_result, staging_identity: tuple[int, int, int, int]
) -> bool:
    """The ordered strong/weak match: a known difference is never ignored."""
    if not stat.S_ISREG(actual.st_mode):
        return False
    device, inode, size, mtime_ns = staging_identity
    if device != 0 and actual.st_dev != 0 and device != actual.st_dev:
        return False
    if inode != 0 and actual.st_ino != 0 and inode != actual.st_ino:
        return False
    return actual.st_size == size and actual.st_mtime_ns == mtime_ns


def _export_create_stage(stage: _PrivateStage) -> None:
    """Create the export database once inside the private directory."""
    try:
        fd = _stage_create_entry(stage, "stage.db", 0o644)
    except OSError:
        stage.owned = False
        raise ValueError(EXPORT_WRITE_FAILED) from None
    try:
        try:
            info = _stage_fstat(fd)
        except OSError:
            stage.owned = False
            raise NoAbsenceClaim(EXPORT_STAGING) from None
    finally:
        try:
            _stage_close(fd)
        except OSError:
            pass
    if not stat.S_ISREG(info.st_mode):
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    stage.creation = (info.st_dev, info.st_ino)


def _export_preconnect(stage: _PrivateStage) -> None:
    """Prove the created entry immediately before ``sqlite3.connect``."""
    if not _private_dir_matches(stage):
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    try:
        info = _stage_name_lstat(stage, "stage.db")
    except OSError:
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING) from None
    if not stat.S_ISREG(info.st_mode):
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    if info.st_dev == 0 or info.st_ino == 0:
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    if stage.creation is None or (info.st_dev, info.st_ino) != stage.creation:
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)


def _export_verify_built(stage: _PrivateStage) -> tuple[int, int, int, int]:
    """Verify the built database and return its post-close four-field identity."""
    staging_path = _stage_path(stage, "stage.db")
    flags = (
        os.O_RDWR
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        fd = _stage_open(staging_path, flags)
    except OSError:
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING) from None
    try:
        try:
            _stage_fsync(fd)
            info = _stage_fstat(fd)
        except OSError:
            stage.owned = False
            raise NoAbsenceClaim(EXPORT_STAGING) from None
        if not stat.S_ISREG(info.st_mode):
            stage.owned = False
            raise NoAbsenceClaim(EXPORT_STAGING)
        try:
            path_info = _stage_lstat(staging_path)
        except OSError:
            stage.owned = False
            raise NoAbsenceClaim(EXPORT_STAGING) from None
        if not stat.S_ISREG(path_info.st_mode):
            stage.owned = False
            raise NoAbsenceClaim(EXPORT_STAGING)
        if stage.creation is None:
            stage.owned = False
            raise NoAbsenceClaim(EXPORT_STAGING)
        if (info.st_dev, info.st_ino) != stage.creation:
            stage.owned = False
            raise NoAbsenceClaim(EXPORT_STAGING)
        if (path_info.st_dev, path_info.st_ino) != stage.creation:
            stage.owned = False
            raise NoAbsenceClaim(EXPORT_STAGING)
    finally:
        try:
            _stage_close(fd)
        except OSError:
            pass
    try:
        final = _stage_lstat(staging_path)
    except OSError:
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING) from None
    if not stat.S_ISREG(final.st_mode):
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    if final.st_dev == 0 or final.st_ino == 0:
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    if (final.st_dev, final.st_ino) != stage.creation:
        stage.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    return (final.st_dev, final.st_ino, final.st_size, final.st_mtime_ns)


def _recheck_private_staging(
    private: _PrivateStage, staging_identity: tuple[int, int, int, int]
) -> None:
    """Re-prove the directory and the staging entry immediately before publish."""
    if not _private_dir_matches(private):
        private.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    try:
        if private.fd is not None:
            dir_info = _stage_fstat(private.fd)
        else:
            dir_info = _stage_lstat(private.path)
    except OSError:
        private.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING) from None
    if (dir_info.st_dev, dir_info.st_ino) != private.identity:
        private.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    try:
        info = _stage_name_lstat(private, "stage.db")
    except OSError:
        private.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING) from None
    if not stat.S_ISREG(info.st_mode):
        private.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    if info.st_dev == 0 or info.st_ino == 0:
        private.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    if private.creation is None or (info.st_dev, info.st_ino) != private.creation:
        private.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)
    if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != staging_identity:
        private.owned = False
        raise NoAbsenceClaim(EXPORT_STAGING)


def _connect_staging(path: Path) -> sqlite3.Connection:
    """Module-local ``sqlite3.connect`` seam for the pre-connect swap row."""
    return sqlite3.connect(path)


def _publish_existing(
    staging: Path, output: Path, staging_identity: tuple[int, int, int, int],
    *, private: _PrivateStage | None = None, raised_before: bool = False,
) -> None:
    """Replace an existing target; success is read from the disk, not the call."""
    if private is not None:
        _recheck_private_staging(private, staging_identity)
    raised = raised_before
    try:
        _replace(staging, output)
    except OSError:
        raised = True
    try:
        info = _lstat(output)
    except OSError:
        if raised and private is not None:
            private.owned = False
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    if not _matches_staging(info, staging_identity):
        if raised and private is not None:
            private.owned = False
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None


def _publish_new_fallback(
    staging: Path, output: Path, staging_identity: tuple[int, int, int, int], existed_error: bool,
    *, private: _PrivateStage | None = None,
) -> None:
    """The second absence recheck, then the fallback replace."""
    try:
        info = _lstat(output)
    except (FileNotFoundError, NotADirectoryError):
        info = None
    except OSError:
        if private is not None:
            private.owned = False
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    if info is not None:
        if _matches_staging(info, staging_identity):
            return
        if private is not None:
            private.owned = False
        raise NoAbsenceClaim(EXPORT_APPEARED if existed_error else EXPORT_UNPROVEN) from None
    _publish_existing(
        staging, output, staging_identity, private=private, raised_before=True
    )


def _publish_new(
    staging: Path,
    output: Path,
    staging_identity: tuple[int, int, int, int],
    identity: TargetIdentity,
    *,
    private: _PrivateStage | None = None,
) -> None:
    """Link a new path and confirm the published entry from the disk."""
    _recheck_target(output, identity)
    if private is not None:
        _recheck_private_staging(private, staging_identity)
    _before_publish_new()
    raised = False
    already_existed = False
    try:
        _link(staging, output)
    except OSError as exc:
        raised = True
        already_existed = isinstance(exc, FileExistsError) or exc.errno == errno.EEXIST
    try:
        info = _lstat(output)
    except (FileNotFoundError, NotADirectoryError):
        if not raised:
            raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
        _publish_new_fallback(staging, output, staging_identity, already_existed, private=private)
        return
    except OSError:
        if raised and private is not None:
            private.owned = False
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    if _matches_staging(info, staging_identity):
        return
    if raised and private is not None:
        private.owned = False
    if raised and already_existed:
        raise NoAbsenceClaim(EXPORT_APPEARED) from None
    raise NoAbsenceClaim(EXPORT_UNPROVEN) from None

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE project (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT, tags TEXT NOT NULL, metadata TEXT NOT NULL);
CREATE TABLE runs (id TEXT PRIMARY KEY, name TEXT, started_at TEXT, params TEXT NOT NULL, conditions TEXT, metadata TEXT NOT NULL);
CREATE TABLE artifacts (id TEXT PRIMARY KEY, path TEXT NOT NULL, sha256 TEXT, size_bytes INTEGER, kind TEXT, run_id TEXT, volatile INTEGER NOT NULL, artifact_type TEXT, digest_format TEXT, dataset_id TEXT, metadata TEXT NOT NULL);
CREATE TABLE results (id TEXT PRIMARY KEY, run_id TEXT NOT NULL, name TEXT NOT NULL, value TEXT, artifact_id TEXT, locator TEXT, metadata TEXT NOT NULL, metric_definition TEXT);
CREATE TABLE evidence (id TEXT PRIMARY KEY, claim TEXT NOT NULL, source TEXT, metadata TEXT NOT NULL);
CREATE TABLE evidence_refs (evidence_id TEXT NOT NULL, relation TEXT NOT NULL, target TEXT NOT NULL);
CREATE TABLE relationships (source TEXT NOT NULL, target TEXT NOT NULL, type TEXT NOT NULL, note TEXT);
"""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, allow_nan=True, sort_keys=True)


def _same_path(output: Path, source: Path) -> bool:
    try:
        if os.path.realpath(output) == os.path.realpath(source):
            return True
        return os.path.samefile(output, source)
    except OSError:
        return False


def export_sqlite(loaded: LoadedManifest, output: Path, *, force: bool = False) -> dict[str, Any]:
    output = Path(output)
    if os.path.islink(output):
        raise ValueError(EXPORT_SYMLINK)
    if _same_path(output, loaded.path):
        raise ValueError(EXPORT_MANIFEST)
    identity = _guard_export_target(output)
    if identity.existed and not force:
        raise ValueError(f"{output} already exists; use --force to replace it")
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = _private_stage(output, EXPORT_WRITE_FAILED)
    try:
        _export_create_stage(stage)
        _export_preconnect(stage)
        connection = _connect_staging(_stage_path(stage, "stage.db"))
        try:
            connection.executescript(SCHEMA)
            manifest = loaded.manifest
            digest = hashlib.sha256(loaded.source_bytes).hexdigest()
            connection.executemany(
                "INSERT INTO meta(key, value) VALUES (?, ?)",
                [
                    ("format", FORMAT),
                    ("version", "0.1"),
                    ("schema_version", manifest.schema_version),
                    ("manifest_sha256", digest),
                ],
            )
            project = manifest.project
            connection.execute(
                "INSERT INTO project(id, name, description, tags, metadata) VALUES (?, ?, ?, ?, ?)",
                (project.id, project.name, project.description, _json(project.tags), _json(project.metadata)),
            )
            for run in manifest.runs:
                connection.execute(
                    "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        run.id,
                        run.name,
                        run.started_at.isoformat() if run.started_at else None,
                        _json(run.params),
                        _json(run.conditions.model_dump(mode="json")) if run.conditions else None,
                        _json(run.metadata),
                    ),
                )
            for artifact in manifest.artifacts:
                connection.execute(
                    "INSERT INTO artifacts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        artifact.id,
                        artifact.path,
                        artifact.sha256,
                        artifact.size_bytes,
                        artifact.kind,
                        artifact.run_id,
                        int(artifact.volatile),
                        artifact.artifact_type,
                        artifact.digest_format,
                        getattr(artifact, "dataset_id", None),
                        _json(artifact.metadata),
                    ),
                )
            for result in manifest.results:
                payload = result.model_dump(mode="json")
                connection.execute(
                    "INSERT INTO results VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        result.id,
                        result.run_id,
                        result.name,
                        _json(payload["value"]),
                        result.artifact_id,
                        _json(payload["locator"]) if payload["locator"] is not None else None,
                        _json(result.metadata),
                        _json(payload["metric_definition"]) if payload.get("metric_definition") else None,
                    ),
                )
            for evidence in manifest.evidence:
                connection.execute(
                    "INSERT INTO evidence VALUES (?, ?, ?, ?)",
                    (evidence.id, evidence.claim, evidence.source, _json(evidence.metadata)),
                )
                for relation, refs in (("supports", evidence.supports), ("contradicts", evidence.contradicts)):
                    connection.executemany(
                        "INSERT INTO evidence_refs VALUES (?, ?, ?)",
                        [(evidence.id, relation, ref) for ref in refs],
                    )
            for relationship in manifest.relationships:
                connection.execute(
                    "INSERT INTO relationships VALUES (?, ?, ?, ?)",
                    (relationship.source, relationship.target, relationship.type.value, relationship.note),
                )
            connection.commit()
        finally:
            connection.close()
        staging_identity = _export_verify_built(stage)
        if identity.existed:
            _recheck_target(output, identity)
            _publish_existing(
                _stage_path(stage, "stage.db"), output, staging_identity, private=stage
            )
        else:
            _publish_new(
                _stage_path(stage, "stage.db"), output, staging_identity, identity, private=stage
            )
    finally:
        _cleanup_stage(stage)
    return {
        "format": FORMAT,
        "version": "0.1",
        "path": str(output),
        "manifest_sha256": digest,
        "counts": {
            "runs": len(manifest.runs),
            "artifacts": len(manifest.artifacts),
            "results": len(manifest.results),
            "evidence": len(manifest.evidence),
            "relationships": len(manifest.relationships),
        },
        "exit_code": 0,
    }


def _unreadable_check() -> dict[str, Any]:
    return {"format": "runevidence-db-check-v1", "ok": False,
            "error": "database-unreadable", "exit_code": 2}


def check_sqlite(loaded: LoadedManifest, database: Path) -> dict[str, Any]:
    """Compare a derived SQLite cache with the current manifest snapshot."""
    database = Path(database)
    if not database.is_file():
        return {"format": "runevidence-db-check-v1", "ok": False,
                "error": "database-not-found", "exit_code": 2}
    try:
        connection = sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True)
    except (sqlite3.Error, OSError):
        return _unreadable_check()
    manifest = loaded.manifest
    digest = hashlib.sha256(loaded.source_bytes).hexdigest()
    database_digest = None
    expected = {
        "runs": {run.id for run in manifest.runs},
        "artifacts": {artifact.id for artifact in manifest.artifacts},
        "results": {result.id for result in manifest.results},
        "evidence": {evidence.id for evidence in manifest.evidence},
    }
    mismatches: list[dict[str, Any]] = []
    try:
        try:
            row = connection.execute(
                "select value from meta where key='manifest_sha256'"
            ).fetchone()
            database_digest = row[0] if row else None
            if database_digest != digest:
                mismatches.append({"table": "meta", "reason": "manifest-changed"})
        except (sqlite3.Error, OSError):
            mismatches.append({"table": "meta", "reason": "manifest-changed"})
        for table, ids in expected.items():
            try:
                actual = {item[0] for item in connection.execute(f"select id from {table}")}
            except (sqlite3.Error, OSError):
                mismatches.append({"table": table, "reason": "table-missing"})
                continue
            if actual != ids:
                mismatches.append({
                    "table": table,
                    "missing": sorted(ids - actual),
                    "extra": sorted(actual - ids),
                })
        expected_relationships = {
            (item.source, item.target, item.type.value)
            for item in manifest.relationships
        }
        expected_refs = {
            (evidence.id, relation, target)
            for evidence in manifest.evidence
            for relation, refs in (
                ("supports", evidence.supports),
                ("contradicts", evidence.contradicts),
            )
            for target in refs
        }
        expected_rows = {
            "project": {
                (manifest.project.id, manifest.project.name, manifest.project.description,
                 _json(manifest.project.tags), _json(manifest.project.metadata))
            },
            "runs": {
                (run.id, run.name, run.started_at.isoformat() if run.started_at else None,
                 _json(run.params),
                 _json(run.conditions.model_dump(mode="json")) if run.conditions else None,
                 _json(run.metadata))
                for run in manifest.runs
            },
            "artifacts": {
                (artifact.id, artifact.path, artifact.sha256, artifact.size_bytes,
                 artifact.kind, artifact.run_id, int(artifact.volatile),
                 artifact.artifact_type, artifact.digest_format,
                 getattr(artifact, "dataset_id", None), _json(artifact.metadata))
                for artifact in manifest.artifacts
            },
            "results": {
                (result.id, result.run_id, result.name, _json(result.value),
                 result.artifact_id,
                 _json(result.locator) if result.locator is not None else None,
                 _json(result.metadata),
                 _json(result.metric_definition) if getattr(result, "metric_definition", None) else None)
                for result in manifest.results
            },
            "evidence": {
                (evidence.id, evidence.claim, evidence.source, _json(evidence.metadata))
                for evidence in manifest.evidence
            },
            "relationships": expected_relationships,
            "evidence_refs": expected_refs,
        }
        queries = {
            "project": "select id, name, description, tags, metadata from project",
            "runs": "select id, name, started_at, params, conditions, metadata from runs",
            "artifacts": "select id, path, sha256, size_bytes, kind, run_id, volatile, artifact_type, digest_format, dataset_id, metadata from artifacts",
            "results": "select id, run_id, name, value, artifact_id, locator, metadata, metric_definition from results",
            "evidence": "select id, claim, source, metadata from evidence",
            "relationships": "select source, target, type from relationships",
            "evidence_refs": "select evidence_id, relation, target from evidence_refs",
        }
        for table, expected_table_rows in expected_rows.items():
            try:
                actual_rows = {
                    tuple(row) for row in connection.execute(queries[table])
                }
            except (sqlite3.Error, OSError):
                mismatches.append({"table": table, "reason": "table-missing"})
                continue
            if actual_rows != expected_table_rows:
                mismatches.append({
                    "table": table,
                    "missing": sorted(expected_table_rows - actual_rows),
                    "extra": sorted(actual_rows - expected_table_rows),
                })
    except (sqlite3.Error, OSError):
        return _unreadable_check()
    finally:
        try:
            connection.close()
        except sqlite3.Error:
            pass
    return {
        "format": "runevidence-db-check-v1",
        "ok": not mismatches,
        "manifest_sha256": digest,
        "database_sha256": database_digest,
        "mismatches": mismatches,
        "exit_code": 0 if not mismatches else 1,
    }


def query_sqlite(database: Path, sql: str, *, limit: int = 1000) -> dict[str, Any]:
    """Run one read-only query against a derived cache."""
    statement = sql.strip()
    first = statement.split(None, 1)[0].upper() if statement else ""
    if first not in ("SELECT", "WITH"):
        return {"format": "runevidence-db-query-v1", "ok": False,
                "error": "only SELECT/WITH queries are allowed", "exit_code": 2}
    database = Path(database)
    if not database.is_file():
        return {"format": "runevidence-db-query-v1", "ok": False,
                "error": "database-not-found", "exit_code": 2}
    try:
        connection = sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True)
        try:
            cursor = connection.execute(statement)
            columns = [item[0] for item in cursor.description or ()]
            rows = cursor.fetchmany(limit + 1)
        finally:
            try:
                connection.close()
            except sqlite3.Error:
                pass
    except (sqlite3.Error, OSError, UnicodeError):
        return {"format": "runevidence-db-query-v1", "ok": False,
                "error": "database-unreadable", "exit_code": 2}
    truncated = len(rows) > limit
    return {
        "format": "runevidence-db-query-v1",
        "ok": True,
        "columns": columns,
        "rows": [list(row) for row in rows[:limit]],
        "truncated": truncated,
        "exit_code": 0,
    }
