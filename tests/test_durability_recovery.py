"""Fixtures for the durability harness's SIGKILL recovery record.

The harness writes a record before every mutation, and a later run uses it to
restore the file a kill left mutated, to restore a proper prefix of the mutation
when a pre-change direct-write leg, an outside truncation or a future
non-atomic writer left one, to clear the record when the file already holds the
original, and to refuse when a person edited the file in between. Those branches
used to have no merged fixture, so deleting any one of them left every check
green. The nodes also pin the startup caller that turns a refusal into exit 2
before the baseline, the ordinary path where no record exists at all, checked
against a read-only target and a read-only bystander: ``0o444`` blocks a direct
in-place rewrite at the OS, and a staged replacement, a new file in the root or
a write to stderr fails the inode, root-listing or stderr check, four malformed
records that are refused and left in place, a record that carries no entries
refused rather than read as a completed recovery, its ``files`` value rejected
when it is not a list at all with its type named in the message, the same
refusal reaching exit 2 through ``main`` before the baseline, an unmapped
``OSError`` after a restore reaching exit 2 with its failure line, the
expected-line resolver refusing a colliding table before any target is written,
the same collision stopping ``main`` before the baseline, the resolver refusing
two rows that name one expected assertion on different lines, the same duplicate
text stopping ``main`` before the baseline while the real table still resolves,
the pre-flight line staying authoritative when the baseline edits the
expectation file, a FIFO
target refused by the type check instead of a blocking read, a symlink to a FIFO
refused as the assertion file or as a mutation source at the referent check
before the baseline, a non-UTF8 target
refused by name instead of a traceback, a FIFO assertion file refused by the
same guarded reader before the baseline, an invalid-UTF8 assertion file refused
at the drift read with the mutated target restored, a real one-entry
record still restoring, the record's own trust checks, that the record lands on
disk before the mutation does, the run installing its termination handler, the
mutation arming the active path and original bytes that handler restores, the
staged write that keeps a kill from leaving a prefix in the target, a partial
prefix of the mutation restored while a prefix of the original alone is refused
as a changed file, the mode node whose write assertion pins the stage chmod
while its restore assertion is only a behaviour check, both restore sites
staging their own write under the two interrupt nodes, the startup sweep of
stage siblings, each parent swept only with its own target's name shape so a
cross-pattern bystander survives, a symlinked stage sibling and a symlinked
cache directory both left alone by their sweeps, the exclusive stage create
refusing a symlink planted at the exact stage name with exit 2 while the
outside file, the link and the target stay untouched, the same refusal for a
hardlink planted after the sweep with both names still one untouched inode, a
refused create leaving the target's inode, mtime and bytes exactly as they were
because the restore is skipped when the mutation write never returned, an
interrupt delivered right after the rename restoring the target byte for byte
with no record or stage left because the restore is the default rather than a
flag set after the write, a close error at the staged write unlinking the stage
after exactly one close attempt with the target and its inode untouched, an
interrupt delivered on the close itself leaving the stage descriptor closed,
the stage gone and the target restored because the cleanup probes the number
with ``fstat`` rather than trusting a flag set before the call, a fill error
beside a parent that is made read-only after the create leaving the stage
descriptor closed even though the removal is refused, with the target unchanged
and the sibling left for the sweep, a refused restore inside the SIGTERM
handler warning that it was refused and exiting 2 with the record kept while
the mutation site's own refused restore leaves it for the next run, which
recovers the mutation, an ordinary staged run completing with the target's mode
preserved, the writer refusing a symlinked or hardlinked target with exit 2
before it stages anything, and the record's own uid check,
the recovery entry's uid check and the writer's own uid check, each reached by
patching ``os.getuid`` on the loaded module, so a deletion at any of those seams
fails a node instead of surviving.

Eight nodes pin the run lock. Two real runs in one checkout, started together
under different ``TMPDIR`` values, must leave exactly one run and one refusal
naming the lock path, so the lock cannot depend on the temp directory. A FIFO at
the lock path must be refused by type without hanging. A real child holding the
flock must refuse this run with exit 2 naming the path, before any record or
cache directory is written. A child that SIGKILLs itself mid-mutation must leave
the record and a free lock, and the next run must take the lock with no reclaim
message, restore the target and finish. A real ``SIGTERM`` mid-mutation must
leave no record and a free lock, with the lock file still in place. A second
descriptor's failed ``flock`` must show the lock held at the recovery and again
at the baseline, in that order, and free before and after the run. The lock and
the record must follow a ``.git`` directory, a linked worktree's ``gitdir:``
file, a bare fixture root, and a separate Git directory whose name holds a
newline, with its space runs kept. A descriptor taken for a run must not be
inheritable, and a failure while it is inspected must close it, so the refusal
names the lock and no descriptor is leaked.

The harness has three ``status.st_uid != os.getuid()`` terms: the write path's
target check in ``_require_mutation_target``, the recovery record's own check
and the per-entry check inside recovery. It reads ``os.getuid()`` when each
check runs, so a node can patch it on the loaded module and present a target, a
record or a tree another user owns. The record node patches it for the whole
call, so both the record and the target look foreign; deleting the record term
leaves the per-entry term to refuse the same call. The entry node lets the
record pass its own check and then makes the tree look foreign; deleting the
entry term leaves the writer's target term to refuse the restore. Each of those
nodes therefore pins its guard's distinct refusal message, and the target and
the record stay untouched in every one of those runs. The write node patches it
for a direct ``_write_atomic`` call and pins the writer's own message, with the
target bytes unchanged and no stage sibling or record left behind; deleting the
write term lets the staged write replace the target, so that node fails. The
record itself is never checked for a single link; the mutation target and every
recorded entry are, and the linked-target and refused-entry nodes pin those link
terms.

Seven limits remain. First, the handler node reads ``signal.getsignal`` after
``main`` returns, so no node shows that the install precedes the first
``_recover`` call or the baseline, only that it happened before ``main``
returned. Second, the active node stubs ``_run``, so no node shows that
``_mutate`` arms ``_ACTIVE_PATH`` and ``_ACTIVE_ORIGINAL`` before
``_write_atomic`` rather than after it: moving the arm after the staged write
leaves a window where a ``SIGTERM`` finds no active mutation, and every node
stays green. Third, the no-record node's read-only barrier falls away for a run
as root, and a same-inode, same-byte rewrite is not always visible: the inode
check catches a replacement, the mode check catches a rewrite that had to lift
the read-only mode and left it widened, and the mtime check catches it only
where the filesystem moves the timestamp, which two writes inside one clock
tick do not. The clear-only node pins the inode and mtime of its own target
around the call, so a same-byte staged replacement of a target that already
holds the original fails there even though the bytes and the mode are
unchanged. Fourth, the record and entry nodes pin the distinct message of their
own guard, not that the term alone refuses: because the patch stays active for
the whole call, deleting either term still leaves the next ``st_uid`` guard to
refuse the same run, so only the message changes. Only the write node has no
next guard behind it, so deleting its term changes the outcome and fails that
node. Fifth, the drift node compares the recomputed line with the pre-flight
line, so an edit that leaves the expected assertion on the same line is not
refused by it. Sixth, the SIGTERM node plants a link at the restore stage, so the
handler's refusal line and the mutation site's ``finally`` refusal line, both
with the record kept, are pinned; the recovery path's own refused-restore line,
which wraps the same writer error, is still pinned by no node, and the two
stage-name nodes pin the mutation-site refusal, which never restored.
Seventh, the lock is advisory: a run that does not take it, and
anything that unlinks or replaces the lock inode, is outside its guarantee. The
recovery record now sits beside the lock, so a record an earlier revision wrote
to the old system temp location is not found and needs that original temp
directory.

This module loads the harness by path, the way the docs-contract check loads the
counts tool, and points its ``REPO_ROOT`` and temp directory at each test's
``tmp_path``, so the real tree and the real system temp are never touched. It
is POSIX only because the record keeps the single-link regular-file entry rule
and the last nodes deliver a real ``SIGTERM`` and ``SIGKILL`` to a child, which
Windows cannot do; the reference collection is POSIX and the qualification
record states that.
"""

from __future__ import annotations

import base64
import errno
import importlib.util
import itertools
import json
import os
import signal
import stat
import subprocess
import sys
import textwrap
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DURABILITY = ROOT / "scripts" / "check_durability_mutations.py"

POSIX_ONLY = pytest.mark.skipif(
    os.name != "posix", reason="the durability harness is POSIX only"
)

ORIGINAL = b"alpha\nbeta\n"
# The mutation diverges in its first byte, so no proper prefix of the original
# is also a prefix of the mutation, and the partial-write branch's direction is
# pinned: a prefix of the original alone must be refused as an edit.
MUTATED = b"ALPHA\ngamma\n"
EDITED = b"alpha\ndelta\n"
UNTOUCHED = b"bytes the record must not touch\n"
CONTAINMENT_CASES = ("parent-escape", "absolute", "symlink", "hardlink", "fifo", "null-byte")


