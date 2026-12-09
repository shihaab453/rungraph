"""Row 10, enforced: a durability guard's own fixture must fail when it is gone.

Row 10 says a check's fixture must bite. A suite can look complete and still
pass when a guard is deleted, because no node's fixture ever reaches the branch
the guard protects. This module is the named check for that row on the
durability harness: for each registered seam it prepares a control arm and a
mutant arm, runs the named node in the control, deletes exactly the claimed
guard term in the mutant's copy, and runs the same node there.

Each arm owns a fresh copy of the tree plus its own HOME, TMPDIR and bytecode
cache prefix, all siblings under the test's scratch root, and both are asserted
disjoint before anything runs. They are deleted together after the pair, so a
cache or home file the control writes cannot make the mutant fail on leftover
state instead of the mutation.

Each arm writes a JUnit report into its own root, and the decision reads that
report's exact testcase for the registered node instead of the process exit
code. The exit code alone has two false passes: a run whose only node was
skipped exits 0, and a setup error exits 1 without ever entering the test body.
So the control must exit 0 and record exactly one entry, ``passed`` with no
``skipped``, ``failure`` or ``error`` child, and the mutated arm must exit 1 and
record exactly one entry, ``failure``, which pytest writes for a call-phase
failure and not for a setup or teardown ``error``. A node whose body fails and
whose fixture then errors gets two entries, so the reader keeps every entry and
refuses anything but one. A child killed after it wrote the report is refused on
its exit status, which the JUnit file cannot show. A strict XPASS is written as
a ``failure`` with exit 1 even though the body passed, so any entry whose
message or type mentions XPASS, a deselection or a rerun is refused as well. A
missing testcase, a skipped node, a green node or an error in either arm fails
this module loudly and prints the report lines. So does a surviving mutant, a
timeout or crash, an anchor that is missing or ambiguous, and an anchor that no
longer sits on its registered line. None of them skips, so a refactor cannot
quietly retire a guard or move it out from under the line the registry claims.

Six regression nodes build a throwaway tree with one deliberately skipped test,
one test whose fixture raises in setup, one whose body fails and whose teardown
also raises, one whose child kills itself after the report is written and one
that hangs past the deadline, one strict xfail that passes, and one whose
control writes a home cache file that would poison a shared mutant, and require
the decision to reject or isolate each case. They are the false passes above, kept as nodes so the shortcuts cannot
come back.

The copies are mutated in place and discarded, so the working tree is never
written. Each run is capped with a wall-clock deadline that the runner enforces
by killing the child's process group, so a hung child fails its arm loudly and
no external tool is needed on any POSIX platform. The child gets no bytecode
cache, no Git configuration and no lazy fetch, so it is offline and cannot be
masked by a stale ``.pyc``. The interpreter is the one running this module,
passed explicitly, so a different ``python`` on ``PATH`` cannot decide the
result.

Only seams that genuinely survive are registered. At this base the three
``st_uid`` terms are already killed by their own nodes, so they are recorded in
the module docstring of ``tests/test_durability_recovery.py`` and not restated
here; the two sweep ``is_symlink`` terms had no node reaching them until this
change, which is why they are the registry.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable

# The durability harness and its fixtures are POSIX only, so this module is
# too. On Windows it reports nine skips.
pytestmark = pytest.mark.skipif(
    os.name != "posix", reason="the durability harness and its caps are POSIX only"
)

# A deadline that is generous for one node and still bounds a hung run.
TIMEOUT_SECONDS = 60

CONTROL_REPORT = "row10-control.xml"
MUTATED_REPORT = "row10-mutated.xml"

# A JUnit ``failure`` can stand for something other than a failed assertion.
# A strict XPASS is written as a failure with exit 1, and a deselection or a
# rerun report can reuse the same shape. None of them proves the guard bites.
NOT_A_BITE = ("xpass", "deselected", "rerun")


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
# about lines 858 and 902. The registry line must move with them, and the
# anchor-drift failure below names both numbers.
SEAMS = (
    Seam(
        name="cache-sweep-symlink",
        path=Path("scripts") / "check_durability_mutations.py",
        line=858,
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
        line=902,
        anchor="                if not entry.is_file() or entry.is_symlink():\n",
        mutation="                if not entry.is_file():\n",
        node=(
            "tests/test_durability_recovery.py::"
            "test_a_symlinked_stage_temporary_survives_the_sweep"
        ),
    ),
)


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


@dataclass(frozen=True)
class Workspace:
    """One arm's fresh copy of the tree and its own home and caches."""

    root: Path
    tree: Path
    home: Path
    tmp: Path
    pycache: Path

    def paths(self) -> tuple[Path, ...]:
        return (self.root, self.tree, self.home, self.tmp, self.pycache)


