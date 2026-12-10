#!/usr/bin/env python3
"""Prove that every registered guard fails its test when the guard is removed.

A test can show that a guard is present and still pass after the guard is
deleted, because another path produces the same effect or because the test only
reads a name. This runner closes that gap. Each registry entry names one exact
textual removal and the pytest node that guards it, and the run requires that
node to fail once the removal is applied.

The registry is a JSON list. Each entry has five string fields::

    [
      {
        "id": "duplicate-run-id",
        "source": "src/runevidence/authoring.py",
        "anchor": "    _text(entry, \"id\", \"a run\")\\n    if ...",
        "replacement": "    _text(entry, \"id\", \"a run\")\\n    if False: ...",
        "node": "tests/test_module.py::test_the_guard_refuses"
      }
    ]

``source`` is relative to the tree and must resolve inside it. ``anchor`` is
matched as exact bytes and must occur exactly once; zero or several occurrences
are refused by name, because a loose anchor can silence an unrelated guard.
``replacement`` may be empty, which deletes the anchor. ``node`` is one pytest
node id, run without the repository's ``addopts`` so the node is collected as
written rather than deselected by a marker. The match is exact bytes, so a
checkout that rewrites line endings needs anchors written for its own newline.

Usage::

    python scripts/check_mutation_proofs.py --tree <repo root> --registry <json>

The tree is copied once into a private temporary root before any entry runs.
Every entry mutates the copy, runs its node, and rewrites the original bytes in
a ``finally`` block, so the tree named by ``--tree`` is never written to and is
left byte for byte as it was found; the copy is the only mutation target. The
copy excludes ``.git``, ``.venv``, virtualenv directories and bytecode or cache
directories, so it holds sources, tests and configuration only. ``symlinks=True``
keeps a link a link instead of following it out of the tree. A registered source
that is itself a link is refused, because writing through it in the copy could
reach the file the link names, and the copied source is checked again before any
write. The temporary root is removed at the end, and a removal failure is
reported rather than ignored.

Both the mutation write and the restore inspect the path with ``lstat`` and,
where the platform provides it, open it with ``O_NOFOLLOW``. A node that
replaces the copied source with a link, a directory or a FIFO therefore cannot
make the restore write through it: the restore is refused with a named
``RESTORE FAILED`` for that id, the outside file the link named is left alone,
and the run exits 2. The same check on the mutation write means a source that
changes type between the anchor check and the write is reported instead of
followed.

That refusal covers the final path component only. ``lstat`` and ``O_NOFOLLOW``
inspect the copied source name itself, and ``O_NOFOLLOW`` refuses a link only at
that last name; it does not resolve the parent directories under a held
descriptor. An intermediate directory replaced by a symlink to a directory
outside the copy is therefore followed, and so is a hardlink swapped in at the
source name, because a hardlink is not a link to refuse and its target is not
named by the path. Either case can redirect a mutation or a restore onto outside
bytes, and neither is refused. Guarding them needs a descriptor walk from the
copy root with ``O_DIRECTORY`` and one ``openat``-style step per component,
which this runner does not do.

The node runs with the tree's own virtualenv interpreter
(``<tree>/.venv/bin/python``) when that file exists, and with the interpreter
running this script otherwise, so a fixture tree needs no virtualenv. The child
gets ``PYTHONPATH`` set to the copy's ``src`` and to every ``packages/*/src``
directory in the copy, in that order. The package sources matter because an
installed adapter distribution puts the real checkout on the interpreter's path
through its editable ``.pth`` file: with only ``src`` on ``PYTHONPATH`` a mutated
adapter source in the copy is not the module the node imports, so the node reads
the unmutated real file and a removed guard is reported as a false pin. Every
copy root is listed before the interpreter's own paths, so the copy wins. The
child also gets ``PYTHONDONTWRITEBYTECODE=1`` so a same-size mutation cannot be
masked by a stale bytecode file, and no inherited ``PYTEST_ADDOPTS``. Bytecode
is also confined to the copy.

A nonzero node exit is a bite, whatever the reason, because the run proves the
node depends on the guarded code rather than merely naming it. A mutation that
leaves the code compiling and makes the node fail on a different assertion
still counts: proving the exact failure reason needs a per-entry predicate, and
that stricter contract belongs to a fixed harness, not to a general registry.
The bite line therefore carries a short excerpt of the node's own failure output,
capped at a few lines, so a reader can see why it failed without opening the
copy; the excerpt is evidence, not a predicate, and an excerpt that names an
unrelated error is the signal to look at the entry. A node that cannot run at
all is not a bite. Exit code 5, and an exit 4 that pytest reports as finding no
collectors, mean nothing ran; a genuine pytest usage error and a per-entry
timeout are refused as registry or tree faults instead of being counted.

``id`` and ``node`` must each be encodable as UTF-8, because both are printed
and the node is passed to a child process as an argument. A lone surrogate is
valid JSON and a valid Python string, so it survives the decode and the anchor
check; it fails only when stdout encodes it or the child is started, which used
to print a traceback and exit 1. An entry whose ``id`` or ``node`` is not
encodable is therefore refused by name at the read, with ``ENTRY NOT UTF-8``,
the field and the entry index or id, and exit 2. The anchor and replacement are
checked again where they are encoded, so a field that is missed at the read
sinks into the same named refusal instead of a traceback.

Printing is not limited to the stream's encoding. A valid non-ASCII character,
such as the ``é`` in an id, node, source path or refusal, is encodable as UTF-8
but not as ASCII, and ``print`` used the stream's default ``strict`` handler.
On an ASCII stream (``PYTHONIOENCODING=ascii``) the encode therefore raised
``UnicodeEncodeError``, printed a traceback and exited 1, which is the false-pin
code, or replaced an intended exit 2 refusal. The runner reconfigures stdout
and stderr once at startup with ``backslashreplace``, so such a character is
written as an escape such as ``\\xe9``. The visible text stays readable, a
UTF-8 stream is unchanged, and every exit code below is the same on any stream
encoding.

An exception the runner did not plan for is a fault, never a result. A node
argument or source path that raises while it is validated or run, for example
one carrying a NUL byte, is caught per entry, printed as a named ``FAULT`` for
that id and exits 2; the run prints no traceback and never reports the exit code
1 that a false pin uses.

No unmutated baseline is run, so a node that already fails on the tree is
reported as a bite. An entry is therefore expected to pass unmutated, and the
starter entry was checked both ways. The copy also has no Git history and no
virtualenv, so a node that needs either does not belong in a registry.

Exit codes: 0 when every node fails under its mutation; 1 when at least one node
still passes, which is a false pin named by id and node; 2 for a malformed
entry, an anchor that is missing or duplicated, an empty, unreadable or
non-UTF-8 registry, an id, node, anchor or replacement that cannot be encoded as
UTF-8, a tree that is not a directory, a node that collects nothing, a timeout,
an unexpected exception, or a copy, mutation, restore or cleanup failure. Each
refusal prints a named message and names the file or entry it refused.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

DEFAULT_TIMEOUT_SECONDS = 120
ENTRY_KEYS = ("id", "source", "anchor", "replacement", "node")
EXCERPT_LINES = 12
EXCERPT_WIDTH = 200
IGNORED_NAMES = (
    ".git",
    ".venv",
    "venv",
    ".env",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    "node_modules",
    ".eggs",
)


def main(argv: Optional[list[str]] = None) -> int:
    """Run every registered proof and return the exit code."""
    _make_stream_safe()
    parser = argparse.ArgumentParser(
        description="Prove every registered guard fails its test when removed.",
    )
    parser.add_argument("--tree", required=True, help="repository root to copy")
    parser.add_argument("--registry", required=True, help="JSON registry of proofs")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"seconds per node (default {DEFAULT_TIMEOUT_SECONDS})",
    )
    arguments = parser.parse_args(argv)

    tree = Path(arguments.tree).resolve()
    if not tree.is_dir():
        return _refuse(f"TREE NOT A DIRECTORY: {tree} is not a directory")
    if not arguments.timeout > 0:
        return _refuse(f"TIMEOUT LIMIT INVALID: {arguments.timeout} must be positive")

    entries, problem = _load_registry(arguments.registry)
    if problem is not None:
        return _refuse(problem)
    assert entries is not None

    problems = _validate_entries(entries, tree)
    if problems:
        for problem in problems:
            print(problem)
        return 2

    python = _resolve_python(tree)
    parent = Path(tempfile.mkdtemp(prefix="mutation-proofs-"))
    copy_root = parent / "tree"
    exit_code = 2
    try:
        try:
            shutil.copytree(
                tree,
                copy_root,
                symlinks=True,
                ignore=shutil.ignore_patterns(*IGNORED_NAMES),
            )
        except OSError as exc:
            return _refuse(f"COPY FAILED: {tree} could not be copied: {exc}")

        originals, problems = _check_anchors(entries, copy_root)
        if problems:
            for problem in problems:
                print(problem)
            return 2

        exit_code = _run_entries(
            entries, originals, copy_root, python, arguments.timeout
        )
    finally:
        shutil.rmtree(parent, ignore_errors=True)
        if parent.exists():
            print(f"CLEANUP FAILED: {parent} was not removed")
            exit_code = 2
    return exit_code


def _refuse(message: str) -> int:
    """Print one named refusal and return exit code 2."""
    print(message)
    return 2


def _make_stream_safe() -> None:
    """Escape characters the output encoding cannot take, instead of crashing.

    ``print`` encodes with the stream's configured error handler, which is
    ``strict`` by default, so an ASCII stream such as ``PYTHONIOENCODING=ascii``
    raises ``UnicodeEncodeError`` on any non-ASCII character in an id, node,
    path or message. The run then dies with a traceback and exit 1, the false-pin
    code, or loses an intended exit 2 refusal. Both standard streams are
    reconfigured once here with ``backslashreplace``, which shows an unencodable
    character as an escape such as ``\\xe9``. A UTF-8 stream is unchanged, and a
    stream that has no ``reconfigure`` (an in-process replacement) is left alone.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="backslashreplace")
        except (OSError, ValueError):
            continue


