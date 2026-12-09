#!/usr/bin/env python3
"""Prove the durability fixture bites, by mutation, on every run.

The class 10 fix made the refresh fixture load-bearing, but its proof used to be
mutations run by hand. This harness runs the focused test unmutated, then each
of nine single textual mutations, and requires every one to fail for the reason
the fixture pins: exit code 1 and a failure line that is exactly
``tests/test_docs_contract.py:<expected line>: AssertionError``, where the line
is where that mutation's expected assertion sits in the mutated text. Anything
else is a harness failure, reported as ``bites for the wrong reason`` with exit
2, so a syntax error, a ``NameError``, or an unrelated assertion cannot pass as
a bite. A surviving mutation prints ``PASSES`` and turns the job red.

Bytecode writing is disabled and the bytecode cache is redirected to a fresh
temporary directory for every run, so a same-size source mutation cannot be
masked by a stale timestamp ``.pyc``. That directory is removed at the end, and
a run first removes every ``durability-pycache-*`` directory an earlier run left
in the system temp directory after a ``SIGKILL`` skipped its cleanup, reporting
each removal. Only that prefix is touched, and a removal failure warns without
stopping the run. Each file is restored byte for byte after its run, a
``SIGTERM`` handler restores the active file and exits 2 if the harness is
interrupted mid-mutation, and a missing anchor also fails the job.

A ``SIGKILL`` cannot be caught, so it cannot run that restore. Before each
mutation the harness writes a recovery record beside the lock in the checkout's
Git directory, named ``durability-run.json``, holding the root, the relative
path, and the original and mutated bytes, base64-encoded. The record is written
atomically: a temporary sibling, fsync, ``os.replace``, then fsync the parent
directory. It is removed on every path that can remove it: a bite, a survivor, a
wrong-reason failure, and the ``SIGTERM`` handler. A run checks for the record
before the cache sweep and the baseline. Because the record and the lock sit
beside each other in the Git directory, a run with a different ``TMPDIR`` still
sees a crash another run in the same checkout left. A record written by an
earlier revision to the old ``<tempdir>/durability-recovery-<digest>.json``
location is not found here, so that crash needs its original temp directory:
rerun the earlier revision with ``TMPDIR`` set to it. The record is untrusted
input, so each entry must name a relative path to a regular file owned by this
user with a single link, and must resolve inside this checkout, or the run
refuses the record and leaves the file and the record untouched. A record must
carry at least one entry: an empty ``files`` list is refused, not treated as a
completed recovery, and a ``files`` value that is not a list at all is refused
by that check instead of iterating to nothing. An empty mapping would otherwise
skip the loop, remove the record and return as if the restore had happened,
leaving the target mutated with no record left to say so.

A ``SIGKILL`` inside that write, before its ``os.replace``, leaves a
``durability-run.json.<random>`` sibling from ``tempfile.mkstemp`` in the Git
directory, and nothing sweeps it. The mutation is not applied in that window,
because the record is written before the target is touched, so the next run has
nothing to restore from that attempt and removes the record itself if one is
present. The leftover sibling needs a manual cleanup.

One run per checkout is enforced by the kernel. Before the startup recovery the
harness opens ``<gitdir>/durability-run.lock``, without following a symlink and
without blocking, refuses anything that is not a regular file, and takes an
exclusive ``flock`` without waiting. A second run in the same checkout is
refused with a ``FAIL:`` line naming the lock and exit 2. Any other open or
``flock`` failure, ``ENOLCK`` and ``EOPNOTSUPP`` included, also refuses the run
with exit 2, because a platform that cannot take the lock cannot prove an
exclusive run and must not proceed unlocked. A run after a ``SIGKILL`` just
finds the lock free, because the kernel releases it when the holding process
dies, so there is nothing to reclaim and no stale-pid rule to get wrong. The
file is closed rather than removed, and the descriptor is never inherited by a
child, so the lock covers every step from the startup recovery to the cache
cleanup. A FIFO or a symlink at the lock path is refused by name instead of
being read or followed, so it cannot hang the run. The lock is advisory: a
process that does not take it, and anything that unlinks or replaces the lock
inode, is outside the guarantee. It is per checkout: a run in another checkout
is not refused, and the cache sweep still removes every
``durability-pycache-*`` directory in the temp directory, so that warning
stands.

The mutation is staged as well. The complete mutated bytes land in a sibling
named ``.<target>.<pid>-<serial>.durability-stage.tmp`` and are renamed onto
the target with ``os.replace``, so a kill leaves either the complete original
or the complete mutation in the target, never a prefix of the mutation in it. A
kill during the staged write can leave that sibling behind, so a startup sweep
removes only that exact name shape in the parents of the two mutation targets,
reporting each removal and warning without stopping on a removal failure. Each
parent is listed once and swept with the shapes of the targets it holds only, so
a bystander in one target's parent that happens to match the other target's
shape survives, because only a target's own sibling can be this harness's
leftover. Any other name survives. The restores use the same staged write. That
write reads the target's mode before staging and applies it to the sibling
before the rename, so the replace keeps the permission bits, the execute bit
included, and a ``0600`` target stays ``0600``. One node pins that mode through
a mutation write; its restore assertion is only a behaviour check, because both
writes share the one stage chmod and a ``_recover`` reverted to a direct write
would keep the mode too. The two interrupt nodes, one on each restore site, carry the
pin that a restore stages its own write.

The writer refuses a target it must not rewrite. Before staging, it applies the
rule ``_recover`` already applies to a recorded path: the target must be a
regular file, owned by this user, with a single link. A symlinked target used
to be followed by the old direct write and is now refused with a ``FAIL:`` line
naming the path and exit 2 before anything is written, and a hardlinked target
is refused the same way instead of having the pair broken, so a target that is
already linked when the check runs is refused instead of silently having its
link swapped for a regular file, and a foreign-owned or multiply linked target
is never rewritten. The record is written before the mutation, so a refused
write removes it again: the target was never touched, and the next run has
nothing to restore and nothing to refuse a second time.

Every read that interprets a target as text shares one guarded reader. It
checks the target's type first, so a target that is neither a regular file nor
a symlink, a FIFO for example, is refused by name instead of blocking the read,
and it refuses a target that does not decode as UTF-8 by name instead of
letting the decode escape as a traceback. A symlink is followed, and its
referent must be a regular file as well, so a link to a FIFO or a dangling link
is refused by name instead of blocking on the referent read. The mutation
sources, the pre-flight resolution of the assertion file and the post-write
drift read of it all go through it, so the assertion file is guarded exactly as
the sources are, and the writer's own post-write comparisons do too. Those
writer comparisons are defence in depth and no node pins them: no fixture
plants a FIFO or invalid UTF-8 between the write and the comparison, so only
the sources and the two assertion-file reads are pinned. A symlink to a
regular file passes those checks and keeps the writer guard's later refusal,
which runs before anything is staged. The recovery path alone keeps
raw byte reads, because a truncated write can cut a multi-byte character and
that prefix must still be recognised and restored rather than refused for not
decoding.

Three limits follow. The sweep does not probe the pid in the name, so only the
run lock keeps a second run in the same checkout from removing a sibling a live
run is about to rename in: the lock refuses that run before the sweep, so the
gap is unreachable while the lock holds. The target check and the rename are
separate steps, so the linked-target guarantee is narrowed rather than absolute:
a target swapped to a symlink, or linked again, after the check and before the
``os.replace`` still has its link swapped or its pair broken, because only the
state the check read is refused. The drift check compares line numbers only,
so an edit between pre-flight and the bite that leaves the expected assertion
on the same line is not refused.

If the file holds the mutated bytes, the run restores the original, reports
``recovered <path> from an interrupted mutation``, and removes the record. If it
holds a proper prefix of the mutated bytes and not the original, the run treats
it as a truncated mutation, restores the original, reports ``recovered <path>
from a partial interrupted write``, and removes the record. Since the mutation
and the restores are staged, this harness's own write leaves the original or the
complete mutation, so that prefix branch is reachable only through a record an
earlier revision's direct write left, an outside truncation, or a future
non-atomic writer; it stays as defence in depth. If it already holds the
original, the run just removes the record. If it holds none of the original, the
complete mutation and a prefix of the mutation, the file was edited after the
kill, so the run warns that the file changed, exits 2, and leaves the file and
the record untouched rather than overwrite a person's edit. That guarantee is
the narrowed one: an edit that is not a prefix of the mutated bytes is never
overwritten, while a truncated edit that is a proper prefix of them, including
the empty file, is restored like the harness's own partial write. The direction
is the mutation's own: a proper prefix of the original bytes alone is not a
prefix of the mutation, so it is refused as an edit. The fixture's mutated bytes
diverge from the original in their first byte, so a predicate that asked whether
the original starts with the current bytes cannot pass that case.
``DURABILITY_MUTATION_KILL_AFTER_WRITE`` is a test-only hook: when it is
set, the harness SIGKILLs itself right after replacing a mutation, which is how
the recovery path is proven.

Each of the nine mutations names the assertion it breaks, so a reported bite
says which branch broke as well as where. The resolved-parent subset catches
the lexical parent fsync, the set equality catches the lexical final directory
set, the symlink assertion catches the display target, the ordering assertion
catches the skipped repeat, one line per page catches the earlier-share
expectation, and the observed count catches the deferred directory fsync. No
two mutations share an assertion, so each reported line names one branch: the
durability fixture's extra ``docs/`` page, placed before the ``extra/`` page,
is the first page with a non-zero earlier share, so the zero expectation fails
on that page, while the lexical earlier side agrees on it and departs only on
the last page, where the symlinked earlier page's lexical ``notes/`` parent is
not ``extra/``. A run resolves every
mutation's expected line from the mutated text held in memory before the loop,
before the loop writes any target and before the baseline, and refuses two
mutations that resolve to one expected line, because one assertion cannot prove
two separate bites: it names both labels and the line, then exits 2, so the
collision is refused before any mutation runs and no earlier result can hide it.
The run also refuses two mutations that name the same expected assertion text,
even when their texts would put it on different lines, because a reordered
table can give one assertion to two rows and the line check alone would pass
it: it names both labels and the shared text, then exits 2 before the baseline
or any write. That resolved line is authoritative for the bite: after the
mutated text is written, the harness recomputes the line from the written file
through the same guarded reader and refuses with a ``FAIL:`` and exit 2 when it
differs from the pre-flight value, before the mutated test is run, so a test
file edited between the pre-flight check and the bite cannot move the line the
bite is judged against. A refusal at the drift read leaves the run in the same
state as any other post-write failure: the harness writes the original bytes
back, leaving no stage sibling, and then attempts to remove the record. When
that restore write succeeds, the removal is attempted: a failed unlink warns
and can leave the record in place for a person to inspect, and a failed sync
of the record's directory prints the same warning after the record is already
gone. When the restore write itself fails, the removal is skipped and the
record stays for the next run's recovery, and the restore failure line
replaces the drift message.
The pre-flight read is not part of a mutation: it refuses before this run starts
a new mutation or creates a new record, so there is nothing new to restore and
nothing new to remove, though the startup recovery that runs first may already
have restored a previous mutation.
The test's own fixture cases pin the staging error branches.
"""

