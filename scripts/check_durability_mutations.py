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
mutation the harness writes a recovery record to the system temp directory,
named ``durability-recovery-<first 16 hex of the root sha256>.json``, holding the
root, the relative path, and the original and mutated bytes, base64-encoded.
The record is written atomically: a temporary sibling, fsync, ``os.replace``,
then fsync the parent directory. It is removed on every path that can remove
it: a bite, a survivor, a wrong-reason failure, and the ``SIGTERM`` handler. A
run checks for the record before the cache sweep and the baseline. The record
is untrusted input, so each entry must name a relative path to a regular file
owned by this user with a single link, and must resolve inside this checkout,
or the run refuses the record and leaves the file and the record untouched. If
the file still holds the mutated bytes, the run restores the original, reports
``recovered <path> from an interrupted mutation``, and removes the record. If it
already holds the original, the run just removes the record. If it holds
neither, the file was edited after the kill, so the run warns that the file
changed, exits 2, and leaves the file and the record untouched rather than
overwrite a person's edit. ``DURABILITY_MUTATION_KILL_AFTER_WRITE`` is a
test-only hook: when it is set, the harness SIGKILLs itself right after writing
a mutation, which is how the recovery path is proven.

Six of the nine mutations expect ``assert len(before) == expected_before``,
because they all break the same shared assertion. The exact-line check pins that
assertion, not which of the six branches broke: the distinct mutated values and
the other three assertions separate those behaviours, and the test's own
fixture cases pin the staging error branches.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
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
RECORD_PREFIX = "durability-recovery-"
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
        "assert len(before) == expected_before",
    ),
    (
        "test: expected_before is the page index", TEST, 12, BEFORE,
        "expected_before = index",
        "assert len(before) == expected_before",
    ),
    (
        "test: expected_before is zero", TEST, 12, BEFORE,
        "expected_before = 0",
        "assert len(before) == expected_before",
    ),
    (
        "test: expected_before is one",
        TEST,
        12,
        BEFORE,
        "expected_before = 1",
        "assert len(before) == expected_before",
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
        "assert len(before) == expected_before",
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
        "assert len(before) == expected_before",
    ),
)


_ACTIVE_PATH: Path | None = None
_ACTIVE_ORIGINAL: bytes | None = None
_ACTIVE_RECORD: Path | None = None


class HarnessError(RuntimeError):
    """A mutation anchor is missing, or the file could not be restored."""


def _record_path() -> Path:
    """Return the recovery record path for this repository root.

    The name is derived from the root alone, so each checkout gets its own
    record and a run finds the record a killed earlier run left behind.
    """
    digest = hashlib.sha256(str(REPO_ROOT).encode("utf-8")).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / f"{RECORD_PREFIX}{digest}.json"


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_record(
    record_path: Path, relative: Path, original: bytes, mutated: bytes
) -> None:
    """Write the recovery record atomically, then fsync the temp directory.

    A kill during this write must not leave a half-written record, so the bytes
    land in a temporary sibling, are fsynced, and are renamed into place. The
    parent is fsynced after the rename so the record outlives a crash.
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
    changed after the interrupted run. A changed file is never overwritten: the
    warning names it, and the record stays in place for a person to inspect.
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
        entries = [
            (
                Path(entry["path"]),
                base64.b64decode(entry["original"]),
                base64.b64decode(entry["mutated"]),
            )
            for entry in payload["files"]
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
            pending.append((path, relative, original))
        elif current != original:
            print(
                f"warning: {path} changed after the interrupted run, so it "
                "matches neither the original nor the mutated bytes"
            )
            print(
                f"warning: restoring nothing and leaving the record {record_path} "
                "in place; undo the edit or reset the file from git, then rerun"
            )
            return False
    for path, relative, original in pending:
        path.write_bytes(original)
        if path.read_bytes() != original:
            raise HarnessError(
                f"could not restore {relative} from the recovery record"
            )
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
    path.write_bytes(original)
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


def _expected_line(path: Path, snippet: str) -> int:
    """Return the one line in ``path`` whose stripped text is ``snippet``."""
    needle = snippet.strip()
    matches = [
        number
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), 1
        )
        if line.strip() == needle
    ]
    if len(matches) != 1:
        raise HarnessError(
            f"expected assertion occurs {len(matches)} times in {path.name}, "
            "expected 1"
        )
    return matches[0]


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
        check=False,
    )


def _mutate(
    mutation, interpreter: str, pycache: Path
) -> tuple[subprocess.CompletedProcess[str], int]:
    label, relative, indent, old_text, new_text, expected = mutation
    path = REPO_ROOT / relative
    original = path.read_bytes()
    text = original.decode("utf-8")
    old, new = _block(old_text, indent), _block(new_text, indent)
    occurrences = text.count(old)
    if occurrences != 1:
        raise HarnessError(
            f"{label}: anchor occurs {occurrences} times in {relative}, expected 1"
        )
    updated = text.replace(old, new, 1)
    if updated == text:
        raise HarnessError(f"{label}: replacement did not change {relative}")
    global _ACTIVE_PATH, _ACTIVE_ORIGINAL, _ACTIVE_RECORD
    written = updated.encode("utf-8")
    record_path = _record_path()
    _write_record(record_path, relative, original, written)
    _ACTIVE_RECORD = record_path
    try:
        _ACTIVE_PATH, _ACTIVE_ORIGINAL = path, original
        path.write_bytes(written)
        if path.read_bytes() != written:
            raise HarnessError(f"{label}: {relative} did not take the mutation")
        if os.environ.get(KILL_AFTER_WRITE):
            # Test-only hook: a SIGKILL cannot run the restore above, so this
            # proves the next run recovers from the record. Crashes by design.
            os.kill(os.getpid(), signal.SIGKILL)
        # The expected line is read from the mutated text, so a mutation that
        # changes the test file's line count must report the shifted line.
        expected_line = _expected_line(REPO_ROOT / TEST, expected)
        return _run(interpreter, pycache), expected_line
    finally:
        path.write_bytes(original)
        _clear_active()
        if path.read_bytes() != original:
            raise HarnessError(f"{label}: could not restore {relative} byte for byte")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pytest", default=sys.executable)
    arguments = parser.parse_args(argv)
    if os.name != "posix":
        print("FAIL: the durability mutation harness is POSIX-only")
        return 2
    signal.signal(signal.SIGTERM, _on_sigterm)
    try:
        if not _recover(_record_path()):
            return 2
    except (HarnessError, OSError) as error:
        print(f"FAIL: {error}")
        return 2
    _sweep_cache_dirs()
    pycache = Path(tempfile.mkdtemp(prefix=CACHE_PREFIX))
    try:
        baseline = _run(arguments.pytest, pycache)
        if baseline.returncode != 0:
            print("FAIL: the unmutated durability test is not green")
            print(_tail(baseline))
            return 1
        print("baseline: green")
        try:
            for mutation in MUTATIONS:
                result, expected_line = _mutate(mutation, arguments.pytest, pycache)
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


if __name__ == "__main__":
    raise SystemExit(main())