def _load_harness():
    """Load the harness by path, registering it so its module state resolves."""
    spec = importlib.util.spec_from_file_location(
        "durability_recovery", DURABILITY
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["durability_recovery"] = module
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
    # The kill hook is in-tree and a developer may have it exported to probe
    # recovery by hand. The startup node reaches ``_mutate``, so an inherited
    # hook would SIGKILL this whole pytest process; the nodes that need a kill
    # deliver one explicitly instead.
    monkeypatch.delenv("DURABILITY_MUTATION_KILL_AFTER_WRITE", raising=False)
    return root, scratch


def _plant_record(module, relative, original=ORIGINAL, mutated=MUTATED):
    """Write a recovery record for one relative path and return its location."""
    record = module._record_path()
    module._write_record(record, Path(relative), original, mutated)
    return record


def _interrupt_a_restore_stage(module, monkeypatch):
    """Make a staged write of the original bytes die half way through.

    ``_write_atomic`` fills a stage sibling through its descriptor and renames
    it in, so the target is untouched when the fill dies. Only a stage fill is
    interrupted: a restore site reverted to writing the target directly never
    reaches this seam, so the node built on this helper fails when that site
    stops staging. Return the names of the siblings the interrupt filled.
    """
    real_fill = module._fill_stage
    observed = []

    def interrupted_fill(stage, descriptor, data):
        if data == ORIGINAL:
            observed.append(Path(stage).name)
            os.write(descriptor, data[: len(data) // 2])
            raise KeyboardInterrupt("simulated kill during the restore")
        return real_fill(stage, descriptor, data)

    monkeypatch.setattr(module, "_fill_stage", interrupted_fill)
    return observed


# The record payload.


@POSIX_ONLY
def test_record_holds_the_root_path_and_both_byte_strings(tmp_path, monkeypatch):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "pkg" / "thing.py"
    target.parent.mkdir()
    target.write_bytes(MUTATED)

    record = module._record_path()
    module._write_record(record, Path("pkg/thing.py"), ORIGINAL, MUTATED)

    payload = json.loads(record.read_text(encoding="utf-8"))
    assert payload["root"] == str(root)
    assert len(payload["files"]) == 1
    entry = payload["files"][0]
    assert entry["path"] == "pkg/thing.py"
    assert base64.b64decode(entry["original"]) == ORIGINAL
    assert base64.b64decode(entry["mutated"]) == MUTATED
    assert record.is_file()
    assert list(scratch.iterdir()) == []


# The ordinary path, where an earlier run left no record at all.


@POSIX_ONLY
def test_no_record_returns_true_and_touches_nothing(tmp_path, monkeypatch, capsys):
    """A recovery with no record must touch nothing at all.

    The target and the bystander are read-only, which blocks a direct in-place
    rewrite at the OS; a staged replacement still succeeds at the OS despite the
    read-only mode, so only the inode assertion catches it. Their inode, mtime
    and mode are pinned as well: a replacement swaps the inode, a rewrite that
    lifts the read-only mode and leaves it widened fails the mode check, and a
    same-byte rewrite that puts the mode back still fails the mtime check where
    the filesystem moves the timestamp. The root listing and the captured stderr
    catch a new file in the root and a diagnostic write. A run as root needs no
    mode lift, so the barrier does not stand in for those checks there.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(ORIGINAL)
    target.chmod(0o444)
    # An unrelated temporary stands in for any other file a recovery could
    # touch, and it is read-only for the same reason as the target.
    bystander = scratch / "durability-recovery-other.json"
    bystander.write_bytes(UNTOUCHED)
    bystander.chmod(0o444)
    record = module._record_path()
    assert not record.exists()
    target_before = (
        target.stat().st_ino,
        target.stat().st_mtime_ns,
        stat.S_IMODE(target.stat().st_mode),
    )
    bystander_before = (
        bystander.stat().st_ino,
        bystander.stat().st_mtime_ns,
        stat.S_IMODE(bystander.stat().st_mode),
    )

    assert module._recover(record) is True

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
    assert not record.exists()
    assert target.read_bytes() == ORIGINAL
    assert (
        target.stat().st_ino,
        target.stat().st_mtime_ns,
        stat.S_IMODE(target.stat().st_mode),
    ) == target_before
    assert bystander.read_bytes() == UNTOUCHED
    assert (
        bystander.stat().st_ino,
        bystander.stat().st_mtime_ns,
        stat.S_IMODE(bystander.stat().st_mode),
    ) == bystander_before
    assert sorted(root.iterdir()) == [target]
    assert sorted(scratch.iterdir()) == [bystander]


# The three branches a startup run can take.


@POSIX_ONLY
def test_a_mutated_file_is_restored_and_the_record_removed(tmp_path, monkeypatch):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "pkg" / "thing.py"
    target.parent.mkdir()
    target.write_bytes(MUTATED)
    record = _plant_record(module, "pkg/thing.py")

    assert module._recover(record) is True

    assert target.read_bytes() == ORIGINAL
    assert not record.exists()
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_an_original_file_only_clears_the_record(tmp_path, monkeypatch, capsys):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "pkg" / "thing.py"
    target.parent.mkdir()
    target.write_bytes(ORIGINAL)
    # A read-only file makes a direct in-place rewrite raise instead of silently
    # passing the byte comparison.
    target.chmod(0o444)
    record = _plant_record(module, "pkg/thing.py")
    # The clear branch must not touch the target at all. A same-byte staged
    # replacement keeps the bytes and the mode, so the inode and mtime are the
    # pair that catches it.
    target_before = (target.stat().st_ino, target.stat().st_mtime_ns)

    assert module._recover(record) is True

    assert capsys.readouterr().out == ""
    assert target.read_bytes() == ORIGINAL
    assert stat.S_IMODE(target.stat().st_mode) == 0o444
    assert (target.stat().st_ino, target.stat().st_mtime_ns) == target_before
    assert not record.exists()
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_a_changed_file_is_refused_and_both_warnings_print(
    tmp_path, monkeypatch, capsys
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "pkg" / "thing.py"
    target.parent.mkdir()
    target.write_bytes(EDITED)
    record = _plant_record(module, "pkg/thing.py")
    record_before = record.read_bytes()

    assert module._recover(record) is False

    output = capsys.readouterr().out
    assert target.read_bytes() == EDITED
    assert record.read_bytes() == record_before
    assert f"warning: {target} changed after the interrupted run" in output
    assert "matches neither the original nor a complete mutation" in output
    assert (
        f"warning: restoring nothing and leaving the record {record} in place"
        in output
    )


@POSIX_ONLY
def test_a_partial_prefix_of_the_mutated_bytes_is_restored(
    tmp_path, monkeypatch, capsys
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "pkg" / "thing.py"
    target.parent.mkdir()
    # The staged write cannot leave a prefix in the target, so this shape now
    # comes from a pre-change direct-write record, an outside truncation or a
    # future non-atomic writer. The branch stays as defence in depth, and its
    # restore covers every proper prefix, including the empty file.
    target.write_bytes(MUTATED[:4])
    record = _plant_record(module, "pkg/thing.py")

    assert module._recover(record) is True

    output = capsys.readouterr().out
    assert target.read_bytes() == ORIGINAL
    assert not record.exists()
    assert list(scratch.iterdir()) == []
    assert "recovered pkg/thing.py from a partial interrupted write" in output
    assert "changed after the interrupted run" not in output


@POSIX_ONLY
def test_a_prefix_of_the_original_only_is_refused_as_changed(
    tmp_path, monkeypatch, capsys
):
    """Pin the direction of the partial-write branch.

    ``MUTATED`` diverges from ``ORIGINAL`` in its first byte, so this prefix
    belongs to the original alone and is not a prefix of the mutation. The run
    must refuse it as an edit, leave the target and the record untouched and
    restore nothing. A predicate that asked whether the original starts with
    the current bytes would restore this file and fail the node instead.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "pkg" / "thing.py"
    target.parent.mkdir()
    target.write_bytes(ORIGINAL[:4])
    record = _plant_record(module, "pkg/thing.py")
    record_before = record.read_bytes()

    assert module._recover(record) is False

    output = capsys.readouterr().out
    assert target.read_bytes() == ORIGINAL[:4]
    assert record.read_bytes() == record_before
    assert f"warning: {target} changed after the interrupted run" in output
    assert "matches neither the original nor a complete mutation" in output
    assert "recovered" not in output


# The entry rules that keep a record from naming anything outside the tree.


@POSIX_ONLY
@pytest.mark.parametrize("case", CONTAINMENT_CASES)
def test_a_refused_entry_leaves_the_target_and_the_record(
    case, tmp_path, monkeypatch
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    outside = tmp_path / "outside.txt"
    outside.write_bytes(UNTOUCHED)
    inside = root / "inside.txt"
    inside.write_bytes(UNTOUCHED)
    target = None
    if case == "parent-escape":
        relative = Path("../outside.txt")
        target = outside
    elif case == "absolute":
        # The target exists inside the root, so only the absolute-path guard
        # can refuse it. An outside target would also trip the later resolve
        # check, which is how a deleted guard used to survive.
        relative = inside
        target = inside
    elif case == "symlink":
        target = root / "real.txt"
        target.write_bytes(UNTOUCHED)
        (root / "link.txt").symlink_to("real.txt")
        relative = Path("link.txt")
    elif case == "hardlink":
        target = root / "real.txt"
        target.write_bytes(UNTOUCHED)
        os.link(target, root / "hard.txt")
        relative = Path("hard.txt")
    elif case == "fifo":
        target = root / "pipe"
        os.mkfifo(target)
        relative = Path("pipe")
    else:
        relative = Path("bad\x00name")
    record = _plant_record(module, relative)
    record_before = record.read_bytes()

    with pytest.raises(module.HarnessError) as raised:
        module._recover(record)

    if case == "absolute":
        assert (
            f"names {relative}, which is not a relative regular path"
            in str(raised.value)
        )
    assert record.read_bytes() == record_before
    if case == "fifo":
        assert stat.S_ISFIFO(target.lstat().st_mode)
    elif target is not None:
        assert target.read_bytes() == UNTOUCHED
    if case == "hardlink":
        assert (root / "real.txt").read_bytes() == UNTOUCHED


@POSIX_ONLY
def test_a_target_owned_by_another_user_is_refused(tmp_path, monkeypatch):
    """Pin the recovery entry's ``st_uid`` term.

    The record check and the entry check read the same ``os.getuid()`` value,
    so this node returns the real uid until the record itself has been read,
    then another uid: the record is this user's and the file it names is not.
    The patch stays active for the whole call, so deleting this term does not
    restore the target: the writer's own ``st_uid`` term refuses the restore
    instead, and the node fails on this guard's distinct message. The target
    and the record stay untouched in either run.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(MUTATED)
    record = _plant_record(module, "data.txt")
    record_before = record.read_bytes()
    real_uid = os.getuid()
    other_uid = real_uid + 1
    forged = {"active": False}
    monkeypatch.setattr(
        module.os, "getuid", lambda: other_uid if forged["active"] else real_uid
    )
    real_read = Path.read_bytes

    def switching_read(self):
        data = real_read(self)
        if Path(self) == record:
            # The record has passed its own trust check before this read, so
            # the tree can look foreign from here without the record doing so.
            forged["active"] = True
        return data

    monkeypatch.setattr(Path, "read_bytes", switching_read)

    with pytest.raises(module.HarnessError) as raised:
        module._recover(record)

    assert (
        f"the recovery record {record} names data.txt, which is not a regular "
        "file owned by this user with a single link" in str(raised.value)
    )
    assert target.read_bytes() == MUTATED
    assert record.read_bytes() == record_before
    assert record.is_file()


# The record itself is untrusted, so its owner, a link or another root is
# refused.


@POSIX_ONLY
def test_a_record_owned_by_another_user_is_refused(tmp_path, monkeypatch):
    """Pin the record's own ``st_uid`` term.

    The harness reads ``os.getuid()`` when it checks the record, so this node
    patches it on the loaded module and presents a record another user owns.
    The patch stays active for the whole call, so both the record and the
    target look foreign; deleting this term does not remove the record or
    restore the target, because the per-entry ``st_uid`` term refuses the same
    call instead. The node fails on the record's distinct message, and the
    target and the record stay untouched in either run.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(MUTATED)
    record = _plant_record(module, "data.txt")
    record_before = record.read_bytes()
    other_uid = os.getuid() + 1
    monkeypatch.setattr(module.os, "getuid", lambda: other_uid)

    with pytest.raises(module.HarnessError) as raised:
        module._recover(record)

    assert (
        f"the recovery record {record} is not a regular file owned by this user"
        in str(raised.value)
    )
    assert target.read_bytes() == MUTATED
    assert record.read_bytes() == record_before
    assert record.is_file()


# The writer refuses a target another user owns before it stages anything.


@POSIX_ONLY
def test_a_write_target_owned_by_another_user_is_refused(tmp_path, monkeypatch):
    """Pin the writer's ``st_uid`` term.

    ``_require_mutation_target`` reads ``os.getuid()`` when it runs, so this
    node patches it on the loaded module and calls the writer on a regular
    target. With the term the refusal comes before anything is staged, so the
    target keeps its bytes and the root gains no stage sibling or record.
    Deleting the term removes the refusal and lets the staged write replace the
    target, so the node fails at ``pytest.raises`` and never reaches the byte
    and listing asserts. Those asserts sit after the refusal and guard the
    state whenever it is present.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(ORIGINAL)
    other_uid = os.getuid() + 1
    monkeypatch.setattr(module.os, "getuid", lambda: other_uid)

    with pytest.raises(module.HarnessError) as raised:
        module._write_atomic(target, MUTATED)

    assert (
        f"the mutation target {target} is not a regular file owned by this "
        "user with a single link" in str(raised.value)
    )
    assert target.read_bytes() == ORIGINAL
    assert sorted(root.iterdir()) == [target]
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_a_symlinked_record_is_refused(tmp_path, monkeypatch):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(UNTOUCHED)
    payload = tmp_path / "payload.json"
    module._write_record(payload, Path("data.txt"), ORIGINAL, MUTATED)
    payload_before = payload.read_bytes()
    record = module._record_path()
    record.symlink_to(payload)

    with pytest.raises(module.HarnessError) as raised:
        module._recover(record)

    assert "is not a regular file owned by this user" in str(raised.value)
    assert target.read_bytes() == UNTOUCHED
    assert record.is_symlink()
    assert record.resolve() == payload.resolve()
    assert payload.read_bytes() == payload_before


@POSIX_ONLY
def test_a_record_naming_another_root_is_refused(tmp_path, monkeypatch):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(MUTATED)
    other = tmp_path / "elsewhere"
    other.mkdir()
    record = module._record_path()
    record.write_text(
        json.dumps(
            {
                "root": str(other),
                "files": [
                    {
                        "path": "data.txt",
                        "original": base64.b64encode(ORIGINAL).decode("ascii"),
                        "mutated": base64.b64encode(MUTATED).decode("ascii"),
                    }
                ],
            },
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    record_before = record.read_bytes()

    with pytest.raises(module.HarnessError) as raised:
        module._recover(record)

    assert f"names {other}, not {root}" in str(raised.value)
    assert target.read_bytes() == MUTATED
    assert record.read_bytes() == record_before


# A malformed record is refused and left for a person to inspect.

MALFORMED_CASES = ("truncated", "missing-files", "path-not-a-string", "entry-not-an-object")


@POSIX_ONLY
@pytest.mark.parametrize("case", MALFORMED_CASES)
def test_a_malformed_record_is_refused_and_left_in_place(
    case, tmp_path, monkeypatch
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(MUTATED)
    entry = {
        "path": "data.txt",
        "original": base64.b64encode(ORIGINAL).decode("ascii"),
        "mutated": base64.b64encode(MUTATED).decode("ascii"),
    }
    if case == "truncated":
        # Cut the closing brackets off a complete record, so the text is not
        # JSON at all.
        text = json.dumps({"root": str(root), "files": [entry]}, sort_keys=True)[:-8]
    elif case == "missing-files":
        text = json.dumps({"root": str(root)}, sort_keys=True)
    elif case == "path-not-a-string":
        text = json.dumps(
            {"root": str(root), "files": [entry | {"path": 7}]}, sort_keys=True
        )
    else:
        text = json.dumps({"root": str(root), "files": [7]}, sort_keys=True)
    record = module._record_path()
    record.write_text(text + "\n", encoding="utf-8")
    record_before = record.read_bytes()

    with pytest.raises(module.HarnessError) as raised:
        module._recover(record)

    # The payload parse names the key it could not read, so the entry-count
    # guard's "no entries" wording cannot stand in for the missing-files branch.
    message = str(raised.value)
    assert f"the recovery record {record} is unreadable" in message
    if case == "missing-files":
        assert "('files')" in message
    assert target.read_bytes() == MUTATED
    assert record.read_bytes() == record_before


# A record must carry at least one entry.


EMPTY_RECORD_CASES = ("empty-list", "empty-mapping", "string", "integer")


@POSIX_ONLY
@pytest.mark.parametrize("case", EMPTY_RECORD_CASES)
def test_a_record_without_entries_is_refused_and_left_in_place(
    case, tmp_path, monkeypatch
):
    """Pin the rule that a record carries at least one entry.

    Before the guard, an empty ``files`` list left the loop nothing to check,
    ``pending`` stayed empty, the record was removed and the call returned True,
    so the target stayed mutated and the record that named it was gone. An empty
    mapping did the same by iterating to nothing, and a bare string raised only
    by accident, when indexing a character failed. A number raised only by
    accident too, when iterating it failed, so before the guard its refusal was
    a different check's accident rather than this one. Each case now raises, and
    the target and the record are left byte for byte as the test wrote them. The
    message is pinned per case with the type name, so a refusal from the later
    root or containment guards cannot stand in for the entry-count guard, and
    the wording is pinned as well: the type is named once, so a number reads
    ``files is int`` and not ``files is a int``.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(MUTATED)
    files = {
        "empty-list": [],
        "empty-mapping": {},
        "string": "data.txt",
        "integer": 7,
    }[case]
    record = module._record_path()
    record.write_text(
        json.dumps({"root": str(root), "files": files}, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    record_before = record.read_bytes()

    with pytest.raises(module.HarnessError) as raised:
        module._recover(record)

    message = str(raised.value)
    assert f"the recovery record {record} is unreadable" in message
    if case == "empty-list":
        assert "it contains no entries" in message
    else:
        assert f"files is {type(files).__name__}, not a list of entries" in message
    assert target.read_bytes() == MUTATED
    assert record.read_bytes() == record_before
    assert record.is_file()
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_a_single_entry_record_still_restores(tmp_path, monkeypatch, capsys):
    """A real one-entry record is not caught by the at-least-one-entry guard."""
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(MUTATED)
    record = module._record_path()
    module._write_record(record, Path("data.txt"), ORIGINAL, MUTATED)
    assert len(json.loads(record.read_text(encoding="utf-8"))["files"]) == 1

    assert module._recover(record) is True

    assert target.read_bytes() == ORIGINAL
    assert not record.exists()
    assert list(scratch.iterdir()) == []
    assert "recovered data.txt from an interrupted mutation" in capsys.readouterr().out


# Startup recovery runs before the baseline, and a mutation still records itself.


@POSIX_ONLY
def test_startup_recovery_runs_before_the_baseline(
    tmp_path, monkeypatch, capsys
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(MUTATED)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    record = _plant_record(module, "fake.txt")
    seen = []

    def stub(interpreter, pycache):
        current = module._record_path()
        seen.append(
            (
                target.read_bytes(),
                current.read_bytes() if current.exists() else None,
            )
        )
        if len(seen) == 1:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(
            returncode=1,
            stdout="tests/test_docs_contract.py:1: AssertionError\n",
            stderr="",
        )

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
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
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 0
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr().out
    assert "recovered fake.txt from an interrupted mutation" in output
    assert target.read_bytes() == ORIGINAL
    assert len(seen) == 2
    assert seen[0][0] == ORIGINAL
    assert seen[0][1] is None
    assert seen[1][0] == MUTATED
    assert seen[1][1] is not None
    written = json.loads(seen[1][1])["files"][0]
    assert written["path"] == "fake.txt"
    assert base64.b64decode(written["original"]) == ORIGINAL
    assert base64.b64decode(written["mutated"]) == MUTATED
    assert not module._record_path().exists()


@POSIX_ONLY
def test_a_changed_file_stops_the_startup_before_the_baseline(
    tmp_path, monkeypatch, capsys
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(EDITED)
    expectation = root / "fake_test.py"
    expectation.write_text("alpha\nbeta\n", encoding="utf-8")
    record = _plant_record(module, "fake.txt")
    record_before = record.read_bytes()
    calls = []

    def stub(interpreter, pycache):
        calls.append((interpreter, pycache))
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    # Keep the snippet in the mutation's own target so the pre-flight finds it.
    monkeypatch.setattr(
        module,
        "MUTATIONS",
        (
            (
                "test: the fake line changes",
                Path("fake_test.py"),
                0,
                "alpha\nbeta",
                "ALPHA\ngamma",
                "gamma",
            ),
        ),
    )
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr().out
    # A pre-flight refusal prints a FAIL line, so its absence shows the exit 2
    # came from the changed file rather than from the fixture table.
    assert "FAIL:" not in output
    assert calls == []
    assert target.read_bytes() == EDITED
    assert record.read_bytes() == record_before
    assert f"warning: {target} changed after the interrupted run" in output
    assert "matches neither the original nor a complete mutation" in output
    assert (
        f"warning: restoring nothing and leaving the record {record} in place"
        in output
    )


@POSIX_ONLY
def test_an_unreadable_record_stops_the_startup_before_the_baseline(
    tmp_path, monkeypatch, capsys
):
    """Pin ``main``'s own refusal path: a raising ``_recover`` becomes exit 2.

    No other node calls ``main([])`` with a record that makes ``_recover``
    raise, so the ``except (HarnessError, OSError)`` around it was unpinned: a
    refusal could turn into a traceback, or be swallowed and let the baseline
    run. The record here carries an empty ``files`` list, which the recovery
    refuses. ``_run`` is stubbed and records every call, so a refusal that ran
    the baseline or a mutation would fail this node, and the fixture is stubbed
    too so a deleted refusal mutates only this test's scratch file. The record
    and the target are left byte for byte for a person to inspect. The refusal
    must also write nothing to stderr, so a caught error that printed a
    traceback and still returned 2 would fail this node.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(MUTATED)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    record = module._record_path()
    record.write_text(
        json.dumps({"root": str(root), "files": []}, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    record_before = record.read_bytes()
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        return types.SimpleNamespace(
            returncode=1,
            stdout="tests/test_docs_contract.py:1: AssertionError\n",
            stderr="",
        )

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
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
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr()
    assert calls == []
    assert output.err == ""
    assert f"FAIL: the recovery record {record} is unreadable" in output.out
    assert "it contains no entries" in output.out
    assert target.read_bytes() == MUTATED
    assert record.read_bytes() == record_before
    assert record.is_file()
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_an_oserror_after_the_restore_stops_the_startup(
    tmp_path, monkeypatch, capsys
):
    """Pin the ``OSError`` half of ``main``'s startup catch.

    ``_recover`` can restore every file and then fail on the record's own
    removal: ``unlink`` and the directory fsync raise ``OSError``, not
    ``HarnessError``. ``main`` catches both, so the run reports a FAIL line and
    exits 2 instead of letting a traceback escape. Dropping ``OSError`` from
    that catch fails this node at the ``main`` call. The failure is injected
    after the restore, so the target holds the original and the record is left
    for a person to remove.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(MUTATED)
    record = _plant_record(module, "data.txt")
    (root / "scripts").mkdir()
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    def broken_remove(path):
        raise OSError("the record directory cannot be fsynced")

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "_remove_record", broken_remove)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr()
    assert calls == []
    assert output.err == ""
    assert "recovered data.txt from an interrupted mutation" in output.out
    assert "FAIL: the record directory cannot be fsynced" in output.out
    assert target.read_bytes() == ORIGINAL
    assert record.is_file()


@POSIX_ONLY
def test_the_expected_lines_resolver_refuses_a_collision(tmp_path, monkeypatch):
    """Pin the resolver that refuses two mutations on one expected line.

    The collision check used to live inside the loop, so it could only run
    after the earlier mutation had already executed: a survivor or a
    wrong-reason failure returned before a later collision was seen, and only a
    successful bite continued the loop. The resolver builds every mutated text
    in memory and refuses the pair before any target is written; deleting that
    refusal returns a one-entry map here instead of raising, because both
    labels share one line and the second overwrites the first.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    (root / "fake.txt").write_bytes(ORIGINAL)
    (root / "fake_test.py").write_text(
        "assert fake_value == 1\n", encoding="utf-8"
    )
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    table = (
        (
            "test: the first fake line",
            Path("fake.txt"),
            0,
            "alpha\nbeta",
            "ALPHA\ngamma",
            "assert fake_value == 1",
        ),
        (
            "test: the second fake line",
            Path("fake.txt"),
            0,
            "alpha\nbeta",
            "ALPHA\ngamma",
            "assert fake_value == 1",
        ),
    )

    with pytest.raises(module.HarnessError) as raised:
        module._resolve_expected_lines(table)

    message = str(raised.value)
    assert "both resolve to the expected line fake_test.py:1" in message
    assert "test: the first fake line" in message
    assert "test: the second fake line" in message
    assert "must not share one expected line" in message


@POSIX_ONLY
def test_a_colliding_table_stops_the_startup_before_the_baseline(
    tmp_path, monkeypatch, capsys
):
    """Pin the resolver's refusal through ``main``, before any write or run.

    The table collides on one expected line, so ``main`` must report the two
    labels and the line, then exit 2 without calling ``_run`` at all: no
    baseline and no mutation. The target still holds the original bytes and
    leaves no stage sibling, and the scratch directory stays empty because the
    refusal lands before the cache directory is created. Deleting the resolver's
    collision check lets the baseline and the first mutation run, failing the
    call count and the exit code.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    (root / "fake_test.py").write_text(
        "assert fake_value == 1\n", encoding="utf-8"
    )
    (root / "scripts").mkdir()
    table = (
        (
            "test: the first fake line",
            Path("fake.txt"),
            0,
            "alpha\nbeta",
            "ALPHA\ngamma",
            "assert fake_value == 1",
        ),
        (
            "test: the second fake line",
            Path("fake.txt"),
            0,
            "alpha\nbeta",
            "ALPHA\ngamma",
            "assert fake_value == 1",
        ),
    )
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    monkeypatch.setattr(module, "MUTATIONS", table)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr()
    assert calls == []
    assert output.err == ""
    assert "FAIL: " in output.out
    assert (
        "test: the second fake line and test: the first fake line both resolve "
        "to the expected line fake_test.py:1" in output.out
    )
    assert target.read_bytes() == ORIGINAL
    assert [p for p in root.iterdir() if p.name.endswith(module.STAGE_SUFFIX)] == []
    assert list(scratch.iterdir()) == []


def _resolved_line(module, mutation):
    """Resolve one mutation's expected line the way the pre-flight does."""
    _, relative, _, _, _, expected = mutation
    _, written = module._mutated_bytes(mutation)
    if relative == module.TEST:
        text = written.decode("utf-8")
    else:
        text = module._read_target_text(
            module.REPO_ROOT / module.TEST, module.TEST, role="assertion file"
        )
    return module._line_in_text(text, expected, module.TEST.name)


def _duplicate_text_table(module):
    """Return the reordered table that names one assertion on two lines.

    The source row keeps its own anchor and resolves the shared assertion in
    the unmutated test file; the test row replaces the earlier-share block and
    resolves the same text four lines earlier in its own mutated text. The
    lines differ, so the line guard inserts both, and only the text check
    refuses the pair.
    """
    by_label = {mutation[0]: mutation for mutation in module.MUTATIONS}
    test_row = by_label["test: expected_before is zero"]
    source_row = by_label["source: the display target replaces the resolved path"]
    shared = "assert expected_counts[2] == 1"
    return (source_row[:5] + (shared,), test_row[:5] + (shared,))


@POSIX_ONLY
def test_the_expected_lines_resolver_refuses_duplicate_assertion_text():
    """Pin the assertion-identity refusal the line check alone cannot see.

    The line guard compares resolved numbers, so a reordered table can name one
    assertion twice and pass when the two texts put it on different lines. The
    real table still resolves whole, one label per line. The reordered table
    names ``assert expected_counts[2] == 1`` on both rows: the source row
    resolves it in the unmutated test file and the test row four lines earlier
    in its own mutated text. Those lines differ, so the line check would insert
    both; the resolver must instead refuse on the shared text before any write.
    """
    module = _load_harness()
    real = module._resolve_expected_lines(module.MUTATIONS)
    assert len(real) == len(module.MUTATIONS) == 9
    assert set(real.values()) == {mutation[0] for mutation in module.MUTATIONS}

    table = _duplicate_text_table(module)
    assert _resolved_line(module, table[0]) != _resolved_line(module, table[1])

    with pytest.raises(module.HarnessError) as raised:
        module._resolve_expected_lines(table)

    message = str(raised.value)
    assert "both name the expected assertion" in message
    assert "assert expected_counts[2] == 1" in message
    assert table[0][0] in message
    assert table[1][0] in message
    assert "must not share one expected assertion" in message


@POSIX_ONLY
def test_duplicate_assertion_text_stops_the_startup_before_the_baseline(
    tmp_path, monkeypatch, capsys
):
    """Pin the assertion-identity refusal through ``main``, before any run.

    The copied real test and source keep every anchor exact, so the reordered
    table is the gate blocker itself: both rows name
    ``assert expected_counts[2] == 1``, the source row resolves it at 1641 in
    the unmutated test file and the test row at 1637 in its own mutated text.
    ``main`` must refuse the shared text before creating the cache directory or
    calling ``_run``, so no baseline and no mutation runs, both copies stay byte
    for byte, and the scratch directory stays empty. Deleting the text refusal
    lets the baseline run with a two-entry line map, failing the call count and
    the exit code.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    test_copy = root / module.TEST
    source_copy = root / module.SOURCE
    test_copy.parent.mkdir(parents=True)
    source_copy.parent.mkdir(parents=True)
    test_copy.write_bytes((ROOT / module.TEST).read_bytes())
    source_copy.write_bytes((ROOT / module.SOURCE).read_bytes())
    table = _duplicate_text_table(module)
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "MUTATIONS", table)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr()
    assert calls == []
    assert output.err == ""
    assert "FAIL: " in output.out
    assert "both name the expected assertion" in output.out
    assert "assert expected_counts[2] == 1" in output.out
    assert table[0][0] in output.out
    assert table[1][0] in output.out
    assert "must not share one expected assertion" in output.out
    assert test_copy.read_bytes() == (ROOT / module.TEST).read_bytes()
    assert source_copy.read_bytes() == (ROOT / module.SOURCE).read_bytes()
    assert [p for p in root.rglob(f"*{module.STAGE_SUFFIX}")] == []
    assert list(scratch.iterdir()) == []


# The pre-flight line stays authoritative, and every target read shares one
# guarded reader, the assertion file included.

DRIFT_MUTATION = (
    "test: the fake line changes",
    Path("fake.txt"),
    0,
    "alpha\nbeta",
    "ALPHA\ngamma",
    "assert fake_value == 1",
)


@POSIX_ONLY
def test_a_line_that_drifts_after_preflight_is_refused(
    tmp_path, monkeypatch, capsys
):
    """Pin the pre-flight line as the authoritative expectation for the bite.

    ``main`` resolves every expected line before the baseline, then ``_mutate``
    writes its target and only then runs the mutated test. This baseline stub
    edits the expectation file as it returns, so a harness that re-reads its own
    line after the write resolves line 2 and judges the bite against it. The
    pre-flight map says line 1, so the mutation must refuse with a FAIL line and
    exit 2 before the mutated test is run, restore the target, and leave no
    record or stage sibling behind. Deleting the drift check lets the stub's
    zero return print PASSES and exit 1, failing this node.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    (root / "scripts").mkdir()
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    monkeypatch.setattr(module, "MUTATIONS", (DRIFT_MUTATION,))
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        # The baseline runs after the pre-flight map is resolved. Moving the
        # expected line here makes a post-write re-read resolve a later line.
        expectation.write_text(
            "# a line the pre-flight map never saw\nassert fake_value == 1\n",
            encoding="utf-8",
        )
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "_run", stub)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr()
    assert output.err == ""
    assert "FAIL: " in output.out
    assert "the expected line drifted between preflight and the bite" in output.out
    # Only the baseline ran: the drift is refused before any bite is judged.
    assert len(calls) == 1
    assert target.read_bytes() == ORIGINAL
    assert list(scratch.iterdir()) == []
    assert [p for p in root.iterdir() if p.name.endswith(module.STAGE_SUFFIX)] == []


@POSIX_ONLY
def test_a_fifo_target_is_refused_before_the_read_can_block(tmp_path):
    """Pin the pre-flight target type check with a FIFO and a real timeout.

    ``_mutated_bytes`` reads every target before the loop. Without the lstat
    first, opening a FIFO for reading blocks until a writer appears, so this
    node runs the refusal in a child with a subprocess timeout: with the check
    the child prints a FAIL line naming the FIFO and exits 2, and without it the
    child stays blocked and the timeout fails this node instead of hanging the
    suite.
    """
    root = tmp_path / "repo"
    scratch = tmp_path / "scratch"
    root.mkdir()
    scratch.mkdir()
    os.mkfifo(root / "fake.txt")
    (root / "fake_test.py").write_text("assert fake_value == 1\n", encoding="utf-8")
    (root / "scripts").mkdir()
    script = tmp_path / "fifo_child.py"
    script.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import sys
            import tempfile
            from pathlib import Path

            HARNESS = {str(DURABILITY)!r}
            ROOT = {str(root)!r}
            SCRATCH = {str(scratch)!r}

            spec = importlib.util.spec_from_file_location("durability_fifo", HARNESS)
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_fifo"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path(ROOT)
            harness.TEST = Path("fake_test.py")
            harness.MUTATIONS = (
                (
                    "test: the fake line changes",
                    Path("fake.txt"),
                    0,
                    "alpha\\nbeta",
                    "ALPHA\\ngamma",
                    "assert fake_value == 1",
                ),
            )
            tempfile.tempdir = SCRATCH
            raise SystemExit(harness.main([]))
            """
        ),
        encoding="utf-8",
    )
    environment = os.environ | {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": str(scratch / "pycache"),
    }
    environment.pop("DURABILITY_MUTATION_KILL_AFTER_WRITE", None)

    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=60,
        env=environment,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 2, output
    assert "FAIL: " in output
    assert (
        "the mutation target fake.txt is neither a regular file nor a symlink"
        in output
    )
    assert stat.S_ISFIFO((root / "fake.txt").stat().st_mode)


@POSIX_ONLY
def test_a_non_utf8_target_is_refused_with_a_fail_line(tmp_path, monkeypatch, capsys):
    """Pin the decode refusal, so an invalid target cannot escape as a traceback.

    The target holds bytes that are not UTF-8, so the pre-flight read cannot
    decode its anchor text. The refusal names the path and ``main`` reports it
    as a FAIL line with exit 2, before the baseline or any mutation runs.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(b"\xff\xfe not utf-8\n")
    (root / "fake_test.py").write_text("assert fake_value == 1\n", encoding="utf-8")
    (root / "scripts").mkdir()
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    monkeypatch.setattr(module, "MUTATIONS", (DRIFT_MUTATION,))
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "_run", stub)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr()
    assert output.err == ""
    assert "FAIL: " in output.out
    assert "the mutation target fake.txt is not valid UTF-8" in output.out
    assert calls == []
    assert target.read_bytes() == b"\xff\xfe not utf-8\n"
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_a_fifo_assertion_file_is_refused_before_the_read_can_block(tmp_path):
    """Pin the guarded read of the assertion file itself at pre-flight.

    ``_resolve_expected_lines`` reads the assertion file before the loop, and
    that read used to bypass the type check the mutation sources get, so a FIFO
    there blocked the run forever. The node runs ``main`` in a child with a
    subprocess timeout: with the shared guard the child prints a FAIL line
    naming the assertion file and exits 2 before the baseline, and without it
    the child stays blocked and the timeout fails this node instead of hanging
    the suite. The scratch directory stays empty, so the refusal lands before
    the cache directory and the baseline.
    """
    root = tmp_path / "repo"
    scratch = tmp_path / "scratch"
    root.mkdir()
    scratch.mkdir()
    (root / "fake.txt").write_bytes(ORIGINAL)
    os.mkfifo(root / "fake_test.py")
    (root / "scripts").mkdir()
    script = tmp_path / "fifo_assertion_child.py"
    script.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import sys
            import tempfile
            from pathlib import Path

            HARNESS = {str(DURABILITY)!r}
            ROOT = {str(root)!r}
            SCRATCH = {str(scratch)!r}

            spec = importlib.util.spec_from_file_location(
                "durability_fifo_assertion", HARNESS
            )
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_fifo_assertion"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path(ROOT)
            harness.TEST = Path("fake_test.py")
            harness.MUTATIONS = (
                (
                    "test: the fake line changes",
                    Path("fake.txt"),
                    0,
                    "alpha\\nbeta",
                    "ALPHA\\ngamma",
                    "assert fake_value == 1",
                ),
            )
            tempfile.tempdir = SCRATCH
            raise SystemExit(harness.main([]))
            """
        ),
        encoding="utf-8",
    )
    environment = os.environ | {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": str(scratch / "pycache"),
    }
    environment.pop("DURABILITY_MUTATION_KILL_AFTER_WRITE", None)

    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=60,
        env=environment,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 2, output
    assert "FAIL: " in output
    assert (
        "the assertion file fake_test.py is neither a regular file nor a symlink"
        in output
    )
    assert stat.S_ISFIFO((root / "fake_test.py").stat().st_mode)
    assert (root / "fake.txt").read_bytes() == ORIGINAL
    assert list(scratch.iterdir()) == []


LINK_FIFO_CASES = ("assertion-file", "source-target")
# The child opens the link's referent, which blocks when that referent is a
# FIFO. The timeout only turns that block into a failing node instead of a hung
# suite, and the elapsed bound below is what proves the refusal is prompt.
LINK_FIFO_TIMEOUT_SECONDS = 20
LINK_FIFO_PROMPT_SECONDS = 10


@POSIX_ONLY
@pytest.mark.parametrize("case", LINK_FIFO_CASES)
def test_a_symlink_to_a_fifo_is_refused_before_the_read_can_block(case, tmp_path):
    """Pin the referent check of the shared reader with a link to a FIFO.

    A symlink passes the ``lstat`` type check, but the bytes are read through
    the link, so a link whose referent is a FIFO still blocked the run forever.
    The reader follows the link with ``stat`` and refuses a referent that is not
    a regular file, naming the target. This node runs ``main`` in a child:
    without that referent check the child blocks on the open and the subprocess
    timeout fails this node instead of hanging the suite, and with it the child
    prints a FAIL line and exits 2 well inside the timeout. The assertion file
    reaches the reader at pre-flight and a mutation source reaches it from
    ``_mutated_bytes``, so both entry points are pinned. The link and the FIFO
    stay exactly as they were, no stage sibling appears and the scratch
    directory stays empty, so the refusal lands before the cache directory and
    the baseline.
    """
    module = _load_harness()
    root = tmp_path / "repo"
    scratch = tmp_path / "scratch"
    root.mkdir()
    scratch.mkdir()
    pipe = root / "pipe"
    os.mkfifo(pipe)
    (root / "fake.txt").write_bytes(ORIGINAL)
    test_file = root / "fake_test.py"
    test_file.write_text("assert fake_value == 1\n", encoding="utf-8")
    (root / "scripts").mkdir()
    target_name = "fake_test.py" if case == "assertion-file" else "fake.txt"
    link = root / target_name
    # Replace the stand-in with a link to the FIFO, so the referent, not the
    # link itself, is what the reader must refuse to open.
    link.unlink()
    link.symlink_to("pipe")
    script = tmp_path / "fifo_link_child.py"
    script.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import sys
            import tempfile
            from pathlib import Path

            HARNESS = {str(DURABILITY)!r}
            ROOT = {str(root)!r}
            SCRATCH = {str(scratch)!r}

            spec = importlib.util.spec_from_file_location(
                "durability_fifo_link", HARNESS
            )
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_fifo_link"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path(ROOT)
            harness.TEST = Path("fake_test.py")
            harness.MUTATIONS = (
                (
                    "test: the fake line changes",
                    Path("fake.txt"),
                    0,
                    "alpha\\nbeta",
                    "ALPHA\\ngamma",
                    "assert fake_value == 1",
                ),
            )
            tempfile.tempdir = SCRATCH
            raise SystemExit(harness.main([]))
            """
        ),
        encoding="utf-8",
    )
    environment = os.environ | {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": str(scratch / "pycache"),
    }
    environment.pop("DURABILITY_MUTATION_KILL_AFTER_WRITE", None)

    started = time.monotonic()
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=LINK_FIFO_TIMEOUT_SECONDS,
        env=environment,
        check=False,
    )
    elapsed = time.monotonic() - started

    output = result.stdout + result.stderr
    assert result.returncode == 2, output
    assert "FAIL: " in output
    role = "assertion file" if case == "assertion-file" else "mutation target"
    assert (
        f"the {role} {target_name} resolves to a FIFO and is not a regular file"
        in output
    )
    assert "inspect it by hand" in output
    assert elapsed < LINK_FIFO_PROMPT_SECONDS, (
        f"the refusal took {elapsed:.1f}s; it should be prompt"
    )
    # The link and its referent are untouched: the link still points at the
    # FIFO and the FIFO is still a FIFO.
    assert link.is_symlink()
    assert os.readlink(link) == "pipe"
    assert stat.S_ISFIFO(pipe.stat().st_mode)
    if case == "assertion-file":
        assert (root / "fake.txt").read_bytes() == ORIGINAL
    else:
        assert test_file.read_bytes() == b"assert fake_value == 1\n"
    assert [
        path for path in root.iterdir() if path.name.endswith(module.STAGE_SUFFIX)
    ] == []
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_an_invalid_utf8_assertion_file_is_refused_and_the_target_restored(
    tmp_path, monkeypatch, capsys
):
    """Pin the guarded read of the assertion file at the drift check.

    The pre-flight read of the assertion file is valid UTF-8, so the map
    resolves. The baseline stub then rewrites the assertion file with bytes
    that do not decode, which is the state the drift read finds after the
    mutated source is already on disk. That read used to raise a
    ``UnicodeDecodeError`` traceback; with the shared guard it prints a FAIL
    line and exits 2, and ``_mutate``'s own failure path restores the mutated
    target, so the source is byte for byte as it was and no stage sibling or
    record is left behind.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    (root / "scripts").mkdir()
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    monkeypatch.setattr(module, "MUTATIONS", (DRIFT_MUTATION,))
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        # The baseline runs after the pre-flight map is resolved, so the drift
        # read meets an assertion file the map never read.
        expectation.write_bytes(b"\xff\xfe not utf-8\n")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "_run", stub)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr()
    assert output.err == ""
    assert "FAIL: " in output.out
    assert "the assertion file fake_test.py is not valid UTF-8" in output.out
    # Only the baseline ran: the drift read is refused before any bite.
    assert len(calls) == 1
    assert target.read_bytes() == ORIGINAL
    assert list(scratch.iterdir()) == []
    assert [p for p in root.iterdir() if p.name.endswith(module.STAGE_SUFFIX)] == []
    assert expectation.read_bytes() == b"\xff\xfe not utf-8\n"


# The startup sweeps remove this harness's leftovers and must leave a link
# alone: a symlink under one of their name shapes is not a directory or a file
# this harness wrote.


@POSIX_ONLY
def test_a_symlinked_cache_directory_is_left_alone(tmp_path, monkeypatch, capsys):
    """Pin the cache sweep's ``is_symlink`` term.

    A stale ``durability-pycache-*`` directory is removed, but a symlink with
    that prefix is somebody else's entry under this harness's name shape, so
    the sweep skips it. The real directory is reported removed while the link
    and its referent survive byte for byte and the link is never named in the
    output. Deleting the term sends the link to ``shutil.rmtree``, which
    refuses a symlink and warns, so the node fails on that report.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    real = scratch / f"{module.CACHE_PREFIX}real"
    real.mkdir()
    (real / "stale.pyc").write_bytes(b"stale")
    referent = tmp_path / "precious"
    referent.mkdir()
    precious = referent / "keep.txt"
    precious.write_bytes(UNTOUCHED)
    link = scratch / f"{module.CACHE_PREFIX}link"
    link.symlink_to(referent, target_is_directory=True)

    module._sweep_cache_dirs()

    output = capsys.readouterr().out
    assert f"removed stale cache directory {real}" in output
    assert not real.exists()
    assert link.is_symlink()
    assert link.resolve() == referent.resolve()
    assert precious.read_bytes() == UNTOUCHED
    assert link.name not in output


@POSIX_ONLY
def test_a_symlinked_stage_temporary_survives_the_sweep(
    tmp_path, monkeypatch, capsys
):
    """Pin the stage sweep's ``is_symlink`` term.

    A stage sibling is a regular file this harness stages before a rename, so a
    symlink at that exact name is somebody else's entry under this harness's
    name shape and is skipped. The link, its referent bytes and the silence
    about its name are the observable: deleting the term lets ``is_file``
    follow the link and ``unlink`` remove it, so the node fails.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    scripts = root / "scripts"
    scripts.mkdir()
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    referent = tmp_path / "precious.txt"
    referent.write_bytes(UNTOUCHED)
    planted = root / ".fake_test.py.321-7.durability-stage.tmp"
    planted.symlink_to(referent)
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        if len(calls) == 1:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(
            returncode=1,
            stdout="tests/test_docs_contract.py:1: AssertionError\n",
            stderr="",
        )

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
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
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 0
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr().out
    assert planted.is_symlink()
    assert planted.resolve() == referent.resolve()
    assert referent.read_bytes() == UNTOUCHED
    assert planted.name not in output
    assert expectation.read_text(encoding="utf-8") == "assert fake_value == 1\n"


@POSIX_ONLY
def test_a_target_that_cannot_be_inspected_is_refused_with_a_fail_line(tmp_path):
    """Pin the ``lstat`` refusal of the shared reader with a parent that is a file.

    ``_read_target_text`` ``lstat``s the target before it opens anything, so a
    target whose parent is a regular file makes that call raise
    ``NotADirectoryError`` (ENOTDIR). The parent exists, so nothing on the path
    is missing, and no permission bit is involved, so the same ``OSError`` is
    forced on every POSIX host. No other refusal in the reader can answer for
    it: the type check, the link check and the decode check all need ``lstat``
    to return a status and then need the bytes read, and a path under a regular
    file provides neither. ``main`` reports the guard's own words and exits 2
    before the cache directory or the baseline. Deleting the guard leaves the
    bare ``NotADirectoryError`` to reach the same exit 2 handler without the
    "cannot be inspected" wording, so the message assertions are what fail.
    """
    root = tmp_path / "repo"
    scratch = tmp_path / "scratch"
    root.mkdir()
    scratch.mkdir()
    blocker = root / "blocker"
    blocker.write_text("a regular file where a directory is needed\n", encoding="utf-8")
    (root / "fake_test.py").write_text("assert fake_value == 1\n", encoding="utf-8")
    (root / "scripts").mkdir()
    script = tmp_path / "lstat_child.py"
    script.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import sys
            import tempfile
            from pathlib import Path

            HARNESS = {str(DURABILITY)!r}
            ROOT = {str(root)!r}
            SCRATCH = {str(scratch)!r}

            spec = importlib.util.spec_from_file_location("durability_lstat", HARNESS)
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_lstat"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path(ROOT)
            harness.TEST = Path("fake_test.py")
            harness.MUTATIONS = (
                (
                    "test: the fake line changes",
                    Path("blocker/fake.txt"),
                    0,
                    "alpha\\nbeta",
                    "ALPHA\\ngamma",
                    "assert fake_value == 1",
                ),
            )
            tempfile.tempdir = SCRATCH
            raise SystemExit(harness.main([]))
            """
        ),
        encoding="utf-8",
    )
    environment = os.environ | {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": str(scratch / "pycache"),
    }
    environment.pop("DURABILITY_MUTATION_KILL_AFTER_WRITE", None)

    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=60,
        env=environment,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 2, output
    assert "FAIL: " in output
    assert (
        "test: the fake line changes: the mutation target blocker/fake.txt "
        "cannot be inspected: " in output
    )
    assert f"[Errno {errno.ENOTDIR}]" in output
    assert "inspect it by hand" in output
    assert blocker.read_text(encoding="utf-8") == (
        "a regular file where a directory is needed\n"
    )
    assert [
        path for path in root.iterdir() if path.name.endswith(".durability-stage.tmp")
    ] == []
    assert list(scratch.iterdir()) == []


