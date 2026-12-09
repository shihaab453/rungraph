"""Row 10, enforced: a durability guard's own fixture must fail when it is gone.

Row 10 says a check's fixture must bite. A suite can look complete and still
pass when a guard is deleted, because no node's fixture ever reaches the branch
the guard protects. This module is the named check for that row on the
durability harness: for each registered seam it copies the tree to a temporary
directory, runs the named node unmutated as a control, then deletes exactly the
claimed guard term in the copy and runs the same node again.

Each arm writes a JUnit report into the copy, and the decision reads that
report's exact testcase for the registered node instead of the process exit
code. The exit code alone has two false passes: a run whose only node was
skipped exits 0, and a setup error exits 1 without ever entering the test body.
So the control must exit 0 and record exactly one entry, ``passed`` with no
``skipped``, ``failure`` or ``error`` child, and the mutated arm must exit 1 and
record exactly one entry, ``failure``, which pytest writes for a call-phase
failure and not for a setup or teardown ``error``. A node whose body fails and
whose fixture then errors gets two entries, so the reader keeps every entry and
refuses anything but one. A child killed after it wrote the report is refused on
its exit status, which the JUnit file cannot show. A missing testcase, a skipped
node, a green node or an error in either arm fails this module loudly and prints
the report lines. So does a surviving mutant, a timeout or crash, an anchor that
is missing or ambiguous, and an anchor that no longer sits on its registered
line. None of them skips, so a refactor cannot quietly retire a guard or move it
out from under the line the registry claims.

Four regression nodes build a throwaway tree with one deliberately skipped
test, one test whose fixture raises in setup, one whose body fails and whose
teardown also raises, and one whose child kills itself after the report is
written, and require the decision to reject all four. They are the false passes
above, kept as nodes so the shortcuts cannot come back.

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
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable

# The durability harness, its fixtures and the ``ulimit``/``timeout`` cap are
# POSIX only, so this module is too. On Windows it reports seven skips.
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


# Ordering dependency: the exclusive-stage-create branch (#253) inserts about
# 196 lines above the sweeps, so if it lands first these two anchors move to
# about lines 845 and 889. The registry line must move with them, and the
# anchor-drift failure below names both numbers.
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

CONTROL_REPORT = "row10-control.xml"
MUTATED_REPORT = "row10-mutated.xml"


@dataclass(frozen=True)
class Outcome:
    """One result entry for a node in a JUnit report."""

    node: str
    status: str
    detail: str

    def line(self) -> str:
        if self.detail:
            return f"{self.node}: {self.status} ({self.detail})"
        return f"{self.node}: {self.status}"


@dataclass(frozen=True)
class Arm:
    """One arm's child status and every result entry the report holds."""

    entries: tuple[Outcome, ...]
    exit_code: int

    def lines(self) -> str:
        return "\n".join(entry.line() for entry in self.entries)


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


def _run_node(tree: Path, node: str, report: Path) -> int:
    """Run one pytest node in ``tree`` under the pinned interpreter and caps."""
    if not Path(PYTHON).is_file():
        pytest.fail(f"the pinned interpreter {PYTHON} is not a file")
    argv = [
        PYTHON,
        "-m",
        "pytest",
        node,
        "-q",
        "-p",
        "no:cacheprovider",
        f"--junitxml={report}",
    ]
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
    completed = subprocess.run(
        ["/bin/sh", "-c", command],
        cwd=tree,
        env=environment,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS + 30,
        check=False,
    )
    return completed.returncode


def _case_node(case: ElementTree.Element) -> str:
    """Return the pytest node id a JUnit testcase names."""
    classname = case.get("classname", "")
    name = case.get("name", "")
    return f"{classname.replace('.', '/')}.py::{name}"


def _case_detail(element: ElementTree.Element) -> str:
    """Return a one-line detail for a testcase's outcome child."""
    message = element.get("message")
    if message:
        return message
    text = (element.text or "").strip().splitlines()
    return text[0] if text else ""


STATUS = {"skipped": "skipped", "failure": "failed", "error": "error"}