def _encodable(value: str) -> bool:
    """Say whether this text is valid UTF-8 and usable as a node argument."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _load_registry(path_text: str) -> tuple[Optional[list[Any]], Optional[str]]:
    """Read the registry, refusing an unreadable, malformed or empty file."""
    path = Path(path_text)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"REGISTRY UNREADABLE: {path}: {exc}"
    except UnicodeDecodeError as exc:
        return None, f"REGISTRY NOT UTF-8: {path} is not valid UTF-8: {exc}"
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"REGISTRY MALFORMED: {path} is not valid JSON: {exc}"
    if not isinstance(document, list):
        return None, f"REGISTRY MALFORMED: {path} must hold a JSON list of entries"
    if not document:
        return None, f"EMPTY REGISTRY: {path} must hold at least one entry"
    return document, None


def _validate_entries(entries: list[Any], tree: Path) -> list[str]:
    """Return every structural problem with the registry, in reading order."""
    problems: list[str] = []
    seen: dict[str, int] = {}
    root = tree.resolve()
    for index, entry in enumerate(entries):
        label = f"entry {index}"
        if isinstance(entry, dict):
            entry_id = entry.get("id")
            if isinstance(entry_id, str) and entry_id.strip() and _encodable(entry_id):
                label = f"entry {index} ({entry_id})"
        try:
            problems.extend(_validate_entry(index, entry, root, seen))
        except Exception as exc:  # a value the filesystem refuses is a fault
            problems.append(f"FAULT {label}: the entry cannot be read: {exc}")

    for entry_id, count in seen.items():
        if count > 1:
            problems.append(
                f"DUPLICATE ENTRY ID {entry_id}: registered {count} times"
            )
    return problems


def _validate_entry(
    index: int, entry: Any, root: Path, seen: dict[str, int]
) -> list[str]:
    """Return every structural problem with one entry, in reading order."""
    problems: list[str] = []
    label = f"entry {index}"
    if not isinstance(entry, dict):
        problems.append(f"MALFORMED ENTRY {label}: expected a JSON object")
        return problems
    entry_id = entry.get("id")
    if isinstance(entry_id, str) and entry_id.strip() and _encodable(entry_id):
        label = f"entry {index} ({entry_id})"
        seen[entry_id] = seen.get(entry_id, 0) + 1

    missing = [key for key in ENTRY_KEYS if key not in entry]
    if missing:
        problems.append(
            f"MALFORMED ENTRY {label}: missing {', '.join(missing)}"
        )
    unknown = sorted(set(entry) - set(ENTRY_KEYS))
    if unknown:
        problems.append(
            f"MALFORMED ENTRY {label}: unknown {', '.join(unknown)}"
        )
    for key in ("id", "source", "anchor", "node"):
        value = entry.get(key)
        if not isinstance(value, str) or not value.strip():
            problems.append(
                f"MALFORMED ENTRY {label}: {key} must be a non-empty string"
            )
    replacement = entry.get("replacement")
    if not isinstance(replacement, str):
        problems.append(
            f"MALFORMED ENTRY {label}: replacement must be a string"
        )
    node = entry.get("node")
    if isinstance(node, str) and node.strip():
        if node.startswith("-") or "\n" in node or "\r" in node:
            problems.append(
                f"MALFORMED ENTRY {label}: node must be one pytest node id"
            )
    for key in ("id", "node"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip() and not _encodable(value):
            problems.append(
                f"ENTRY NOT UTF-8 {key} {label}: the {key} cannot be encoded as "
                "UTF-8, so it cannot be printed or passed to the node's process"
            )

    source = entry.get("source")
    if isinstance(source, str) and source.strip():
        relative = Path(source)
        if relative.is_absolute():
            problems.append(
                f"ENTRY ESCAPES TREE {label}: source {source} must be relative"
            )
        elif (root / relative).is_symlink():
            problems.append(
                f"SOURCE IS A SYMLINK {label}: {source} must be a regular file, not a link"
            )
        else:
            resolved = (root / relative).resolve()
            if not resolved.is_relative_to(root):
                problems.append(
                    f"ENTRY ESCAPES TREE {label}: source {source} resolves outside the tree"
                )
            elif not resolved.is_file():
                problems.append(
                    f"MALFORMED ENTRY {label}: source {source} is not a "
                    "regular file in the tree"
                )
    return problems


def _check_anchors(
    entries: list[dict[str, Any]], copy_root: Path
) -> tuple[dict[str, bytes], list[str]]:
    """Save each source's bytes and require its anchor exactly once."""
    originals: dict[str, bytes] = {}
    problems: list[str] = []
    for entry in entries:
        entry_id = entry["id"]
        source = entry["source"]
        path = copy_root / source
        if path.is_symlink():
            problems.append(
                f"SOURCE IS A SYMLINK {entry_id}: {source} is a link in the copy"
            )
            continue
        try:
            resolved = path.resolve()
            data = path.read_bytes()
        except OSError as exc:
            problems.append(f"SOURCE UNREADABLE {entry_id}: {source}: {exc}")
            continue
        if not resolved.is_relative_to(copy_root.resolve()):
            problems.append(
                f"SOURCE ESCAPES COPY {entry_id}: {source} resolves outside the copy"
            )
            continue
        try:
            anchor = entry["anchor"].encode("utf-8")
        except UnicodeEncodeError:
            problems.append(
                f"ANCHOR NOT UTF-8 {entry_id}: the anchor in {source} cannot "
                "be encoded as UTF-8, so it cannot match the file's bytes"
            )
            continue
        count = data.count(anchor)
        if count == 0:
            problems.append(
                f"MISSING ANCHOR {entry_id}: the anchor does not occur in {source}"
            )
        elif count > 1:
            problems.append(
                f"DUPLICATE ANCHOR {entry_id}: the anchor occurs {count} times in {source}"
            )
        else:
            originals[entry_id] = data
    return originals, problems