def test_the_registry_is_not_empty() -> None:
    """An empty registry would make this module pass without checking anything."""
    assert SEAMS, "row 10 registers no seam, so nothing is enforced"


def _copy_tree(source: Path, destination: Path) -> None:
    """Copy a tree, without Git or a virtualenv."""
    shutil.copytree(
        source,
        destination,
        symlinks=True,
        ignore=shutil.ignore_patterns(
            ".git", ".venv", ".pytest_cache", "__pycache__", "*.pyc"
        ),
    )


def _prepare_workspace(root: Path, source: Path) -> Workspace:
    """Give one arm a fresh copy and its own home, temp and cache prefix."""
    root.mkdir(parents=True)
    workspace = Workspace(
        root=root,
        tree=root / "tree",
        home=root / "home",
        tmp=root / "tmp",
        pycache=root / "pycache",
    )
    _copy_tree(source, workspace.tree)
    for path in (workspace.home, workspace.tmp, workspace.pycache):
        path.mkdir(parents=True)
    (workspace.home / ".cache").mkdir()
    return workspace


def _assert_isolated(control: Workspace, mutant: Workspace) -> None:
    """Fail before running if one arm's root holds any of the other's paths."""
    assert control.root != mutant.root
    assert not control.root.is_relative_to(mutant.root)
    assert not mutant.root.is_relative_to(control.root)
    assert set(control.paths()).isdisjoint(mutant.paths())
    for arm, other in ((control, mutant), (mutant, control)):
        for path in (other.tree, other.home, other.tmp, other.pycache):
            assert not path.is_relative_to(arm.root), f"{path} is inside {arm.root}"


def _prepare_pair(
    scratch: Path, source: Path = ROOT
) -> tuple[Workspace, Workspace]:
    """Build a control and a mutant workspace under ``scratch`` and prove them apart."""
    control = _prepare_workspace(scratch / "control", source)
    mutant = _prepare_workspace(scratch / "mutant", source)
    _assert_isolated(control, mutant)
    return control, mutant


def _discard_pair(*workspaces: Workspace) -> None:
    """Delete every arm root after the pair has run."""
    for workspace in workspaces:
        shutil.rmtree(workspace.root, ignore_errors=True)


