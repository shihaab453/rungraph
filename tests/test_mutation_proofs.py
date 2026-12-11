"""Proofs for the mutation-proof runner in ``scripts/check_mutation_proofs.py``.

Each test drives the runner as a subprocess against a small fixture tree, so no
test writes to this checkout and almost none depends on its source. The fixtures
hold one guarded refusal, one node that depends on it and, where a case needs it,
a node that does not. One node runs a real adapter entry against this checkout,
read-only, because the adapter bug it pins needs an installed distribution.

Two nodes guard the runner's central promise, that it reads the tree it names and
mutates only its private copy. One records every path's bytes, inode and
modification time before and after a run, because a runner that mutated the named
tree in place would restore the content and change only the identity. The other
runs a node that writes a marker beside itself, so a run that executed the node
inside the named tree leaves the marker behind.

Anchor text is written with ``newline="\\n"`` so a checkout that would apply
CRLF translation cannot make the fixture and the registry disagree.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Optional

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "check_mutation_proofs.py"
NODE = "tests/test_guard.py::test_a_negative_value_is_named"
NON_ASCII_ID = "guard-caf\u00e9"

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

MARKER_TEST = '''"""A node that records the tree it ran in."""

from __future__ import annotations

from pathlib import Path

from guardmod import check


def test_a_negative_value_is_named():
    root = Path(__file__).resolve().parents[1]
    (root / "node-ran-here.marker").write_text("the node ran here\\n", encoding="utf-8")
    assert check(-1) == "negative"
'''

SWAP_NODE = "tests/test_guard.py::test_the_source_becomes_a_symlink"

SWAP_TEST = '''"""A node that swaps its source for a link to a file outside the tree."""

from __future__ import annotations

from pathlib import Path


def test_the_source_becomes_a_symlink():
    root = Path(__file__).resolve().parents[1]
    target = Path((root / "sentinel-path.txt").read_text(encoding="utf-8"))
    source = root / "src" / "guardmod.py"
    source.unlink()
    source.symlink_to(target)
'''

REASON_TEST = '''"""A node whose failure carries its own reason."""

from __future__ import annotations

from guardmod import check


def test_a_negative_value_is_named():
    assert check(-1) == "negative", "the guarded branch was not reached"
'''

KERAS_SOURCE = "packages/runevidence-keras/src/runevidence_keras/adapter.py"
KERAS_NODE = (
    "packages/runevidence-keras/tests/test_keras_adapter.py"
    "::test_history_csv_wins_over_other_csvs"
)
KERAS_ANCHOR = (
    "        preferred = [rel for rel in candidates if rel.lower() == HISTORY_NAME]\n"
    "        if preferred:\n"
    "            history = preferred[0]\n"
)
KERAS_REPLACEMENT = (
    "        preferred = [rel for rel in candidates if rel.lower() == HISTORY_NAME]\n"
    "        if False:  # mutation: the history.csv preference is removed\n"
    "            history = preferred[0]\n"
)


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


def _run(
    tree: Path,
    registry: Path,
    *extra: str,
    env: Optional[dict[str, str]] = None,
) -> subprocess.CompletedProcess:
    environment = dict(os.environ)
    if env:
        environment.update(env)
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
        env=environment,
    )


def _tree_state(root: Path) -> dict[str, object]:
    """Record every path's bytes, inode, modification time and link target."""
    state: dict[str, object] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            state[relative] = (
                "symlink",
                os.readlink(path),
                info.st_ino,
                info.st_mtime_ns,
            )
        elif stat.S_ISDIR(info.st_mode):
            state[relative] = ("directory", info.st_ino, info.st_mtime_ns)
        else:
            state[relative] = (
                hashlib.sha256(path.read_bytes()).hexdigest(),
                info.st_ino,
                info.st_mtime_ns,
                info.st_size,
            )
    return state


def _changed_paths(
    before: dict[str, object], after: dict[str, object]
) -> list[str]:
    """Name the paths whose state differs, so a failure says what moved."""
    return sorted(
        path for path in set(before) | set(after) if before.get(path) != after.get(path)
    )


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