from __future__ import annotations

import argparse
import base64
import itertools
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TEST = Path("tests") / "test_docs_contract.py"
SOURCE = Path("scripts") / "refresh_counts.py"
FOCUSED_TEST = (
    "tests/test_docs_contract.py::"
    "test_a_successful_refresh_fsyncs_each_staged_file_and_its_parent"
)
TIMEOUT = 180
CACHE_PREFIX = "durability-pycache-"
LOCK_NAME = "durability-run.lock"
RECORD_NAME = "durability-run.json"
STAGE_SUFFIX = ".durability-stage.tmp"
KILL_AFTER_WRITE = "DURABILITY_MUTATION_KILL_AFTER_WRITE"
ASSERTION = re.compile(
    r"^tests/test_docs_contract\.py:(\d+): AssertionError$", re.MULTILINE
)
FSYNC = "_fsync_directory(real.parent)\n"
BEFORE = """\
expected_before = sum(
    1
    for earlier in module.COUNT_PAGES[:index]
    if (tmp_path / earlier).resolve().parent == page.parent
)
"""

# (label, file, base indentation, old text, new text, expected assertion);
# one replacement per run.
MUTATIONS = (
    (
        "test: final directory set uses the lexical parent", TEST, 8,
        """\
        assert {path.resolve() for path in directory_fsynced} == {
            (tmp_path / relative).resolve().parent for relative in module.COUNT_PAGES
        }
        """,
        """\
        assert {path.resolve() for path in directory_fsynced} == {
            (tmp_path / relative.parent).resolve() for relative in module.COUNT_PAGES
        }
        """,
        "assert {path.resolve() for path in directory_fsynced} == {",
    ),
    (
        "test: earlier side uses the lexical parent", TEST, 16,
        "if (tmp_path / earlier).resolve().parent == page.parent",
        "if (tmp_path / earlier).parent.resolve() == page.parent",
        "assert expected_counts[3] == 1",
    ),
    (
        "test: expected_before is the page index", TEST, 12, BEFORE,
        "expected_before = index",
        "assert expected_counts[1] == 0",
    ),
    (
        "test: expected_before is zero", TEST, 12, BEFORE,
        "expected_before = 0",
        "assert expected_counts[2] == 1",
    ),
    (
        "test: expected_before is one",
        TEST,
        12,
        BEFORE,
        "expected_before = 1",
        "assert expected_counts[0] == 0",
    ),
    (
        "source: directory fsyncs run after the last replace", SOURCE, 8,
        """\
            # A rename is durable only once the parent directory is fsynced.
            _fsync_directory(real.parent)
            print(
                f"wrote {target}: {counts.collected:,} collected, "
                f"{counts.selected:,} selected, {counts.deselected:,} deselected, "
                f"{counts.full_set:,} full-set nodes, {counts.guarded:,} rows behind the guard"
            )
        return 0
        """,
        """\
            print(
                f"wrote {target}: {counts.collected:,} collected, "
                f"{counts.selected:,} selected, {counts.deselected:,} deselected, "
                f"{counts.full_set:,} full-set nodes, {counts.guarded:,} rows behind the guard"
            )
        for _, real, _ in staged:
            _fsync_directory(real.parent)
        return 0
        """,
        "assert before_counts == [0, 0, 1, 1]",
    ),
    (
        "source: a repeated directory fsync is skipped", SOURCE, 12,
        FSYNC,
        """\
        seen = {entry[0].parent for entry in replaced[:-1]}
        if real.parent not in seen:
            _fsync_directory(real.parent)
        """,
        "assert any(position > replace_at for position in directory_positions)",
    ),
    (
        "source: the display target replaces the resolved path", SOURCE, 16,
        "real = target.resolve()", "real = target",
        "assert link.is_symlink()",
    ),
    (
        "source: the lexical parent is fsynced instead", SOURCE, 12, FSYNC,
        "_fsync_directory(target.parent)",
        "assert {path.resolve() for path in directory_fsynced} <= {",
    ),
)