def _resolve_python(tree: Path) -> str:
    """Prefer the tree's virtualenv interpreter, else the running one."""
    candidates = (
        Path(".venv") / "bin" / "python",
        Path(".venv") / "Scripts" / "python.exe",
    )
    for relative in candidates:
        candidate = tree / relative
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def _run_entries(
    entries: list[dict[str, Any]],
    originals: dict[str, bytes],
    copy_root: Path,
    python: str,
    timeout: float,
) -> int:
    """Mutate, run and restore each entry, then return the aggregate code."""
    bites: list[str] = []
    pins: list[str] = []
    faults: list[str] = []
    for entry in entries:
        entry_id = entry["id"]
        try:
            _run_entry(
                entry,
                originals[entry_id],
                copy_root,
                python,
                timeout,
                bites,
                pins,
                faults,
            )
        except Exception as exc:  # an unexpected failure is a fault, not a pin
            faults.append(f"FAULT {entry_id}: {entry['node']}: {exc}")

    for line in bites:
        print(line)
    for line in pins:
        print(line)
    for line in faults:
        print(line)
    print(
        f"MUTATION PROOFS: {len(entries)} entries, {len(bites)} bites, "
        f"{len(pins)} false pins, {len(faults)} faults"
    )
    if faults:
        return 2
    if pins:
        return 1
    return 0


