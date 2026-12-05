#!/usr/bin/env python3
"""Generate and verify the full-suite counts block in ``docs/qualification.md``.

The block is the single owner of the suite counts. It is derived from the live
test collection, never typed:

* ``pytest --collect-only -q -o addopts=`` gives every collected node;
* the same command with ``-m scale`` gives the nodes the default
  ``addopts = "-ra -m \\"not scale\\""`` clause deselects;
* the selected total is collected minus deselected;
* the ten-family breakdown is counted from the scale node ids.

``passed`` and ``skipped`` cannot be derived from the tree, so they live in a
separate "last recorded full-suite run" line. That line is filled from a real
pytest JUnit XML report (``--record``) and the check enforces
``passed + skipped == selected`` so a stale record cannot hide.

Usage::

    python scripts/refresh_counts.py                     # rewrite the block
    python scripts/refresh_counts.py --check             # verify, nonzero on drift
    python scripts/refresh_counts.py --record report.xml # record a run, then rewrite
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import re
import subprocess
import sys
import textwrap
import xml.etree.ElementTree as ElementTree
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOC = Path("docs") / "qualification.md"

BEGIN = "<!-- counts:begin -->"
END = "<!-- counts:end -->"

CHECK_FAILURE = (
    "docs/qualification.md counts do not match the tree; "
    "run python scripts/refresh_counts.py"
)

WRAP_WIDTH = 88
COLLECT_TIMEOUT_SECONDS = 120

# Families counted from node ids. The order is the order the page lists them.
FAMILY_ORDER = (
    "earlier scale",
    "discover preflight",
    "declared-load",
    "declared-db",
    "row-route",
    "full-set",
    "single-pass",
    "write-side cap",
    "full-set base arm",
    "pre-cap read",
)

SCALE_MEMORY = "tests/test_scale_memory.py"

# Whole files that hold one family each.
FILE_FAMILIES = {
    "tests/test_single_pass_detail.py": "single-pass",
    "tests/test_write_side_cap.py": "write-side cap",
    "tests/test_full_set_base_arm.py": "full-set base arm",
    "tests/test_pre_cap_read.py": "pre-cap read",
}

# Everything else in tests/test_scale_memory.py is the earliest scale family.
# The longest prefix wins, so declared_db is matched before declared.
PREFIX_FAMILIES = (
    ("test_discover_", "discover preflight"),
    ("test_declared_db", "declared-db"),
    ("test_declared_", "declared-load"),
    ("test_row_route_", "row-route"),
    ("test_full_set_", "full-set"),
)

_COLLECTED = re.compile(r"(?:(\d+)/)?(\d+) tests? collected")
_BLOCK = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)
_RECORD = re.compile(
    r"\*\*Last recorded full-suite run\*\*:\s*"
    r"([\d,]+) passed,\s*([\d,]+) skipped and\s*([\d,]+) subtests,.*?"
    r"This is a recorded run",
    re.S,
)

# The hand-written paragraph the block replaced, read only to explain the
# drift in a checkout that predates the block (for example at bd9eff8).
_LEGACY_FULL_SUITE = re.compile(
    r"Full suite\*\*:\s*([\d,]+) passed,\s*([\d,]+) skipped,\s*([\d,]+) deselected"
)


class CountError(RuntimeError):
    """The tree or the page could not be read as expected."""


@dataclasses.dataclass(frozen=True)
class Counts:
    collected: int
    selected: int
    deselected: int
    families: tuple[tuple[str, int], ...]


@dataclasses.dataclass(frozen=True)
class Record:
    passed: int
    skipped: int
    subtests: int


def _number(value: int) -> str:
    return f"{value:,}"


def _family_part(family: str, count: int) -> str:
    return f"{_number(count)} {family} {'node' if count == 1 else 'nodes'}"


def _wrap(paragraph: str) -> str:
    """Wrap prose without splitting an inline code span across lines."""
    parts = paragraph.split("`")
    protected = [
        part.replace(" ", "\x00") if index % 2 else part for index, part in enumerate(parts)
    ]
    filled = textwrap.fill(
        "`".join(protected),
        width=WRAP_WIDTH,
        subsequent_indent="  ",
        break_long_words=False,
        break_on_hyphens=False,
    )
    return filled.replace("\x00", " ")


def family_of(node_id: str) -> str:
    """Return the family name for one collected node id."""
    path, _, name = node_id.partition("::")
    if path in FILE_FAMILIES:
        return FILE_FAMILIES[path]
    if path != SCALE_MEMORY:
        raise CountError(
            f"scale node {node_id!r} is in a file with no family; add it to "
            "scripts/refresh_counts.py"
        )
    name = name.split("[", 1)[0]
    for prefix, family in PREFIX_FAMILIES:
        if name.startswith(prefix):
            return family
    return "earlier scale"


def count_families(node_ids: list[str]) -> tuple[tuple[str, int], ...]:
    counts = {family: 0 for family in FAMILY_ORDER}
    for node_id in node_ids:
        counts[family_of(node_id)] += 1
    return tuple((family, counts[family]) for family in FAMILY_ORDER)


def _pytest_collect(root: Path, *arguments: str) -> str:
    command = [
        sys.executable,
        "-m",
        "pytest",
        "--collect-only",
        "-q",
        "-o",
        "addopts=",
        "-p",
        "no:cacheprovider",
        *arguments,
    ]
    env = {key: value for key, value in os.environ.items() if key != "PYTEST_ADDOPTS"}
    try:
        completed = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=COLLECT_TIMEOUT_SECONDS,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as error:
        raise CountError(f"collection did not finish in {COLLECT_TIMEOUT_SECONDS}s") from error
    if completed.returncode != 0:
        detail = (completed.stdout + completed.stderr).strip().splitlines()
        tail = "\n".join(detail[-20:])
        raise CountError(f"collection failed with exit {completed.returncode}:\n{tail}")
    return completed.stdout


def _summary(output: str) -> tuple[int, int]:
    """Return (marker-selected, collected) from one collection summary."""
    matches = _COLLECTED.findall(output)
    if not matches:
        raise CountError("collection printed no 'tests collected' summary")
    selected, total = matches[-1]
    return (int(selected) if selected else int(total), int(total))


def _node_ids(output: str) -> list[str]:
    return [
        line.strip()
        for line in output.splitlines()
        if "::" in line and line.startswith(("tests/", "packages/"))
    ]


def collect_counts(root: Path) -> Counts:
    everything = _pytest_collect(root)
    scale = _pytest_collect(root, "-m", "scale")
    _, collected = _summary(everything)
    deselected, scale_total = _summary(scale)
    if scale_total != collected:
        raise CountError(
            f"the two collections disagree: {collected} collected, "
            f"{scale_total} in the scale run"
        )
    node_ids = _node_ids(scale)
    if len(node_ids) != deselected:
        raise CountError(
            f"parsed {len(node_ids)} scale node ids, but the summary reports "
            f"{deselected}"
        )
    families = count_families(node_ids)
    if sum(count for _, count in families) != deselected:
        raise CountError("the family breakdown does not sum to the deselected total")
    return Counts(
        collected=collected,
        selected=collected - deselected,
        deselected=deselected,
        families=families,
    )


def record_from_junit(path: Path) -> Record:
    """Read passed, skipped and subtests from a pytest JUnit XML report.

    pytest writes one ``testcase`` element per test; ``pytest-subtests`` counts
    each subtest in the suite's ``tests`` attribute but writes no element, so
    ``tests - testcases`` is the subtest total.
    """
    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError) as error:
        raise CountError(f"cannot read JUnit report {path}: {error}") from error
    suites = [root] if root.tag == "testsuite" else list(root)
    tests = failures = errors = skipped = cases = 0
    for suite in suites:
        if suite.tag != "testsuite":
            continue
        tests += int(suite.get("tests", "0"))
        failures += int(suite.get("failures", "0"))
        errors += int(suite.get("errors", "0"))
        skipped += int(suite.get("skipped", "0"))
        cases += len(suite.findall("testcase"))
    subtests = tests - cases
    passed = cases - skipped - failures - errors
    if subtests < 0 or passed < 0:
        raise CountError(
            f"JUnit report {path} is inconsistent: {tests} tests, {cases} cases, "
            f"{skipped} skipped, {failures + errors} failed"
        )
    return Record(passed=passed, skipped=skipped, subtests=subtests)


def render_block(counts: Counts, record: Record) -> str:
    family_parts = [_family_part(family, count) for family, count in counts.families]
    breakdown = ", ".join(family_parts[:-1]) + f" and {family_parts[-1]}"
    full_suite = (
        f"- **Full suite (POSIX with `fcntl`)**: {_number(counts.collected)} collected "
        f"and {_number(counts.selected)} selected. The default `-m \"not scale\"` clause "
        f"deselects {_number(counts.deselected)} `scale` nodes: {breakdown}, "
        f"{_number(counts.deselected)} in total. Generated by "
        f"`python scripts/refresh_counts.py`; do not edit this block by hand. Other "
        f"platforms and checkouts without every adapter extra collect a different set, "
        f"so the guard skips there and the required Ubuntu jobs enforce this block."
    )
    recorded = (
        f"- **Last recorded full-suite run**: {_number(record.passed)} passed, "
        f"{_number(record.skipped)} skipped and {_number(record.subtests)} subtests, "
        f"recorded from a pytest JUnit report in the POSIX reference. This is a recorded "
        f"run, not a count "
        f"derived from the tree; passed + skipped = {_number(record.passed + record.skipped)} "
        f"and must equal the selected total above. Refresh it after a new run with "
        f"`python scripts/refresh_counts.py --record REPORT.xml`."
    )
    body = "\n\n".join(_wrap(paragraph) for paragraph in (full_suite, recorded))
    return f"{BEGIN}\n{body}\n{END}"


def parse_record(block: str) -> Record:
    match = _RECORD.search(block)
    if match is None:
        raise CountError(f"no 'last recorded full-suite run' line between {BEGIN} and {END}")
    passed, skipped, subtests = match.groups()
    return Record(
        passed=int(passed.replace(",", "")),
        skipped=int(skipped.replace(",", "")),
        subtests=int(subtests.replace(",", "")),
    )


def read_page(root: Path) -> str:
    page = root / DOC
    try:
        return page.read_text(encoding="utf-8")
    except OSError as error:
        raise CountError(f"cannot read {page}: {error}") from error


def extract_block(text: str) -> str:
    matches = _BLOCK.findall(text)
    if not matches:
        raise CountError(f"no {BEGIN} ... {END} block in docs/qualification.md")
    if len(matches) > 1:
        raise CountError(f"more than one {BEGIN} ... {END} block")
    return matches[0]


def replace_block(text: str, block: str) -> str:
    updated, replacements = _BLOCK.subn(lambda _: block, text, count=1)
    if replacements != 1:
        raise CountError(f"no {BEGIN} ... {END} block to replace")
    return updated


def _legacy_snapshot(text: str) -> str | None:
    match = _LEGACY_FULL_SUITE.search(text)
    if match is None:
        return None
    passed, skipped, deselected = (int(value.replace(",", "")) for value in match.groups())
    return (
        f"the page still has the hand-written paragraph: {passed:,} passed + "
        f"{skipped:,} skipped = {passed + skipped:,}, {deselected:,} deselected"
    )


def check(root: Path) -> int:
    try:
        text = read_page(root)
        counts = collect_counts(root)
    except CountError as error:
        print(f"FAIL: {error}")
        print(CHECK_FAILURE)
        return 2
    problems: list[str] = []
    try:
        block = extract_block(text)
    except CountError as error:
        problems.append(str(error))
        legacy = _legacy_snapshot(text)
        if legacy is not None:
            problems.append(legacy)
        block = None
    if block is not None:
        try:
            record = parse_record(block)
        except CountError as error:
            problems.append(str(error))
            record = None
        if record is not None:
            expected = render_block(counts, record)
            if block != expected:
                problems.append("the generated block is stale")
            if record.passed + record.skipped != counts.selected:
                problems.append(
                    f"the recorded run has {record.passed:,} passed + "
                    f"{record.skipped:,} skipped = {record.passed + record.skipped:,}, "
                    f"but the tree selects {counts.selected:,}"
                )
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        print(
            f"collection: {counts.collected:,} collected, {counts.selected:,} selected, "
            f"{counts.deselected:,} deselected"
        )
        print(CHECK_FAILURE)
        return 1
    print(
        f"PASS: {counts.collected:,} collected, {counts.selected:,} selected, "
        f"{counts.deselected:,} deselected, families "
        + ", ".join(f"{family}={count:,}" for family, count in counts.families)
    )
    return 0


def refresh(root: Path, counts: Counts, record: Record) -> int:
    text = read_page(root)
    if record.passed + record.skipped != counts.selected:
        print(
            f"FAIL: the recorded run has {record.passed:,} passed + "
            f"{record.skipped:,} skipped = {record.passed + record.skipped:,}, "
            f"but the tree selects {counts.selected:,}"
        )
        print(
            "rerun the default suite at this head and pass its JUnit report with "
            "--record <pytest-junit-xml>"
        )
        return 1
    block = render_block(counts, record)
    updated = replace_block(text, block)
    (root / DOC).write_text(updated, encoding="utf-8", newline="\n")
    print(
        f"wrote {root / DOC}: {counts.collected:,} collected, {counts.selected:,} "
        f"selected, {counts.deselected:,} deselected"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root")
    parser.add_argument("--check", action="store_true", help="verify and exit nonzero on drift")
    parser.add_argument(
        "--record",
        type=Path,
        metavar="REPORT",
        help="pytest JUnit XML report for the last recorded run",
    )
    arguments = parser.parse_args(argv)
    root = arguments.root.resolve()
    if arguments.check:
        return check(root)
    text = read_page(root)
    record = None
    if arguments.record is not None:
        try:
            record = record_from_junit(arguments.record)
        except CountError as error:
            print(f"FAIL: {error}")
            return 2
    else:
        try:
            record = parse_record(extract_block(text))
        except CountError as error:
            print(f"FAIL: {error}")
            print("record a run first: --record <pytest-junit-xml>")
            return 2
    try:
        counts = collect_counts(root)
        return refresh(root, counts, record)
    except CountError as error:
        print(f"FAIL: {error}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