_ACTIVE_PATH: Path | None = None
_ACTIVE_ORIGINAL: bytes | None = None
_ACTIVE_RECORD: Path | None = None


class HarnessError(RuntimeError):
    """A mutation anchor is missing, or the file could not be restored."""


def _git_dir() -> Path:
    """Return this checkout's own Git directory, or the root without one.

    ``.git`` is a directory in an ordinary checkout and a file holding
    ``gitdir: <path>`` in a linked worktree, where the real directory is that
    worktree's own entry under the main repository. The run lock and the recovery
    record live there, so every run in one checkout opens the same two paths
    whatever its ``TMPDIR`` is, and a linked worktree does not share the lock of
    the checkout it came from.

    A tree with no ``.git`` at all, such as a copied fixture, locks at the
    checkout root instead: that keeps the paths derived from ``REPO_ROOT`` and
    never from the temp directory, so two runs over one copied tree still meet.
    A ``.git`` that is neither a directory nor a regular ``gitdir:`` file is
    refused rather than guessed at.
    """
    marker = REPO_ROOT / ".git"
    try:
        status = marker.lstat()
    except FileNotFoundError:
        return REPO_ROOT
    except OSError as error:
        raise HarnessError(
            f"cannot inspect this checkout's Git directory at {marker}: {error}; "
            "the run lock and the recovery record live there"
        ) from error
    if stat.S_ISLNK(status.st_mode):
        try:
            status = marker.stat()
        except OSError as error:
            raise HarnessError(
                f"the .git link at {marker} cannot be resolved: {error}; "
                "inspect it by hand"
            ) from error
    if stat.S_ISDIR(status.st_mode):
        return marker
    if not stat.S_ISREG(status.st_mode):
        raise HarnessError(
            f"the .git at {marker} is neither a directory nor a regular "
            "gitdir file; inspect it by hand"
        )
    try:
        raw = marker.read_bytes()
    except OSError as error:
        raise HarnessError(
            f"cannot read the .git file at {marker}: {error}; inspect it by hand"
        ) from error
    # Git's prefix is exactly ``gitdir: `` including its one space, and the path
    # is every byte after it with only terminal CR and LF characters removed, so
    # a path that begins with a space keeps it and a path with an interior
    # newline stays whole. Splitting on a newline would truncate such a path and
    # lock a directory Git never names. An empty marker is refused rather than
    # read as the checkout root, which would lock somewhere no other run looks.
    prefix = b"gitdir: "
    if not raw.startswith(prefix):
        raise HarnessError(
            f"the .git file at {marker} does not begin with 'gitdir: '; "
            "inspect it by hand"
        )
    payload = raw[len(prefix):].rstrip(b"\r\n")
    if not payload:
        raise HarnessError(
            f"the .git file at {marker} names an empty Git directory; "
            "inspect it by hand"
        )
    target = Path(os.fsdecode(payload))
    if not target.is_absolute():
        target = REPO_ROOT / target
    return target