def test_a_registry_that_is_not_utf8_is_refused_by_name(tmp_path: Path) -> None:
    """A registry that is not valid UTF-8 is a named refusal, not a traceback.

    ``read_text`` raises ``UnicodeDecodeError`` on the first bad byte, and that
    is a ``ValueError``, not the ``OSError`` the reader caught, so the process
    used to die with a traceback and exit 1. The refusal names the registry path,
    exits 2 and leaves the named tree untouched. Only the named prefix and the
    path are pinned: the decoder's own wording moves between Python versions and
    between platforms, so a phrase like ``invalid start byte`` would make this
    node fail on an interpreter that words the same refusal differently.
    """
    tree = _make_tree(tmp_path / "tree")
    registry = tmp_path / "registry.json"
    registry.write_bytes(json.dumps([_entry()]).encode("utf-8") + b"\xff\xfe")
    before = _tree_state(tree)

    result = _run(tree, registry)
    output = result.stdout + result.stderr

    assert result.returncode == 2, output
    assert "REGISTRY NOT UTF-8" in result.stdout
    assert "is not valid UTF-8" in result.stdout
    assert str(registry) in result.stdout
    assert "Traceback" not in output
    after = _tree_state(tree)
    assert after == before, _changed_paths(before, after)


def test_a_lone_surrogate_in_an_anchor_is_refused_by_name(tmp_path: Path) -> None:
    """An anchor that JSON can hold but UTF-8 cannot encode is refused by name.

    ``json.dumps`` escapes a lone surrogate as ``\\ud800``, so the registry file
    stays valid UTF-8 and loads cleanly; the crash came later, when the anchor
    was encoded to bytes to match the source. The refusal names the entry and
    the source, exits 2, prints no traceback and leaves the named tree
    untouched.
    """
    tree = _make_tree(tmp_path / "tree")
    anchor = '    if value < 0:\n        return "negative' + chr(0xD800) + '"\n'
    registry = _registry(tmp_path / "registry.json", [_entry(anchor=anchor)])
    before = _tree_state(tree)

    result = _run(tree, registry)
    output = result.stdout + result.stderr

    assert result.returncode == 2, output
    assert "ANCHOR NOT UTF-8 guard" in result.stdout
    assert "src/guardmod.py" in result.stdout
    assert "Traceback" not in output
    after = _tree_state(tree)
    assert after == before, _changed_paths(before, after)


def test_a_lone_surrogate_in_an_id_is_refused_by_name(tmp_path: Path) -> None:
    """An id that JSON can hold but UTF-8 cannot encode is refused by name.

    ``json.dumps`` escapes a lone surrogate as ``\\ud800``, so the registry file
    stays valid UTF-8 and loads cleanly. The id is printed on every result line,
    so the crash came later, when stdout encoded it, with a traceback and exit 1.
    The refusal names the field and the entry index, because the id itself
    cannot be printed, exits 2 and leaves the named tree untouched.
    """
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(
        tmp_path / "registry.json", [_entry(id="guard" + chr(0xD800))]
    )
    before = _tree_state(tree)

    result = _run(tree, registry)
    output = result.stdout + result.stderr

    assert result.returncode == 2, output
    assert "ENTRY NOT UTF-8 id entry 0" in result.stdout
    assert "Traceback" not in output
    after = _tree_state(tree)
    assert after == before, _changed_paths(before, after)


def test_a_lone_surrogate_in_a_node_is_refused_by_name(tmp_path: Path) -> None:
    """A node that JSON can hold but UTF-8 cannot encode is refused by name.

    The node is printed on a false-pin line and passed to the child process as
    an argument, so the crash came later than the decode and the anchor check,
    with a traceback and exit 1. The refusal names the field, the entry index and
    its id, exits 2 and leaves the named tree untouched.
    """
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(
        tmp_path / "registry.json", [_entry(node=NODE + chr(0xD800))]
    )
    before = _tree_state(tree)

    result = _run(tree, registry)
    output = result.stdout + result.stderr

    assert result.returncode == 2, output
    assert "ENTRY NOT UTF-8 node entry 0 (guard)" in result.stdout
    assert "Traceback" not in output
    after = _tree_state(tree)
    assert after == before, _changed_paths(before, after)


