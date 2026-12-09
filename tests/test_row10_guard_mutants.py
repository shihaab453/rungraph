"""Row 10, enforced: a durability guard's own fixture must fail when it is gone.

Row 10 says a check's fixture must bite. A suite can look complete and still
pass when a guard is deleted, because no node's fixture ever reaches the branch
the guard protects. This module is the named check for that row on the
durability harness: for each registered seam it copies the tree to a temporary
directory, runs the named node unmutated as a control, then deletes exactly the
claimed guard term in the copy and runs the same node again.

The control is mandatory. A node that always fails would otherwise "kill" every
mutant for free, so the control must exit 0 and the mutated run must exit 1
before the seam counts as enforced. A surviving mutant, a control that fails, a
mutated run that times out or crashes, a mutated run that fails somewhere other
than the named node, an anchor that is missing or ambiguous, and an anchor that
no longer sits on its registered line all fail this module loudly. None of them
skips, so a refactor cannot quietly retire a guard or move it out from under the
line the registry claims.

The copy is mutated in place and discarded, so the working tree is never
written. Each run is capped with a memory limit and a timeout, and the child
gets no bytecode cache, no Git configuration and no lazy fetch, so it is
offline and cannot be masked by a stale ``.pyc``. The interpreter is the one
running this module, passed explicitly, so a different ``python`` on ``PATH``
cannot decide the result.

Only seams that genuinely survive are registered. At this base the three
``st_uid`` terms are already killed by their own nodes, so they are recorded in
the module docstring of ``tests/test_durability_recovery.py`` and not restated
here; the two sweep ``is_symlink`` terms had no node reaching them until this
change, which is why they are the registry.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable

# The durability harness, its fixtures and the ``ulimit``/``timeout`` cap are
# POSIX only, so this module is too. On Windows it reports three skips.
pytestmark = pytest.mark.skipif(
    os.name != "posix", reason="the durability harness and its caps are POSIX only"
)

# The cap the harness rules name, in kilobytes (2.5 GB of address space), and a
# timeout that is generous for one node and still bounds a hung run.
MEMORY_LIMIT_KB = 2_500_000
TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class Seam:
    """One guard term, the line it sits on, and the node that must bite."""

    name: str
    path: Path
    line: int
    anchor: str
    mutation: str
    node: str


SEAMS = (
    Seam(
        name="cache-sweep-symlink",
        path=Path("scripts") / "check_durability_mutations.py",
        line=649,
        anchor="            if not entry.is_dir() or entry.is_symlink():\n",
        mutation="            if not entry.is_dir():\n",
        node=(
            "tests/test_durability_recovery.py::"
            "test_a_symlinked_cache_directory_is_left_alone"
        ),
    ),
    Seam(
        name="stage-sweep-symlink",
        path=Path("scripts") / "check_durability_mutations.py",
        line=693,
        anchor="                if not entry.is_file() or entry.is_symlink():\n",
        mutation="                if not entry.is_file():\n",
        node=(
            "tests/test_durability_recovery.py::"
            "test_a_symlinked_stage_temporary_survives_the_sweep"
        ),
    ),
)


def test_the_registry_is_not_empty() -> None:
    """An empty registry would make this module pass without checking anything."""
    assert SEAMS, "row 10 registers no seam, so nothing is enforced"


def _copy_tree(destination: Path) -> None:
    """Copy the checkout this module runs in, without Git or a virtualenv."""
    shutil.copytree(
        ROOT,
        destination,
        symlinks=True,
        ignore=shutil.ignore_patterns(
            ".git", ".venv", ".pytest_cache", "__pycache__", "*.pyc"
        ),
    )


def _run_node(tree: Path, node: str) -> subprocess.CompletedProcess[str]:
    """Run one pytest node in ``tree`` under the pinned interpreter and caps."""
    if not Path(PYTHON).is_file():
        pytest.fail(f"the pinned interpreter {PYTHON} is not a file")
    argv = [PYTHON, "-m", "pytest", node, "-q", "-p", "no:cacheprovider"]
    command = (
        f"(ulimit -v {MEMORY_LIMIT_KB}; "
        f"timeout -k 10 {TIMEOUT_SECONDS} "
        + " ".join(shlex.quote(part) for part in argv)
        + ")"
    )
    environment = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tree),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_NO_LAZY_FETCH": "1",
        "PYTHONHASHSEED": "0",
        "PYTHONPATH": str(tree / "src"),
    }
    return subprocess.run(
        ["/bin/sh", "-c", command],
        cwd=tree,
        env=environment,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS + 30,
        check=False,
    )


def _mutate(tree: Path, seam: Seam) -> None:
    """Delete ``seam``'s guard term in ``tree``, refusing a moved anchor."""
    source = tree / seam.path
    text = source.read_text(encoding="utf-8")
    count = text.count(seam.anchor)
    if count != 1:
        pytest.fail(
            f"seam {seam.name}: {seam.path} holds its anchor {count} times, "
            "not once, so the mutation cannot be applied; a refactor must "
            "update this registry instead of retiring the guard"
        )
    line = text[: text.index(seam.anchor)].count("\n") + 1
    if line != seam.line:
        pytest.fail(
            f"seam {seam.name}: the anchor sits at {seam.path}:{line}, not the "
            f"registered {seam.path}:{seam.line}; update the registry line and "
            "reconfirm the seam by hand"
        )
    source.write_text(text.replace(seam.anchor, seam.mutation), encoding="utf-8")


@pytest.mark.parametrize("seam", SEAMS, ids=[seam.name for seam in SEAMS])
def test_each_registered_seam_bites(seam: Seam, tmp_path: Path) -> None:
    """The control passes and the mutated run fails at the named node."""
    tree = tmp_path / "tree"
    _copy_tree(tree)

    control = _run_node(tree, seam.node)
    if control.returncode != 0:
        pytest.fail(
            f"seam {seam.name}: the control run of {seam.node} exited "
            f"{control.returncode}, not 0, so the node does not pass before "
            f"the mutation\n{control.stdout}{control.stderr}"
        )

    _mutate(tree, seam)
    mutated = _run_node(tree, seam.node)

    if mutated.returncode == 0:
        pytest.fail(
            f"seam {seam.name} survives: deleting {seam.path}:{seam.line} "
            f"still leaves {seam.node} green (control exit "
            f"{control.returncode}, mutated exit {mutated.returncode}); the "
            "guard is not load-bearing for the node that claims it"
        )
    if mutated.returncode != 1:
        pytest.fail(
            f"seam {seam.name}: the mutated run of {seam.node} exited "
            f"{mutated.returncode}, not 1, so it did not fail as a test "
            f"(control exit {control.returncode})\n{mutated.stdout}{mutated.stderr}"
        )
    output = mutated.stdout + mutated.stderr
    if seam.node not in output:
        pytest.fail(
            f"seam {seam.name}: the mutated run failed at something other than "
            f"{seam.node} (control exit {control.returncode}, mutated exit "
            f"{mutated.returncode})\n{output}"
        )
