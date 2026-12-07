"""Fixtures for the durability harness's SIGKILL recovery record.

The harness writes a record before every mutation, and a later run uses it to
restore the file a kill left mutated, to clear the record when the file already
holds the original, and to refuse when a person edited the file in between.
Those branches used to have no merged fixture, so deleting any one of them left
every check green.

This module loads the harness by path, the way the row 13 check loads the
counts tool, and points its ``REPO_ROOT`` and temp directory at each test's
``tmp_path``, so the real tree and the real system temp are never touched. It
is POSIX only because the record keeps the single-link regular-file entry rule
and the last node delivers a real ``SIGKILL`` to a child, which Windows cannot
do; the reference collection is POSIX and the qualification record states that.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import signal
import stat
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DURABILITY = ROOT / "scripts" / "check_durability_mutations.py"

POSIX_ONLY = pytest.mark.skipif(
    os.name != "posix", reason="the durability harness is POSIX only"
)

ORIGINAL = b"alpha\nbeta\n"
MUTATED = b"alpha\ngamma\n"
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
    assert sorted(path.name for path in scratch.iterdir()) == [record.name]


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
def test_an_original_file_only_clears_the_record(tmp_path, monkeypatch):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "pkg" / "thing.py"
    target.parent.mkdir()
    target.write_bytes(ORIGINAL)
    record = _plant_record(module, "pkg/thing.py")

    assert module._recover(record) is True

    assert target.read_bytes() == ORIGINAL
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
    assert (
        f"warning: restoring nothing and leaving the record {record} in place"
        in output
    )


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
    target = None
    if case == "parent-escape":
        relative = Path("../outside.txt")
        target = outside
    elif case == "absolute":
        relative = outside
        target = outside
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

    with pytest.raises(module.HarnessError):
        module._recover(record)

    assert record.read_bytes() == record_before
    if case == "fifo":
        assert stat.S_ISFIFO(target.lstat().st_mode)
    elif target is not None:
        assert target.read_bytes() == UNTOUCHED
    if case == "hardlink":
        assert (root / "real.txt").read_bytes() == UNTOUCHED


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
                "beta",
                "gamma",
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


# A real kill, then the next run restores.


@POSIX_ONLY
def test_a_real_kill_leaves_a_record_and_the_next_run_restores(
    tmp_path, monkeypatch, capsys
):
    module = _load_harness()
    root, scratch = _isolate(module, tmp_path, monkeypatch)
    target = root / "data.txt"
    target.write_bytes(ORIGINAL)
    script = tmp_path / "kill_child.py"
    script.write_text(
        "import importlib.util, os, signal, sys, tempfile\n"
        "from pathlib import Path\n"
        f"HARNESS = {str(DURABILITY)!r}\n"
        f"ROOT = {str(root)!r}\n"
        f"SCRATCH = {str(scratch)!r}\n"
        f"ORIGINAL = {ORIGINAL!r}\n"
        f"MUTATED = {MUTATED!r}\n"
        "spec = importlib.util.spec_from_file_location('durability_child', HARNESS)\n"
        "assert spec is not None and spec.loader is not None\n"
        "harness = importlib.util.module_from_spec(spec)\n"
        "sys.modules['durability_child'] = harness\n"
        "spec.loader.exec_module(harness)\n"
        "harness.REPO_ROOT = Path(ROOT)\n"
        "tempfile.tempdir = SCRATCH\n"
        "harness._write_record(\n"
        "    harness._record_path(), Path('data.txt'), ORIGINAL, MUTATED\n"
        ")\n"
        "(Path(ROOT) / 'data.txt').write_bytes(MUTATED)\n"
        "os.kill(os.getpid(), signal.SIGKILL)\n",
        encoding="utf-8",
    )
    environment = os.environ | {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": str(scratch / "pycache"),
    }

    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=120,
        env=environment,
        check=False,
    )

    assert result.returncode in (-signal.SIGKILL, 128 + signal.SIGKILL)
    record = module._record_path()
    assert record.is_file()
    assert target.read_bytes() == MUTATED

    assert module._recover(record) is True

    assert target.read_bytes() == ORIGINAL
    assert not record.exists()
    assert (
        "recovered data.txt from an interrupted mutation"
        in capsys.readouterr().out
    )