def _lock_path() -> Path:
    """Return the run-lock path, beside the record in the Git directory."""
    return _git_dir() / LOCK_NAME


def _record_path() -> Path:
    """Return the recovery record path, beside the lock in the Git directory."""
    return _git_dir() / RECORD_NAME


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _acquire_lock(lock_path: Path) -> int:
    """Take this checkout's kernel run lock, or refuse without waiting.

    The file is opened without following a symlink and without blocking, and
    ``fstat`` must find a regular file, so a FIFO, a symlink or a directory at
    the path is refused by name instead of being read or followed: nothing here
    opens a stream, so a FIFO cannot hang the run. ``flock`` then takes the
    exclusive lock without waiting, and ``EWOULDBLOCK`` means another run in this
    checkout holds it, which the caller turns into a ``FAIL:`` line and exit 2.

    The descriptor is returned and stays owned by this process; ``flock`` is
    released by closing it, so the file itself is never removed and a run after
    a ``SIGKILL`` finds the lock free without any stale-pid rule. The import is
    local because ``fcntl`` does not exist on Windows, where this harness refuses
    to run.
    """
    import fcntl

    try:
        descriptor = os.open(
            lock_path,
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o600,
        )
    except OSError as error:
        raise HarnessError(
            f"the run lock {lock_path} cannot be opened: {error}; a run without "
            "an exclusive lock could collide with another, so this run is refused"
        ) from error
    try:
        status = os.fstat(descriptor)
    except OSError as error:
        os.close(descriptor)
        raise HarnessError(
            f"the run lock {lock_path} cannot be inspected: {error}; "
            "inspect it by hand"
        ) from error
    if not stat.S_ISREG(status.st_mode):
        os.close(descriptor)
        raise HarnessError(
            f"the run lock {lock_path} is not a regular file, so it is refused "
            "without being read; inspect it by hand"
        )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        os.close(descriptor)
        raise HarnessError(
            f"another durability run holds the run lock {lock_path}; wait for "
            "that run to finish, then rerun"
        ) from error
    except OSError as error:
        # ENOLCK, EOPNOTSUPP and every other failure means this platform cannot
        # prove an exclusive run, so it is refused rather than run unlocked.
        os.close(descriptor)
        raise HarnessError(
            f"the run lock {lock_path} cannot be locked: {error}; this platform "
            "cannot prove an exclusive run, so the run is refused rather than "
            "proceeding unlocked"
        ) from error
    # ``os.open`` already returns a descriptor Python does not inherit, and the
    # runner passes close_fds as well, so no pytest child can hold the lock open.
    # Nothing may run between the flock and this return that can fail, because a
    # descriptor acquired and then dropped would keep the lock until the process
    # exits; a step that must run here has to close it on failure.
    return descriptor


def _release_lock(descriptor: int) -> None:
    """Release the run lock by closing it, warning rather than raising.

    Closing the descriptor is the release, because the kernel drops the
    ``flock`` when the last descriptor for it closes, including when the process
    is killed. The lock file is deliberately left in place: a removed file would
    let the next run create a new one while another run still held the old one.
    The caller releases in a ``finally``, including on the ``SIGTERM`` handler's
    ``SystemExit``, so an interrupt mid-mutation leaves no record behind and the
    lock free.
    """
    try:
        os.close(descriptor)
    except OSError as error:
        print(f"warning: cannot close the run lock descriptor: {error}")


_STAGE_SERIAL = itertools.count()


def _stage_name(path: Path) -> str:
    """Return this process's stage sibling name for ``path``.

    The serial keeps two writes in one process apart, and the pid lets a later
    run tell its own siblings from another run's.
    """
    return f".{path.name}.{os.getpid()}-{next(_STAGE_SERIAL)}{STAGE_SUFFIX}"


def _require_mutation_target(path: Path) -> int:
    """Require ``path`` to be a write-safe target, and return its mode bits.

    The rule matches ``_recover``'s per-entry check. A target that is missing,
    not a regular file, owned by another user or written under more than one
    name is refused, because the staged replace would detach the link or leave
    somebody else's file rewritten. The message names the path and asks for a
    person to look at it.
    """
    try:
        status = path.lstat()
    except OSError as error:
        raise HarnessError(
            f"the mutation target {path} cannot be inspected: {error}; "
            "inspect it by hand"
        ) from error
    if (
        not stat.S_ISREG(status.st_mode)
        or status.st_uid != os.getuid()
        or status.st_nlink != 1
    ):
        raise HarnessError(
            f"the mutation target {path} is not a regular file owned by this "
            "user with a single link, so writing it would replace the link or "
            "another name; inspect it by hand"
        )
    return stat.S_IMODE(status.st_mode)