ASSERTION_COUNT_CASES = (
    pytest.param(
        "assert fake_value == 1\nassert fake_value == 1\n", 2, id="duplicate"
    ),
    pytest.param("assert fake_value == 2\n", 0, id="absent"),
)


@POSIX_ONLY
@pytest.mark.parametrize(("assertion_text", "occurrences"), ASSERTION_COUNT_CASES)
def test_an_assertion_count_that_is_not_one_is_refused(
    assertion_text, occurrences, tmp_path
):
    """Pin the count refusal of the expected-line resolver.

    ``_line_in_text`` accepts only the one line whose stripped text is the
    expected assertion, so the resolver cannot tell which line a bite must land
    on when the count is not one. The case fixtures put the pinned text in the
    assertion file twice and, in the second case, not at all; the mutation is a
    source mutation, so the count is read from the assertion file's own text
    rather than from a mutated copy of it. ``main`` reports the count it found
    and exits 2 before the cache directory or the baseline. A no-op count check
    returns the first match for the duplicate and raises an uncaught
    ``IndexError`` for the absent one, so neither case passes then.
    """
    root = tmp_path / "repo"
    scratch = tmp_path / "scratch"
    root.mkdir()
    scratch.mkdir()
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text(assertion_text, encoding="utf-8")
    (root / "scripts").mkdir()
    script = tmp_path / "count_child.py"
    script.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import sys
            import tempfile
            from pathlib import Path

            HARNESS = {str(DURABILITY)!r}
            ROOT = {str(root)!r}
            SCRATCH = {str(scratch)!r}

            spec = importlib.util.spec_from_file_location("durability_count", HARNESS)
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_count"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path(ROOT)
            harness.TEST = Path("fake_test.py")
            harness.MUTATIONS = (
                (
                    "test: the fake line changes",
                    Path("fake.txt"),
                    0,
                    "alpha\\nbeta",
                    "ALPHA\\ngamma",
                    "assert fake_value == 1",
                ),
            )
            tempfile.tempdir = SCRATCH
            raise SystemExit(harness.main([]))
            """
        ),
        encoding="utf-8",
    )
    environment = os.environ | {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": str(scratch / "pycache"),
    }
    environment.pop("DURABILITY_MUTATION_KILL_AFTER_WRITE", None)

    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=60,
        env=environment,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 2, output
    assert "FAIL: " in output
    assert (
        f"expected assertion occurs {occurrences} times in fake_test.py, expected 1"
        in output
    )
    assert expectation.read_text(encoding="utf-8") == assertion_text
    assert target.read_bytes() == ORIGINAL
    assert [
        path for path in root.iterdir() if path.name.endswith(".durability-stage.tmp")
    ] == []
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_a_planted_stage_temporary_is_swept_at_startup(
    tmp_path, monkeypatch, capsys
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    scripts = root / "scripts"
    scripts.mkdir()
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    planted = root / ".fake_test.py.123-4.durability-stage.tmp"
    planted.write_bytes(b"half a write")
    in_scripts = scripts / ".refresh_counts.py.123-5.durability-stage.tmp"
    in_scripts.write_bytes(b"half a write")
    near_miss = root / ".fake_test.py.abc-4.durability-stage.tmp"
    near_miss.write_bytes(UNTOUCHED)
    foreign = root / "notes.durability-stage.tmp"
    foreign.write_bytes(UNTOUCHED)
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        if len(calls) == 1:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(
            returncode=1,
            stdout="tests/test_docs_contract.py:1: AssertionError\n",
            stderr="",
        )

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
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
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 0
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr().out
    assert f"removed stale stage temporary {planted}" in output
    assert f"removed stale stage temporary {in_scripts}" in output
    assert not planted.exists()
    assert not in_scripts.exists()
    assert near_miss.read_bytes() == UNTOUCHED
    assert foreign.read_bytes() == UNTOUCHED
    assert near_miss.name not in output
    assert foreign.name not in output


@POSIX_ONLY
def test_a_cross_pattern_bystander_survives_the_sweep(
    tmp_path, monkeypatch, capsys
):
    """Pin that each parent is swept with its own target's name shape only.

    The sweep used to build one pattern per target and then apply the whole list
    to every parent, so a file in the test target's parent named like the source
    target's sibling was deleted even though only the source target can have
    written it, and the reverse. Each parent now carries only the shapes of the
    targets it holds: both own-shape siblings are removed, and both
    cross-pattern bystanders survive byte for byte.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    scripts = root / "scripts"
    scripts.mkdir()
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    own_in_root = root / ".fake_test.py.900-1.durability-stage.tmp"
    own_in_root.write_bytes(b"half a write")
    cross_in_root = root / ".refresh_counts.py.900-2.durability-stage.tmp"
    cross_in_root.write_bytes(UNTOUCHED)
    own_in_scripts = scripts / ".refresh_counts.py.900-3.durability-stage.tmp"
    own_in_scripts.write_bytes(b"half a write")
    cross_in_scripts = scripts / ".fake_test.py.900-4.durability-stage.tmp"
    cross_in_scripts.write_bytes(UNTOUCHED)
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        if len(calls) == 1:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(
            returncode=1,
            stdout="tests/test_docs_contract.py:1: AssertionError\n",
            stderr="",
        )

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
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
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 0
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr().out
    assert f"removed stale stage temporary {own_in_root}" in output
    assert f"removed stale stage temporary {own_in_scripts}" in output
    assert not own_in_root.exists()
    assert not own_in_scripts.exists()
    # The bystander matches the other target's shape, so only its bytes can
    # show whether the sweep left it alone.
    assert cross_in_root.read_bytes() == UNTOUCHED
    assert cross_in_scripts.read_bytes() == UNTOUCHED
    assert cross_in_root.name not in output
    assert cross_in_scripts.name not in output