def _read_entries(report: Path, node: str) -> tuple[Outcome, ...]:
    """Return every result entry a JUnit report holds for ``node``.

    A node whose body fails and whose fixture then errors in teardown gets two
    testcase entries, so this keeps them all rather than returning the first.
    A report that cannot be read, or that names no testcase for the node, is
    one ``missing`` entry so the caller can still print a report line.
    """
    try:
        suite = ElementTree.parse(report).getroot()
    except (OSError, ElementTree.ParseError) as error:
        return (
            Outcome(node, "missing", f"no usable JUnit report at {report}: {error}"),
        )
    entries = []
    for case in suite.iter("testcase"):
        if _case_node(case) != node:
            continue
        found = None
        for child in case:
            if child.tag in STATUS:
                found = Outcome(node, STATUS[child.tag], _case_detail(child))
                break
        entries.append(found or Outcome(node, "passed", ""))
    if not entries:
        return (Outcome(node, "missing", f"no testcase for {node} in {report}"),)
    return tuple(entries)


def _arm(tree: Path, seam: Seam, report_name: str, label: str) -> Arm:
    """Run one arm and return its child status and every result entry."""
    report = tree / report_name
    try:
        exit_code = _run_node(tree, seam.node, report)
    except subprocess.TimeoutExpired:
        pytest.fail(
            f"seam {seam.name}: the {label} arm of {seam.node} exceeded "
            f"{TIMEOUT_SECONDS} seconds and wrote no report"
        )
    return Arm(_read_entries(report, seam.node), exit_code)


def _require_single(arm: Arm, seam: Seam, role: str) -> Outcome:
    """Fail unless the arm holds exactly one result entry for the node."""
    if len(arm.entries) != 1:
        pytest.fail(
            f"seam {seam.name}: the {role} arm holds {len(arm.entries)} result "
            f"entries for {seam.node}, not one; a failure plus a teardown error "
            "must not pass on whichever entry is listed first; report lines:\n"
            + arm.lines()
        )
    return arm.entries[0]


def _require_control(arm: Arm, seam: Seam) -> None:
    """Fail unless the control child exited 0 and recorded a real pass."""
    if arm.exit_code != 0:
        pytest.fail(
            f"seam {seam.name}: the control child exited {arm.exit_code}, not "
            f"0; report lines:\n{arm.lines()}"
        )
    outcome = _require_single(arm, seam, "control")
    if outcome.status != "passed":
        pytest.fail(
            f"seam {seam.name}: the control arm did not pass {seam.node}; "
            f"report line: {outcome.line()}. A skipped, failed, errored or "
            "missing control is not a pass, so the mutated arm proves nothing"
        )


def _require_mutant(arm: Arm, seam: Seam) -> None:
    """Fail unless the mutant child exited 1 with a call-phase failure."""
    if arm.exit_code != 1:
        pytest.fail(
            f"seam {seam.name}: the mutated child exited {arm.exit_code}, not "
            f"1; a killed child that already wrote its report still proves "
            f"nothing; report lines:\n{arm.lines()}"
        )
    outcome = _require_single(arm, seam, "mutated")
    if outcome.status != "failed":
        pytest.fail(
            f"seam {seam.name}: the mutated arm did not fail {seam.node} in its "
            f"call phase; report line: {outcome.line()}. A skip, an error in "
            "setup or teardown, a missing node and a green node all leave the "
            "guard unproven"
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
            "reconfirm the seam by hand. If the exclusive-stage-create branch "
            "(#253) landed first, the two sweep anchors moved to about 845 and "
            "889."
        )
    source.write_text(text.replace(seam.anchor, seam.mutation), encoding="utf-8")


def _write_regression_tree(root: Path, source: str) -> str:
    """Write a one-test tree and return its node id."""
    tests = root / "tests"
    tests.mkdir(parents=True)
    (tests / "test_regression_pin.py").write_text(source, encoding="utf-8")
    return "tests/test_regression_pin.py::test_regression_pin"


