"""Red and green tests for the runtime swallowed-pin guard.

Each test that plants a node writes a throwaway tree under ``tmp_path`` and
runs a child pytest through ``sys.executable``. The child imports
``runtime_pin_guard`` from this checkout's ``tests`` directory, points its trace
root at the throwaway tree and registers it from a generated conftest. The
green arm of a pair removes that conftest.

The live registry has no exemptions, so the exemption and stale paths run only
here, on planted nodes.

The accepted paired-budget record is ``_MEASUREMENT_RECORD`` below. It is kept
with the tests so the measured numbers live on the branch, not only in a
report.
"""

from __future__ import annotations

import ast
import os
import re
import statistics
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
TESTS = REPO / "tests"
DECOMPOSITION = TESTS / "test_full_set_decomposition.py"
SCALE_MEMORY = TESTS / "test_scale_memory.py"
FOCUSED = "tests/test_repo_hygiene.py::test_pin_tables_distinguish_their_cases"

if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

import runtime_pin_guard as guard  # noqa: E402
import test_repo_hygiene as hygiene  # noqa: E402

_MEASUREMENT_RECORD = """\
L9-B paired measurement at b5c7e3dd, Python 3.14.9, 2026-12-08.
Arms: linked git worktrees l9b-wt-a and l9b-wt-b under the scratch root,
both 22 characters and both HEAD b5c7e3dd. Arm a is untraced: only the
tests/conftest.py guard-loading block is reverted, as an uncommitted
change (git status: M tests/conftest.py). Arm b is clean. diff -ru
--exclude=.git shows only that block; .git differs per worktree by
design. Both arms deselect tests/test_runtime_pin_guard.py. Pairs
alternate: pair 1 untraced then traced, pair 2 traced then untraced,
and so on. Suite and scale rows were measured at b5c7e3dd; the
decomposition row was re-measured at 3fc30f7e after the start-failure
purge. Changes after the measured commits touch only the start-failure
path and worker-thread call events; the sixty pins are single-threaded
and execute neither, so the module row stands (design section 11). The
qualification counts were refreshed to 8,638 collected and 8,402
selected, and this record, its meta-test and that refresh were added
after the runs.

Commands, run from the arm root with the Python 3.14 venv interpreter:
- decomposition: -m pytest -q -p no:cacheprovider
  tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base
  --ignore=tests/test_runtime_pin_guard.py
- suite: -m pytest -q -p no:cacheprovider
  --ignore=tests/test_runtime_pin_guard.py
- scale: -m pytest -q -p no:cacheprovider -m scale
  tests/test_scale_memory.py::test_full_set_baseline_250_rows
  --ignore=tests/test_runtime_pin_guard.py
Each run used PYTHONPATH=src, GIT_CONFIG_GLOBAL=/dev/null, a private
TMPDIR, and the three RUNEVIDENCE_DIFF_BASE* variables; the scale row
added RUNEVIDENCE_SCALE_FULL_SET=1 and RUNEVIDENCE_SCALE_REQUIRED=1.

Decomposition, nine pairs:
  wall untraced [75.55, 78.06, 69.66, 68.12, 69.41, 64.78, 64.50, 68.32, 74.41]
  wall traced   [86.68, 79.84, 67.95, 67.34, 67.85, 67.92, 65.39, 65.09, 65.69]
  wall pair %   [14.73, 2.27, -2.46, -1.15, -2.25, 4.85, 1.39, -4.72, -11.72]; median -1.15%, ratio of medians -2.25%, untraced spread 13.57 s (19.55%)
  CPU untraced  [75.37, 77.93, 69.51, 67.86, 68.13, 64.56, 64.36, 68.07, 74.11]
  CPU traced    [85.56, 79.49, 67.90, 66.97, 67.51, 67.75, 65.28, 64.83, 65.44]
  CPU pair %    [13.52, 2.00, -2.32, -1.31, -0.91, 4.95, 1.43, -4.76, -11.71]; median -0.91%, ratio of medians -0.91%, untraced spread 13.58 s (19.93%)
Suite, five pairs:
  wall untraced [498.19, 475.56, 518.32, 512.87, 515.74]
  wall traced   [479.12, 493.88, 483.24, 501.06, 444.70]
  wall pair %   [-3.83, 3.85, -6.77, -2.30, -13.77]; median -3.83%, ratio of medians -5.78%, untraced spread 42.75 s (8.34%)
  CPU untraced  [476.27, 460.65, 499.07, 494.54, 486.94]
  CPU traced    [461.23, 478.25, 470.25, 481.57, 426.26]
  CPU pair %    [-3.16, 3.82, -5.77, -2.62, -12.46]; median -3.16%, ratio of medians -3.43%, untraced spread 38.41 s (7.89%)
Scale, five pairs:
  wall untraced [28.03, 27.78, 28.57, 27.93, 27.17]
  wall traced   [29.23, 28.55, 28.06, 28.10, 28.05]
  wall pair %   [4.29, 2.76, -1.78, 0.60, 3.21]; median +2.76%, ratio of medians +0.61%, untraced spread 1.39 s (4.99%)
  CPU untraced  [27.98, 27.77, 28.46, 27.86, 27.17]
  CPU traced    [29.16, 28.33, 27.86, 28.09, 28.02]
  CPU pair %    [4.22, 2.01, -2.12, 0.82, 3.13]; median +2.01%, ratio of medians +0.82%, untraced spread 1.29 s (4.64%)

Every run exited 0 and every pair matched counts: decomposition 60/0,
suite 7927 passed / 170 skipped / 236 deselected, scale 5/0. No pair voided.
Share M/S: wall 13.53%, CPU 13.99%. Derived ceiling
2/share: wall 14.78%, CPU 14.29%, beside the retained 13%.
The module medians -1.15% wall and -0.91% CPU are under both.
Addendum: the changed path in the purge refinement is a start-failure
branch outside the traced hot loop; no new timing run was made for it.
The suite and scale rows above were measured at b5c7e3dd, and the
decomposition row at 3fc30f7e.
Ordering note: the earlier recorded table ran untraced first in every
pair. The direction of that confound is not established, so the
alternating schedule is the required method.
"""


# --- child process helpers -------------------------------------------------


def _base_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(REPO / "src"), str(TESTS)])
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTEST_ADDOPTS", None)
    return env


def _run(args, cwd=REPO, env=None, timeout=900):
    merged = _base_env()
    merged.update(env or {})
    return subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=str(cwd),
        env=merged,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _line_of(path: Path, needle: str, occurrence: int = 1) -> int:
    seen = 0
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if needle in line:
            seen += 1
            if seen == occurrence:
                return number
    raise AssertionError(f"{needle!r} occurrence {occurrence} not found in {path}")