# A termination signal restores the active mutation in the child itself.


@POSIX_ONLY
def test_main_installs_the_termination_handler(tmp_path, monkeypatch):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    (root / "scripts").mkdir()
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    # No mutation runs, so this node reads only the handler install, asserted
    # after main returns, and the clean exit that follows it.
    monkeypatch.setattr(module, "MUTATIONS", ())
    monkeypatch.setattr(
        module,
        "_run",
        lambda interpreter, pycache: types.SimpleNamespace(
            returncode=0, stdout="", stderr=""
        ),
    )
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 0
        assert signal.getsignal(signal.SIGTERM) is module._on_sigterm
    finally:
        signal.signal(signal.SIGTERM, previous)


@POSIX_ONLY
def test_the_mutation_arms_the_active_path_and_original(tmp_path, monkeypatch):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    mutation = (
        "test: the fake line changes",
        Path("fake.txt"),
        0,
        "alpha\nbeta",
        "ALPHA\ngamma",
        "assert fake_value == 1",
    )
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    armed = []

    def stub(interpreter, pycache):
        # This runs with the mutation applied and before the restore, so it
        # reads the active pair exactly as the signal handler would, without a
        # kill.
        record = module._ACTIVE_RECORD
        armed.append(
            (
                module._ACTIVE_PATH,
                module._ACTIVE_ORIGINAL,
                record is not None and record.is_file(),
                target.read_bytes(),
            )
        )
        return types.SimpleNamespace(
            returncode=1,
            stdout="tests/test_docs_contract.py:1: AssertionError\n",
            stderr="",
        )

    monkeypatch.setattr(module, "_run", stub)

    result, expected_line = module._mutate(
        mutation, sys.executable, scratch / "pycache", 1
    )

    assert result.returncode == 1
    assert expected_line == 1
    assert len(armed) == 1
    path, original, record_exists, held = armed[0]
    assert path == target
    assert original == ORIGINAL
    assert record_exists
    assert held == MUTATED
    # The mutation restores and disarms on the way out.
    assert target.read_bytes() == ORIGINAL
    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None
    assert not module._record_path().exists()