def _run_entry(
    entry: dict[str, Any],
    original: bytes,
    copy_root: Path,
    python: str,
    timeout: float,
    bites: list[str],
    pins: list[str],
    faults: list[str],
) -> None:
    """Mutate one source, run its node, restore it and classify the result."""
    entry_id = entry["id"]
    node = entry["node"]
    source = entry["source"]
    path = copy_root / source
    encoded: dict[str, bytes] = {}
    for field in ("anchor", "replacement"):
        try:
            encoded[field] = entry[field].encode("utf-8")
        except UnicodeEncodeError:
            faults.append(
                f"ENTRY NOT UTF-8 {field} {entry_id}: the {field} in {source} "
                "cannot be encoded as UTF-8, so it cannot be written"
            )
            return
    anchor = encoded["anchor"]
    replacement = encoded["replacement"]
    mutated = original.replace(anchor, replacement, 1)
    if not _write_nofollow(
        path, mutated, "MUTATION WRITE FAILED", entry_id, faults, source
    ):
        _restore(path, original, entry_id, faults)
        return
    try:
        status, outcome, detail, output = _run_node(python, copy_root, node, timeout)
    finally:
        restored = _restore(path, original, entry_id, faults)
    if not restored:
        return

    if status == "timeout":
        faults.append(
            f"TIMEOUT {entry_id}: {node} did not finish within {timeout:g} s"
        )
    elif status == "not-collected":
        faults.append(
            f"NODE NOT COLLECTED {entry_id}: {node} collected no tests"
        )
    elif status == "usage-error":
        faults.append(
            f"NODE INVALID {entry_id}: {node} was refused as a pytest argument"
        )
    elif status == "not-started":
        faults.append(f"NODE NOT STARTED {entry_id}: {node}: {detail}")
    elif status == "fault":
        faults.append(f"FAULT {entry_id}: {node}: {detail}")
    elif outcome == 0:
        pins.append(
            f"FALSE PIN {entry_id}: {node} still passes when the guard is removed"
        )
    else:
        line = f"BITE {entry_id}: {node} failed under the mutation (exit {outcome})"
        reason = _excerpt(output)
        if reason:
            line = f"{line}\n{reason}"
        bites.append(line)