def _run_node(
    workspace: Workspace, node: str, report: Path, timeout: float
) -> int:
    """Run one pytest node in one arm under the pinned interpreter and deadline.

    The deadline is enforced by this process, and an expiry kills the child's
    whole process group before the timeout is raised. That keeps the runner
    free of any external tool, so the same code path works on every POSIX
    platform.
    """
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
    environment = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(workspace.home),
        "TMPDIR": str(workspace.tmp),
        "XDG_CACHE_HOME": str(workspace.home / ".cache"),
        "PYTHONPYCACHEPREFIX": str(workspace.pycache),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_NO_LAZY_FETCH": "1",
        "PYTHONHASHSEED": "0",
        "PYTHONPATH": str(workspace.tree / "src"),
    }
    process = subprocess.Popen(
        argv,
        cwd=workspace.tree,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()
        raise
    return process.returncode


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


def _arm(
    workspace: Workspace,
    seam: Seam,
    report_name: str,
    label: str,
    timeout: float = TIMEOUT_SECONDS,
) -> Arm:
    """Run one arm and return its child status and every result entry."""
    report = workspace.root / report_name
    try:
        exit_code = _run_node(workspace, seam.node, report, timeout)
    except subprocess.TimeoutExpired:
        pytest.fail(
            f"seam {seam.name}: the {label} arm of {seam.node} exceeded "
            f"{timeout} seconds and wrote no report"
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


def _require_not_a_disguise(arm: Arm, seam: Seam, role: str) -> None:
    """Fail on an XPASS, deselection or rerun report that looks like a bite."""
    for entry in arm.entries:
        lowered = entry.detail.lower()
        for marker in NOT_A_BITE:
            if marker in lowered:
                pytest.fail(
                    f"seam {seam.name}: the {role} arm's result for {seam.node} "
                    f"carries {marker!r}, which is not a real test outcome and "
                    f"cannot stand in for a bite; report line: {entry.line()}"
                )


def _require_control(arm: Arm, seam: Seam) -> None:
    """Fail unless the control child exited 0 and recorded a real pass."""
    if arm.exit_code != 0:
        pytest.fail(
            f"seam {seam.name}: the control child exited {arm.exit_code}, not "
            f"0; report lines:\n{arm.lines()}"
        )
    outcome = _require_single(arm, seam, "control")
    _require_not_a_disguise(arm, seam, "control")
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
    _require_not_a_disguise(arm, seam, "mutated")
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
            "(#253) landed first, the two sweep anchors moved to about 858 and "
            "902."
        )
    source.write_text(text.replace(seam.anchor, seam.mutation), encoding="utf-8")


def _write_regression_tree(root: Path, source: str) -> str:
    """Write a one-test tree and return its node id."""
    tests = root / "tests"
    tests.mkdir(parents=True, exist_ok=True)
    (tests / "test_regression_pin.py").write_text(source, encoding="utf-8")
    return "tests/test_regression_pin.py::test_regression_pin"


@pytest.mark.parametrize("seam", SEAMS, ids=[seam.name for seam in SEAMS])
def test_each_registered_seam_bites(seam: Seam, tmp_path: Path) -> None:
    """The control passes and the mutated run fails at the named node."""
    control, mutant = _prepare_pair(tmp_path / "scratch")
    try:
        control_arm = _arm(control, seam, CONTROL_REPORT, "control")
        _require_control(control_arm, seam)
        _mutate(mutant.tree, seam)
        mutated = _arm(mutant, seam, MUTATED_REPORT, "mutated")
        _require_mutant(mutated, seam)
    finally:
        _discard_pair(control, mutant)


def test_a_skipped_control_is_not_a_pass(tmp_path: Path) -> None:
    """A control that skips exits 0 and used to pass; it must fail loudly."""
    tree = tmp_path / "source"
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
    workspace = _prepare_workspace(tmp_path / "arm", tree)
    try:
        arm = _arm(workspace, seam, CONTROL_REPORT, "control")
    finally:
        _discard_pair(workspace)
    assert [entry.status for entry in arm.entries] == ["skipped"]
    with pytest.raises(pytest.fail.Exception) as raised:
        _require_control(arm, seam)
    assert "skipped" in str(raised.value)
    assert "deliberately skipped" in str(raised.value)


def test_a_setup_error_is_not_a_call_phase_failure(tmp_path: Path) -> None:
    """A setup error exits 1 without the body; it must not count as a bite."""
    tree = tmp_path / "source"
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
    workspace = _prepare_workspace(tmp_path / "arm", tree)
    try:
        arm = _arm(workspace, seam, MUTATED_REPORT, "mutated")
    finally:
        _discard_pair(workspace)
    assert [entry.status for entry in arm.entries] == ["error"]
    with pytest.raises(pytest.fail.Exception) as raised:
        _require_mutant(arm, seam)
    assert "error" in str(raised.value)
    assert "setup exploded" in str(raised.value)


def test_a_duplicated_result_is_rejected(tmp_path: Path) -> None:
    """A body failure plus a teardown error lists two entries; reject both."""
    tree = tmp_path / "source"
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
    workspace = _prepare_workspace(tmp_path / "arm", tree)
    try:
        arm = _arm(workspace, seam, MUTATED_REPORT, "mutated")
    finally:
        _discard_pair(workspace)
    assert arm.exit_code == 1
    assert [entry.status for entry in arm.entries] == ["failed", "error"]
    with pytest.raises(pytest.fail.Exception) as raised:
        _require_mutant(arm, seam)
    message = str(raised.value)
    assert "2 result entries" in message
    for entry in arm.entries:
        assert entry.line() in message


def test_a_child_that_does_not_finish_normally_is_rejected(tmp_path: Path) -> None:
    """A SIGTERM after the report or a hang past the deadline is no bite."""
    tree = tmp_path / "source"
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
    workspace = _prepare_workspace(tmp_path / "arm", tree)
    try:
        arm = _arm(workspace, seam, MUTATED_REPORT, "mutated")
    finally:
        _discard_pair(workspace)
    assert arm.exit_code == -signal.SIGTERM
    assert [entry.status for entry in arm.entries] == ["failed"]
    with pytest.raises(pytest.fail.Exception) as raised:
        _require_mutant(arm, seam)
    assert f"exited {-signal.SIGTERM}" in str(raised.value)

    hang = tmp_path / "hang-source"
    hang_node = _write_regression_tree(
        hang,
        "import time\n"
        "\n"
        "\n"
        "def test_regression_pin():\n"
        "    time.sleep(30)\n",
    )
    hang_seam = Seam("hung-child", Path("unused.py"), 1, "", "", hang_node)
    hang_workspace = _prepare_workspace(tmp_path / "hang-arm", hang)
    started = time.monotonic()
    try:
        with pytest.raises(pytest.fail.Exception) as raised:
            _arm(hang_workspace, hang_seam, MUTATED_REPORT, "mutated", timeout=1)
    finally:
        _discard_pair(hang_workspace)
    assert time.monotonic() - started < 15
    assert "exceeded 1 seconds" in str(raised.value)
    assert "mutated" in str(raised.value)


def test_a_strict_xpass_is_not_a_bite(tmp_path: Path) -> None:
    """A strict xfail that passes is a JUnit failure with exit 1; reject it."""
    tree = tmp_path / "source"
    node = _write_regression_tree(
        tree,
        "import pytest\n"
        "\n"
        "\n"
        "@pytest.mark.xfail(strict=True, reason='must fail')\n"
        "def test_regression_pin():\n"
        "    assert True\n",
    )
    seam = Seam("strict-xpass", Path("unused.py"), 1, "", "", node)
    workspace = _prepare_workspace(tmp_path / "arm", tree)
    try:
        arm = _arm(workspace, seam, MUTATED_REPORT, "mutated")
    finally:
        _discard_pair(workspace)
    assert arm.exit_code == 1
    assert [entry.status for entry in arm.entries] == ["failed"]
    assert "xpass" in arm.entries[0].detail.lower()
    with pytest.raises(pytest.fail.Exception) as raised:
        _require_mutant(arm, seam)
    assert "xpass" in str(raised.value).lower()


def test_a_control_home_cache_does_not_decide_the_mutant(tmp_path: Path) -> None:
    """Each arm gets its own HOME, so control leftovers cannot fail the mutant."""
    tree = tmp_path / "source"
    (tree / "tests").mkdir(parents=True)
    (tree / "tests" / "guard.py").write_text('GUARD = "on"\n', encoding="utf-8")
    node = _write_regression_tree(
        tree,
        "import os\n"
        "from pathlib import Path\n"
        "\n"
        "from guard import GUARD\n"
        "\n"
        "\n"
        "def test_regression_pin():\n"
        "    marker = Path(os.environ['HOME']) / 'cache-marker'\n"
        "    if marker.exists():\n"
        "        raise AssertionError('home cache leaked between arms')\n"
        "    marker.write_text('cached', encoding='utf-8')\n"
        "    assert GUARD == 'on'\n",
    )
    seam = Seam(
        "shared-home",
        Path("tests") / "guard.py",
        1,
        'GUARD = "on"\n',
        'GUARD = "off"\n',
        node,
    )
    control, mutant = _prepare_pair(tmp_path / "scratch", source=tree)
    try:
        control_arm = _arm(control, seam, CONTROL_REPORT, "control")
        _require_control(control_arm, seam)
        _mutate(mutant.tree, seam)
        mutated = _arm(mutant, seam, MUTATED_REPORT, "mutated")
        _require_mutant(mutated, seam)
    finally:
        _discard_pair(control, mutant)
    assert "cache leaked" not in mutated.entries[0].detail
    assert "off" in mutated.entries[0].detail
    assert not control.root.exists()
    assert not mutant.root.exists()