@POSIX_ONLY
def test_sigterm_restores_the_active_mutation_and_exits_two(tmp_path):
    root = tmp_path / "repo"
    scratch = tmp_path / "scratch"
    root.mkdir()
    scratch.mkdir()
    target = root / "data.txt"
    target.write_bytes(MUTATED)
    script = tmp_path / "sigterm_child.py"
    script.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import os
            import signal
            import sys
            import tempfile
            from pathlib import Path

            HARNESS = {str(DURABILITY)!r}
            ROOT = {str(root)!r}
            SCRATCH = {str(scratch)!r}
            ORIGINAL = {ORIGINAL!r}
            MUTATED = {MUTATED!r}

            spec = importlib.util.spec_from_file_location("durability_child", HARNESS)
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_child"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path(ROOT)
            tempfile.tempdir = SCRATCH
            target = Path(ROOT) / "data.txt"
            assert target.read_bytes() == MUTATED, "the child starts mid-mutation"
            record = harness._record_path()
            harness._write_record(record, Path("data.txt"), ORIGINAL, MUTATED)
            # The active pair is set by hand instead of by ``_mutate``, whose
            # ``finally`` restores the file on any exit and would hide a
            # handler that no longer restores.
            harness._ACTIVE_RECORD = record
            harness._ACTIVE_PATH = target
            harness._ACTIVE_ORIGINAL = ORIGINAL
            signal.signal(signal.SIGTERM, harness._on_sigterm)
            os.kill(os.getpid(), signal.SIGTERM)
            print("the handler returned instead of exiting")
            """
        ),
        encoding="utf-8",
    )
    environment = os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}

    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=120,
        env=environment,
        check=False,
    )

    assert result.returncode == 2, result.stdout + result.stderr
    assert target.read_bytes() == ORIGINAL
    assert list(scratch.iterdir()) == []
    assert (
        f"FAIL: terminated during a mutation; restored {target} byte for byte"
        in result.stdout
    )
    assert "the handler returned instead of exiting" not in result.stdout


# A refused restore raised inside the handler keeps the record and exits 2.


@POSIX_ONLY
def test_a_refused_restore_on_sigterm_keeps_the_record_for_the_next_run(
    tmp_path, monkeypatch, capsys
):
    """Pin the refusal provenance of a restore that runs inside the handler.

    The SIGTERM handler restores through the same writer as a mutation site, so
    a file planted at the stage name refuses its restore as well. That refusal
    used to escape the handler and land at the next bytecode boundary, which is
    inside the mutation write's own ``try``: the ``except`` there read it as the
    initial create's refusal, skipped the restore and cleared the record while
    the target held the mutated bytes. The handler now catches the refusal
    itself, warns that the restore was refused and the record stays, and exits
    2. The mutation site's own ``finally`` restore hits the same plant, so its
    refusal propagates before ``_clear_active`` and the record survives for the
    next run, which restores the mutation from it.

    The restore uses the next serial for its stage name, so the child points
    every restore after the mutation's own stage at one planted name. A plant at
    a single serial would let the second restore through: it would succeed,
    clear the record and hide the loss this node exists to catch. The plant is a
    symlink to a file outside the checkout, so the node also shows that the
    refusal never follows the link: the outside file keeps its bytes and the
    target keeps the mutation the plant did not touch.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(ORIGINAL)
    outside = tmp_path / "outside.txt"
    outside.write_bytes(UNTOUCHED)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    record = module._record_path()
    script = tmp_path / "sigterm_refusal.py"
    script.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import os
            import signal
            import sys
            import tempfile
            import types
            from pathlib import Path

            HARNESS = {str(DURABILITY)!r}
            ROOT = {str(root)!r}
            SCRATCH = {str(scratch)!r}
            OUTSIDE = {str(outside)!r}
            ORIGINAL = {ORIGINAL!r}
            MUTATED = {MUTATED!r}
            MUTATION = (
                "test: the fake line changes",
                Path("data.txt"),
                0,
                "alpha\\nbeta\\n",
                "ALPHA\\ngamma\\n",
                "assert fake_value == 1",
            )

            spec = importlib.util.spec_from_file_location("durability_child", HARNESS)
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_child"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path(ROOT)
            harness.TEST = Path("fake_test.py")
            harness.MUTATIONS = (MUTATION,)
            tempfile.tempdir = SCRATCH
            target = Path(ROOT) / "data.txt"
            plant = target.with_name(
                f".{{target.name}}.{{os.getpid()}}-planted{{harness.STAGE_SUFFIX}}"
            )
            plant.symlink_to(OUTSIDE)
            real_stage_name = harness._stage_name
            allowed = [1]

            def hooked_stage_name(path):
                # The mutation's own stage keeps its real name; every restore
                # after it is pointed at the plant, the way the next serial
                # would name the first restore's stage.
                if allowed:
                    allowed.pop()
                    return real_stage_name(path)
                return plant.name

            harness._stage_name = hooked_stage_name
            real_replace = harness.os.replace
            killed = []

            def kill_after_rename(source, destination):
                real_replace(source, destination)
                # The interrupt lands while the frame is still inside the
                # mutation write, after the mutated bytes are in the target.
                if Path(destination) == target and not killed:
                    killed.append(Path(source).name)
                    os.kill(os.getpid(), signal.SIGTERM)

            harness.os.replace = kill_after_rename
            harness._run = lambda interpreter, pycache: types.SimpleNamespace(
                returncode=0, stdout="", stderr=""
            )
            raise SystemExit(harness.main([]))
            """
        ),
        encoding="utf-8",
    )
    environment = os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}

    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=120,
        env=environment,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 2, output
    # The handler's refusal is named, the record is kept for the next run, and
    # the mutation site's own restore refusal says the target may still hold
    # the mutated bytes.
    assert f"warning: the restore of {target} was refused" in output
    assert f"the record {record} stays for the next run" in output
    assert (
        f"FAIL: test: the fake line changes: the restore of data.txt was refused, "
        "so the target may still hold the mutated bytes and the record "
        f"{record} is left for the next run" in output
    )
    assert "a file or link is already there" in output
    # The plant was never followed, so the outside file and the target keep
    # their bytes: the target holds the mutation the next run recovers.
    assert outside.read_bytes() == UNTOUCHED
    assert target.read_bytes() == MUTATED
    plants = [
        path for path in root.iterdir() if path.name.endswith(module.STAGE_SUFFIX)
    ]
    assert len(plants) == 1
    assert plants[0].is_symlink()
    assert plants[0].resolve() == outside.resolve()
    payload = json.loads(record.read_text(encoding="utf-8"))
    assert payload["root"] == str(root)
    entry = payload["files"][0]
    assert entry["path"] == "data.txt"
    assert base64.b64decode(entry["original"]) == ORIGINAL
    assert base64.b64decode(entry["mutated"]) == MUTATED
    assert record == root / module.RECORD_NAME
    assert list(scratch.iterdir()) == []

    # The next startup recovery is the one that restores the mutation.
    assert module._recover(record) is True
    assert target.read_bytes() == ORIGINAL
    assert not record.exists()
    assert (
        "recovered data.txt from an interrupted mutation"
        in capsys.readouterr().out
    )


# A kill during a restore leaves the mutation, the record and the active state.


@POSIX_ONLY
def test_a_kill_during_the_recover_restore_leaves_the_mutation_and_record(
    tmp_path, monkeypatch
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "pkg" / "thing.py"
    target.parent.mkdir()
    target.write_bytes(MUTATED)
    record = _plant_record(module, "pkg/thing.py")
    record_before = record.read_bytes()
    observed = _interrupt_a_restore_stage(module, monkeypatch)

    with pytest.raises(KeyboardInterrupt):
        module._recover(record)

    # The restore died in a stage sibling, so the target keeps the complete
    # mutation and the record stays for the next run. A direct write would
    # truncate the target, complete the restore and remove the record instead.
    assert len(observed) == 1
    assert observed[0].startswith(".thing.py.")
    assert observed[0].endswith(module.STAGE_SUFFIX)
    assert target.read_bytes() == MUTATED
    assert record.read_bytes() == record_before
    assert [
        path
        for path in target.parent.iterdir()
        if path.name.endswith(module.STAGE_SUFFIX)
    ] == []
    assert record.is_file()
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_a_kill_during_the_active_restore_leaves_the_mutation_and_state(
    tmp_path, monkeypatch
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(MUTATED)
    record = _plant_record(module, "data.txt")
    # The active triple is set by hand, as the SIGTERM child sets it, so this
    # reaches ``_restore_active`` rather than ``_mutate``'s own finally.
    monkeypatch.setattr(module, "_ACTIVE_RECORD", record)
    monkeypatch.setattr(module, "_ACTIVE_PATH", target)
    monkeypatch.setattr(module, "_ACTIVE_ORIGINAL", ORIGINAL)
    observed = _interrupt_a_restore_stage(module, monkeypatch)

    with pytest.raises(KeyboardInterrupt):
        module._restore_active()

    # The restore died before the rename, so the target keeps the complete
    # mutation and the active state and the record are still there.
    assert len(observed) == 1
    assert observed[0].startswith(".data.txt.")
    assert observed[0].endswith(module.STAGE_SUFFIX)
    assert target.read_bytes() == MUTATED
    assert module._ACTIVE_PATH == target
    assert module._ACTIVE_ORIGINAL == ORIGINAL
    assert module._ACTIVE_RECORD == record
    assert record.is_file()
    assert [
        path for path in root.iterdir() if path.name.endswith(module.STAGE_SUFFIX)
    ] == []


# A linked target is refused before the record or the target is written.

LINK_CASES = ("symlink", "hardlink")


@POSIX_ONLY
@pytest.mark.parametrize("case", LINK_CASES)
def test_a_linked_target_is_refused_with_exit_two(case, tmp_path, monkeypatch, capsys):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    referent = root / "real_source.py"
    referent.write_bytes(ORIGINAL)
    if case == "symlink":
        target = root / "fake_test.py"
        target.symlink_to("real_source.py")
    else:
        target = root / "fake_test.py"
        os.link(referent, target)
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    # This target is the stand-in test file, so the expected line only has to
    # resolve once in the mutated text: the writer refuses the linked target
    # before any run can report a bite.
    monkeypatch.setattr(
        module,
        "MUTATIONS",
        (
            (
                "test: the fake line changes",
                Path("fake_test.py"),
                0,
                "alpha\nbeta",
                "ALPHA\ngamma",
                "gamma",
            ),
        ),
    )
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr().out
    assert (
        f"FAIL: the mutation target {target} is not a regular file owned by "
        "this user with a single link" in output
    )
    # The refusal happens on the first mutation, so only the baseline ran and
    # the referent and the link are byte-identical and untied.
    assert len(calls) == 1
    assert referent.read_bytes() == ORIGINAL
    assert target.read_bytes() == ORIGINAL
    if case == "symlink":
        assert target.is_symlink()
        assert target.resolve() == referent.resolve()
    else:
        assert referent.stat().st_nlink == 2
        assert target.stat().st_nlink == 2
    assert [
        path for path in root.iterdir() if path.name.endswith(module.STAGE_SUFFIX)
    ] == []
    # The record is written before the target, so a refused write removes it:
    # nothing was mutated and the next run must not refuse a stale record.
    assert list(scratch.iterdir()) == []


# A name already at the stage path is refused, not written through.


@POSIX_ONLY
def test_a_symlink_at_the_stage_name_is_refused_with_exit_two(
    tmp_path, monkeypatch, capsys
):
    """Pin the exclusive create against a symlink at the stage name.

    The stage name is ``.<target>.<pid>-<serial>.durability-stage.tmp``, so
    anyone with checkout write access can predict it. ``Path.write_bytes`` used
    to follow a link planted there: the file outside the checkout received the
    mutated bytes and the target's mode, the target became the link, and the
    recovery restore then refused the linked target. The startup sweep leaves a
    symlink alone because only a regular sibling can be this harness's leftover,
    so the planted link reaches the exclusive create. That create raises
    ``FileExistsError``, the run refuses with a ``FAIL:`` line that names the
    stage path and exits 2, and the link, the outside file and the target are
    untouched.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake_test.py"
    target.write_bytes(ORIGINAL)
    before = target.stat()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(UNTOUCHED)
    monkeypatch.setattr(module, "_STAGE_SERIAL", itertools.count(7))
    stage = target.with_name(f".{target.name}.{os.getpid()}-7{module.STAGE_SUFFIX}")
    stage.symlink_to(outside)
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    # This target is the stand-in test file, so the expected line only has to
    # resolve once in the mutated text: the refusal happens before any bite.
    monkeypatch.setattr(
        module,
        "MUTATIONS",
        (
            (
                "test: the fake line changes",
                Path("fake_test.py"),
                0,
                "alpha\nbeta",
                "ALPHA\ngamma",
                "gamma",
            ),
        ),
    )
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr().out
    # The exploit this node pins: with the old direct write the link was
    # followed, so the outside file held the mutated bytes and the target had
    # become the link. These come first so a revert fails on the exploit.
    assert outside.read_bytes() == UNTOUCHED
    assert target.read_bytes() == ORIGINAL
    assert not target.is_symlink()
    assert stage.is_symlink()
    assert stage.resolve() == outside.resolve()
    assert f"FAIL: the stage path {stage} already exists" in output
    assert "a file or link is already there" in output
    # The mutation write never returned, so nothing was restored: a restore
    # here used to stage a fresh copy of the original and rename it onto the
    # target, which kept the bytes but replaced the inode and the mtime.
    after = target.stat()
    assert after.st_ino == before.st_ino
    assert after.st_mtime_ns == before.st_mtime_ns
    # Only the baseline ran: the refusal happens on the first mutation.
    assert len(calls) == 1
    # The record is written before the target is staged, so a refused stage
    # removes it: nothing was mutated and the next run must not restore.
    assert list(scratch.iterdir()) == []
    assert [
        path for path in root.iterdir() if path.name.endswith(module.STAGE_SUFFIX)
    ] == [stage]