def test_a_non_ascii_result_line_survives_an_ascii_stream(tmp_path: Path) -> None:
    """A named result line prints on a stream that cannot encode its id.

    A valid non-ASCII id passes the UTF-8 read, so the entry is accepted. The
    bite line printed it with the stream's default ``strict`` handler, so an
    ASCII stream (``PYTHONIOENCODING=ascii``) raised ``UnicodeEncodeError``,
    printed a traceback and exited 1 instead of the intended bite and exit 0.
    With ``backslashreplace`` the id is shown as a readable escape, the run
    prints no traceback, and its exit code matches the same run on a UTF-8
    stream.
    """
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(tmp_path / "registry.json", [_entry(id=NON_ASCII_ID)])

    utf8 = _run(tree, registry, env={"PYTHONIOENCODING": "utf-8"})
    ascii_run = _run(tree, registry, env={"PYTHONIOENCODING": "ascii"})
    output = ascii_run.stdout + ascii_run.stderr

    assert utf8.returncode == 0, utf8.stdout + utf8.stderr
    assert ascii_run.returncode == utf8.returncode, output
    assert "BITE guard-caf\\xe9" in ascii_run.stdout
    assert "0 false pins" in ascii_run.stdout
    assert "Traceback" not in output
    assert "UnicodeEncodeError" not in output


def test_a_non_ascii_id_in_a_refusal_survives_an_ascii_stream(
    tmp_path: Path,
) -> None:
    """A refusal prints its non-ASCII id on a stream that cannot encode it.

    The missing-anchor refusal names the entry id. That id is valid UTF-8, so
    the read accepts it, but the refusal's ``print`` used the stream's default
    ``strict`` handler: on an ASCII stream it raised ``UnicodeEncodeError``,
    printed a traceback and exited 1 instead of the intended exit 2. With
    ``backslashreplace`` the id appears as a readable escape, the refusal is
    still named, no traceback is printed, and the exit code matches the same
    refusal on a UTF-8 stream.
    """
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(
        tmp_path / "registry.json",
        [
            _entry(
                id=NON_ASCII_ID,
                anchor='    if value < 0:\n        return "absent"\n',
            )
        ],
    )

    utf8 = _run(tree, registry, env={"PYTHONIOENCODING": "utf-8"})
    ascii_run = _run(tree, registry, env={"PYTHONIOENCODING": "ascii"})
    output = ascii_run.stdout + ascii_run.stderr

    assert utf8.returncode == 2, utf8.stdout + utf8.stderr
    assert ascii_run.returncode == utf8.returncode, output
    assert "MISSING ANCHOR guard-caf\\xe9" in ascii_run.stdout
    assert "Traceback" not in output
    assert "UnicodeEncodeError" not in output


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
    before = _tree_state(tree)

    result = _run(tree, registry, "--timeout", "1")

    assert result.returncode == 2, result.stdout + result.stderr
    assert "TIMEOUT guard" in result.stdout
    assert node in result.stdout
    after = _tree_state(tree)
    assert after == before, _changed_paths(before, after)


def test_the_runner_never_writes_to_the_tree_it_reads(tmp_path: Path) -> None:
    """The named tree keeps its content, its inodes and its modification times.

    Content alone is not enough: a runner that mutated the named tree in place
    and then restored the saved bytes would pass a byte-for-byte hash, because
    the bytes come back. Only the file identity and its modification time record
    that the write happened, so both are pinned here.
    """
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(tmp_path / "registry.json", [_entry()])
    before = _tree_state(tree)

    result = _run(tree, registry)

    assert result.returncode == 0, result.stdout + result.stderr
    after = _tree_state(tree)
    assert after == before, _changed_paths(before, after)


def test_a_write_from_the_node_lands_in_the_copy_and_not_the_named_tree(
    tmp_path: Path,
) -> None:
    """A node that writes beside itself must not reach the tree it was given."""
    tree = _make_tree(tmp_path / "tree", node=MARKER_TEST)
    registry = _registry(tmp_path / "registry.json", [_entry()])
    before = _tree_state(tree)

    result = _run(tree, registry)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "BITE guard" in result.stdout
    assert list(tree.rglob("node-ran-here.marker")) == []
    after = _tree_state(tree)
    assert after == before, _changed_paths(before, after)