@pytest.mark.parametrize("seam", SEAMS, ids=[seam.name for seam in SEAMS])
def test_each_registered_seam_bites(seam: Seam, tmp_path: Path) -> None:
    """The control passes and the mutated run fails at the named node."""
    tree = tmp_path / "tree"
    _copy_tree(tree)

    control = _arm(tree, seam, CONTROL_REPORT, "control")
    _require_control(control, seam)

    _mutate(tree, seam)
    mutated = _arm(tree, seam, MUTATED_REPORT, "mutated")
    _require_mutant(mutated, seam)


def test_a_skipped_control_is_not_a_pass(tmp_path: Path) -> None:
    """A control that skips exits 0 and used to pass; it must fail loudly."""
    tree = tmp_path / "tree"
    node = _write_regression_tree(
        tree,
        "import pytest\n"
        "\n"
        "\n"
        "@pytest.mark.skip(reason='deliberately skipped')\n"
        "def test_regression_pin():\n"
        "    assert False\n",
    )
    seam = Seam("skipped-control", Path("unused.py"), 1, "", "", node)
    arm = _arm(tree, seam, CONTROL_REPORT, "control")
    assert [entry.status for entry in arm.entries] == ["skipped"]
    with pytest.raises(pytest.fail.Exception) as raised:
        _require_control(arm, seam)
    assert "skipped" in str(raised.value)
    assert "deliberately skipped" in str(raised.value)


def test_a_setup_error_is_not_a_call_phase_failure(tmp_path: Path) -> None:
    """A setup error exits 1 without the body; it must not count as a bite."""
    tree = tmp_path / "tree"
    node = _write_regression_tree(
        tree,
        "import pytest\n"
        "\n"
        "\n"
        "@pytest.fixture\n"
        "def broken():\n"
        "    raise RuntimeError('setup exploded')\n"
        "\n"
        "\n"
        "def test_regression_pin(broken):\n"
        "    assert True\n",
    )
    seam = Seam("erroring-mutant", Path("unused.py"), 1, "", "", node)
    arm = _arm(tree, seam, MUTATED_REPORT, "mutated")
    assert [entry.status for entry in arm.entries] == ["error"]
    with pytest.raises(pytest.fail.Exception) as raised:
        _require_mutant(arm, seam)
    assert "error" in str(raised.value)
    assert "setup exploded" in str(raised.value)


def test_a_duplicated_result_is_rejected(tmp_path: Path) -> None:
    """A body failure plus a teardown error lists two entries; reject both."""
    tree = tmp_path / "tree"
    node = _write_regression_tree(
        tree,
        "import pytest\n"
        "\n"
        "\n"
        "@pytest.fixture\n"
        "def boom():\n"
        "    yield\n"
        "    raise RuntimeError('teardown exploded')\n"
        "\n"
        "\n"
        "def test_regression_pin(boom):\n"
        "    assert 1 == 2\n",
    )
    seam = Seam("duplicated-result", Path("unused.py"), 1, "", "", node)
    arm = _arm(tree, seam, MUTATED_REPORT, "mutated")
    assert arm.exit_code == 1
    assert [entry.status for entry in arm.entries] == ["failed", "error"]
    with pytest.raises(pytest.fail.Exception) as raised:
        _require_mutant(arm, seam)
    message = str(raised.value)
    assert "2 result entries" in message
    for entry in arm.entries:
        assert entry.line() in message


def test_a_child_killed_after_its_report_is_rejected(tmp_path: Path) -> None:
    """A SIGTERM after the report leaves a failure and exit 143; reject it."""
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "conftest.py").write_text(
        "import os\n"
        "import signal\n"
        "\n"
        "\n"
        "def pytest_unconfigure(config):\n"
        "    os.kill(os.getpid(), signal.SIGTERM)\n",
        encoding="utf-8",
    )
    node = _write_regression_tree(
        tree,
        "def test_regression_pin():\n"
        "    assert 1 == 2\n",
    )
    seam = Seam("killed-child", Path("unused.py"), 1, "", "", node)
    arm = _arm(tree, seam, MUTATED_REPORT, "mutated")
    assert arm.exit_code == 143
    assert [entry.status for entry in arm.entries] == ["failed"]
    with pytest.raises(pytest.fail.Exception) as raised:
        _require_mutant(arm, seam)
    assert "143" in str(raised.value)
