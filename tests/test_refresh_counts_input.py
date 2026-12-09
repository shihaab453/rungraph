"""Record-time input validation for ``scripts/refresh_counts.py``.

Each node names one refusal or one allowed case: a red report, a nested
testsuite, a report whose arithmetic does not hold, a dirty tree, an untracked
file a run would collect, the two allowed untracked paths, and a green record
on a clean tree. The tree rule runs in the CLI entry point, so every node drives
the tool as a child process and checks that no page byte changed on a refusal.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFRESH_COUNTS = ROOT / "scripts" / "refresh_counts.py"
DOCS_CONTRACT = ROOT / "tests" / "test_docs_contract.py"

GREEN_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
</testsuites>
"""

RED_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="1" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain">
      <failure message="planted"/>
    </testcase>
  </testsuite>
</testsuites>
"""

NESTED_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="3" failures="0" errors="0" skipped="0">
    <testcase classname="outer" name="a"/>
    <testsuite name="inner" tests="2" failures="0" errors="0" skipped="0">
      <testcase classname="inner" name="b"/>
    </testsuite>
  </testsuite>
</testsuites>
"""

SUBTEST_OUTSIDE_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="0" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
  </testsuite>
</testsuites>
"""

TWO_CASES_REPORT = """\
<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="2" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_scale_memory" name="test_one_plain"/>
    <testcase classname="tests.test_scale_memory" name="test_one_scale"/>
  </testsuite>
</testsuites>
"""


def _load(name: str, path: Path):
    """Load a module by path, registering it so its dataclasses resolve."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key != "PYTEST_ADDOPTS"}
    env["GIT_NO_LAZY_FETCH"] = "1"
    return env


def _run(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REFRESH_COUNTS), "--root", str(root), *arguments],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(),
    )


def _git(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        text=True,
        check=False,
        env=_env(),
    )


def _write_fixture_tree(root: Path) -> None:
    _load("docs_contract_input", DOCS_CONTRACT)._write_fixture_tree(root)


def _write_checkout(root: Path) -> None:
    """A fixture tree committed as one checkout, with no inherited hooks."""
    _write_fixture_tree(root)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    committed = _git(
        root,
        "-c",
        "user.name=Shihaab Alam",
        "-c",
        "user.email=shihaabxd3@gmail.com",
        "-c",
        "core.hooksPath=",
        "commit",
        "-qm",
        "fixture",
    )
    assert committed.returncode == 0, committed.stdout + committed.stderr


def _pages(root: Path) -> dict[Path, bytes]:
    module = _load("refresh_counts_input", REFRESH_COUNTS)
    return {
        relative: (root / relative).read_bytes() for relative in module.COUNT_PAGES
    }


def _report(root: Path, text: str, name: str = "report.xml") -> Path:
    path = root / name
    path.write_text(text, encoding="utf-8")
    return path


def test_a_red_junit_report_is_refused_and_no_block_is_written(tmp_path):
    """Exit 2 names the failure counts and nothing on the pages moves."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = _report(root, RED_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "is not green" in result.stdout
    assert "1 failure(s) and 0 error(s) declared" in result.stdout
    assert "a recorded line must come from a green run" in result.stdout
    assert _pages(root) == before


def test_a_nested_testsuite_is_refused_by_the_flat_report_rule(tmp_path):
    """Exit 2 names the nested shape and the flat shape that is accepted."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    report = _report(root, NESTED_REPORT)
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "nests a testsuite inside a testsuite" in result.stdout
    assert "reads pytest's flat report shape only" in result.stdout
    assert _pages(root) == before


def test_a_report_whose_arithmetic_does_not_hold_is_refused(tmp_path):
    """A negative subtests total and a total that misses selected both refuse."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_fixture_tree(root)
    before = _pages(root)

    outside = _report(root, SUBTEST_OUTSIDE_REPORT, "outside.xml")
    result = _run(root, "--record", str(outside))

    assert result.returncode == 2
    assert "does not add up" in result.stdout
    assert "subtests fall outside its testcases" in result.stdout
    assert _pages(root) == before

    mismatch = _report(root, TWO_CASES_REPORT, "mismatch.xml")
    result = _run(root, "--record", str(mismatch))

    assert result.returncode == 2
    assert "records 2 passed + 0 skipped = 2" in result.stdout
    assert "the tree selects 1" in result.stdout
    assert _pages(root) == before


def test_a_dirty_tree_is_refused_at_record_time(tmp_path):
    """A tracked change outside the count pages refuses and names the file."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    config = root / "pyproject.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + "\n# local change\n", encoding="utf-8"
    )
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "has changes outside the generated count pages" in result.stdout
    assert "pyproject.toml" in result.stdout
    assert "commit them so the record names what ran" in result.stdout
    assert _pages(root) == before


def test_an_untracked_collectable_file_is_refused_at_record_time(tmp_path):
    """A new file under tests/ refuses and is named with the commit rule."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)
    unseen = root / "tests" / "test_unseen.py"
    unseen.write_text("def test_unseen():\n    assert True\n", encoding="utf-8")
    before = _pages(root)

    result = _run(root, "--record", str(report))

    assert result.returncode == 2
    assert "untracked file(s) that a run would collect or read" in result.stdout
    assert "tests/test_unseen.py" in result.stdout
    assert "commit them or add them to .gitignore before recording" in result.stdout
    assert _pages(root) == before


def test_agents_md_and_a_report_in_the_root_do_not_block_a_record(tmp_path):
    """The two allowed paths record, whether the report is new or changed."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    (root / "AGENTS.md").write_text("local agent notes\n", encoding="utf-8")
    # The report sits under tests/, where the untracked rule would otherwise
    # refuse it. The path exception is what lets it through.
    report = _report(root, GREEN_REPORT, "tests/report.xml")

    result = _run(root, "--record", str(report))

    assert result.returncode == 0, result.stdout + result.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped" in page
    assert "2 collected and 1 selected" in page
    clean = _run(root, "--check")
    assert clean.returncode == 0, clean.stdout + clean.stderr

    # Track the report, then change it. A tracked change at the report path
    # must not be mistaken for a code change the record would describe.
    _git(root, "add", "tests/report.xml")
    committed = _git(
        root,
        "-c",
        "user.name=Shihaab Alam",
        "-c",
        "user.email=shihaabxd3@gmail.com",
        "-c",
        "core.hooksPath=",
        "commit",
        "-qm",
        "report",
    )
    assert committed.returncode == 0, committed.stdout + committed.stderr
    report.write_text(GREEN_REPORT + "\n", encoding="utf-8")

    changed = _run(root, "--record", str(report))

    assert changed.returncode == 0, changed.stdout + changed.stderr


def test_a_green_report_on_a_clean_tree_still_records(tmp_path):
    """A green report from outside the root records on a committed tree."""
    root = tmp_path / "repo"
    root.mkdir()
    _write_checkout(root)
    report = _report(tmp_path, GREEN_REPORT)

    result = _run(root, "--record", str(report))

    assert result.returncode == 0, result.stdout + result.stderr
    page = (root / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "1 passed, 0 skipped and 0 subtests" in page
