#!/usr/bin/env python3
"""Prove the durability fixture bites, by mutation, on every run.

The class 10 fix made the refresh fixture load-bearing, but its proof used to be
mutations run by hand. This harness runs the focused test unmutated, then each
of nine single textual mutations, and requires every one to fail for the reason
the fixture pins: exit code 1, an ``AssertionError`` in the output, and a
failure line in ``tests/test_docs_contract.py``. Anything else is a harness
failure, reported as ``bites for the wrong reason`` with exit 2, so a syntax
error or a ``NameError`` cannot pass as a bite. A surviving mutation prints
``PASSES`` and turns the job red.

Bytecode writing is disabled for every run, so a same-size source mutation
cannot be masked by a stale timestamp ``.pyc``. Each file is restored byte for
byte after its run, a ``SIGTERM`` handler restores the active file and exits 2
if the harness is interrupted mid-mutation, and a missing anchor also fails the
job.
"""

from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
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
ASSERTION = re.compile(r"tests/test_docs_contract\.py:(\d+):")
FSYNC = "_fsync_directory(real.parent)\n"
BEFORE = """\
expected_before = sum(
    1
    for earlier in module.COUNT_PAGES[:index]
    if (tmp_path / earlier).resolve().parent == page.parent
)
"""

# (label, file, base indentation, old text, new text); one replacement per run.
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
    ),
    (
        "test: earlier side uses the lexical parent", TEST, 16,
        "if (tmp_path / earlier).resolve().parent == page.parent",
        "if (tmp_path / earlier).parent.resolve() == page.parent",
    ),
    (
        "test: expected_before is the page index", TEST, 12, BEFORE,
        "expected_before = index",
    ),
    ("test: expected_before is zero", TEST, 12, BEFORE, "expected_before = 0"),
    (
        "test: expected_before is one",
        TEST,
        12,
        BEFORE,
        "expected_before = 1",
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
    ),
    (
        "source: a repeated directory fsync is skipped", SOURCE, 12,
        FSYNC,
        """\
        seen = {entry[0].parent for entry in replaced[:-1]}
        if real.parent not in seen:
            _fsync_directory(real.parent)
        """,
    ),
    (
        "source: the display target replaces the resolved path", SOURCE, 16,
        "real = target.resolve()", "real = target",
    ),
    (
        "source: the lexical parent is fsynced instead", SOURCE, 12, FSYNC,
        "_fsync_directory(target.parent)",
    ),
)


_ACTIVE_PATH: Path | None = None
_ACTIVE_ORIGINAL: bytes | None = None


class HarnessError(RuntimeError):
    """A mutation anchor is missing, or the file could not be restored."""


def _clear_active() -> None:
    global _ACTIVE_PATH, _ACTIVE_ORIGINAL
    _ACTIVE_PATH = None
    _ACTIVE_ORIGINAL = None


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


def _run(interpreter: str) -> subprocess.CompletedProcess[str]:
    source = str(REPO_ROOT / "src")
    existing = os.environ.get("PYTHONPATH")
    environment = os.environ | {
        "PYTHONPATH": os.pathsep.join(filter(None, (source, existing))),
        # A timestamp ``.pyc`` from an earlier run must not stand in for the
        # mutated source, or a same-size mutation can survive or false-bite.
        "PYTHONDONTWRITEBYTECODE": "1",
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


def _mutate(mutation, interpreter: str) -> subprocess.CompletedProcess[str]:
    label, relative, indent, old_text, new_text = mutation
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
    global _ACTIVE_PATH, _ACTIVE_ORIGINAL
    try:
        written = updated.encode("utf-8")
        _ACTIVE_PATH, _ACTIVE_ORIGINAL = path, original
        path.write_bytes(written)
        if path.read_bytes() != written:
            raise HarnessError(f"{label}: {relative} did not take the mutation")
        return _run(interpreter)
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
    baseline = _run(arguments.pytest)
    if baseline.returncode != 0:
        print("FAIL: the unmutated durability test is not green")
        print(_tail(baseline))
        return 1
    print("baseline: green")
    try:
        for mutation in MUTATIONS:
            result = _mutate(mutation, arguments.pytest)
            if result.returncode == 0:
                print(f"{mutation[0]}: PASSES")
                print(_tail(result))
                return 1
            output = result.stdout + result.stderr
            lines = ASSERTION.findall(output)
            line = lines[-1] if lines else None
            if result.returncode != 1 or line is None or "AssertionError" not in output:
                print(f"{mutation[0]}: bites for the wrong reason")
                print(_tail(result))
                return 2
            print(f"{mutation[0]}: bites (tests/test_docs_contract.py:{line})")
    except (HarnessError, OSError, subprocess.SubprocessError) as error:
        print(f"FAIL: {error}")
        return 2
    print(f"PASS: baseline green and all {len(MUTATIONS)} mutations bite")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