@POSIX_ONLY
def test_a_hardlink_at_the_stage_name_is_refused_with_exit_two(
    tmp_path, monkeypatch, capsys
):
    """Pin the exclusive create against a hardlink at the stage name.

    The startup sweep removes an exact-shape regular sibling, so a hardlink
    planted before the run is reclaimed as a leftover before any write and never
    reaches the create. This node plants the link in the baseline stub, after
    the sweep and before the mutation, which is the state a concurrent actor can
    produce. The create raises ``FileExistsError`` and the run refuses with exit
    2, both names still point at one untouched inode, and the target keeps its
    own inode and mtime because the refused create is never restored.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake_test.py"
    target.write_bytes(ORIGINAL)
    before = target.stat()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(UNTOUCHED)
    monkeypatch.setattr(module, "_STAGE_SERIAL", itertools.count(7))
    stage = target.with_name(f".{target.name}.{os.getpid()}-7{module.STAGE_SUFFIX}")
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        if len(calls) == 1:
            # After the sweep and before the write: plant the link now.
            os.link(outside, stage)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(
            returncode=1,
            stdout="tests/test_docs_contract.py:1: AssertionError\n",
            stderr="",
        )

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    monkeypatch.setattr(
        module,
        "MUTATIONS",
        (
            (
                "test: the fake line changes",
                Path("fake_test.py"),
                0,
                "alpha\nbeta",
                "ALPHA\ngamma",
                "gamma",
            ),
        ),
    )
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 2
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr().out
    # Both names must still point at one untouched inode. The old direct
    # write followed the hardlink, so the outside file held the mutated bytes
    # and the link name was renamed onto the target; these come first so a
    # revert fails on the exploit.
    assert outside.read_bytes() == UNTOUCHED
    assert stage.read_bytes() == UNTOUCHED
    assert stage.stat().st_ino == outside.stat().st_ino
    assert outside.stat().st_nlink == 2
    assert target.read_bytes() == ORIGINAL
    assert f"FAIL: the stage path {stage} already exists" in output
    assert "a file or link is already there" in output
    # The mutation write never returned, so the restore is skipped and the
    # target keeps its inode and mtime. The old unconditional restore staged a
    # copy of the original over it, which kept the bytes and changed both.
    after = target.stat()
    assert after.st_ino == before.st_ino
    assert after.st_mtime_ns == before.st_mtime_ns
    # Only the baseline ran: the plant and the refusal both happen before any
    # mutation could be reported.
    assert len(calls) == 1
    assert list(scratch.iterdir()) == []
    assert [
        path for path in root.iterdir() if path.name.endswith(module.STAGE_SUFFIX)
    ] == [stage]


# A close error removes the stage before it is re-raised, and is not retried.


@POSIX_ONLY
def test_a_close_error_unlinks_the_stage_after_one_attempt(tmp_path, monkeypatch):
    """Pin that a close error removes the stage and is never retried.

    The close used to sit in a ``finally`` after the stage cleanup handlers, so
    an error from ``os.close`` escaped them and left the complete stage sibling
    beside the target. It now runs once inside the guarded block, so a close
    error unlinks the stage and then re-raises. It is not retried: a failed
    close may already have released the descriptor number, so a second call can
    close a descriptor another open in this process has since reused. This node
    fails every close of the stage descriptor, so a retry is refused again and
    counted, and it asserts the attempt count is one. Moving the close outside
    the cleanup leaves the stage sibling behind instead, which the stage
    assertion catches.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(ORIGINAL)
    before = target.stat()
    opened = []
    attempts = []
    real_fill = module._fill_stage
    real_close = os.close

    def observed_fill(stage, descriptor, data):
        opened.append(descriptor)
        return real_fill(stage, descriptor, data)

    def failing_close(descriptor):
        if opened and descriptor == opened[0]:
            attempts.append(descriptor)
            raise OSError("simulated close failure")
        return real_close(descriptor)

    monkeypatch.setattr(module, "_fill_stage", observed_fill)
    monkeypatch.setattr(os, "close", failing_close)

    with pytest.raises(OSError, match="simulated close failure"):
        module._write_atomic(target, MUTATED)

    # One attempt on the stage descriptor, and no second close: a retry would
    # add a second entry here even though its error is swallowed.
    assert len(opened) == 1
    assert attempts == [opened[0]]
    # The stage is gone, so the target is exactly as it was: same bytes, same
    # mode, same inode, same mtime, and no record was written by this call.
    assert target.read_bytes() == ORIGINAL
    after = target.stat()
    assert stat.S_IMODE(after.st_mode) == stat.S_IMODE(before.st_mode)
    assert after.st_ino == before.st_ino
    assert after.st_mtime_ns == before.st_mtime_ns
    assert [
        path for path in root.iterdir() if path.name.endswith(module.STAGE_SUFFIX)
    ] == []
    assert list(scratch.iterdir()) == []


# An interrupt on the close itself cannot leave the stage descriptor open.


@POSIX_ONLY
def test_an_interrupt_before_the_close_still_closes_the_stage(
    tmp_path, monkeypatch
):
    """Pin that the close is probed, not assumed, after an interrupt.

    ``close_attempted`` used to be set before ``os.close``, so an interrupt
    delivered between that assignment and the call made the cleanup believe the
    close ran, and the descriptor stayed open. The close now runs
    inside a guarded block, and the cleanup asks ``fstat`` whether the number is
    still open instead of trusting a flag: an interrupt that landed before the
    call leaves it open, so the cleanup closes it once, and a close that
    returned or failed is never repeated. This node raises
    ``KeyboardInterrupt`` from the first close of the mutation's stage
    descriptor before it closes anything, so the stage descriptor is left open,
    which is the state the old flag misread. The node probes the number with
    ``fstat`` immediately, before any other file is opened here, so an open
    number would be reported rather than hidden by reuse. The mutation's
    ``finally`` still restores the target, and no stage sibling or record
    survives.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    mutation = (
        "test: the fake line changes",
        Path("fake.txt"),
        0,
        "alpha\nbeta",
        "ALPHA\ngamma",
        "assert fake_value == 1",
    )
    staged = []
    interrupted = []
    real_fill = module._fill_stage
    real_close = os.close

    def observed_fill(stage, descriptor, data):
        if data == MUTATED:
            staged.append(descriptor)
        return real_fill(stage, descriptor, data)

    def interrupt_before_close(descriptor):
        # Only the mutation's own stage close is interrupted, and only once.
        # The restore's stage can land on the same number once the cleanup has
        # closed it, so a second call is allowed through.
        if staged and descriptor == staged[0] and not interrupted:
            interrupted.append(descriptor)
            raise KeyboardInterrupt("simulated interrupt on the close")
        return real_close(descriptor)

    monkeypatch.setattr(module, "_fill_stage", observed_fill)
    monkeypatch.setattr(os, "close", interrupt_before_close)

    with pytest.raises(KeyboardInterrupt):
        module._mutate(mutation, sys.executable, scratch / "pycache", 1)

    assert interrupted == staged
    # The cleanup closed the number the interrupted call never released, so the
    # probe runs on a released number and raises EBADF.
    with pytest.raises(OSError) as released:
        os.fstat(interrupted[0])
    assert released.value.errno == errno.EBADF
    assert target.read_bytes() == ORIGINAL
    assert not module._record_path().exists()
    assert [p for p in root.iterdir() if p.name.endswith(module.STAGE_SUFFIX)] == []
    assert list(scratch.iterdir()) == []
    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None


# A refused stage removal cannot leave the stage descriptor open.


@POSIX_ONLY
def test_a_refused_stage_removal_still_closes_the_stage(tmp_path, monkeypatch):
    """Pin that the cleanup closes the stage before it removes the sibling.

    The cleanup used to remove the sibling first, so a fill error beside a
    parent that is not writable made ``unlink`` raise ``PermissionError``
    before the probe and the close, and the stage descriptor stayed open. The
    close now runs first, so the interrupted write leaves no descriptor open
    even when the removal is refused. This node chmods the parent to ``0500``
    after the exclusive create and raises from the fill, then probes the stage
    number with ``fstat`` before anything else opens a file here, so a leaked
    number is reported rather than hidden by reuse. The refused sibling waits
    for the startup sweep, which removes it once the parent is writable again,
    the target keeps its bytes, inode, mode and mtime, and the fill error is
    still the one raised. Root ignores the mode bits, so the node skips there.
    """
    if os.geteuid() == 0:
        pytest.skip("root ignores the parent's mode bits")
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(ORIGINAL)
    target.chmod(0o640)
    before = target.stat()
    monkeypatch.setattr(module, "TEST", Path("data.txt"))
    monkeypatch.setattr(module, "_STAGE_SERIAL", itertools.count(4))
    stage = target.with_name(f".{target.name}.{os.getpid()}-4{module.STAGE_SUFFIX}")
    opened = []

    def refusing_fill(staged, descriptor, data):
        opened.append(descriptor)
        root.chmod(0o500)
        raise OSError("simulated fill failure")

    monkeypatch.setattr(module, "_fill_stage", refusing_fill)

    with pytest.raises(OSError, match="simulated fill failure"):
        module._write_atomic(target, MUTATED)

    # The probe runs before any other open here, so the number is the stage's.
    assert len(opened) == 1
    with pytest.raises(OSError) as released:
        os.fstat(opened[0])
    assert released.value.errno == errno.EBADF
    # The refused removal cannot touch the target and writes no record.
    assert target.read_bytes() == ORIGINAL
    after = target.stat()
    assert stat.S_IMODE(after.st_mode) == stat.S_IMODE(before.st_mode)
    assert after.st_ino == before.st_ino
    assert after.st_mtime_ns == before.st_mtime_ns
    assert not module._record_path().exists()
    # The removal really was refused, and the sweep clears what it left.
    assert stage.exists()
    root.chmod(0o700)
    module._sweep_stage_temporaries()
    assert [p for p in root.iterdir() if p.name.endswith(module.STAGE_SUFFIX)] == []
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_a_normal_mutation_run_completes_and_keeps_the_mode(
    tmp_path, monkeypatch, capsys
):
    """Pin that the exclusive stage create still lets an ordinary run finish.

    The stage is created at ``0600`` and ``fchmod``ed to the target's bits
    through its descriptor, so a run whose only mutation bites completes, the
    target comes back byte for byte with its mode, no stage sibling survives and
    no record is left. The ``0660`` target is not reachable through the default
    umask, so a stage that kept its create mode would be visibly widened.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    target.chmod(0o660)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        if len(calls) == 1:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(
            returncode=1,
            stdout="tests/test_docs_contract.py:1: AssertionError\n",
            stderr="",
        )

    monkeypatch.setattr(module, "_run", stub)
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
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
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 0
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr().out
    assert "baseline: green" in output
    assert "test: the fake line changes: bites" in output
    assert "PASS: baseline green and all 1 mutations bite" in output
    assert len(calls) == 2
    assert target.read_bytes() == ORIGINAL
    assert stat.S_IMODE(target.stat().st_mode) == 0o660
    assert list(scratch.iterdir()) == []
    assert [
        path for path in root.iterdir() if path.name.endswith(module.STAGE_SUFFIX)
    ] == []