@pytest.mark.skipif(
    os.name != "posix", reason="a symlinked source needs POSIX link creation"
)
def test_a_restore_through_a_swapped_symlink_is_refused_and_the_target_is_untouched(
    tmp_path: Path,
) -> None:
    """A node that swaps the source for a link cannot make the restore write through it."""
    tree = _make_tree(tmp_path / "tree", node=SWAP_TEST)
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_text("outside bytes\n", encoding="utf-8", newline="\n")
    (tree / "sentinel-path.txt").write_text(
        str(sentinel), encoding="utf-8", newline="\n"
    )
    registry = _registry(tmp_path / "registry.json", [_entry(node=SWAP_NODE)])
    before = _tree_state(tree)

    result = _run(tree, registry)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "RESTORE FAILED guard" in result.stdout
    assert "a symlink" in result.stdout
    assert "0 false pins" in result.stdout
    assert sentinel.read_text(encoding="utf-8") == "outside bytes\n"
    after = _tree_state(tree)
    assert after == before, _changed_paths(before, after)


def test_a_bite_prints_the_reason_the_node_failed(tmp_path: Path) -> None:
    """A bite carries a short excerpt of the node's own output, not only its exit code."""
    tree = _make_tree(tmp_path / "tree", node=REASON_TEST)
    registry = _registry(tmp_path / "registry.json", [_entry()])

    result = _run(tree, registry)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "BITE guard" in result.stdout
    assert "the guarded branch was not reached" in result.stdout
    assert "  | " in result.stdout


@pytest.mark.skipif(
    os.name != "posix", reason="the Keras adapter needs POSIX descriptor reads"
)
def test_a_real_adapter_entry_bites_from_the_copy(tmp_path: Path) -> None:
    """An adapter source under ``packages/*/src`` is mutated in the module that is imported.

    The installed adapter distribution puts this checkout on the interpreter's
    path through its editable file. With only ``src`` on ``PYTHONPATH`` the node
    imports the unmutated adapter from there, so the removal is invisible and the
    entry is reported as a false pin; the copy's package source must come first.
    """
    if importlib.util.find_spec("runevidence_keras") is None:
        pytest.skip("install packages/runevidence-keras to run its node")
    registry = _registry(
        tmp_path / "registry.json",
        [
            {
                "id": "keras-history-preferred",
                "source": KERAS_SOURCE,
                "anchor": KERAS_ANCHOR,
                "replacement": KERAS_REPLACEMENT,
                "node": KERAS_NODE,
            }
        ],
    )

    result = _run(ROOT, registry)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "BITE keras-history-preferred" in result.stdout
    assert "more than one CSV is present" in result.stdout
    assert "0 false pins" in result.stdout


def test_a_nul_byte_in_a_source_is_a_named_fault_and_never_a_false_pin(
    tmp_path: Path,
) -> None:
    """A NUL byte is refused by name on every platform, never counted as a pin.

    The refusing branch differs by platform, and both named refusals are
    accepted. Where the path helpers raise on the bad name, the per-entry catch
    prints a ``FAULT`` naming the embedded null; where they swallow it, the
    source fails the regular-file check as a ``MALFORMED ENTRY``. Only the parts
    that do not move are pinned: exit 2, the entry id, and no traceback.
    """
    tree = _make_tree(tmp_path / "tree")
    registry = _registry(
        tmp_path / "registry.json", [_entry(source="src/guardmod.py\x00")]
    )

    result = _run(tree, registry)
    output = result.stdout + result.stderr

    assert result.returncode == 2, output
    assert "entry 0 (guard)" in output
    assert "Traceback" not in output
    fault = "FAULT entry 0 (guard)" in output and "embedded null" in output
    malformed = "MALFORMED ENTRY entry 0 (guard)" in output
    assert fault or malformed, output


def test_a_node_path_that_collects_nothing_is_refused_at_exit_five(
    tmp_path: Path,
) -> None:
    """pytest exit 5 is a fault, and the entry is not counted as a bite."""
    tree = _make_tree(tmp_path / "tree")
    (tree / "tests" / "hollow").mkdir()
    node = "tests/hollow"
    registry = _registry(tmp_path / "registry.json", [_entry(node=node)])

    result = _run(tree, registry)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "NODE NOT COLLECTED guard" in result.stdout
    assert node in result.stdout
    assert "0 bites" in result.stdout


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
    before = _tree_state(tree)

    result = _run(tree, registry)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "SOURCE IS A SYMLINK entry 0 (guard)" in result.stdout
    after = _tree_state(tree)
    assert after == before, _changed_paths(before, after)