def _write_atomic(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` through a complete sibling and a rename.

    ``os.replace`` swaps the sibling in with one atomic step, so a kill before
    it leaves the target exactly as it was, and a kill after it leaves the
    complete new bytes. A kill during the sibling write leaves either the old
    target or a stage sibling that the next run's sweep removes. The sibling is
    removed on any error here, so a caught failure leaves nothing behind.

    The target is checked before anything is staged, the same way ``_recover``
    checks a recorded path: it must be a regular file owned by this user with a
    single link, or this raises instead of replacing the link with a regular
    file or breaking a hardlinked pair.

    The sibling inherits the target's permission bits before the rename, because
    the rename would otherwise swap in the mode the sibling was created with. A
    ``0600`` target stays ``0600``, and the execute, read and write bits all
    survive a mutation and a restore.
    """
    mode = _require_mutation_target(path)
    stage = path.with_name(_stage_name(path))
    try:
        stage.write_bytes(data)
        os.chmod(stage, mode)
        os.replace(stage, path)
    except BaseException:
        stage.unlink(missing_ok=True)
        raise


def _write_record(
    record_path: Path, relative: Path, original: bytes, mutated: bytes
) -> None:
    """Write the recovery record atomically, then fsync its directory.

    A kill during this write must not leave a half-written record, so the bytes
    land in a temporary sibling, are fsynced, and are renamed into place. The
    parent is fsynced after the rename so the record outlives a crash. A
    ``SIGKILL`` before the rename leaves that ``tempfile.mkstemp`` sibling,
    named ``durability-run.json.<random>``, beside the record in the Git
    directory, and nothing sweeps it. The mutation is not applied in that window, because
    the record is written before the target is touched, so the next run has
    nothing to restore from that attempt and removes the record itself if one is
    present. The sibling needs a manual cleanup.
    """
    payload = {
        "root": str(REPO_ROOT),
        "files": [
            {
                "path": relative.as_posix(),
                "original": base64.b64encode(original).decode("ascii"),
                "mutated": base64.b64encode(mutated).decode("ascii"),
            }
        ],
    }
    data = json.dumps(payload, sort_keys=True).encode("utf-8") + b"\n"
    descriptor, name = tempfile.mkstemp(
        prefix=f"{record_path.name}.", dir=record_path.parent
    )
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, record_path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    _fsync_directory(record_path.parent)


def _remove_record(record_path: Path) -> None:
    try:
        record_path.unlink()
    except FileNotFoundError:
        return
    _fsync_directory(record_path.parent)


def _recover(record_path: Path) -> bool:
    """Restore a mutation a ``SIGKILL`` left behind, before any other work.

    Return True when there is nothing left to do, and False when the file
    changed after the interrupted run. The complete mutation and a proper
    prefix of it are both restored. The prefix is normally a truncated write
    from an earlier revision's direct write, an outside truncation or a future
    non-atomic writer, because this harness's staged write leaves the original
    or the complete mutation; the branch stays as defence in depth. A file that
    is not the original and not a prefix of the mutation is never overwritten.
    The warning names it, and the record stays in place for a person to inspect.
    """
    try:
        status = record_path.lstat()
    except FileNotFoundError:
        return True
    except OSError as error:
        raise HarnessError(f"cannot inspect the recovery record {record_path}: {error}")
    if not stat.S_ISREG(status.st_mode) or status.st_uid != os.getuid():
        raise HarnessError(
            f"the recovery record {record_path} is not a regular file owned by "
            "this user; inspect it by hand"
        )
    try:
        raw = record_path.read_bytes()
    except OSError as error:
        raise HarnessError(f"cannot read the recovery record {record_path}: {error}")
    try:
        payload = json.loads(raw)
        root = payload["root"]
        files = payload["files"]
    except (KeyError, TypeError, ValueError) as error:
        raise HarnessError(
            f"the recovery record {record_path} is unreadable ({error}); "
            "inspect it by hand"
        )
    # The entries are parsed only from a real list, so a mapping, a string or a
    # number is refused here rather than iterating to nothing in the loop below.
    if not isinstance(files, list):
        raise HarnessError(
            f"the recovery record {record_path} is unreadable "
            f"(files is {type(files).__name__}, not a list of entries); "
            "inspect it by hand"
        )
    if not files:
        raise HarnessError(
            f"the recovery record {record_path} is unreadable (it contains no "
            "entries); inspect it by hand"
        )
    try:
        entries = [
            (
                Path(entry["path"]),
                base64.b64decode(entry["original"]),
                base64.b64decode(entry["mutated"]),
            )
            for entry in files
        ]
    except (KeyError, TypeError, ValueError) as error:
        raise HarnessError(
            f"the recovery record {record_path} is unreadable ({error}); "
            "inspect it by hand"
        )
    if root != str(REPO_ROOT):
        raise HarnessError(
            f"the recovery record {record_path} names {root}, not {REPO_ROOT}; "
            "inspect it by hand"
        )
    root_resolved = REPO_ROOT.resolve()
    pending = []
    for relative, original, mutated in entries:
        if relative.is_absolute():
            raise HarnessError(
                f"the recovery record {record_path} names {relative}, which is "
                "not a relative regular path under the repository; inspect it by hand"
            )
        path = REPO_ROOT / relative
        try:
            status = path.lstat()
        except (TypeError, ValueError) as error:
            raise HarnessError(
                f"the recovery record {record_path} names {relative!r}, which is "
                f"not a usable path ({error}); inspect it by hand"
            )
        except OSError as error:
            raise HarnessError(f"cannot inspect {relative} for recovery: {error}")
        if (
            not stat.S_ISREG(status.st_mode)
            or status.st_uid != os.getuid()
            or status.st_nlink != 1
        ):
            raise HarnessError(
                f"the recovery record {record_path} names {relative}, which is not "
                "a regular file owned by this user with a single link; inspect it "
                "by hand"
            )
        try:
            resolved = path.resolve()
        except (OSError, ValueError) as error:
            raise HarnessError(f"cannot resolve {relative} for recovery: {error}")
        if not resolved.is_relative_to(root_resolved):
            raise HarnessError(
                f"the recovery record {record_path} names {relative}, which "
                "resolves outside the repository; inspect it by hand"
            )
        try:
            current = path.read_bytes()
        except OSError as error:
            raise HarnessError(f"cannot read {relative} for recovery: {error}")
        if current == mutated:
            pending.append((path, relative, original, False))
        elif current != original and mutated.startswith(current):
            # The staged write cannot leave a prefix, so this shape comes from
            # an earlier revision's direct write, an outside truncation or a
            # future non-atomic writer. Restore it instead of blaming an edit.
            pending.append((path, relative, original, True))
        elif current != original:
            print(
                f"warning: {path} changed after the interrupted run, so it "
                "matches neither the original nor a complete mutation"
            )
            print(
                f"warning: restoring nothing and leaving the record {record_path} "
                "in place; undo the edit or reset the file from git, then rerun"
            )
            return False
    for path, relative, original, partial in pending:
        _write_atomic(path, original)
        if path.read_bytes() != original:
            raise HarnessError(
                f"could not restore {relative} from the recovery record"
            )
        if partial:
            print(f"recovered {relative} from a partial interrupted write")
        else:
            print(f"recovered {relative} from an interrupted mutation")
    _remove_record(record_path)
    return True


def _clear_active() -> None:
    global _ACTIVE_PATH, _ACTIVE_ORIGINAL, _ACTIVE_RECORD
    record, _ACTIVE_RECORD = _ACTIVE_RECORD, None
    _ACTIVE_PATH = None
    _ACTIVE_ORIGINAL = None
    if record is not None:
        try:
            _remove_record(record)
        except OSError as error:
            print(f"warning: cannot remove the recovery record {record}: {error}")


def _restore_active() -> Path | None:
    path, original = _ACTIVE_PATH, _ACTIVE_ORIGINAL
    if path is None or original is None:
        return None
    _write_atomic(path, original)
    _clear_active()
    return path


def _on_sigterm(signum: int, frame: object) -> None:
    path = _restore_active()
    if path is None:
        print("FAIL: terminated with no active mutation")
    else:
        print(f"FAIL: terminated during a mutation; restored {path} byte for byte")
    raise SystemExit(2)


def _block(text: str, indent: int) -> str:
    return textwrap.indent(textwrap.dedent(text).strip("\n"), " " * indent)


def _tail(result: subprocess.CompletedProcess[str]) -> str:
    output = result.stdout + result.stderr
    return "\n".join(output.strip().splitlines()[-15:])


def _sweep_cache_dirs() -> None:
    """Remove cache directories a killed earlier run left in the temp directory.

    Only directories whose name starts with ``CACHE_PREFIX`` are considered, so
    no other entry is touched. A removal failure is reported and skipped: a
    leftover directory must not stop this run.
    """
    directory = Path(tempfile.gettempdir())
    try:
        entries = sorted(directory.iterdir())
    except OSError as error:
        print(f"warning: cannot list {directory}: {error}")
        return
    for entry in entries:
        if not entry.name.startswith(CACHE_PREFIX):
            continue
        try:
            if not entry.is_dir() or entry.is_symlink():
                continue
            shutil.rmtree(entry)
        except OSError as error:
            print(f"warning: cannot remove stale cache directory {entry}: {error}")
        else:
            print(f"removed stale cache directory {entry}")


def _stage_name_pattern(path: Path) -> re.Pattern[str]:
    """Return the exact stage-sibling name shape for ``path``."""
    return re.compile(
        rf"^\.{re.escape(path.name)}\.[0-9]+-[0-9]+{re.escape(STAGE_SUFFIX)}$"
    )


def _sweep_stage_temporaries() -> None:
    """Remove stage siblings a killed earlier write left beside the targets.

    The sweep reads the parents of the two mutation targets, the test module
    and the counts source, and no other directory. Each of those parents is
    listed once, and only with the name shapes of the targets that parent
    holds, so a bystander in one target's parent whose name matches the other
    target's shape survives: only a target's own sibling can be a leftover
    write of this harness. A future third mutation target must be added to the
    target tuple this sweep reads, even if its parent is already visited,
    because the name shape comes from the target. A near miss or any foreign
    file survives too. A removal failure is reported and skipped: a leftover
    sibling must not stop this run. The pid in the name is not probed, because
    this sweep only runs while this checkout's run lock is held, and that lock
    has already refused any second run in the same checkout.
    """
    per_parent: dict[Path, list[re.Pattern[str]]] = {}
    for target in (REPO_ROOT / TEST, REPO_ROOT / SOURCE):
        per_parent.setdefault(target.parent, []).append(_stage_name_pattern(target))
    for parent, patterns in per_parent.items():
        try:
            entries = sorted(parent.iterdir())
        except OSError as error:
            print(f"warning: cannot list {parent}: {error}")
            continue
        for entry in entries:
            if not any(pattern.fullmatch(entry.name) for pattern in patterns):
                continue
            try:
                if not entry.is_file() or entry.is_symlink():
                    continue
                entry.unlink()
            except OSError as error:
                print(
                    f"warning: cannot remove stale stage temporary {entry}: {error}"
                )
            else:
                print(f"removed stale stage temporary {entry}")


def _kind_label(status: os.stat_result) -> str:
    """Return a short name for a target's file type, for a refusal message."""
    for predicate, name in (
        (stat.S_ISFIFO, "a FIFO"),
        (stat.S_ISDIR, "a directory"),
        (stat.S_ISCHR, "a character device"),
        (stat.S_ISBLK, "a block device"),
        (stat.S_ISSOCK, "a socket"),
    ):
        if predicate(status.st_mode):
            return name
    return "a special file"


def _read_target_text(
    path: Path,
    relative: Path,
    role: str = "mutation target",
    label: str | None = None,
) -> str:
    """Return a target's text, refusing a read that could block or not decode.

    Every read that interprets a target as text shares this one helper: the
    mutation sources, the pre-flight resolution of the assertion file, the
    post-write drift read of it, and the writer's own post-write comparisons.
    The path is ``lstat``ed before it is opened, so a target that is neither a
    regular file nor a symlink, such as a FIFO, is refused by name instead of
    blocking the read. A symlink is then followed with ``stat`` and its referent
    must be a regular file too, so a link to a FIFO or a dangling link is
    refused by name instead of blocking on the referent read. The bytes are then
    read once and decoded as UTF-8, and a target that does not decode is refused
    by name instead of escaping as a ``UnicodeDecodeError`` traceback. The
    decoded text encodes back to the same bytes, so a caller that needs the
    original bytes, such as the recovery record, gets them exactly. A symlink to
    a regular file passes both checks and keeps the writer guard's later
    refusal, which runs before anything is staged.

    The recovery path keeps its own raw byte reads. Its restore recognises a
    truncated prefix of the mutated bytes, and a cut through a multi-byte
    character is not valid UTF-8, so it must compare bytes rather than text.
    """
    prefix = f"{label}: " if label else ""
    try:
        status = path.lstat()
    except OSError as error:
        raise HarnessError(
            f"{prefix}the {role} {relative} cannot be inspected: {error}; "
            "inspect it by hand"
        ) from error
    if not stat.S_ISREG(status.st_mode) and not stat.S_ISLNK(status.st_mode):
        raise HarnessError(
            f"{prefix}the {role} {relative} is neither a regular file nor a "
            "symlink, so reading it could block or never end; inspect it by hand"
        )
    if stat.S_ISLNK(status.st_mode):
        try:
            referent = path.stat()
        except OSError as error:
            raise HarnessError(
                f"{prefix}the {role} {relative} cannot be resolved through its "
                f"link: {error}; inspect it by hand"
            ) from error
        if not stat.S_ISREG(referent.st_mode):
            raise HarnessError(
                f"{prefix}the {role} {relative} resolves to "
                f"{_kind_label(referent)} and is not a regular file; "
                "inspect it by hand"
            )
    original = path.read_bytes()
    try:
        return original.decode("utf-8")
    except UnicodeDecodeError as error:
        raise HarnessError(
            f"{prefix}the {role} {relative} is not valid UTF-8 ({error}); "
            "inspect it by hand"
        ) from error


def _line_in_text(text: str, snippet: str, name: str) -> int:
    """Return the one line in ``text`` whose stripped text is ``snippet``."""
    needle = snippet.strip()
    matches = [
        number
        for number, line in enumerate(text.splitlines(), 1)
        if line.strip() == needle
    ]
    if len(matches) != 1:
        raise HarnessError(
            f"expected assertion occurs {len(matches)} times in {name}, "
            "expected 1"
        )
    return matches[0]


def _expected_line(relative: Path, snippet: str) -> int:
    """Return the one line in ``relative`` whose stripped text is ``snippet``."""
    return _line_in_text(
        _read_target_text(REPO_ROOT / relative, relative, role="assertion file"),
        snippet,
        relative.name,
    )


def _mutated_bytes(mutation) -> tuple[bytes, bytes]:
    """Return one mutation's original bytes and the bytes it would write.

    The anchor is located and replaced the way the run replaces it, so a caller
    reads the same text a mutation would put on disk without writing anything.
    The target is read through ``_read_target_text``, so a FIFO is refused by
    name instead of blocking and a target that does not decode as UTF-8 is
    refused by name instead of escaping as a traceback. The decoded text
    encodes back to the same bytes, so the original the caller gets for the
    recovery record is exact.
    """
    label, relative, indent, old_text, new_text, _ = mutation
    path = REPO_ROOT / relative
    text = _read_target_text(path, relative, label=label)
    original = text.encode("utf-8")
    old, new = _block(old_text, indent), _block(new_text, indent)
    occurrences = text.count(old)
    if occurrences != 1:
        raise HarnessError(
            f"{label}: anchor occurs {occurrences} times in {relative}, expected 1"
        )
    updated = text.replace(old, new, 1)
    if updated == text:
        raise HarnessError(f"{label}: replacement did not change {relative}")
    return original, updated.encode("utf-8")


def _resolve_expected_lines(mutations) -> dict[int, str]:
    """Resolve every mutation's expected line before any target is written.

    Each mutation's file text is built in memory, so the line is read without
    writing a target, and the map is complete before the loop starts. The
    assertion file is read once here through the guarded reader, so a FIFO or a
    file that does not decode is refused with a ``FAIL:`` line and exit 2 before
    the baseline. Two mutations that resolve to one line are refused here, before
    the baseline and before any write, so no mutation runs before the collision
    is refused and no earlier result can hide it. Two mutations that name the
    same expected assertion text are refused the same way, even when the
    assertion would sit on different lines in their separate texts: one
    assertion cannot prove two separate bites, and a reordered table can put the
    same text on two different lines, which the line check alone would pass.
    """
    test_text = _read_target_text(REPO_ROOT / TEST, TEST, role="assertion file")
    resolved: dict[int, str] = {}
    named: dict[str, str] = {}
    for mutation in mutations:
        label, relative, _, _, _, expected = mutation
        _, written = _mutated_bytes(mutation)
        text = written.decode("utf-8") if relative == TEST else test_text
        line = _line_in_text(text, expected, TEST.name)
        earlier = resolved.get(line)
        if earlier is not None:
            raise HarnessError(
                f"{label} and {earlier} both resolve to the expected line "
                f"{TEST.as_posix()}:{line}; two mutations must not "
                "share one expected line"
            )
        shared = named.get(expected.strip())
        if shared is not None:
            raise HarnessError(
                f"{label} and {shared} both name the expected assertion "
                f"{expected.strip()!r}; two mutations must not share one "
                "expected assertion"
            )
        resolved[line] = label
        named[expected.strip()] = label
    return resolved


def _run(interpreter: str, pycache: Path) -> subprocess.CompletedProcess[str]:
    source = str(REPO_ROOT / "src")
    existing = os.environ.get("PYTHONPATH")
    environment = os.environ | {
        "PYTHONPATH": os.pathsep.join(filter(None, (source, existing))),
        # A timestamp ``.pyc`` from an earlier run must not stand in for the
        # mutated source, or a same-size mutation can survive or false-bite.
        # The fresh prefix means an existing cache is never read, and no write
        # escapes into it because bytecode writing is disabled too.
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": str(pycache),
    }
    return subprocess.run(
        [interpreter, "-m", "pytest", FOCUSED_TEST, "-q", "-p", "no:cacheprovider"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        env=environment,
        # The run lock is not inheritable and this closes every other descriptor
        # anyway, so no pytest child can hold the lock open.
        close_fds=True,
        check=False,
    )


def _mutate(
    mutation, interpreter: str, pycache: Path, expected_line: int
) -> tuple[subprocess.CompletedProcess[str], int]:
    label, relative, _, _, _, expected = mutation
    path = REPO_ROOT / relative
    original, written = _mutated_bytes(mutation)
    original_text, written_text = original.decode("utf-8"), written.decode("utf-8")
    global _ACTIVE_PATH, _ACTIVE_ORIGINAL, _ACTIVE_RECORD
    record_path = _record_path()
    _write_record(record_path, relative, original, written)
    _ACTIVE_RECORD = record_path
    try:
        _ACTIVE_PATH, _ACTIVE_ORIGINAL = path, original
        # Stage the complete mutation in a sibling and rename it in, so a kill
        # can only leave the original or the complete mutation in the target.
        try:
            _write_atomic(path, written)
        except BaseException:
            # A staged write is all or nothing, so a refusal or a failed stage
            # leaves the target untouched and the record with nothing to
            # restore. Remove it here, or the next run would restore nothing
            # and then refuse the same target again.
            _clear_active()
            raise
        if _read_target_text(path, relative, label=label) != written_text:
            raise HarnessError(f"{label}: {relative} did not take the mutation")
        # The pre-flight line is the authoritative expectation. Recompute it
        # from the mutated text now on disk and refuse a line that moved, so a
        # target edited between the pre-flight check and this write cannot make
        # the bite pass on a line the map never resolved.
        actual_line = _expected_line(TEST, expected)
        if actual_line != expected_line:
            raise HarnessError(
                f"{label}: the expected line drifted between preflight and the "
                f"bite ({TEST.as_posix()}:{expected_line} became "
                f"{TEST.as_posix()}:{actual_line}); refusing before the bite is "
                "judged"
            )
        if os.environ.get(KILL_AFTER_WRITE):
            # Test-only hook: a SIGKILL cannot run the restore below, so this
            # proves the next run recovers from the record. Crashes by design.
            os.kill(os.getpid(), signal.SIGKILL)
        # The bite is judged against the pre-flight line, not a line re-read
        # here, so the map stays authoritative even when the file moved.
        return _run(interpreter, pycache), expected_line
    finally:
        _write_atomic(path, original)
        _clear_active()
        if _read_target_text(path, relative, label=label) != original_text:
            raise HarnessError(f"{label}: could not restore {relative} byte for byte")


def _run_locked(pytest: str) -> int:
    """Sweep and mutate, with the lock held and the recovery already verified."""
    _sweep_cache_dirs()
    _sweep_stage_temporaries()
    try:
        # The pre-flight resolves every expected line before the loop, so a
        # collision is refused before any mutation runs and no earlier result
        # can hide it, and no colliding target is ever written.
        resolved = _resolve_expected_lines(MUTATIONS)
    except (HarnessError, OSError) as error:
        print(f"FAIL: {error}")
        return 2
    expected_lines = {label: line for line, label in resolved.items()}
    pycache = Path(tempfile.mkdtemp(prefix=CACHE_PREFIX))
    try:
        baseline = _run(pytest, pycache)
        if baseline.returncode != 0:
            print("FAIL: the unmutated durability test is not green")
            print(_tail(baseline))
            return 1
        print("baseline: green")
        try:
            for mutation in MUTATIONS:
                result, expected_line = _mutate(
                    mutation,
                    pytest,
                    pycache,
                    expected_lines[mutation[0]],
                )
                if result.returncode == 0:
                    print(f"{mutation[0]}: PASSES")
                    print(_tail(result))
                    return 1
                output = result.stdout + result.stderr
                lines = ASSERTION.findall(output)
                line = lines[-1] if lines else None
                if (
                    result.returncode != 1
                    or line is None
                    or int(line) != expected_line
                ):
                    print(f"{mutation[0]}: bites for the wrong reason")
                    print(_tail(result))
                    return 2
                print(f"{mutation[0]}: bites (tests/test_docs_contract.py:{line})")
        except (HarnessError, OSError, subprocess.SubprocessError) as error:
            print(f"FAIL: {error}")
            return 2
        print(f"PASS: baseline green and all {len(MUTATIONS)} mutations bite")
        return 0
    finally:
        shutil.rmtree(pycache, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pytest", default=sys.executable)
    arguments = parser.parse_args(argv)
    if os.name != "posix":
        print("FAIL: the durability mutation harness is POSIX-only")
        return 2
    try:
        descriptor = _acquire_lock(_lock_path())
    except (HarnessError, OSError) as error:
        print(f"FAIL: {error}")
        return 2
    try:
        try:
            if not _recover(_record_path()):
                return 2
        except (HarnessError, OSError) as error:
            print(f"FAIL: {error}")
            return 2
        # The handler is installed only after a verified recovery: a signal
        # during the recovery keeps the default disposition, so the process dies
        # and the record stays for the next run. Installing it earlier could
        # interrupt the restore and leave a half-recovered record.
        signal.signal(signal.SIGTERM, _on_sigterm)
        return _run_locked(arguments.pytest)
    finally:
        # The ``SIGTERM`` handler raises ``SystemExit``, so closing the lock also
        # runs when the harness is interrupted mid-mutation.
        _release_lock(descriptor)


if __name__ == "__main__":
    raise SystemExit(main())