# A staged write keeps the target's mode.


@POSIX_ONLY
def test_a_staged_write_and_a_restore_keep_the_target_mode(tmp_path, monkeypatch):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "pkg" / "thing.py"
    target.parent.mkdir()
    target.write_bytes(ORIGINAL)
    target.chmod(0o600)

    # This node is the mode pin. A mutation write through the stage sibling
    # must not swap in the mode the sibling was created with, which the default
    # umask would widen, and removing the stage chmod in ``_write_atomic``
    # fails the next assertion.
    module._write_atomic(target, MUTATED)

    assert target.read_bytes() == MUTATED
    assert stat.S_IMODE(target.stat().st_mode) == 0o600

    record = _plant_record(module, "pkg/thing.py")
    assert module._recover(record) is True

    # This restore assertion is a behaviour check only: a restore keeps the
    # target's mode. It does not pin the restore's staging, because the two
    # writes share the one stage chmod and a ``_recover`` reverted to a direct
    # write keeps the mode as well. The two interrupt nodes carry that pin.
    assert target.read_bytes() == ORIGINAL
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert not record.exists()

    # The execute bit is part of the same mode and survives the same write, so
    # this second write is also a mode pin.
    target.chmod(0o751)
    module._write_atomic(target, MUTATED)

    assert stat.S_IMODE(target.stat().st_mode) == 0o751

    # The execute bit survives a restore too, but this assertion is again a
    # behaviour check: the restore-staging pin stays with the interrupt nodes.
    record = _plant_record(module, "pkg/thing.py")
    assert module._recover(record) is True

    assert target.read_bytes() == ORIGINAL
    assert stat.S_IMODE(target.stat().st_mode) == 0o751
    assert not record.exists()


# A kill during the staged write leaves the target alone.


@POSIX_ONLY
def test_a_kill_during_the_staged_write_leaves_the_original_intact(
    tmp_path, monkeypatch
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    mutation = (
        "test: the fake line changes",
        Path("fake.txt"),
        0,
        "alpha\nbeta",
        "ALPHA\ngamma",
        "assert fake_value == 1",
    )
    observed = []
    real_fill = module._fill_stage

    def interrupted_fill(stage, descriptor, data):
        # The mutated bytes only ever land in a stage sibling, so a kill here
        # leaves the target untouched. A direct write would truncate the target
        # instead, never reach this seam, and let the mutate call return.
        if data == MUTATED:
            observed.append((Path(stage).name, target.read_bytes()))
            os.write(descriptor, data[: len(data) // 2])
            raise KeyboardInterrupt("simulated kill during the staged write")
        return real_fill(stage, descriptor, data)

    monkeypatch.setattr(module, "_fill_stage", interrupted_fill)

    with pytest.raises(KeyboardInterrupt):
        module._mutate(mutation, sys.executable, scratch / "pycache", 1)

    assert len(observed) == 1
    name, before = observed[0]
    assert name.startswith(".fake.txt.")
    assert name.endswith(module.STAGE_SUFFIX)
    assert before == ORIGINAL
    assert target.read_bytes() == ORIGINAL
    assert not module._record_path().exists()
    assert [p for p in root.iterdir() if p.name.endswith(module.STAGE_SUFFIX)] == []


# An interrupt after the rename restores, because the restore is the default.


@POSIX_ONLY
def test_an_interrupt_after_the_rename_restores_the_target(tmp_path, monkeypatch):
    """Pin the default restore against an interrupt right after the rename.

    ``os.replace`` is patched to perform the real rename and then raise. CPython
    runs a pending handler as a builtin returns, so this is the window in which
    a ``KeyboardInterrupt`` lands after the mutated bytes are already in the
    target and before the old ``replaced = True`` line could run. With that flag
    the restore was skipped and the record was cleared, leaving the mutation
    with nothing to recover it. The restore is now the default and only the
    exclusive create's refusal skips it, so the target comes back byte for byte
    and the record and any stage sibling are gone. The interrupt stays an
    interrupt: it is re-raised after the restore.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    mutation = (
        "test: the fake line changes",
        Path("fake.txt"),
        0,
        "alpha\nbeta",
        "ALPHA\ngamma",
        "assert fake_value == 1",
    )
    real_replace = module.os.replace
    renamed = []

    def interrupt_after_rename(source, destination):
        real_replace(source, destination)
        # Only the mutation write is interrupted. The restore renames its own
        # stage over the same target and must be allowed to finish, so the hook
        # fires once, on the first stage that lands on the target.
        if (
            not renamed
            and Path(source).name.endswith(module.STAGE_SUFFIX)
            and Path(destination) == target
        ):
            renamed.append(Path(source).name)
            raise KeyboardInterrupt("simulated interrupt after the rename")

    monkeypatch.setattr(module.os, "replace", interrupt_after_rename)

    with pytest.raises(KeyboardInterrupt):
        module._mutate(mutation, sys.executable, scratch / "pycache", 1)

    # The rename happened before the interrupt, so the target held the mutated
    # bytes at that point; the record was on disk too. The requirement is the
    # target restored or the record kept, and this implementation restores.
    assert len(renamed) == 1
    assert renamed[0].startswith(".fake.txt.")
    assert target.read_bytes() == ORIGINAL
    assert not module._record_path().exists()
    assert [p for p in root.iterdir() if p.name.endswith(module.STAGE_SUFFIX)] == []
    assert module._ACTIVE_PATH is None
    assert module._ACTIVE_ORIGINAL is None
    assert module._ACTIVE_RECORD is None


# A real kill, then the next run restores.


@POSIX_ONLY
def test_a_real_kill_leaves_a_record_and_the_next_run_restores(
    tmp_path, monkeypatch, capsys
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(ORIGINAL)
    expectation = root / "fake_test.py"
    expectation.write_text("assert fake_value == 1\n", encoding="utf-8")
    script = tmp_path / "kill_child.py"
    script.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import sys
            import tempfile
            from pathlib import Path

            HARNESS = {str(DURABILITY)!r}
            ROOT = {str(root)!r}
            SCRATCH = {str(scratch)!r}
            ORIGINAL = {ORIGINAL!r}
            MUTATED = {MUTATED!r}
            MUTATION = (
                "test: the fake line changes",
                Path("data.txt"),
                0,
                "alpha\\nbeta\\n",
                "ALPHA\\ngamma\\n",
                "assert fake_value == 1",
            )

            spec = importlib.util.spec_from_file_location("durability_child", HARNESS)
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_child"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path(ROOT)
            harness.TEST = Path("fake_test.py")
            tempfile.tempdir = SCRATCH
            target = Path(ROOT) / "data.txt"
            record = harness._record_path()
            write_bytes = Path.write_bytes

            def guarded_write(self, data):
                if data == MUTATED:
                    # The record has to be on disk before the mutation is
                    # written anywhere, stage sibling or target, or a kill at
                    # this point would leave nothing to restore.
                    assert record.is_file(), "mutation written before the record"
                return write_bytes(self, data)

            Path.write_bytes = guarded_write
            harness._mutate(MUTATION, sys.executable, Path(SCRATCH) / "pycache", 1)
            """
        ),
        encoding="utf-8",
    )
    environment = os.environ | {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": str(scratch / "pycache"),
        # The hook makes the child SIGKILL itself inside ``_mutate``, after the
        # record and the mutated bytes are on disk.
        "DURABILITY_MUTATION_KILL_AFTER_WRITE": "1",
    }

    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=120,
        env=environment,
        check=False,
    )

    assert result.returncode in (-signal.SIGKILL, 128 + signal.SIGKILL), (
        result.stdout + result.stderr
    )
    record = module._record_path()
    assert record.is_file()
    payload = json.loads(record.read_text(encoding="utf-8"))
    assert payload["root"] == str(root)
    entry = payload["files"][0]
    assert entry["path"] == "data.txt"
    assert base64.b64decode(entry["original"]) == ORIGINAL
    assert base64.b64decode(entry["mutated"]) == MUTATED
    # The staged write means the target holds the original or the complete
    # mutation, never a prefix, and the hook fires after the rename.
    assert target.read_bytes() == MUTATED
    assert [p for p in root.iterdir() if p.name.endswith(module.STAGE_SUFFIX)] == []

    assert module._recover(record) is True

    assert target.read_bytes() == ORIGINAL
    assert not record.exists()
    assert (
        "recovered data.txt from an interrupted mutation"
        in capsys.readouterr().out
    )



# The run lock: one run per checkout, enforced by the kernel.

_CHILD_ENVIRONMENT = os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}


def _lock_is_held(path):
    """Whether a second open of ``path`` is refused the flock, from this process.

    ``flock`` is per open file description, so a second descriptor sees the
    lock the harness holds through its own, and the answer is a real probe
    rather than a reading of harness state.
    """
    import fcntl

    try:
        descriptor = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    else:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        return False
    finally:
        os.close(descriptor)


def _write_runner_child(path, root, go):
    """Write a child that runs the harness with a stubbed focused test run."""
    path.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import sys
            import time
            import types
            from pathlib import Path

            HARNESS = {str(DURABILITY)!r}
            ROOT = {str(root)!r}
            GO = {str(go)!r}

            spec = importlib.util.spec_from_file_location("durability_child", HARNESS)
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_child"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path(ROOT)
            harness.TEST = Path("fake_test.py")
            harness.MUTATIONS = (
                (
                    "test: the fake line changes",
                    Path("fake.txt"),
                    0,
                    "alpha\\nbeta",
                    "ALPHA\\ngamma",
                    "gamma",
                ),
            )

            def runner(interpreter, pycache):
                if harness._ACTIVE_RECORD is None:
                    print("call: baseline", flush=True)
                    time.sleep(0.4)
                    return types.SimpleNamespace(returncode=0, stdout="", stderr="")
                print("call: bite", flush=True)
                time.sleep(0.4)
                return types.SimpleNamespace(
                    returncode=1,
                    stdout="tests/test_docs_contract.py:3: AssertionError\\n",
                    stderr="",
                )

            harness._run = runner
            deadline = time.time() + 30
            while not Path(GO).exists():
                if time.time() > deadline:
                    raise SystemExit(3)
                time.sleep(0.005)
            raise SystemExit(harness.main([]))
            """
        ),
        encoding="utf-8",
    )


@POSIX_ONLY
def test_two_runs_with_different_tmpdir_leave_one_run_and_one_refusal(tmp_path):
    """Two runs of one checkout, under different TMPDIR values, cannot both run.

    The lock and the record are derived from ``REPO_ROOT`` alone, so the temp
    directory a run is given cannot move either path. Both children wait for one
    go file and then start together; exactly one runs its baseline and mutation
    loop, and the other is refused with exit 2 and a ``FAIL:`` line naming the
    lock path.
    """
    module = _load_harness()
    root = tmp_path / "repo"
    root.mkdir()
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    (root / "fake_test.py").write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    for name in ("tmpA", "tmpB"):
        (tmp_path / name).mkdir()
    go = tmp_path / "go"
    script = tmp_path / "runner_child.py"
    _write_runner_child(script, root, go)

    children = [
        subprocess.Popen(
            [sys.executable, str(script)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=_CHILD_ENVIRONMENT | {"TMPDIR": str(tmp_path / name)},
        )
        for name in ("tmpA", "tmpB")
    ]
    go.write_text("go", encoding="utf-8")
    outputs = [child.communicate(timeout=180)[0] for child in children]
    codes = [child.returncode for child in children]

    assert sorted(codes) == [0, 2], outputs
    winner = 0 if codes[0] == 0 else 1
    loser = 1 - winner
    lock = root / module.LOCK_NAME
    assert "call: baseline" in outputs[winner]
    assert "call: bite" in outputs[winner]
    assert "call: baseline" not in outputs[loser]
    assert (
        f"FAIL: another durability run holds the run lock {lock}" in outputs[loser]
    )
    assert target.read_bytes() == ORIGINAL
    assert not (root / module.RECORD_NAME).exists()
    # The lock file is left in place and free, and each TMPDIR is clean.
    assert lock.is_file()
    assert _lock_is_held(lock) is False
    assert list((tmp_path / "tmpA").iterdir()) == []
    assert list((tmp_path / "tmpB").iterdir()) == []


@POSIX_ONLY
def test_a_fifo_at_the_lock_path_is_refused_without_hanging(tmp_path):
    """A FIFO at the lock path is refused by type, never opened for a read."""
    module = _load_harness()
    root = tmp_path / "repo"
    root.mkdir()
    temp = tmp_path / "tmp"
    temp.mkdir()
    lock = root / module.LOCK_NAME
    os.mkfifo(lock)
    script = tmp_path / "fifo_child.py"
    script.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import sys
            from pathlib import Path

            spec = importlib.util.spec_from_file_location("durability_child", {str(DURABILITY)!r})
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_child"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path({str(root)!r})
            raise SystemExit(harness.main([]))
            """
        ),
        encoding="utf-8",
    )

    completed = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=60,
        env=_CHILD_ENVIRONMENT | {"TMPDIR": str(temp)},
        check=False,
    )

    assert completed.returncode == 2, completed.stdout + completed.stderr
    assert (
        f"FAIL: the run lock {lock} is not a regular file" in completed.stdout
    )
    assert list(temp.iterdir()) == []
    assert stat.S_ISFIFO(lock.lstat().st_mode)
    assert not (root / module.RECORD_NAME).exists()