def _excerpt(output: str) -> str:
    """Return a short indented excerpt of a node's failure output."""
    lines = [line.rstrip() for line in output.splitlines() if line.strip()]
    if not lines:
        return ""
    kept = []
    for line in lines[-EXCERPT_LINES:]:
        if len(line) > EXCERPT_WIDTH:
            line = f"{line[: EXCERPT_WIDTH - 3]}..."
        kept.append(f"  | {line}")
    return "\n".join(kept)


def _kind(info: os.stat_result) -> str:
    """Name a path's type for a refusal message."""
    if stat.S_ISLNK(info.st_mode):
        return "a symlink"
    if stat.S_ISDIR(info.st_mode):
        return "a directory"
    if stat.S_ISFIFO(info.st_mode):
        return "a FIFO"
    if stat.S_ISCHR(info.st_mode) or stat.S_ISBLK(info.st_mode):
        return "a device"
    return "not a regular file"


def _write_nofollow(
    path: Path,
    data: bytes,
    label: str,
    entry_id: str,
    faults: list[str],
    name: str,
) -> bool:
    """Write bytes to an existing regular file, refusing any link at the path."""
    try:
        info = path.lstat()
    except OSError as exc:
        faults.append(f"{label} {entry_id}: {name}: {exc}")
        return False
    if not stat.S_ISREG(info.st_mode):
        faults.append(
            f"{label} {entry_id}: {name} is {_kind(info)}; the saved bytes were "
            "not written through it"
        )
        return False
    try:
        descriptor = os.open(
            path, os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        )
    except OSError as exc:
        faults.append(f"{label} {entry_id}: {name}: {exc}")
        return False
    try:
        written = 0
        while written < len(data):
            chunk = os.write(descriptor, data[written:])
            if chunk <= 0:
                raise OSError(f"short write of {len(data)} bytes")
            written += chunk
        os.fsync(descriptor)
    except OSError as exc:
        faults.append(f"{label} {entry_id}: {name}: {exc}")
        return False
    finally:
        try:
            os.close(descriptor)
        except OSError:
            pass
    return True


