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

The node runs with the tree's own virtualenv interpreter
(``<tree>/.venv/bin/python``) when that file exists, and with the interpreter
running this script otherwise, so a fixture tree needs no virtualenv. The child
gets ``PYTHONPATH=src`` relative to the copy, ``PYTHONDONTWRITEBYTECODE=1`` so a
same-size mutation cannot be masked by a stale bytecode file, and no inherited
``PYTEST_ADDOPTS``. Bytecode is also confined to the copy.

A nonzero node exit is a bite, whatever the reason, because the run proves the
node depends on the guarded code rather than merely naming it. A mutation that
leaves the code compiling and makes the node fail on a different assertion
still counts: proving the exact failure reason needs a per-entry predicate, and
that stricter contract belongs to a fixed harness, not to a general registry. A
node that cannot run at all is not a bite. Exit code 5, and an exit 4 that
pytest reports as finding no collectors, mean nothing ran; a genuine pytest
usage error and a per-entry timeout are refused as registry or tree faults
instead of being counted.

No unmutated baseline is run, so a node that already fails on the tree is
reported as a bite. An entry is therefore expected to pass unmutated, and the
starter entry was checked both ways. The copy also has no Git history and no
virtualenv, so a node that needs either does not belong in a registry.

Exit codes: 0 when every node fails under its mutation; 1 when at least one node
still passes, which is a false pin named by id and node; 2 for a malformed
entry, an anchor that is missing or duplicated, an empty or unreadable registry,
a tree that is not a directory, a node that collects nothing, a timeout, or a
copy, restore or cleanup failure. Each refusal prints a named message.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

DEFAULT_TIMEOUT_SECONDS = 120
ENTRY_KEYS = ("id", "source", "anchor", "replacement", "node")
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


def _load_registry(path_text: str) -> tuple[Optional[list[Any]], Optional[str]]:
    """Read the registry, refusing an unreadable, malformed or empty file."""
    path = Path(path_text)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"REGISTRY UNREADABLE: {path}: {exc}"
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
        if not isinstance(entry, dict):
            problems.append(f"MALFORMED ENTRY {label}: expected a JSON object")
            continue
        entry_id = entry.get("id")
        if isinstance(entry_id, str) and entry_id.strip():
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

    for entry_id, count in seen.items():
        if count > 1:
            problems.append(
                f"DUPLICATE ENTRY ID {entry_id}: registered {count} times"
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
        anchor = entry["anchor"].encode("utf-8")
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
        node = entry["node"]
        path = copy_root / entry["source"]
        original = originals[entry_id]
        anchor = entry["anchor"].encode("utf-8")
        replacement = entry["replacement"].encode("utf-8")
        mutated = original.replace(anchor, replacement, 1)
        try:
            path.write_bytes(mutated)
        except OSError as exc:
            faults.append(
                f"MUTATION WRITE FAILED {entry_id}: {entry['source']}: {exc}"
            )
            _restore(path, original, entry_id, faults)
            continue
        try:
            status, outcome, detail = _run_node(python, copy_root, node, timeout)
        finally:
            _restore(path, original, entry_id, faults)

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
        elif outcome == 0:
            pins.append(
                f"FALSE PIN {entry_id}: {node} still passes when the guard is removed"
            )
        else:
            bites.append(f"BITE {entry_id}: {node} failed under the mutation (exit {outcome})")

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


def _restore(
    path: Path, original: bytes, entry_id: str, faults: list[str]
) -> None:
    """Rewrite the saved bytes and record a failure instead of raising."""
    try:
        path.write_bytes(original)
        if path.read_bytes() != original:
            faults.append(
                f"RESTORE FAILED {entry_id}: {path.name} did not return to its bytes"
            )
    except OSError as exc:
        faults.append(f"RESTORE FAILED {entry_id}: {path}: {exc}")


def _run_node(
    python: str, copy_root: Path, node: str, timeout: float
) -> tuple[str, Optional[int], str]:
    """Run one node in the copy and classify its result."""
    environment = dict(os.environ)
    environment["PYTHONPATH"] = "src"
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
        return "timeout", None, ""
    except OSError as exc:
        return "not-started", None, str(exc)
    if completed.returncode == 5:
        return "not-collected", completed.returncode, ""
    if completed.returncode == 4:
        if "found no collectors" in completed.stdout or "no tests ran" in completed.stdout:
            return "not-collected", completed.returncode, ""
        return "usage-error", completed.returncode, ""
    return "ran", completed.returncode, ""


if __name__ == "__main__":
    sys.exit(main())