@POSIX_ONLY
def test_a_real_lock_holder_refuses_the_run_with_exit_two(
    tmp_path, monkeypatch, capsys
):
    """A real child holding the flock refuses this run, before any record.

    The holder is a separate process, so its lock is visible through the kernel
    rather than through any state this process could read. The refusal comes
    before the recovery and the baseline, so no record and no cache directory
    are written.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    lock = module._lock_path()
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import fcntl, os, sys, time\n"
                "descriptor = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)\n"
                "fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                "print('holding', flush=True)\n"
                "time.sleep(120)\n"
            ),
            str(lock),
        ],
        stdout=subprocess.PIPE,
        text=True,
        env=_CHILD_ENVIRONMENT,
    )
    assert holder.stdout is not None
    assert holder.stdout.readline().strip() == "holding"
    try:
        previous = signal.getsignal(signal.SIGTERM)
        try:
            assert module.main([]) == 2
        finally:
            signal.signal(signal.SIGTERM, previous)

        output = capsys.readouterr().out
        assert f"FAIL: another durability run holds the run lock {lock}" in output
        assert not module._record_path().exists()
        assert list(scratch.iterdir()) == []
    finally:
        holder.kill()
        holder.wait()


@POSIX_ONLY
def test_a_sigkill_leaves_the_lock_free_and_the_next_run_restores(
    tmp_path, monkeypatch, capsys
):
    """A killed run leaves the record and a free lock, and the next run restores.

    The child SIGKILLs itself through the in-tree hook after the record and the
    mutation are on disk, so the kernel drops its lock. The next run must take
    the lock with no reclaim message, restore the target, remove the record and
    finish its mutation loop.
    """
    module = _load_harness()
    root = tmp_path / "repo"
    scratch = tmp_path / "scratch"
    root.mkdir()
    scratch.mkdir()
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    (root / "fake_test.py").write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    go = tmp_path / "go"
    go.write_text("go", encoding="utf-8")
    script = tmp_path / "kill_child.py"
    _write_runner_child(script, root, go)

    killed = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=120,
        env=_CHILD_ENVIRONMENT
        | {"TMPDIR": str(scratch), "DURABILITY_MUTATION_KILL_AFTER_WRITE": "1"},
        check=False,
    )

    assert killed.returncode in (-signal.SIGKILL, 128 + signal.SIGKILL)
    record = root / module.RECORD_NAME
    lock = root / module.LOCK_NAME
    assert record.is_file()
    assert target.read_bytes() == MUTATED
    assert lock.is_file()
    assert _lock_is_held(lock) is False

    monkeypatch.setattr(module, "REPO_ROOT", root)
    monkeypatch.setattr(module.tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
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
                "gamma",
            ),
        ),
    )
    calls = []

    def stub(interpreter, pycache):
        calls.append(1)
        if len(calls) == 1:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(
            returncode=1,
            stdout="tests/test_docs_contract.py:3: AssertionError\n",
            stderr="",
        )

    monkeypatch.setattr(module, "_run", stub)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 0
    finally:
        signal.signal(signal.SIGTERM, previous)

    output = capsys.readouterr().out
    assert "recovered fake.txt from an interrupted mutation" in output
    assert "reclaim" not in output
    assert len(calls) == 2
    assert target.read_bytes() == ORIGINAL
    assert not record.exists()
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_a_sigterm_mid_mutation_leaves_no_record_and_a_free_lock(tmp_path):
    """A real ``SIGTERM`` mid-mutation restores, removes the record and frees the lock.

    The child runs ``main``, so the handler is the harness's own and the lock is
    closed by its ``finally``. Its stubbed runner reports whether the record and
    the lock are live while the mutation is in flight, then signals itself. Both
    the record and the lock must be gone or free when the process exits, and the
    lock file must still be in place.
    """
    module = _load_harness()
    root = tmp_path / "repo"
    root.mkdir()
    (tmp_path / "tmp").mkdir()
    target = root / "fake.txt"
    target.write_bytes(ORIGINAL)
    (root / "fake_test.py").write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    script = tmp_path / "sigterm_child.py"
    script.write_text(
        textwrap.dedent(
            f"""\
            import importlib.util
            import os
            import signal
            import sys
            import types
            from pathlib import Path

            HARNESS = {str(DURABILITY)!r}
            ROOT = {str(root)!r}

            spec = importlib.util.spec_from_file_location("durability_child", HARNESS)
            assert spec is not None and spec.loader is not None
            harness = importlib.util.module_from_spec(spec)
            sys.modules["durability_child"] = harness
            spec.loader.exec_module(harness)
            harness.REPO_ROOT = Path(ROOT)
            harness.TEST = Path("fake_test.py")
            harness.MUTATIONS = (
                (
                    "test: the fake line changes",
                    Path("fake.txt"),
                    0,
                    "alpha\\nbeta",
                    "ALPHA\\ngamma",
                    "gamma",
                ),
            )

            def runner(interpreter, pycache):
                if harness._ACTIVE_RECORD is None:
                    return types.SimpleNamespace(returncode=0, stdout="", stderr="")
                print(
                    "in flight: "
                    f"lock={{harness._lock_path().is_file()}} "
                    f"record={{harness._record_path().exists()}}",
                    flush=True,
                )
                os.kill(os.getpid(), signal.SIGTERM)
                print("the handler returned instead of exiting")

            harness._run = runner
            harness.main([])
            print("the run returned instead of exiting")
            """
        ),
        encoding="utf-8",
    )

    completed = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=120,
        env=_CHILD_ENVIRONMENT | {"TMPDIR": str(tmp_path / "tmp")},
        check=False,
    )

    assert completed.returncode == 2, completed.stdout + completed.stderr
    assert "in flight: lock=True record=True" in completed.stdout
    assert (
        f"FAIL: terminated during a mutation; restored {target} byte for byte"
        in completed.stdout
    )
    assert "returned instead of exiting" not in completed.stdout
    assert target.read_bytes() == ORIGINAL
    assert not (root / module.RECORD_NAME).exists()
    assert (root / module.LOCK_NAME).is_file()
    assert _lock_is_held(root / module.LOCK_NAME) is False


@POSIX_ONLY
def test_the_lock_is_held_across_the_recovery_and_the_baseline(
    tmp_path, monkeypatch
):
    """The lock is held at the recovery and again at the baseline, in that order.

    A second descriptor cannot take the lock while the run holds it, so each
    recorded probe answers whether the lock is held at that step. The probe is
    false before ``main`` and after it returns, so the two true answers are the
    run's own hold and not an artefact of the probe.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    lock = module._lock_path()
    lock.touch()
    (root / "fake_test.py").write_text("alpha\n", encoding="utf-8")
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    monkeypatch.setattr(module, "MUTATIONS", ())
    assert _lock_is_held(lock) is False

    order = []
    real_recover = module._recover

    def probing_recover(record_path):
        order.append(("recover", _lock_is_held(lock)))
        return real_recover(record_path)

    def probing_run(interpreter, pycache):
        order.append(("baseline", _lock_is_held(lock)))
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "_recover", probing_recover)
    monkeypatch.setattr(module, "_run", probing_run)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 0
    finally:
        signal.signal(signal.SIGTERM, previous)

    assert [name for name, _ in order] == ["recover", "baseline"]
    assert [held for _, held in order] == [True, True]
    assert _lock_is_held(lock) is False
    assert lock.is_file()
    assert list(scratch.iterdir()) == []


@POSIX_ONLY
def test_the_lock_and_record_follow_the_git_dir_file_or_bare_root(tmp_path, monkeypatch):
    """The lock lives in the Git directory, a worktree's gitdir, or the bare root.

    A checkout with a ``.git`` directory uses it; a linked worktree whose
    ``.git`` is a ``gitdir:`` file uses that worktree's own directory; and a
    copied tree with no ``.git`` locks at its root, never in the temp directory.
    The ``gitdir:`` parsing keeps a leading space in the path, as Git does, and
    refuses an empty or space-less marker instead of reading it as the root. The
    run's temp directory is this fixture's, and a sentinel cache directory in a
    different one must survive the startup sweep.
    """
    module = _load_harness()

    bare = tmp_path / "bare"
    bare.mkdir()
    monkeypatch.setattr(module, "REPO_ROOT", bare)
    assert module._lock_path() == bare / module.LOCK_NAME
    assert module._record_path() == bare / module.RECORD_NAME

    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / ".git").mkdir()
    monkeypatch.setattr(module, "REPO_ROOT", plain)
    assert module._lock_path() == plain / ".git" / module.LOCK_NAME
    assert module._record_path() == plain / ".git" / module.RECORD_NAME

    worktree = tmp_path / "worktree"
    worktree.mkdir()
    gitdir = tmp_path / "main" / ".git" / "worktrees" / "worktree"
    gitdir.mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
    monkeypatch.setattr(module, "REPO_ROOT", worktree)
    assert module._lock_path() == gitdir / module.LOCK_NAME
    assert module._record_path() == gitdir / module.RECORD_NAME

    # A path that begins with a space keeps it: the prefix is "gitdir: " and
    # only trailing whitespace is trimmed, which is how Git reads the file.
    spaced = tmp_path / "spaced"
    spaced.mkdir()
    (spaced / " spaced").mkdir()
    (spaced / ".git").write_text("gitdir:  spaced\n", encoding="utf-8")
    monkeypatch.setattr(module, "REPO_ROOT", spaced)
    assert module._lock_path() == spaced / " spaced" / module.LOCK_NAME

    # Trailing spaces belong to the path and are kept: only terminal CR and LF
    # bytes are removed.
    trailing = tmp_path / "trailing"
    trailing.mkdir()
    (trailing / " spaced  ").mkdir()
    (trailing / ".git").write_text("gitdir:  spaced  \n", encoding="utf-8")
    monkeypatch.setattr(module, "REPO_ROOT", trailing)
    assert module._lock_path() == trailing / " spaced  " / module.LOCK_NAME

    # An empty marker, an empty path and a missing space are refused, not read
    # as the checkout root.
    monkeypatch.setattr(module, "REPO_ROOT", spaced)
    for marker_text in ("gitdir:\n", "gitdir: \n", "gitdir:/nowhere\n"):
        (spaced / ".git").write_text(marker_text, encoding="utf-8")
        with pytest.raises(module.HarnessError) as raised:
            module._lock_path()
        assert f"the .git file at {spaced / '.git'}" in str(raised.value)

    monkeypatch.setattr(module, "REPO_ROOT", bare)
    temp = tmp_path / "tmp"
    temp.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    sentinel = other / "durability-pycache-sentinel"
    sentinel.mkdir()
    monkeypatch.setattr(module.tempfile, "tempdir", str(temp))
    (bare / "fake_test.py").write_text("alpha\n", encoding="utf-8")
    monkeypatch.setattr(module, "TEST", Path("fake_test.py"))
    monkeypatch.setattr(module, "MUTATIONS", ())
    observed_temp = []

    def stub(interpreter, pycache):
        observed_temp.append(module.tempfile.gettempdir())
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "_run", stub)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        assert module.main([]) == 0
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert (bare / module.LOCK_NAME).is_file()
    assert not (bare / module.RECORD_NAME).exists()
    # The run's temp root is this fixture's, so its cache sweep cannot reach the
    # sentinel in the sibling directory or another checkout's temporaries.
    assert observed_temp == [str(temp)]
    assert sentinel.is_dir()
    assert list(temp.iterdir()) == []


@POSIX_ONLY
def test_the_lock_descriptor_is_not_inherited_and_a_setup_failure_frees_it(
    tmp_path, monkeypatch
):
    """The lock descriptor is not inherited, and a setup failure leaves no lock.

    ``os.open`` returns a descriptor Python does not inherit, so the redundant
    call that could fail after the flock is gone. A failure while the descriptor
    is inspected closes it before the lock is taken, names the lock, and leaves
    it free; an ``OSError`` from ``fstat`` stands in for any setup failure.
    """
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    lock = module._lock_path()
    descriptor = module._acquire_lock(lock)
    try:
        assert os.get_inheritable(descriptor) is False
        assert _lock_is_held(lock) is True
    finally:
        module._release_lock(descriptor)
    assert _lock_is_held(lock) is False

    class FailingFstat:
        """The harness's own ``os``, with ``fstat`` failing and ``close`` recorded."""

        def __init__(self):
            self.opened = []
            self.closed = []

        def __getattr__(self, name):
            return getattr(os, name)

        def open(self, *args, **kwargs):
            descriptor = os.open(*args, **kwargs)
            self.opened.append(descriptor)
            return descriptor

        def fstat(self, descriptor):
            raise OSError("the descriptor cannot be inspected")

        def close(self, descriptor):
            self.closed.append(descriptor)
            os.close(descriptor)

    # The proxy replaces the harness module's ``os`` only. Patching the real
    # module would also break pytest's capture teardown, which calls ``fstat``.
    proxy = FailingFstat()
    monkeypatch.setattr(module, "os", proxy)
    with pytest.raises(module.HarnessError) as raised:
        module._acquire_lock(lock)
    assert f"the run lock {lock} cannot be inspected" in str(raised.value)
    # The descriptor opened before the failure is closed, not leaked, so the
    # refusal cannot leave a lock behind or lose a descriptor.
    assert proxy.opened
    assert proxy.closed == proxy.opened
    assert _lock_is_held(lock) is False


@POSIX_ONLY
def test_a_separate_git_dir_with_an_embedded_newline_resolves_like_git(
    tmp_path, monkeypatch
):
    """A gitdir path with an interior newline is kept whole, as Git keeps it.

    ``git init --separate-git-dir`` can name a directory with a newline in it.
    The marker then holds that newline inside the path and one more at the end,
    so only the terminal CR and LF bytes may be removed. Git is asked for the
    directory it resolves so the assertion is against Git's own answer.
    """
    module = _load_harness()
    gitdir = tmp_path / "line\nbreak"
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    environment = os.environ | {
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    subprocess.run(
        ["git", "init", "--separate-git-dir", str(gitdir), str(checkout)],
        capture_output=True,
        text=True,
        check=True,
        env=environment,
    )
    marker = (checkout / ".git").read_bytes()
    assert b"\n" in marker[len(b"gitdir: "):].rstrip(b"\r\n")

    discovered = subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "--absolute-git-dir"],
        capture_output=True,
        text=True,
        check=True,
        env=environment,
    )
    expected = Path(discovered.stdout.rstrip("\r\n"))
    assert "\n" in expected.name

    monkeypatch.setattr(module, "REPO_ROOT", checkout)
    assert module._lock_path() == expected / module.LOCK_NAME
    assert module._record_path() == expected / module.RECORD_NAME