def _write_tree(tmp_path, source, pin, exempt=(), guard_loaded=True, extra_conftest=""):
    """Write a planted test module and, when requested, its guard conftest."""
    test_path = tmp_path / "test_plant.py"
    test_path.write_text(
        "import builtins\nimport contextlib\nimport sys\nimport threading\n"
        "import time\nimport pytest\n\n" + textwrap.dedent(source),
        encoding="utf-8",
    )
    if guard_loaded:
        entries = []
        for entry in exempt:
            line = _line_of(test_path, entry["needle"], entry.get("occurrence", 1))
            entries.append(
                "guard.Exemption("
                f"nodeid={entry['nodeid']!r}, "
                f"file={str(test_path)!r}, "
                f"line={line}, "
                f"function={entry['function']!r}, "
                "exception=AssertionError, "
                f"message={entry['message']!r})"
            )
        conftest = (
            "import sys\n"
            "import threading\n"
            "import runtime_pin_guard as guard\n\n"
            f"PIN = {sorted(pin)!r}\n"
            f"EXEMPT = [{', '.join(entries)}]\n\n"
            "def pytest_configure(config):\n"
            f"{extra_conftest}"
            f"    guard.configure(pin=PIN, exempt=EXEMPT, trace_root={str(tmp_path)!r}, "
            "expected_count=len(PIN))\n"
            '    config.pluginmanager.register(guard, "runtime_pin_guard")\n'
            '    if not config.pluginmanager.hasplugin("runtime_pin_guard"):\n'
            '        raise RuntimeError("the runtime pin guard did not register")\n'
        )
        (tmp_path / "conftest.py").write_text(conftest, encoding="utf-8")
    return test_path


def _run_tree(
    tmp_path, pin, source, exempt=(), guard_loaded=True, args=(), extra_conftest=""
):
    _write_tree(tmp_path, source, pin, exempt, guard_loaded, extra_conftest)
    return _run(["-q", "-p", "no:cacheprovider", "-o", "addopts=", *args], cwd=tmp_path)


SWALLOW = '''
def _swallow(message):
    real = builtins.open
    builtins.open = lambda *args, **kwargs: contextlib.suppress(AssertionError)
    try:
        with open(__file__):
            assert False, message
    finally:
        builtins.open = real
'''


# --- registry and reader agreement ----------------------------------------


def _registry_problems(collected, pin):
    expected = sorted(collected)
    actual = sorted(pin)
    if expected == actual:
        return []
    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    if missing or unexpected:
        return [f"missing: {missing}; unexpected: {unexpected}"]
    return ["duplicate registry entry: the sorted lists differ but the id sets match"]


