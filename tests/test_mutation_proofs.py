"""Proofs for the mutation-proof runner in ``scripts/check_mutation_proofs.py``.

Each test drives the runner as a subprocess against a small fixture tree, so no
test depends on this checkout's source and none writes to it. The fixtures hold
one guarded refusal, one node that depends on it and, where a case needs it, a
node that does not. The final node hashes the fixture tree before and after a
run and requires every byte and every path to be unchanged, which is the
runner's central promise: it reads the tree it names and mutates only its
private copy.

Anchor text is written with ``newline="\\n"`` so a checkout that would apply
CRLF translation cannot make the fixture and the registry disagree.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "check_mutation_proofs.py"
NODE = "tests/test_guard.py::test_a_negative_value_is_named"

GUARD = '''"""A guarded refusal used by the runner fixtures."""

from __future__ import annotations


def check(value):
    if value < 0:
        return "negative"
    return "fine"
'''

GUARD_TEST = '''"""A node that fails when the guarded branch is removed."""

from __future__ import annotations

from guardmod import check


def test_a_negative_value_is_named():
    assert check(-1) == "negative"
    assert check(1) == "fine"
'''

VACUOUS_TEST = '''"""A node that still passes when the guarded branch is removed."""

from __future__ import annotations

from guardmod import check


def test_a_nonzero_value_is_fine():
    assert check(1) == "fine"
'''

ANCHOR = '    if value < 0:\n        return "negative"\n'
REPLACEMENT = (
    "    if False:  # mutation: the guarded branch is removed\n"
    '        return "negative"\n'
)

DIVIDE_GUARD = '''"""A guarded refusal that raises its own error."""

from __future__ import annotations


def divide(numerator, denominator):
    if denominator == 0:
        raise ZeroDivisionError("refused: zero denominator")
    return numerator / denominator
'''

DIVIDE_TEST = '''"""A node that pins the guarded error message."""

from __future__ import annotations

import pytest

from guardmod import divide


def test_a_zero_denominator_is_refused():
    with pytest.raises(ZeroDivisionError, match="refused"):
        divide(1, 0)
    assert divide(4, 2) == 2
'''

DIVIDE_ANCHOR = (
    '    if denominator == 0:\n'
    '        raise ZeroDivisionError("refused: zero denominator")\n'
)

SLOW_TEST = '''"""A node that outlives a short per-entry timeout."""

from __future__ import annotations

import time

from guardmod import check


def test_a_slow_check():
    time.sleep(5)
    assert check(-1) == "negative"
'''

TWICE_GUARD = '''"""Two functions that share one refusal line."""

from __future__ import annotations


def divide(numerator, denominator):
    if denominator == 0:
        raise ZeroDivisionError("refused: zero denominator")
    return numerator / denominator


def modulo(numerator, denominator):
    if denominator == 0:
        raise ZeroDivisionError("refused: zero denominator")
    return numerator % denominator
'''


def _entry(**overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "id": "guard",
        "source": "src/guardmod.py",
        "anchor": ANCHOR,
        "replacement": REPLACEMENT,
        "node": NODE,
    }
    entry.update(overrides)
    return entry


def _make_tree(
    root: Path,
    *,
    guard: str = GUARD,
    node: str = GUARD_TEST,
) -> Path:
    (root / "src").mkdir(parents=True)
    (root / "src" / "guardmod.py").write_text(
        guard, encoding="utf-8", newline="\n"
    )
    (root / "tests").mkdir()
    (root / "tests" / "test_guard.py").write_text(
        node, encoding="utf-8", newline="\n"
    )
    return root


def _registry(path: Path, entries: object) -> Path:
    path.write_text(json.dumps(entries), encoding="utf-8", newline="\n")
    return path


def _run(tree: Path, registry: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            "--tree",
            str(tree),
            "--registry",
            str(registry),
            *extra,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )


def _digest(root: Path) -> dict[str, str]:
    digests: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_file():
            digests[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            digests[relative] = "directory"
    return digests


def test_a_guarded_node_fails_under_the_removal_and_the_run_exits_zero(
    tmp_path: Path,
) -> None:
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(tmp_path / "registry.json", [_entry()])

    result = _run(tree, registry)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "BITE guard" in result.stdout
    assert NODE in result.stdout
    assert "0 false pins" in result.stdout


def test_a_vacuous_node_is_reported_as_a_false_pin_and_exits_one(
    tmp_path: Path,
) -> None:
    tree = _make_tree(tmp_path / "tree", node=VACUOUS_TEST)
    vacuous = "tests/test_guard.py::test_a_nonzero_value_is_fine"
    registry = _registry(tmp_path / "registry.json", [_entry(node=vacuous)])

    result = _run(tree, registry)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "FALSE PIN guard" in result.stdout
    assert vacuous in result.stdout
    assert "1 false pins" in result.stdout


def test_a_missing_anchor_is_refused_by_name(tmp_path: Path) -> None:
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(
        tmp_path / "registry.json",
        [_entry(anchor='    if value < 0:\n        return "absent"\n')],
    )

    result = _run(tree, registry)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "MISSING ANCHOR guard" in result.stdout


def test_a_duplicated_anchor_is_refused_by_name(tmp_path: Path) -> None:
    tree = _make_tree(tmp_path / "tree", guard=TWICE_GUARD)
    shared = '        raise ZeroDivisionError("refused: zero denominator")\n'
    registry = _registry(
        tmp_path / "registry.json",
        [_entry(anchor=shared)],
    )

    result = _run(tree, registry)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "DUPLICATE ANCHOR guard" in result.stdout
    assert "2 times" in result.stdout


def test_an_empty_registry_is_refused_by_name(tmp_path: Path) -> None:
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(tmp_path / "registry.json", [])

    result = _run(tree, registry)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "EMPTY REGISTRY" in result.stdout


def test_a_tree_that_is_not_a_directory_is_refused_by_name(
    tmp_path: Path,
) -> None:
    not_a_tree = tmp_path / "not-a-tree"
    not_a_tree.write_text("not a tree\n", encoding="utf-8", newline="\n")
    registry = _registry(tmp_path / "registry.json", [_entry()])

    result = _run(not_a_tree, registry)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "TREE NOT A DIRECTORY" in result.stdout


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        (["not-an-object"], "MALFORMED ENTRY entry 0"),
        (
            [
                {
                    "id": "guard",
                    "source": "src/guardmod.py",
                    "anchor": ANCHOR,
                    "replacement": REPLACEMENT,
                }
            ],
            "missing node",
        ),
        ([dict(_entry(), replacment=REPLACEMENT)], "unknown replacment"),
        ([_entry(anchor=7)], "anchor must be a non-empty string"),
        ([_entry(replacement=None)], "replacement must be a string"),
        ([_entry(node="-k test")], "node must be one pytest node id"),
        ([_entry(source="/outside.py")], "ENTRY ESCAPES TREE"),
        ([_entry(source="../outside.py")], "ENTRY ESCAPES TREE"),
        ([_entry(source="src/absent.py")], "is not a regular file in the tree"),
        ([_entry(), _entry()], "DUPLICATE ENTRY ID guard"),
    ],
)
def test_a_malformed_entry_is_refused_by_name(
    tmp_path: Path, entries: object, message: str
) -> None:
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(tmp_path / "registry.json", entries)

    result = _run(tree, registry)

    assert result.returncode == 2, result.stdout + result.stderr
    assert message in result.stdout


def test_a_node_that_collects_nothing_is_refused_instead_of_counted(
    tmp_path: Path,
) -> None:
    tree = _make_tree(tmp_path / "tree")
    absent = "tests/test_guard.py::test_absent"
    registry = _registry(tmp_path / "registry.json", [_entry(node=absent)])

    result = _run(tree, registry)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "NODE NOT COLLECTED guard" in result.stdout
    assert absent in result.stdout


def test_a_failure_for_a_different_reason_still_counts_as_a_bite(
    tmp_path: Path,
) -> None:
    """A compiled removal that fails another assertion still proves dependence.

    Removing the guard leaves the function body valid, so the node runs to its
    own assertion instead of disappearing. It then fails on the pinned error
    message (the interpreter's ``ZeroDivisionError`` text), not on a missing
    exception. That still proves the node depends on the guarded branch: a
    vacuous or name-only node would pass. Proving the exact failure reason
    needs one expected predicate per entry, which the fixed durability harness
    carries and a general registry cannot infer, so this runner accepts any
    nonzero node exit except the ones that mean the node never ran.
    """
    tree = _make_tree(tmp_path / "tree", guard=DIVIDE_GUARD, node=DIVIDE_TEST)
    registry = _registry(
        tmp_path / "registry.json",
        [
            _entry(
                anchor=DIVIDE_ANCHOR,
                replacement=(
                    "    if False:  # mutation: the guarded branch is removed\n"
                    '        raise ZeroDivisionError("refused: zero denominator")\n'
                ),
                node="tests/test_guard.py::test_a_zero_denominator_is_refused",
            )
        ],
    )

    result = _run(tree, registry)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "BITE guard" in result.stdout


def test_a_timeout_is_refused_by_name_and_the_source_is_restored(
    tmp_path: Path,
) -> None:
    tree = _make_tree(tmp_path / "tree", node=SLOW_TEST)
    node = "tests/test_guard.py::test_a_slow_check"
    registry = _registry(tmp_path / "registry.json", [_entry(node=node)])
    before = _digest(tree)

    result = _run(tree, registry, "--timeout", "1")

    assert result.returncode == 2, result.stdout + result.stderr
    assert "TIMEOUT guard" in result.stdout
    assert node in result.stdout
    assert _digest(tree) == before


def test_the_runner_never_writes_to_the_tree_it_reads(tmp_path: Path) -> None:
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(tmp_path / "registry.json", [_entry()])
    before = _digest(tree)

    result = _run(tree, registry)

    assert result.returncode == 0, result.stdout + result.stderr
    assert _digest(tree) == before


@pytest.mark.skipif(
    os.name != "posix", reason="a symlinked source needs POSIX link creation"
)
def test_a_symlinked_source_is_refused_and_its_target_is_untouched(
    tmp_path: Path,
) -> None:
    tree = _make_tree(tmp_path / "tree")
    target = tree / "shared" / "guardmod.py"
    target.parent.mkdir()
    (tree / "src" / "guardmod.py").rename(target)
    (tree / "src" / "guardmod.py").symlink_to(target)
    registry = _registry(tmp_path / "registry.json", [_entry()])
    before = _digest(tree)

    result = _run(tree, registry)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "SOURCE IS A SYMLINK entry 0 (guard)" in result.stdout
    assert _digest(tree) == before