def _read_nofollow(path: Path) -> tuple[Optional[bytes], Optional[str]]:
    """Read a regular file without following a link, with a failure reason."""
    try:
        info = path.lstat()
    except OSError as exc:
        return None, str(exc)
    if not stat.S_ISREG(info.st_mode):
        return None, f"the path is {_kind(info)}"
    try:
        descriptor = os.open(
            path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        )
    except OSError as exc:
        return None, str(exc)
    try:
        chunks: list[bytes] = []
        while True:
            chunk = os.read(descriptor, 1 << 20)
            if not chunk:
                break
            chunks.append(chunk)
    except OSError as exc:
        return None, str(exc)
    finally:
        try:
            os.close(descriptor)
        except OSError:
            pass
    return b"".join(chunks), None


def _restore(
    path: Path, original: bytes, entry_id: str, faults: list[str]
) -> bool:
    """Rewrite the saved bytes and verify them without following a link."""
    if not _write_nofollow(
        path, original, "RESTORE FAILED", entry_id, faults, path.name
    ):
        return False
    restored, reason = _read_nofollow(path)
    if restored is None:
        faults.append(
            f"RESTORE FAILED {entry_id}: {path.name} cannot be read back: {reason}"
        )
        return False
    if restored != original:
        faults.append(
            f"RESTORE FAILED {entry_id}: {path.name} did not return to its bytes"
        )
        return False
    return True


def _python_path(copy_root: Path) -> str:
    """List the copy's import roots, packages included, before any venv path."""
    roots = ["src"]
    packages = copy_root / "packages"
    if packages.is_dir():
        root = copy_root.resolve()
        for candidate in sorted(packages.glob("*/src")):
            if candidate.is_dir() and not candidate.is_symlink():
                resolved = candidate.resolve()
                if resolved.is_relative_to(root):
                    roots.append(candidate.relative_to(copy_root).as_posix())
    return os.pathsep.join(roots)


def _run_node(
    python: str, copy_root: Path, node: str, timeout: float
) -> tuple[str, Optional[int], str, str]:
    """Run one node in the copy and classify its result."""
    environment = dict(os.environ)
    environment["PYTHONPATH"] = _python_path(copy_root)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.pop("PYTEST_ADDOPTS", None)
    command = [
        python,
        "-m",
        "pytest",
        "-q",
        "-o",
        "addopts=",
        "-p",
        "no:cacheprovider",
        node,
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=copy_root,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "timeout", None, "", ""
    except OSError as exc:
        return "not-started", None, str(exc), ""
    except Exception as exc:  # an argument the platform refuses is a fault
        return "fault", None, f"{type(exc).__name__}: {exc}", ""
    if completed.returncode == 5:
        return "not-collected", completed.returncode, "", completed.stdout
    if completed.returncode == 4:
        if "found no collectors" in completed.stdout or "no tests ran" in completed.stdout:
            return "not-collected", completed.returncode, "", completed.stdout
        return "usage-error", completed.returncode, "", completed.stdout
    return "ran", completed.returncode, "", completed.stdout


if __name__ == "__main__":
    sys.exit(main())