def _collected_owned_ids():
    proc = _run(
        [
            "--collect-only",
            "-q",
            "-o",
            "addopts=",
            "-p",
            "no:cacheprovider",
            str(SCALE_MEMORY.relative_to(REPO)),
            str(DECOMPOSITION.relative_to(REPO)),
        ]
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    ids = [
        line.strip()
        for line in proc.stdout.splitlines()
        if "::" in line and line.startswith("tests/")
    ]
    owned = []
    for nodeid in ids:
        module, _, rest = nodeid.partition("::")
        function = rest.split("[", 1)[0]
        if any(
            module == path and function == name
            for _role, path, name in hygiene.PIN_TARGET_FUNCTIONS
        ):
            owned.append(nodeid)
    return ids, owned


def test_registry_matches_the_collected_pin_ids():
    all_ids, owned = _collected_owned_ids()
    assert len(all_ids) == 229
    assert _registry_problems(owned, guard.PIN) == []
    assert len(guard.PIN) == 65
    scale = [nodeid for nodeid in guard.PIN if nodeid.startswith("tests/test_scale_memory.py")]
    decomposition = [nodeid for nodeid in guard.PIN if "test_full_set_decomposition.py" in nodeid]
    assert len(scale) == 5
    assert len(decomposition) == 60


def test_registry_comparison_catches_a_missing_renamed_new_and_duplicate_id():
    base = [
        "tests/a.py::test_one[x]",
        "tests/a.py::test_one[y]",
        "tests/b.py::test_two[z]",
    ]
    assert _registry_problems(base, base) == []
    missing = base[:-1]
    assert "missing" in _registry_problems(base, missing)[0]
    renamed = ["tests/a.py::test_one[x]", "tests/a.py::test_one[y]", "tests/b.py::test_two[renamed]"]
    assert "missing" in _registry_problems(base, renamed)[0]
    new = base + ["tests/b.py::test_two[new]"]
    assert "unexpected" in _registry_problems(base, new)[0]
    duplicate = base + [base[0]]
    assert "duplicate" in _registry_problems(base, duplicate)[0]


def test_reader_export_agrees_with_the_projection_scan():
    assert len(hygiene.PIN_TARGET_FUNCTIONS) == 2
    roles = {role: (path, function) for role, path, function in hygiene.PIN_TARGET_FUNCTIONS}
    assert set(roles) == {"scale", "decomposition"}
    for path, _function in roles.values():
        assert (REPO / path).is_file()
    scale_path, scale_function = roles["scale"]
    decomposition_path, decomposition_function = roles["decomposition"]
    assert scale_path == "tests/test_scale_memory.py"
    assert scale_function == hygiene.BASELINE_ROWS
    tree = ast.parse(DECOMPOSITION.read_text(encoding="utf-8"))
    owners = hygiene._projection_owners(tree)
    assert len(owners) == 1
    assert owners[0].name == decomposition_function == "test_head_rows_match_the_pinned_base"
    registry_functions = {
        nodeid.partition("::")[2].split("[", 1)[0] for nodeid in guard.PIN
    }
    assert registry_functions == {scale_function, decomposition_function}


# --- planted L9 and L10 swallows ------------------------------------------


L9_SOURCE = SWALLOW + '''

def test_l9_store():
    _swallow("l9")
'''

L10_SOURCE = SWALLOW + '''

class Holder:
    pass


def test_l10_object_graph():
    holder = Holder()
    holder.open = lambda *args, **kwargs: contextlib.suppress(AssertionError)
    with holder.open(__file__):
        assert False, "l10"
'''

L10_BUILTINS_SOURCE = '''
def test_l10_builtins_graph():
    f = print
    real = f.__self__.open
    f.__self__.open = lambda *args, **kwargs: contextlib.suppress(AssertionError)
    try:
        with f.__self__.open(__file__):
            assert False, "l10-builtins"
    finally:
        f.__self__.open = real
'''


@pytest.mark.parametrize(
    "source,name",
    [
        (L9_SOURCE, "test_l9_store"),
        (L10_SOURCE, "test_l10_object_graph"),
        (L10_BUILTINS_SOURCE, "test_l10_builtins_graph"),
    ],
    ids=["l9", "l10-holder", "l10-builtins"],
)
def test_planted_swallow_is_green_without_the_guard(tmp_path, source, name):
    proc = _run_tree(tmp_path, (), source, guard_loaded=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize(
    "source,name,message",
    [
        (L9_SOURCE, "test_l9_store", "l9"),
        (L10_SOURCE, "test_l10_object_graph", "l10"),
        (L10_BUILTINS_SOURCE, "test_l10_builtins_graph", "l10-builtins"),
    ],
    ids=["l9", "l10-holder", "l10-builtins"],
)
def test_planted_swallow_is_red_with_the_guard(tmp_path, source, name, message):
    pin = [f"test_plant.py::{name}"]
    proc = _run_tree(tmp_path, pin, source)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "L9 runtime pin guard: swallowed AssertionError" in proc.stdout
    assert f"node: test_plant.py::{name}" in proc.stdout
    assert "phase: call" in proc.stdout
    assert "site: " in proc.stdout
    assert f"AssertionError('{message}\\nassert False')" in proc.stdout


# --- phase and thread coverage --------------------------------------------


SETUP_SOURCE = SWALLOW + '''

@pytest.fixture
def swallowing_setup():
    _swallow("setup")


def test_setup_swallow(swallowing_setup):
    pass
'''

TEARDOWN_SOURCE = SWALLOW + '''

@pytest.fixture
def swallowing_teardown():
    yield
    _swallow("teardown")


def test_teardown_swallow(swallowing_teardown):
    pass
'''

JOINED_THREAD_SOURCE = SWALLOW + '''

def test_joined_thread():
    thread = threading.Thread(target=lambda: _swallow("thread"))
    thread.start()
    thread.join()
'''

OUTLIVED_THREAD_SOURCE = '''
def test_outlived_thread():
    thread = threading.Thread(target=lambda: time.sleep(0.3))
    thread.start()
'''


def test_setup_swallow_is_red_and_named(tmp_path):
    pin = ["test_plant.py::test_setup_swallow"]
    proc = _run_tree(tmp_path, pin, SETUP_SOURCE)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "phase: setup" in proc.stdout
    assert "ERROR" in proc.stdout


def test_teardown_swallow_is_red_and_named(tmp_path):
    pin = ["test_plant.py::test_teardown_swallow"]
    proc = _run_tree(tmp_path, pin, TEARDOWN_SOURCE)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "phase: teardown" in proc.stdout
    assert "ERROR" in proc.stdout


def test_joined_worker_swallow_is_red_and_named(tmp_path):
    pin = ["test_plant.py::test_joined_thread"]
    proc = _run_tree(tmp_path, pin, JOINED_THREAD_SOURCE)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "phase: call" in proc.stdout
    assert "in _swallow" in proc.stdout


def test_outliving_worker_is_unproven_not_failed(tmp_path):
    pin = ["test_plant.py::test_outlived_thread"]
    proc = _run_tree(tmp_path, pin, OUTLIVED_THREAD_SOURCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "threads outliving their phase: 1" in proc.stdout
    assert "thread outlived the phase" in proc.stdout


LATE_WORKER_SOURCE = '''
gate = threading.Event()
worker = None


def _late_swallow():
    gate.wait(5)
    real = builtins.open
    builtins.open = lambda *args, **kwargs: contextlib.suppress(AssertionError)
    try:
        with open(__file__):
            assert False, "late"
    finally:
        builtins.open = real


def test_start_worker():
    global worker
    worker = threading.Thread(target=_late_swallow)
    worker.start()


def test_other_node_is_not_blamed():
    gate.set()
    worker.join(5)
    assert True
'''


def test_late_worker_event_is_unproven_for_its_own_node(tmp_path):
    pin = [
        "test_plant.py::test_start_worker",
        "test_plant.py::test_other_node_is_not_blamed",
    ]
    proc = _run_tree(tmp_path, pin, LATE_WORKER_SOURCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "L9 runtime pin guard: swallowed AssertionError" not in proc.stdout
    assert "ERROR" not in proc.stdout
    assert "late AssertionError from a thread that outlived its phase" in proc.stdout
    assert "test_start_worker" in proc.stdout


EARLY_WORKER_SOURCE = SWALLOW + '''
ready = threading.Event()


class EarlyThread(threading.Thread):
    def start(self):
        super().start()
        ready.wait(5)


def _early_worker():
    _swallow("early")
    ready.set()


def test_early_worker():
    thread = EarlyThread(target=_early_worker)
    thread.start()
    thread.join()
'''


def test_early_worker_swallow_before_start_returns_fails(tmp_path):
    pin = ["test_plant.py::test_early_worker"]
    proc = _run_tree(tmp_path, pin, EARLY_WORKER_SOURCE)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "swallowed=1" in proc.stdout or "swallowed AssertionError: 1" in proc.stdout


IN_PHASE_OUTLIVING_SOURCE = SWALLOW + '''
gate = threading.Event()
done = threading.Event()
worker = None


def _in_phase_worker():
    _swallow("in-phase")
    done.set()
    gate.wait(5)


def test_worker_swallow_then_outlives():
    global worker
    worker = threading.Thread(target=_in_phase_worker)
    worker.start()
    done.wait(5)


def test_join_worker():
    gate.set()
    worker.join(5)
    assert True
'''


def test_worker_that_swallows_and_outlives_is_unproven(tmp_path):
    pin = [
        "test_plant.py::test_worker_swallow_then_outlives",
        "test_plant.py::test_join_worker",
    ]
    proc = _run_tree(tmp_path, pin, IN_PHASE_OUTLIVING_SOURCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "L9 runtime pin guard: swallowed AssertionError" not in proc.stdout
    assert "unproven: 1" in proc.stdout


LATE_TAMPER_SOURCE = '''
gate = threading.Event()
worker = None


def _late_tamper():
    gate.wait(5)
    sys.settrace(None)


def test_start_worker():
    global worker
    worker = threading.Thread(target=_late_tamper)
    worker.start()


def test_next_node():
    gate.set()
    worker.join(5)
    assert True
'''


def test_late_tamper_from_outliving_worker_does_not_fail_next_node(tmp_path):
    pin = [
        "test_plant.py::test_start_worker",
        "test_plant.py::test_next_node",
    ]
    proc = _run_tree(tmp_path, pin, LATE_TAMPER_SOURCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "tamper: 1" not in proc.stdout.split("trace integrity")[0]
    assert "late tamper from a thread that outlived its phase" in proc.stdout


SEQUENTIAL_SOURCE = SWALLOW + '''
def _run_worker():
    thread = threading.Thread(target=lambda: _swallow("sequential"))
    thread.start()
    thread.join()


''' + "".join(
    f"def test_worker_{index:02d}():\n    _run_worker()\n\n" for index in range(60)
)


def test_sixty_sequential_joined_workers_all_fail(tmp_path):
    pin = [f"test_plant.py::test_worker_{index:02d}" for index in range(60)]
    proc = _run_tree(tmp_path, pin, SEQUENTIAL_SOURCE)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "60 failed" in proc.stdout
    assert "unproven: 0" in proc.stdout


TWO_NODE_SOURCE = SWALLOW + '''
def _run_worker():
    thread = threading.Thread(target=lambda: _swallow("two-node"))
    thread.start()
    thread.join()


def test_first_worker():
    _run_worker()


def test_second_worker():
    _run_worker()
'''


def test_two_sequential_joined_workers_both_fail_every_run(tmp_path):
    pin = [
        "test_plant.py::test_first_worker",
        "test_plant.py::test_second_worker",
    ]
    for run in range(8):
        case = tmp_path / str(run)
        case.mkdir()
        proc = _run_tree(case, pin, TWO_NODE_SOURCE)
        assert proc.returncode == 1, (run, proc.stdout + proc.stderr)
        assert "2 failed" in proc.stdout, (run, proc.stdout)
        assert "unproven: 0" in proc.stdout, (run, proc.stdout)


HELPER_BOOTSTRAP_SOURCE = SWALLOW + '''
def _bootstrap_inner():
    return None


def _worker():
    _bootstrap_inner()
    _swallow("helper")


def test_helper_named_bootstrap():
    thread = threading.Thread(target=_worker)
    thread.start()
    thread.join()
'''


def test_user_helper_named_bootstrap_does_not_prune_ownership(tmp_path):
    pin = ["test_plant.py::test_helper_named_bootstrap"]
    proc = _run_tree(tmp_path, pin, HELPER_BOOTSTRAP_SOURCE)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "swallowed AssertionError: 1" in proc.stdout


CHILD_OF_OUTLIVING_SOURCE = SWALLOW + '''
gate = threading.Event()
child_done = threading.Event()
worker = None


def _child():
    _swallow("child")
    child_done.set()


def _worker():
    gate.wait(5)
    thread = threading.Thread(target=_child)
    thread.start()
    thread.join()


def test_start_worker():
    global worker
    worker = threading.Thread(target=_worker)
    worker.start()


def test_later_waits():
    gate.set()
    child_done.wait(5)
    worker.join(5)
    assert True
'''


def test_child_of_outliving_worker_is_unproven_not_a_failure(tmp_path):
    pin = [
        "test_plant.py::test_start_worker",
        "test_plant.py::test_later_waits",
    ]
    proc = _run_tree(tmp_path, pin, CHILD_OF_OUTLIVING_SOURCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "L9 runtime pin guard: swallowed AssertionError" not in proc.stdout
    assert "unproven:" in proc.stdout
    assert "unproven: 0" not in proc.stdout


START_RAISES_SOURCE = SWALLOW + '''
gate = threading.Event()
worker = None


def _worker():
    gate.wait(5)
    _swallow("late")


def test_start_worker():
    global worker
    worker = threading.Thread(target=_worker)
    worker.start()


def test_start_again_raises():
    with pytest.raises(RuntimeError):
        worker.start()
    gate.set()
    worker.join(5)
    assert True
'''


def test_start_that_raises_leaves_no_ownership(tmp_path):
    pin = [
        "test_plant.py::test_start_worker",
        "test_plant.py::test_start_again_raises",
    ]
    proc = _run_tree(tmp_path, pin, START_RAISES_SOURCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "L9 runtime pin guard: swallowed AssertionError" not in proc.stdout
    assert "unproven:" in proc.stdout
    assert "unproven: 0" not in proc.stdout


START_INSIDE_SOURCE = SWALLOW + '''
gate = threading.Event()
done = threading.Event()
worker = None


class BlockingStarted(threading.Event):
    def is_set(self):
        gate.set()
        done.wait(5)
        return super().is_set()


def _worker():
    gate.wait(5)
    _swallow("inside-start")
    done.set()


def test_start_worker():
    global worker
    worker = threading.Thread(target=_worker)
    worker.start()


def test_start_again_raises():
    blocking = BlockingStarted()
    blocking.set()
    worker._started = blocking
    with pytest.raises(RuntimeError):
        worker.start()
    worker.join(5)
    assert True
'''


def test_swallow_inside_a_failed_start_is_purged(tmp_path):
    pin = [
        "test_plant.py::test_start_worker",
        "test_plant.py::test_start_again_raises",
    ]
    proc = _run_tree(tmp_path, pin, START_INSIDE_SOURCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "L9 runtime pin guard: swallowed AssertionError" not in proc.stdout
    assert "swallowed AssertionError: 0" in proc.stdout
    assert "unproven:" in proc.stdout
    assert "unproven: 0" not in proc.stdout


SAME_NODE_SWALLOW_SOURCE = SWALLOW + '''
def _worker():
    _swallow("same-node")


def test_swallow_then_retry():
    thread = threading.Thread(target=_worker)
    thread.start()
    thread.join()
    with pytest.raises(RuntimeError):
        thread.start()
    assert True
'''


def test_same_node_swallow_survives_a_failed_retry(tmp_path):
    pin = ["test_plant.py::test_swallow_then_retry"]
    proc = _run_tree(tmp_path, pin, SAME_NODE_SWALLOW_SOURCE)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "swallowed AssertionError: 1" in proc.stdout


SAME_NODE_TAMPER_SOURCE = '''
def _worker():
    sys.settrace(None)


def test_tamper_then_retry():
    thread = threading.Thread(target=_worker)
    thread.start()
    thread.join()
    with pytest.raises(RuntimeError):
        thread.start()
    assert True
'''


def test_same_node_tamper_survives_a_failed_retry(tmp_path):
    pin = ["test_plant.py::test_tamper_then_retry"]
    proc = _run_tree(tmp_path, pin, SAME_NODE_TAMPER_SOURCE)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "tamper: 1" in proc.stdout
    assert "trace integrity: tampered" in proc.stdout


OVERLAPPING_SOURCE = SWALLOW + '''
gate = threading.Event()
done = threading.Event()
first_result = {}


class OverlapStarted(threading.Event):
    def __init__(self):
        super().__init__()
        self.calls = 0

    def is_set(self):
        self.calls += 1
        if self.calls == 1:
            gate.set()
            done.wait(5)
            return True
        return super().is_set()


def _worker():
    _swallow("overlap")


def _first_start(thread):
    try:
        thread.start()
    except BaseException as exc:
        first_result["exc"] = exc


def _second_start(thread):
    thread.start()
    thread.join()
    done.set()


def test_overlapping_starts():
    thread = threading.Thread(target=_worker)
    started = OverlapStarted()
    thread._started = started
    first = threading.Thread(target=_first_start, args=(thread,))
    first.start()
    gate.wait(5)
    second = threading.Thread(target=_second_start, args=(thread,))
    second.start()
    first.join(5)
    second.join(5)
    assert "exc" in first_result
    assert True
'''


def test_overlapping_starts_keep_the_successful_start_evidence(tmp_path):
    pin = ["test_plant.py::test_overlapping_starts"]
    proc = _run_tree(tmp_path, pin, OVERLAPPING_SOURCE)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "swallowed AssertionError: 1" in proc.stdout


WAIT_RAISES_SOURCE = SWALLOW + '''
gate = threading.Event()
done = threading.Event()


class WaitRaises(threading.Event):
    def wait(self, timeout=None):
        gate.set()
        done.wait(5)
        raise RuntimeError("wait exploded")


def _worker():
    gate.wait(5)
    _swallow("wait-raise")
    done.set()


def test_start_that_fails_while_running():
    thread = threading.Thread(target=_worker)
    thread._started = WaitRaises()
    with pytest.raises(RuntimeError):
        thread.start()
    thread.join(5)
    assert True
'''


def test_start_that_fails_while_running_keeps_evidence(tmp_path):
    pin = ["test_plant.py::test_start_that_fails_while_running"]
    proc = _run_tree(tmp_path, pin, WAIT_RAISES_SOURCE)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "swallowed AssertionError: 1" in proc.stdout


COLLISION_SOURCE = SWALLOW + '''
gate = threading.Event()
done = threading.Event()
old = None


class BlockingStarted(threading.Event):
    def is_set(self):
        gate.set()
        done.wait(5)
        return super().is_set()


def _old_worker():
    gate.wait(5)
    _swallow("collision")
    done.set()


def test_start_old():
    global old
    old = threading.Thread(target=_old_worker)
    old.start()


def test_failed_unowned_start():
    new = threading.Thread(target=lambda: None)
    blocking = BlockingStarted()
    blocking.set()
    new._started = blocking
    with pytest.raises(RuntimeError):
        new.start()
    old.join(5)
    assert True
'''


def test_collision_during_a_failed_unowned_start_is_unproven(tmp_path):
    pin = [
        "test_plant.py::test_start_old",
        "test_plant.py::test_failed_unowned_start",
    ]
    proc = _run_tree(tmp_path, pin, COLLISION_SOURCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "swallowed AssertionError: 0" in proc.stdout
    assert "tamper: 0" in proc.stdout
    assert "unproven:" in proc.stdout
    assert "unproven: 0" not in proc.stdout


TRACERS = '''
A = {"calls": []}
B = {"calls": []}


def a_tracer(frame, event, arg):
    if event == "call":
        A["calls"].append(frame.f_code.co_name)
    return a_local


def a_local(frame, event, arg):
    return a_local


def b_tracer(frame, event, arg):
    if event == "call":
        B["calls"].append(frame.f_code.co_name)
    return b_local


def b_local(frame, event, arg):
    return b_local
'''

CHILD_TRACER_SOURCE = '''
import tracers

gate = threading.Event()
done = threading.Event()
worker = None


def _child_call():
    return 1


def _child():
    _child_call()
    done.set()


def _worker():
    gate.wait(5)
    thread = threading.Thread(target=_child)
    thread.start()
    thread.join()


def test_start_worker():
    global worker
    worker = threading.Thread(target=_worker)
    worker.start()


def test_switch_tracer():
    sys.settrace(tracers.b_tracer)
    threading.settrace(tracers.b_tracer)


def test_later_waits():
    gate.set()
    done.wait(5)
    worker.join(5)
    assert "_child_call" in tracers.B["calls"]
    assert "_child_call" not in tracers.A["calls"]
'''


def test_child_uses_the_thread_tracer_installed_when_it_starts(tmp_path):
    (tmp_path / "tracers.py").write_text(TRACERS, encoding="utf-8")
    pin = [
        "test_plant.py::test_start_worker",
        "test_plant.py::test_later_waits",
    ]
    proc = _run_tree(
        tmp_path,
        pin,
        CHILD_TRACER_SOURCE,
        extra_conftest=(
            "    import tracers\n"
            "    sys.settrace(tracers.a_tracer)\n"
            "    threading.settrace(tracers.a_tracer)\n"
        ),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


# --- chained previous tracer ----------------------------------------------


COUNTER = '''
COUNTER = {"armed": False, "frames": [], "calls": [], "noncalls": []}


def tracer(frame, event, arg):
    if COUNTER["armed"]:
        if event == "call":
            COUNTER["calls"].append(frame.f_code.co_name)
        else:
            COUNTER["noncalls"].append(event)
    return local


def local(frame, event, arg):
    if COUNTER["armed"]:
        COUNTER["frames"].append(frame.f_code.co_filename)
    return local
'''

CHAINED_SOURCE = '''
import json
import pathlib
import counter


def test_chained_out_of_scope_frames():
    counter.COUNTER["armed"] = True
    counter.COUNTER["frames"].clear()
    json.dumps({"a": [1, 2, 3]})
    counter.COUNTER["armed"] = False
    names = list(counter.COUNTER["frames"])
    parts = [pathlib.Path(name).parts for name in names]
    assert any("json" in item and item[-1] == "encoder.py" for item in parts)
    assert any("test_plant.py" in item for item in parts)
'''

RAISING_TRACER = '''
import pathlib

RAISER = {"armed": False}


def tracer(frame, event, arg):
    if RAISER["armed"] and "json" in pathlib.Path(frame.f_code.co_filename).parts:
        raise RuntimeError("previous tracer exploded")
    return local


def local(frame, event, arg):
    return local
'''

RAISING_SOURCE = '''
import json
import raising


def test_previous_tracer_raises():
    raising.RAISER["armed"] = True
    json.dumps({"a": 1})
    assert True
'''


def test_previous_tracer_sees_out_of_scope_frames(tmp_path):
    (tmp_path / "counter.py").write_text(COUNTER, encoding="utf-8")
    pin = ["test_plant.py::test_chained_out_of_scope_frames"]
    proc = _run_tree(
        tmp_path,
        pin,
        CHAINED_SOURCE,
        extra_conftest="    import counter\n    sys.settrace(counter.tracer)\n",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_previous_tracer_that_raises_fails_the_node(tmp_path):
    (tmp_path / "raising.py").write_text(RAISING_TRACER, encoding="utf-8")
    pin = ["test_plant.py::test_previous_tracer_raises"]
    proc = _run_tree(
        tmp_path,
        pin,
        RAISING_SOURCE,
        extra_conftest="    import raising\n    sys.settrace(raising.tracer)\n",
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "tampered" in proc.stdout
    assert "previous tracer raised RuntimeError" in proc.stdout


WORKER_CHAINED_SOURCE = '''
import json
import pathlib
import counter

gate = threading.Event()
done = threading.Event()
worker = None


def _worker():
    gate.wait(5)
    counter.COUNTER["armed"] = True
    counter.COUNTER["frames"].clear()
    json.dumps({"a": 1})
    done.set()


def test_start_worker():
    global worker
    worker = threading.Thread(target=_worker)
    worker.start()


def test_worker_outlives_and_chains():
    gate.set()
    done.wait(5)
    worker.join(5)
    counter.COUNTER["armed"] = False
    names = list(counter.COUNTER["frames"])
    parts = [pathlib.Path(name).parts for name in names]
    assert any("json" in item and item[-1] == "encoder.py" for item in parts)
    assert any("test_plant.py" in item for item in parts)
'''


def test_previous_tracer_survives_a_worker_outliving_the_phase(tmp_path):
    (tmp_path / "counter.py").write_text(COUNTER, encoding="utf-8")
    pin = [
        "test_plant.py::test_start_worker",
        "test_plant.py::test_worker_outlives_and_chains",
    ]
    proc = _run_tree(
        tmp_path,
        pin,
        WORKER_CHAINED_SOURCE,
        extra_conftest=(
            "    import counter\n"
            "    sys.settrace(counter.tracer)\n"
            "    threading.settrace(counter.tracer)\n"
        ),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


WORKER_CALLS_SOURCE = '''
import counter

gate = threading.Event()
done = threading.Event()
worker = None


def _during_call():
    return 1


def _after_call():
    return 2


def _worker():
    counter.COUNTER["armed"] = True
    counter.COUNTER["calls"].clear()
    counter.COUNTER["noncalls"].clear()
    _during_call()
    gate.wait(5)
    _after_call()
    counter.COUNTER["armed"] = False
    done.set()


def test_start_worker():
    global worker
    worker = threading.Thread(target=_worker)
    worker.start()


def test_worker_calls_reach_the_previous_tracer():
    gate.set()
    done.wait(5)
    worker.join(5)
    calls = list(counter.COUNTER["calls"])
    noncalls = list(counter.COUNTER["noncalls"])
    assert "_during_call" in calls
    assert "_after_call" in calls
    assert noncalls == []
'''


def test_previous_tracer_gets_worker_call_events_before_and_after_the_phase(tmp_path):
    (tmp_path / "counter.py").write_text(COUNTER, encoding="utf-8")
    pin = [
        "test_plant.py::test_start_worker",
        "test_plant.py::test_worker_calls_reach_the_previous_tracer",
    ]
    proc = _run_tree(
        tmp_path,
        pin,
        WORKER_CALLS_SOURCE,
        extra_conftest=(
            "    import counter\n"
            "    sys.settrace(counter.tracer)\n"
            "    threading.settrace(counter.tracer)\n"
        ),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


# --- exemptions and the loud control --------------------------------------


def test_expected_catch_is_green_when_registered_as_exempt(tmp_path):
    source = '''
def test_expected_catch():
    with pytest.raises(AssertionError, match="authored"):
        assert False, "authored"
'''
    pin = ["test_plant.py::test_expected_catch"]
    exempt = [
        {
            "nodeid": pin[0],
            "needle": 'assert False, "authored"',
            "function": "test_expected_catch",
            "message": "authored",
        }
    ]
    proc = _run_tree(tmp_path, pin, source, exempt=exempt)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_expected_catch_is_red_when_not_exempt(tmp_path):
    source = '''
def test_expected_catch():
    with pytest.raises(AssertionError, match="authored"):
        assert False, "authored"
'''
    pin = ["test_plant.py::test_expected_catch"]
    proc = _run_tree(tmp_path, pin, source)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "swallowed AssertionError" in proc.stdout


def test_uncaught_assertion_keeps_its_own_failure(tmp_path):
    source = '''
def test_loud_control():
    assert False, "loud control"
'''
    pin = ["test_plant.py::test_loud_control"]
    proc = _run_tree(tmp_path, pin, source)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "loud control" in proc.stdout
    assert "L9 runtime pin guard" in proc.stdout


def test_second_caught_assertion_in_an_exempt_node_fails(tmp_path):
    source = '''
def test_second_catch():
    for _ in range(2):
        with pytest.raises(AssertionError):
            assert False, "authored"
'''
    pin = ["test_plant.py::test_second_catch"]
    exempt = [
        {
            "nodeid": pin[0],
            "needle": 'assert False, "authored"',
            "function": "test_second_catch",
            "message": "authored",
        }
    ]
    proc = _run_tree(tmp_path, pin, source, exempt=exempt)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "swallowed AssertionError" in proc.stdout


REJECTED_MESSAGES = [
    "authored\n",
    "authored\nchanged",
    "authored\nassert changed",
    "authored\nassertion moved",
    "authored extra",
]


@pytest.mark.parametrize("message", REJECTED_MESSAGES)
def test_rejected_exemption_message_is_stale(tmp_path, message):
    literal = (
        '"authored\\n"'
        if message == "authored\n"
        else '"' + message.replace("\n", "\\n") + '"'
    )
    source = f'''
def test_stale_message():
    with pytest.raises(AssertionError):
        assert False, {literal}
'''
    pin = ["test_plant.py::test_stale_message"]
    exempt = [
        {
            "nodeid": pin[0],
            "needle": "assert False, ",
            "function": "test_stale_message",
            "message": "authored",
        }
    ]
    proc = _run_tree(tmp_path, pin, source, exempt=exempt)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "stale exemption:" in proc.stdout


def test_exemption_matcher_accepts_only_the_authored_message(tmp_path):
    path = tmp_path / "plant.py"
    path.write_text("", encoding="utf-8")
    authored = "authored"
    accepted = guard.Exemption(
        "node", str(path), 1, "f", AssertionError, authored
    )

    def event(text):
        return guard._Event(
            AssertionError(text), str(path), 1, "f", threading.current_thread()
        )

    assert guard._authored_match(accepted, event("authored"))
    assert guard._authored_match(accepted, event("authored\nassert False"))
    for text in (
        "authored\n",
        "authored\n  \nassert False",
        "authored\n  changed\nassert False",
        "authored\n  assert changed\nassert False",
        "authored\n  assertion moved\nassert False",
        "authored extra\nassert False",
    ):
        assert not guard._authored_match(accepted, event(text)), text


def test_missing_raise_is_reported_as_a_stale_exemption(tmp_path):
    source = '''
def test_no_longer_raises():
    assert True
'''
    pin = ["test_plant.py::test_no_longer_raises"]
    exempt = [
        {
            "nodeid": pin[0],
            "needle": "assert True",
            "function": "test_no_longer_raises",
            "message": "authored",
        }
    ]
    proc = _run_tree(tmp_path, pin, source, exempt=exempt)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "stale exemption:" in proc.stdout


# --- skip and xfail after a swallow ---------------------------------------


def test_swallow_then_skip_exits_nonzero(tmp_path):
    source = SWALLOW + '''
def test_skip_after_swallow():
    _swallow("skipped")
    pytest.skip("after the swallow")
'''
    pin = ["test_plant.py::test_skip_after_swallow"]
    proc = _run_tree(tmp_path, pin, source)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "swallowed AssertionError" in proc.stdout
    assert "skipped: 0" in proc.stdout


def test_non_strict_xfail_swallow_exits_nonzero(tmp_path):
    source = SWALLOW + '''
@pytest.mark.xfail
def test_xpass_swallow():
    _swallow("xpass")
'''
    pin = ["test_plant.py::test_xpass_swallow"]
    proc = _run_tree(tmp_path, pin, source)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "swallowed AssertionError" in proc.stdout


def test_legitimate_xfail_stays_xfailed(tmp_path):
    source = '''
@pytest.mark.xfail
def test_expected_xfail():
    assert False, "expected xfail"
'''
    pin = ["test_plant.py::test_expected_xfail"]
    proc = _run_tree(tmp_path, pin, source)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "xfailed" in proc.stdout
    assert "skipped: 0" in proc.stdout


# --- trace tampering -------------------------------------------------------


TAMPER_SOURCES = {
    "sys-none": (
        "test_sys_settrace_none",
        '''
def test_sys_settrace_none():
    original = sys.gettrace()
    sys.settrace(None)
    sys.settrace(original)
''',
    ),
    "thread-none": (
        "test_thread_settrace_none",
        '''
def test_thread_settrace_none():
    threading.settrace(None)
''',
    ),
    "sys-rebind": (
        "test_sys_settrace_rebind",
        '''
def test_sys_settrace_rebind():
    sys.settrace = None
''',
    ),
    "thread-rebind": (
        "test_thread_settrace_rebind",
        '''
def test_thread_settrace_rebind():
    threading.settrace = None
''',
    ),
    "previous-tracer": (
        "test_previous_tracer",
        '''
def test_previous_tracer():
    sys.settrace(lambda *args: None)
''',
    ),
}


@pytest.mark.parametrize("name", sorted(TAMPER_SOURCES))
def test_tamper_fails_the_node(tmp_path, name):
    function, source = TAMPER_SOURCES[name]
    pin = [f"test_plant.py::{function}"]
    proc = _run_tree(tmp_path, pin, source)
    assert proc.returncode == 1, (name, proc.stdout + proc.stderr)
    assert "tampered" in proc.stdout
    assert "trace integrity: tampered" in proc.stdout


def test_named_limits_are_recorded():
    text = Path(guard.__file__).read_text(encoding="utf-8")
    for phrase in (
        "threads that already exist when a phase starts",
        "child processes are untraced",
        "frame.f_trace = None",
        "C-level ``PyEval_SetTrace``",
        "--noconftest",
    ):
        assert phrase in text


# --- promised reports ------------------------------------------------------


def test_base_root_initialized_outside_a_guarded_phase_is_named():
    if not os.environ.get("RUNEVIDENCE_DIFF_BASE_FULL_SET"):
        pytest.skip("RUNEVIDENCE_DIFF_BASE_FULL_SET is unset")
    args = [
        "-q",
        "-p",
        "no:cacheprovider",
        "-o",
        "addopts=",
        "tests/test_full_set_decomposition.py::test_digest_mismatch_between_the_index_and_check",
        "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base"
        "[report-baseline-identical]",
    ]
    proc = _run(args)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (
        "base_root initialized outside a guarded phase (node: "
        "tests/test_full_set_decomposition.py::test_digest_mismatch_between_the_index_and_check"
        "[validate])" in proc.stdout
    )
    assert "(node: )" not in proc.stdout
    assert "unproven: 1" in proc.stdout


def test_guarded_first_does_not_report_base_root_outside():
    if not os.environ.get("RUNEVIDENCE_DIFF_BASE_FULL_SET"):
        pytest.skip("RUNEVIDENCE_DIFF_BASE_FULL_SET is unset")
    proc = _run(
        [
            "-q",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "tests/test_full_set_decomposition.py::test_head_rows_match_the_pinned_base"
            "[report-baseline-identical]",
        ]
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "base_root initialized outside a guarded phase" not in proc.stdout
    assert "unproven: 0" in proc.stdout


def test_only_the_decomposition_base_root_is_reported():
    if not os.environ.get("RUNEVIDENCE_DIFF_BASE_FULL_SET"):
        pytest.skip("RUNEVIDENCE_DIFF_BASE_FULL_SET is unset")
    proc = _run(
        [
            "-q",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "tests/test_full_set_base_arm.py::test_full_set_base_heavy[validate-250-0]",
        ]
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "base_root initialized outside a guarded phase" not in proc.stdout


def test_skipped_exempt_node_is_reported_unverified(tmp_path):
    source = '''
def test_exempt_skip():
    pytest.skip("skipped exemption")
'''
    pin = ["test_plant.py::test_exempt_skip"]
    exempt = [
        {
            "nodeid": pin[0],
            "needle": "pytest.skip",
            "function": "test_exempt_skip",
            "message": "authored",
        }
    ]
    proc = _run_tree(tmp_path, pin, source, exempt=exempt)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "unverified exemption: test_plant.py::test_exempt_skip was skipped" in proc.stdout


def _malformed_tree(tmp_path, pin_literal, expected_count, source=""):
    (tmp_path / "test_plant.py").write_text(
        source or "def test_placeholder():\n    assert True\n", encoding="utf-8"
    )
    conftest = (
        "import runtime_pin_guard as guard\n\n"
        f"PIN = {pin_literal}\n\n"
        "def pytest_configure(config):\n"
        f"    guard.configure(pin=PIN, exempt=[], trace_root={str(tmp_path)!r}, "
        f"expected_count={expected_count})\n"
        '    config.pluginmanager.register(guard, "runtime_pin_guard")\n'
    )
    (tmp_path / "conftest.py").write_text(conftest, encoding="utf-8")
    return _run(["-q", "-p", "no:cacheprovider", "-o", "addopts="], cwd=tmp_path)


@pytest.mark.parametrize(
    "literal,expected",
    [
        ('["test_plant.py::test_a", "test_plant.py::test_a"]', 2),
        ('["not a node id"]', 1),
        ("[123]", 1),
        ('["test_plant.py::test_a"]', 2),
        ('[["test_plant.py::test_a"]]', 1),
        ('[("test_plant.py::test_a",)]', 1),
    ],
    ids=[
        "duplicate",
        "bad-shape",
        "not-a-string",
        "wrong-count",
        "list-entry",
        "nested-tuple",
    ],
)
def test_malformed_registry_is_a_usage_error(tmp_path, literal, expected):
    proc = _malformed_tree(tmp_path, literal, expected)
    assert proc.returncode == 4, proc.stdout + proc.stderr
    assert "runtime_pin_guard:" in proc.stdout + proc.stderr


def test_call_phase_skip_is_counted_as_skipped(tmp_path):
    source = '''
def test_call_skip():
    pytest.skip("inside call")
'''
    pin = ["test_plant.py::test_call_skip"]
    proc = _run_tree(tmp_path, pin, source)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selected: 1, executed: 1, not selected: 0, skipped: 1" in proc.stdout


# --- scope check -----------------------------------------------------------


def _reset_scope(root, cwd):
    guard.TRACE_ROOT = str(root)
    if hasattr(guard._in_scope, "cache_clear"):
        guard._in_scope.cache_clear()
    os.chdir(cwd)


def test_scope_check_tracks_a_working_directory_change(tmp_path):
    root = tmp_path / "root"
    other = tmp_path / "other"
    root.mkdir()
    other.mkdir()
    (root / "test.py").write_text("", encoding="utf-8")
    old_root = guard.TRACE_ROOT
    old_cwd = os.getcwd()
    try:
        _reset_scope(root, root)
        assert guard._in_scope("test.py") is True
        os.chdir(other)
        assert guard._in_scope("test.py") is False
    finally:
        os.chdir(old_cwd)
        guard.TRACE_ROOT = old_root
        if hasattr(guard._in_scope, "cache_clear"):
            guard._in_scope.cache_clear()


def test_scope_check_tracks_a_symlink_retarget(tmp_path):
    root = tmp_path / "root"
    inside = root / "inside"
    outside = tmp_path / "outside"
    inside.mkdir(parents=True)
    outside.mkdir()
    link = root / "link"
    try:
        os.symlink(inside, link, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"cannot create a directory symlink here: {exc}")
    old_root = guard.TRACE_ROOT
    old_cwd = os.getcwd()
    try:
        _reset_scope(root, old_cwd)
        target = str(link / "test.py")
        assert guard._in_scope(target) is True
        link.unlink()
        os.symlink(outside, link, target_is_directory=True)
        assert guard._in_scope(target) is False
    finally:
        os.chdir(old_cwd)
        guard.TRACE_ROOT = old_root
        if hasattr(guard._in_scope, "cache_clear"):
            guard._in_scope.cache_clear()


# --- loading ---------------------------------------------------------------


def test_blocked_plugin_exits_four_and_names_the_guard():
    proc = _run(
        ["-q", "-p", "no:cacheprovider", "-p", "no:runtime_pin_guard", FOCUSED]
    )
    assert proc.returncode == 4, proc.stdout + proc.stderr
    assert "runtime_pin_guard" in proc.stderr


def test_bare_run_loads_the_guard_and_prints_the_summary():
    proc = _run(["-q", "-p", "no:cacheprovider", FOCUSED])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "runtime pin guard: guarded=65 pin=65 exempt=0" in proc.stdout
    assert "guarded nodes: 65 (65 pin, 0 exempt)" in proc.stdout
    assert "trace integrity: ok" in proc.stdout


def test_noconftest_is_a_recorded_silent_disable():
    proc = _run(["-q", "-p", "no:cacheprovider", "--noconftest", FOCUSED])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "runtime pin guard" not in proc.stdout


# --- selection independence, pins unchanged and wrapper ordering ----------


def test_digest_selection_is_independent_of_the_registry():
    guarded = _run(
        [
            "-q",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            str(DECOMPOSITION.relative_to(REPO)),
            "-k",
            "digest",
        ]
    )
    assert guarded.returncode == 0, guarded.stdout + guarded.stderr
    assert "not selected: 65" in guarded.stdout


def test_makereport_ordering_puts_the_guard_post_yield_last():
    guard_impl = getattr(guard.pytest_runtest_makereport, "pytest_impl", {})
    skipping_impl = getattr(
        __import__("_pytest.skipping", fromlist=["pytest_runtest_makereport"])
        .pytest_runtest_makereport,
        "pytest_impl",
        {},
    )
    assert guard_impl.get("wrapper") is True
    assert guard_impl.get("tryfirst") is True
    assert skipping_impl.get("wrapper") is True
    assert skipping_impl.get("tryfirst") is not True


def test_summary_line_is_printed_for_a_pin_module():
    proc = _run(
        [
            "-q",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            str(DECOMPOSITION.relative_to(REPO)),
            "--collect-only",
        ]
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "guarded nodes: 65 (65 pin, 0 exempt)" in proc.stdout


# --- measurement record ----------------------------------------------------


def _record_blocks(text):
    headers = [
        ("decomposition", "Decomposition, nine pairs:"),
        ("suite", "Suite, five pairs:"),
        ("scale", "Scale, five pairs:"),
    ]
    blocks = {}
    for index, (name, header) in enumerate(headers):
        start = text.index(header) + len(header)
        end = (
            text.index(headers[index + 1][1])
            if index + 1 < len(headers)
            else text.index("Every run exited 0")
        )
        blocks[name] = text[start:end]
    return blocks


def _record_values(block, label):
    match = re.search(
        rf"^\s*{re.escape(label)}\s+\[([^\]]*)\]", block, re.MULTILINE
    )
    assert match is not None, label
    return [float(value) for value in match.group(1).split(",")]


def _record_summary(block, label):
    match = re.search(
        rf"^\s*{re.escape(label)}\s+\[[^\]]*\]; median ([+-]?\d+\.\d+)%, "
        r"ratio of medians ([+-]?\d+\.\d+)%, untraced spread (\d+\.\d+) s "
        r"\((\d+\.\d+)%\)",
        block,
        re.MULTILINE,
    )
    assert match is not None, label
    return tuple(float(value) for value in match.groups())


def test_measurement_record_matches_its_runs():
    text = _MEASUREMENT_RECORD
    blocks = _record_blocks(text)
    medians = {}
    pair_medians = {}
    for row, block in blocks.items():
        for statistic in ("wall", "CPU"):
            untraced = _record_values(block, f"{statistic} untraced")
            traced = _record_values(block, f"{statistic} traced")
            stated_pairs = _record_values(block, f"{statistic} pair %")
            (
                stated_median,
                stated_rom,
                stated_spread,
                stated_spread_pct,
            ) = _record_summary(block, f"{statistic} pair %")
            assert len(untraced) == len(traced) == len(stated_pairs)
            recomputed_pairs = [
                round((right / left - 1) * 100, 2)
                for left, right in zip(untraced, traced)
            ]
            for recomputed, stated in zip(recomputed_pairs, stated_pairs):
                assert abs(recomputed - stated) <= 0.05, (row, statistic)
            recomputed_median = statistics.median(recomputed_pairs)
            assert abs(recomputed_median - stated_median) <= 0.05
            recomputed_rom = (
                statistics.median(traced) / statistics.median(untraced) - 1
            ) * 100
            assert abs(recomputed_rom - stated_rom) <= 0.05
            recomputed_spread = max(untraced) - min(untraced)
            assert abs(recomputed_spread - stated_spread) <= 0.02
            recomputed_spread_pct = (
                recomputed_spread / statistics.median(untraced) * 100
            )
            assert abs(recomputed_spread_pct - stated_spread_pct) <= 0.05
            medians[(row, statistic)] = statistics.median(untraced)
            pair_medians[(row, statistic)] = recomputed_median
    share_wall = (
        medians[("decomposition", "wall")] / medians[("suite", "wall")] * 100
    )
    share_cpu = (
        medians[("decomposition", "CPU")] / medians[("suite", "CPU")] * 100
    )
    match = re.search(
        r"Share M/S: wall ([\d.]+)%, CPU ([\d.]+)%\. Derived ceiling\s+"
        r"2/share: wall ([\d.]+)%, CPU ([\d.]+)%, beside the retained 13%",
        text,
    )
    assert match is not None
    stated_share_wall, stated_share_cpu, stated_ceiling_wall, stated_ceiling_cpu = (
        float(value) for value in match.groups()
    )
    assert abs(share_wall - stated_share_wall) <= 0.05
    assert abs(share_cpu - stated_share_cpu) <= 0.05
    ceiling_wall = 200 / share_wall
    ceiling_cpu = 200 / share_cpu
    assert abs(ceiling_wall - stated_ceiling_wall) <= 0.05
    assert abs(ceiling_cpu - stated_ceiling_cpu) <= 0.05
    assert pair_medians[("decomposition", "wall")] < 13.0
    assert pair_medians[("decomposition", "CPU")] < 13.0
    assert pair_medians[("decomposition", "wall")] < ceiling_wall
    assert pair_medians[("decomposition", "CPU")] < ceiling_cpu
    prose = re.search(
        r"The module medians ([+-]?\d+\.\d+)% wall and "
        r"([+-]?\d+\.\d+)% CPU are under both\.",
        text,
    )
    assert prose is not None
    prose_wall, prose_cpu = (float(value) for value in prose.groups())
    assert abs(prose_wall - pair_medians[("decomposition", "wall")]) <= 0.05
    assert abs(prose_cpu - pair_medians[("decomposition", "CPU")]) <= 0.05
    assert prose_wall < 13.0 and prose_wall < ceiling_wall
    assert prose_cpu < 13.0 and prose_cpu < ceiling_cpu
    record_counts = re.search(
        r"qualification counts were refreshed to ([\d,]+) collected and\s+"
        r"([\d,]+)\s+selected",
        text,
    )
    docs = (REPO / "docs" / "qualification.md").read_text(encoding="utf-8")
    docs_counts = re.search(
        r"([\d,]+) collected and\s+([\d,]+)\s+selected", docs
    )
    assert record_counts is not None and docs_counts is not None
    assert record_counts.groups() == docs_counts.groups()
