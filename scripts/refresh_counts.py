#!/usr/bin/env python3
"""Generate and verify every page that states a suite count.

``docs/qualification.md`` owns the full-suite block: collected, selected, the
deselected total and the ten-family breakdown. ``docs/scale-measurement.md`` and
``docs/full-set-decomposition-rfc.md`` quote the full-set family and the
guarded-row count through their own marked blocks. Every number is derived from
the live collection, never typed:

* ``pytest --collect-only -q -o addopts=`` gives every collected node;
* the same command with ``-m scale`` gives the nodes the default
  ``addopts = "-ra -m \\"not scale\\""`` clause deselects;
* the selected total is collected minus deselected;
* the ten-family breakdown is counted from the scale node ids;
* the full-set family is the ``test_full_set_`` nodes, and the guarded rows are
  that family minus the band-formula node.

``--check`` also scans the three pages for a derived count stated outside a
generated block, so a page cannot keep a hand-typed copy beside the generated
one. Historical counts stay when they are wrapped in
``<!-- counts:historical:begin -->`` ... ``<!-- counts:historical:end -->``.

``passed`` and ``skipped`` cannot be derived from the tree, so they live in a
separate "last recorded full-suite run" line. That line is filled from a real
pytest JUnit XML report (``--record``) and the check enforces
``passed + skipped == selected`` so a stale record cannot hide.

A report is refused unless it is green, uses pytest's flat report shape and
adds up. A record is refused from a checkout whose tracked files are changed
outside the generated count pages, or whose untracked or ignored files would
change what the suite collects. The rule is exact: a path refuses the record,
whether it is untracked or ignored, when it is one of these five. First, every
config file pytest discovers by name at any level, which is pytest 9.2's own
loader table: ``pytest.toml``, ``.pytest.toml``, ``pytest.ini``,
``.pytest.ini``, ``pyproject.toml``, ``tox.ini`` and ``setup.cfg``. A
``pytest.toml`` or an untracked ``pyproject.toml`` sets ``testpaths`` and
changes what the suite walks, so it is in the set. Second, every
``conftest.py``. Third, every collectable test file (``test_*.py`` or
``*_test.py``) anywhere. Fourth, anything under a ``tests/`` directory. Fifth,
a symlink entry: git lists a symlink to a directory as one ordinary file entry
and lists nothing inside the target, while pytest follows the link and collects
the tests there under a name git never reported, so an untracked or ignored
symlink refuses by its own entry. A link whose own name pytest loads, such as
a ``.pytest.ini`` link at the root, refuses for that reason too, because a
leading-dot name is otherwise a directory discovery never enters. The target is
never read to decide this; the entry is refused whether or not it resolves. The report path is the exception,
because it is excluded before the entry is judged, so a report symlink still
records. Ignored paths are read with
``git ls-files --others --ignored --exclude-standard``, which recurses into an
ignored directory; ``git status --ignored=matching`` reports such a directory
but not the files inside it, so a test hidden behind an ignored directory would
be missed. A path that git reports as a directory entry, which ends in a slash,
is refused whatever else it is: that is how git names a nested repository, and
the files inside it are not listed at all, so a committed test there would
otherwise be collected unnoticed. A tracked submodule is not this shape,
because a submodule is a gitlink with a named entry, and neither is a directory
entry whose every component discovery never enters, such as a vendored checkout
inside ``.venv``. What discovery never reads is allowed instead of refused: a
directory pytest's default ``norecursedirs`` skips (``*.egg``, ``.*``,
``_darcs``, ``build``, ``CVS``, ``dist``, ``node_modules``, ``venv`` and
``{arch}``) and ``__pycache__``, which holds only byte caches. The same skip
allows a symlink inside such a directory, which is why an installed package's
links under ``.venv`` do not refuse a record. Coverage output needs no rule of
its own, because none of its names is collectable:
``.coverage``, ``.coverage.*``, ``coverage.xml``, ``coverage.json`` and
``coverage.lcov`` are not test modules, and ``htmlcov`` holds only report pages.
The rule is conservative: an unrelated untracked file under ``tests/``, such as
a fixture data file that pytest would not collect, is still refused, because
such a file can change what a fixture reads or what the run depends on. The
report path is excluded from the untracked check. A root that is not a Git
checkout, or a host without ``git``, cannot run this guard; that is reported as
a named note on standard error instead of failing in silence. The guard is
whole-repo, not per ``--root``: it reads the status of the checkout that
contains the root, so a record from a subdirectory is judged by every other
change in that checkout. The discovery skip list is applied below the recorded
root only, because pytest starts its config and discovery at that root: a path
inside the root is judged by its root-relative form, so ``--root build/pkg``
still loads an ignored ``.pytest.ini`` named there and refuses it, while the
root's own components are not treated as skipped. A path outside the root
keeps the whole-checkout form, so an installed environment elsewhere in the
checkout still records. The one exception on the ancestor chain between the
checkout top and the root is a config file pytest discovers by name or a
``conftest.py``, which config discovery walks on that chain and which is
therefore judged without the skip list, so ``--root build/pkg`` also refuses an
ignored ``build/.pytest.ini``. The ``conftest.py`` arm there is conservative
rather than a demonstrated load: ``confcutdir`` defaults to ``rootdir``, so
when the root carries a config of its own an ignored ``build/conftest.py``
above it is never imported. Because the guard sees an uncommitted tree, the
order is commit, run, record, amend: commit the guards and tests, run the
suite on that clean tree, record the report, then amend the record into the
same commit. The amend changes the commit and the page bytes, and the recorded
counts still describe the code that ran.

A refresh stages every page beside its target and replaces the targets only
after every write and fsync succeeds. A ``SIGKILL`` cannot be caught, so two
residuals remain. A kill between page replacements leaves a mixed page set;
the next refresh recomputes and rewrites every page, so it heals. A kill after
several staged pages leaves one temporary per staged page, which a later run's
sweep removes once that run is gone.

The sweep owns one exact name shape: ``.<page>.<pid>-<serial>.tmp``, that is the
dot and the page name, a dot, one or more ASCII digits, a hyphen, one or more
ASCII digits and ``.tmp``. It parses the pid from that name and removes a
temporary only when it cannot belong to a live run. On POSIX a temporary is
stale when its pid is not alive, probed with signal 0, and this process's own
pid is never swept, so a concurrent run's temporary survives. A platform without
that safe probe uses an age rule instead: a temporary is stale only when its
``st_mtime`` is older than ``STALE_TEMPORARY_GRACE_SECONDS`` (one hour), so a
live run's seconds-old temporary survives. Some costs follow, each a way the
rule can keep a file too long or take one too early. A reused pid can retain a
dead run's temporary until that pid dies, and a pid outside the platform's range
is treated as alive. A leftover whose pid this run reuses is kept by the own-pid
rule, so the next staging create on that serial fails with EEXIST and exits 2 for
a manual cleanup. On the age rule a temporary is reclaimed only once its
``st_mtime`` is older than the grace period, so a killed run's fresh temporary
waits, and the sharper cost is that a live run's temporary older than the grace
period is swept while that run still holds it. A killed ``_restore_bytes`` now
leaves the same deterministic name as staging, so a later run's sweep reclaims
it once that writer is gone on POSIX, or after the grace period on the age rule.
A user file whose whole name is exactly
``.<page>.<ASCII digits>-<ASCII digits>.tmp`` is swept once the rule calls it
stale, while a file with any other shape, including an unprefixed
``<pid>-<serial>.tmp``, is left alone. The sweep runs once per page in
``COUNT_PAGES``, so a temporary for a page this revision no longer writes is
left alone until the page returns and the rule then calls that name stale. On
the signal-0 path a temporary whose recorded pid is still live survives, while
the age rule never consults the pid, so an old one can still be swept.
Separately, a resolved page parent must be readable: a directory listing failure
exits 2 before any staging or replace.

Usage::

    python scripts/refresh_counts.py                     # rewrite every block
    python scripts/refresh_counts.py --check             # verify, nonzero on drift
    python scripts/refresh_counts.py --record report.xml # record a run, then rewrite
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import re
import stat
import subprocess
import sys
import textwrap
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOC = Path("docs") / "qualification.md"
SCALE_DOC = Path("docs") / "scale-measurement.md"
FULL_SET_RFC = Path("docs") / "full-set-decomposition-rfc.md"
COUNT_PAGES = (DOC, SCALE_DOC, FULL_SET_RFC)

# Every config file pytest 9.2 discovers by name, in its precedence order, from
# ``_pytest.config.findpaths.CONFIG_LOADERS_BY_NAME``. Any of them can set
# ``testpaths``, ``norecursedirs`` or an addopts clause, so any of them can
# change what the suite collects.
CONFIG_FILES = frozenset(
    {
        "pytest.toml",
        ".pytest.toml",
        "pytest.ini",
        ".pytest.ini",
        "pyproject.toml",
        "tox.ini",
        "setup.cfg",
    }
)

BEGIN = "<!-- counts:begin -->"
END = "<!-- counts:end -->"
FULL_SET_BEGIN = "<!-- counts:full-set:begin -->"
FULL_SET_END = "<!-- counts:full-set:end -->"
HISTORY_BEGIN = "<!-- counts:historical:begin -->"
HISTORY_END = "<!-- counts:historical:end -->"

CHECK_FAILURE = (
    "docs/qualification.md counts do not match the tree; "
    "run python scripts/refresh_counts.py"
)

WRAP_WIDTH = 88
COLLECT_TIMEOUT_SECONDS = 120

# POSIX signal 0 only asks whether a pid exists. Elsewhere ``os.kill`` may
# terminate the target, so the sweep falls back to an age rule with this grace
# period: longer than any live run holds a staged page, short enough that a
# killed run's temporary is reclaimed within the hour.
SIGNAL_ZERO_PROBE = os.name == "posix" and hasattr(os, "kill")
STALE_TEMPORARY_GRACE_SECONDS = 60 * 60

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
FULL_SET_PREFIX = "test_full_set_"
BAND_FORMULA_NODE = "test_full_set_band_formula_is_the_section_7_rule"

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
_MARKED = re.compile(
    "|".join(
        re.escape(begin) + r".*?" + re.escape(end)
        for begin, end in (
            (BEGIN, END),
            (FULL_SET_BEGIN, FULL_SET_END),
            (HISTORY_BEGIN, HISTORY_END),
        )
    ),
    re.S,
)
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

# A derived count stated in prose rather than inside a generated block. The
# check reports it even when the number happens to match, because the next
# feature would leave it behind. The number needs real word boundaries: without
# them a comma list can be read as a number and `V8` as 8.
_FAMILY_NAMES = "|".join(
    re.escape(family)
    for family in sorted(FAMILY_ORDER, key=len, reverse=True)
)
_COUNT = r"(?<![\w.,])(?P<number>\d{1,3}(?:,\d{3})*)(?![\w-])"
_DERIVED_STATEMENTS = (
    (
        re.compile(
            _COUNT + r"\s+(?P<family>" + _FAMILY_NAMES + r")\s+(?:nodes|rows)"
        ),
        "family",
    ),
    (
        re.compile(_COUNT + r"\s+`?scale`?\s+nodes"),
        "deselected",
    ),
    (
        re.compile(
            _COUNT + r"\s+rows\s+behind\s+the\s+(?:`[^`\n]*`\s*)?guard"
        ),
        "guarded",
    ),
    (
        re.compile(r"These\s+" + _COUNT + r"\s+nodes\s+are\s+the\s+full-set"),
        "full-set",
    ),
)


class CountError(RuntimeError):
    """The tree or the page could not be read as expected."""


@dataclasses.dataclass(frozen=True)
class Counts:
    collected: int
    selected: int
    deselected: int
    families: tuple[tuple[str, int], ...]
    full_set: int
    guarded: int


@dataclasses.dataclass(frozen=True)
class Record:
    passed: int
    skipped: int
    subtests: int


def _number(value: int) -> str:
    return f"{value:,}"


def _family_part(family: str, count: int) -> str:
    return f"{_number(count)} {family} {'node' if count == 1 else 'nodes'}"


def _wrap(paragraph: str, subsequent_indent: str = "  ") -> str:
    """Wrap prose without splitting an inline code span across lines."""
    parts = paragraph.split("`")
    protected = [
        part.replace(" ", "\x00") if index % 2 else part for index, part in enumerate(parts)
    ]
    filled = textwrap.fill(
        "`".join(protected),
        width=WRAP_WIDTH,
        subsequent_indent=subsequent_indent,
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
    full_set_ids = [
        node_id
        for node_id in node_ids
        if node_id.partition("::")[0] == SCALE_MEMORY
        and node_id.partition("::")[2].startswith(FULL_SET_PREFIX)
    ]
    full_set = len(full_set_ids)
    if dict(families)["full-set"] != full_set:
        raise CountError(
            f"the full-set family has {dict(families)['full-set']} nodes, but "
            f"{full_set} test_full_set_ node ids were parsed"
        )
    guarded = sum(1 for node_id in full_set_ids if BAND_FORMULA_NODE not in node_id)
    return Counts(
        collected=collected,
        selected=collected - deselected,
        deselected=deselected,
        families=families,
        full_set=full_set,
        guarded=guarded,
    )


def _plural(count: int, singular: str) -> str:
    """The noun for a count: singular when it is one, plural otherwise."""
    return singular if count == 1 else f"{singular}s"


def _suite_count(suite: ElementTree.Element, attribute: str, path: Path) -> int:
    """Read one testsuite count, refusing a non-integer or negative value."""
    raw = suite.get(attribute, "0")
    try:
        value = int(raw)
    except ValueError:
        raise CountError(
            f"the JUnit report {path} has a non-integer {attribute} {raw!r} on a "
            f"testsuite; tests, failures, errors, skipped and the derived "
            f"subtests total must each be a non-negative integer"
        ) from None
    if value < 0:
        raise CountError(
            f"the JUnit report {path} has a negative {attribute} {value} on a "
            f"testsuite; tests, failures, errors, skipped and the derived "
            f"subtests total must each be a non-negative integer"
        )
    return value


def record_from_junit(path: Path) -> Record:
    """Read passed, skipped and subtests from a green pytest JUnit XML report.

    pytest writes one ``testcase`` element per test; ``pytest-subtests`` counts
    each subtest in the suite's ``tests`` attribute but writes no element, so
    ``tests - testcases`` is the subtest total. Only the flat report pytest
    writes is read: any testsuite inside another testsuite, however deeply it
    sits, is refused rather than summed twice, and a report carrying any failure
    or error is refused before its counts are used. Every declared count is
    checked as a non-negative integer before the arithmetic, so a malformed
    report cannot write a page or raise a traceback.
    """
    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError) as error:
        raise CountError(f"cannot read JUnit report {path}: {error}") from error
    suites = list(root.iter("testsuite"))
    for suite in suites:
        if suite.find(".//testsuite") is not None:
            raise CountError(
                f"the JUnit report {path} nests a testsuite inside a testsuite; "
                f"this tool reads pytest's flat report shape only"
            )
    tests = failures = errors = skipped = 0
    for suite in suites:
        tests += _suite_count(suite, "tests", path)
        failures += _suite_count(suite, "failures", path)
        errors += _suite_count(suite, "errors", path)
        skipped += _suite_count(suite, "skipped", path)
    failure_elements = error_elements = cases = 0
    for suite in suites:
        for case in suite.findall("testcase"):
            cases += 1
            if case.find("failure") is not None:
                failure_elements += 1
            if case.find("error") is not None:
                error_elements += 1
    if failures or errors or failure_elements or error_elements:
        raise CountError(
            f"the JUnit report {path} is not green: {failures} failure(s) and "
            f"{errors} error(s) declared, {failure_elements} failure and "
            f"{error_elements} error element(s) present; a recorded line must "
            f"come from a green run"
        )
    if cases == 0:
        raise CountError(f"the JUnit report {path} has no test cases")
    subtests = tests - cases
    passed = cases - skipped
    problems: list[str] = []
    if subtests < 0:
        problems.append(
            f"it declares {tests} {_plural(tests, 'test')} but carries "
            f"{cases} {_plural(cases, 'testcase element')}, so the subtest "
            f"total would be {subtests} and subtests fall outside its testcases"
        )
    if passed < 0:
        problems.append(
            f"it declares {skipped} skipped but carries only {cases} "
            f"{_plural(cases, 'testcase element')}, so the passed total would "
            f"be {passed}"
        )
    if problems:
        raise CountError(
            f"the JUnit report {path} does not add up: "
            + "; ".join(problems)
            + "; a report with a negative passed or subtest total cannot be recorded"
        )
    return Record(passed=passed, skipped=skipped, subtests=subtests)


def _skipped_directory(part: str) -> bool:
    """True for a directory pytest's default ``norecursedirs`` never enters.

    ``__pycache__`` is added because it holds only byte caches, so no test
    module can be collected from it.
    """
    return (
        part.startswith(".")
        or part
        in {
            "build",
            "dist",
            "node_modules",
            "venv",
            "CVS",
            "_darcs",
            "{arch}",
            "__pycache__",
        }
        or part.endswith(".egg")
    )


def _root_relative(path: str, root_prefix: str) -> str:
    """The path the skip rule judges, relative to the recorded root when inside.

    Discovery starts at the recorded root, so the root's own components are
    never skipped: ``--root build/pkg`` still loads ``build/pkg/.pytest.ini``
    even though pytest's default ``norecursedirs`` skips ``build``. A path
    inside the root is therefore judged by its root-relative form, and a path
    outside the root keeps the whole-checkout form, which is the judgement the
    guard made before this rule. An empty ``root_prefix`` means the root is the
    checkout top, so every path is already root-relative.
    """
    if not root_prefix:
        return path
    prefix = root_prefix + "/"
    if path.startswith(prefix):
        return path[len(prefix) :]
    return path


def _ancestor_config(path: str, root_prefix: str) -> bool:
    """True for a config file or ``conftest.py`` strictly above the record root.

    pytest starts config discovery at the recorded root and walks the ancestor
    chain up to the checkout top, so a config file on that chain is read even
    when one of its own components is a directory the default ``norecursedirs``
    skips below the root. With ``--root build/pkg``, an ignored
    ``build/.pytest.ini`` there is loaded, so it is judged without the skip
    list. A ``conftest.py`` on the chain is judged the same way, which is
    conservative rather than a demonstrated load: ``confcutdir`` defaults to
    ``rootdir``, so when the root carries a config of its own an ignored
    ``build/conftest.py`` above it is never imported. A non-config path on the
    chain keeps the whole-checkout judgement, and a path below the root keeps
    the ``_root_relative`` form.

    Only a strict ancestor of the root needs this arm. A config file at the
    root itself is judged by ``_root_relative``, whose relative form has no
    directory component left to skip, and a config file at the checkout top is
    outside the root prefix, so it keeps the whole-checkout form with no
    directory component either. Neither can be hidden by a skipped name, so an
    arm for either of them could not change an outcome.
    """
    if not root_prefix:
        return False
    name = path.rsplit("/", 1)[-1]
    if name not in CONFIG_FILES and name != "conftest.py":
        return False
    parent = path.rsplit("/", 1)[0] if "/" in path else ""
    return root_prefix.startswith(parent + "/")


def _discovery_enters(relative: str) -> bool:
    """True when pytest discovery could enter the directory path of ``relative``.

    Every component is read, so a path inside ``.venv``, ``build`` or any other
    name on pytest's default ``norecursedirs`` is never entered, and nothing
    beneath it is collected, whatever the entry itself is called.
    """
    return not any(
        _skipped_directory(part) for part in relative.split("/") if part
    )


def _symlink_entry(top: Path, relative: str) -> bool:
    """True when the entry itself is a symlink, read without following it.

    ``Path.is_symlink`` is an ``lstat``, so the target is never touched, and a
    path that vanished between the status read and this call reports False
    rather than raising.
    """
    return (top / relative).is_symlink()


def _link_refuses(relative: str, *, ancestor_config: bool = False) -> bool:
    """True when a symlink entry must refuse the record.

    A link refuses for either reason a name can matter: discovery could walk
    through it into the target, or its own name is one pytest reads by name
    (a ``CONFIG_FILES`` entry or any ``conftest.py``). The second arm is why a
    link called ``.pytest.ini`` at the root refuses, because pytest loads that
    name as configuration whatever the entry is, while ``_discovery_enters``
    alone treats the leading dot as a directory it never enters. A link inside
    a directory discovery never enters is allowed with that directory, so an
    installed environment's links under ``.venv`` still record.
    ``ancestor_config`` marks a link on the recorded root's ancestor chain,
    which is judged without the skip list for the same reason a plain config
    file there is; see ``_ancestor_config``.
    """
    return _discovery_enters(relative) or _collectable(
        relative, ancestor_config=ancestor_config
    )


def _collectable(relative: str, *, ancestor_config: bool = False) -> bool:
    """True when pytest discovery or a fixture could read this path.

    The rule is exact: every config file pytest discovers by name (see
    ``CONFIG_FILES``) at any level, any ``conftest.py``, any collectable test
    file (``test_*.py`` or ``*_test.py``) anywhere, and anything under a
    ``tests/`` directory. A directory pytest's default ``norecursedirs`` skips
    is allowed, and so is one path component inside it, so a ``pytest.ini``
    installed in a ``.venv`` and a ``.pyc`` in ``tests/__pycache__`` are both
    allowed. The skip is applied to the directory part only, and then to the
    last name, so ``.pytest.ini`` at the root is still refused. The rule is
    deliberately conservative: an unrelated file under ``tests/`` is refused
    even when pytest would not collect it, because a fixture there can still
    change the run.

    A path ending in a slash is a directory entry, which is what git reports
    for a nested repository instead of the files inside it. Its contents are
    hidden, so it is always refused unless every component is one of the
    directories discovery never enters. Such a repository is not a submodule:
    a submodule is a tracked gitlink and is listed as a named entry, and this
    rule never sees it.

    This rule reads names only. A symlink entry is judged by the readers that
    can ``lstat`` it, by this name rule and by whether discovery would enter
    through it: a link whose own name is collectable here is refused even when
    its target is elsewhere, because pytest reads the target through the link;
    see ``_link_refuses``, ``_status_paths`` and ``_ignored_paths``.

    ``ancestor_config`` marks a path on the recorded root's ancestor chain that
    carries a config name or ``conftest.py``. pytest starts config discovery at
    the root and walks that chain, so such a path is judged without the skip
    list, even though one of its components is a directory the default rule
    skips below the root; see ``_ancestor_config``.
    """
    parts = [part for part in relative.split("/") if part]
    if not parts:
        return False
    if relative.endswith("/"):
        return _discovery_enters(relative)
    directories, name = parts[:-1], parts[-1]
    if not ancestor_config and any(
        _skipped_directory(part) for part in directories
    ):
        return False
    if name in CONFIG_FILES or name == "conftest.py":
        return True
    return (
        (name.startswith("test_") and name.endswith(".py"))
        or name.endswith("_test.py")
        or "tests" in directories
    )


def _repository_top(root: Path) -> Path | None:
    """The checkout's top directory, or None when ``root`` is not a checkout."""
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if completed.returncode != 0:
        return None
    return Path(
        completed.stdout.decode("utf-8", "surrogateescape").strip()
    ).resolve()


def _status_paths(
    stdout: bytes, excluded: set[str], top: Path, root_prefix: str
) -> tuple[list[str], list[str], list[str]]:
    """Split one ``git status --porcelain=v1 -z`` stream into three lists.

    A rename or copy carries its destination first and its source as the next
    field, so the source is consumed exactly once. A copy leaves the source
    untouched, so only its destination is a change. A rename removes the
    source, so both sides are changes: refusing only the destination would let
    a rename into an excluded path hide a tracked deletion.

    The three lists are the tracked changes, the untracked paths whose names
    are collectable, and the untracked paths that are symlink entries. The last
    list is separate because a symlink is refused by its own entry: git lists a
    link to a directory as one plain file entry, so its name need not look
    collectable while pytest still collects the target's tests through it, and
    a link whose name is a config file is loaded by name even though the entry
    is a link. A link inside a directory discovery never enters is allowed with
    that directory, and an excluded path is skipped before either judgement,
    which is what keeps a report symlink allowed. An untracked path is judged
    by ``_root_relative``, so a path inside the recorded root is not skipped for
    a component that belongs to the root itself, and a config name on the
    root's ancestor chain is judged without the skip list; see
    ``_ancestor_config``. A tracked change is recorded as ``dirty`` with no
    skip or name judgement at all, because a tracked path is already a change
    the run must name.
    """
    fields = stdout.split(b"\0")
    dirty: list[str] = []
    untracked: list[str] = []
    links: list[str] = []
    index = 0
    while index < len(fields):
        field = fields[index]
        index += 1
        if not field:
            continue
        code = field[:2].decode("ascii", "replace")
        relative = field[3:].decode("utf-8", "surrogateescape")
        source = None
        if code[:1] in {"R", "C"}:
            if index < len(fields):
                source = fields[index].decode("utf-8", "surrogateescape")
                index += 1
        paths = [(relative, code == "??")]
        if source is not None and code[:1] == "R":
            paths.append((source, False))
        for path, is_untracked in paths:
            if path in excluded:
                continue
            if is_untracked:
                judged = _root_relative(path, root_prefix)
                ancestor_config = _ancestor_config(path, root_prefix)
                if _symlink_entry(top, path) and _link_refuses(
                    judged, ancestor_config=ancestor_config
                ):
                    links.append(path)
                elif _collectable(judged, ancestor_config=ancestor_config):
                    untracked.append(path)
            else:
                dirty.append(path)
    return dirty, untracked, links


@dataclasses.dataclass(frozen=True)
class TreeStatus:
    """What ``git status`` and the ignored listing say about one checkout.

    ``untracked`` and ``ignored`` hold the paths whose own names make them
    collectable. ``untracked_links`` and ``ignored_links`` hold the symlink
    entries, which refuse on the entry because the target is never read to
    decide it, and because a link's own name can be one pytest reads even when
    discovery would not enter it. ``dirty`` holds the tracked changes outside
    the excluded paths.
    """

    dirty: list[str]
    untracked: list[str]
    untracked_links: list[str]
    ignored: list[str]
    ignored_links: list[str]


def _status_problems(
    root: Path, report: Path, given_report: Path | None = None
) -> TreeStatus:
    """Read ``git status`` and the ignored listing for one checkout.

    The status output is NUL separated, so a path with a newline stays one
    field; see ``_status_paths`` for the rename and copy rule.
    ``--untracked-files=all`` lists the files inside an untracked directory
    instead of hiding them behind the directory, so a new directory holding a
    test file cannot collapse to one accepted entry. A nested repository is the
    exception: git reports it as one directory entry with a trailing slash
    whatever this flag says, so those entries are refused by name in
    ``_collectable``. A symlink to a directory is another exception, and the
    opposite one: git reports it as a plain file entry and never lists the
    target, while pytest follows it, so it is refused as an entry by
    ``_status_paths``. Ignored paths are read separately with
    ``git ls-files --others --ignored --exclude-standard``,
    which recurses into an ignored directory: ``git status --ignored=matching``
    names such a directory and not the files inside it, so an ignored
    ``tests/test_hidden.py`` reached through an ignored parent would be missed.
    A nested repository inside an ignored directory is again a single
    trailing-slash entry, so it goes through the same rule, and an ignored
    symlink is refused by the same entry rule. The generated count
    pages and the report path are excluded, so an excluded path is never judged
    by either rule. Every status path is in checkout-relative form, so the
    recorded root's own prefix is stripped before the skip rule reads a path
    inside it; see ``_root_relative``. A config file or ``conftest.py`` on the
    root's ancestor chain is judged without the skip list, because pytest's
    config discovery walks that chain; see ``_ancestor_config``.

    A root outside Git, or a host without ``git``, cannot run the guard; that
    is a named note on standard error, not a silent pass.
    """
    top = _repository_top(root)
    if top is None:
        print(
            "note: cannot run the record-time tree guard: "
            f"{root} is not a git checkout or git is unavailable; untracked and "
            "dirty files are not checked",
            file=sys.stderr,
        )
        return TreeStatus([], [], [], [], [])
    completed = subprocess.run(
        [
            "git",
            "-C",
            str(top),
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
        ],
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise CountError(
            f"cannot read git status in {root}: "
            f"{completed.stderr.decode('utf-8', 'replace').strip()}"
        )
    try:
        root_prefix = root.relative_to(top).as_posix()
    except ValueError:
        root_prefix = ""
    if root_prefix == ".":
        root_prefix = ""
    excluded = set()
    for relative in COUNT_PAGES:
        try:
            excluded.add((root / relative).relative_to(top).as_posix())
        except ValueError:
            pass
    reports = [report]
    if given_report is not None:
        # Resolve the parent only, so a symlinked report keeps the name the
        # checkout sees and is still recognised as the report it was given.
        reports.append(given_report.parent.resolve() / given_report.name)
    for candidate in reports:
        try:
            excluded.add(candidate.relative_to(top).as_posix())
        except ValueError:
            pass
    dirty, untracked, untracked_links = _status_paths(
        completed.stdout, excluded, top, root_prefix
    )
    ignored, ignored_links = _ignored_paths(top, root, excluded, root_prefix)
    return TreeStatus(
        dirty=dirty,
        untracked=untracked,
        untracked_links=untracked_links,
        ignored=ignored,
        ignored_links=ignored_links,
    )


def _ignored_paths(
    top: Path, root: Path, excluded: set[str], root_prefix: str
) -> tuple[list[str], list[str]]:
    """Ignored files that would change what the suite collects, by name.

    ``git ls-files --others --ignored --exclude-standard`` lists every ignored
    file, including the files inside an ignored directory, so a collectable test
    cannot hide behind one. A nested repository is the exception, because git
    names it as one trailing-slash entry, and ``_collectable`` refuses that
    entry. A symlink entry is the other exception, and the second list: it is
    refused on the entry by the same rule ``_status_paths`` applies, so a
    hidden link to a directory of tests cannot be collected either, and a
    hidden link named ``.pytest.ini`` cannot be loaded as configuration. Every
    entry goes through one of those two judgements, which is
    what keeps ``__pycache__``, the build directories pytest skips and coverage
    output from refusing a record. The exception is a config name or
    ``conftest.py`` on the recorded root's ancestor chain, which pytest's
    config discovery walks, so the skip list is not applied to it; the
    ``conftest.py`` arm is conservative there, see ``_ancestor_config``.
    """
    completed = subprocess.run(
        [
            "git",
            "-C",
            str(top),
            "ls-files",
            "-z",
            "--others",
            "--ignored",
            "--exclude-standard",
        ],
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise CountError(
            f"cannot read the ignored files in {root}: "
            f"{completed.stderr.decode('utf-8', 'replace').strip()}"
        )
    ignored: list[str] = []
    links: list[str] = []
    for path in completed.stdout.decode("utf-8", "surrogateescape").split("\0"):
        if not path or path in excluded:
            continue
        judged = _root_relative(path, root_prefix)
        ancestor_config = _ancestor_config(path, root_prefix)
        if _symlink_entry(top, path):
            if _link_refuses(judged, ancestor_config=ancestor_config):
                links.append(path)
        elif _collectable(judged, ancestor_config=ancestor_config):
            ignored.append(path)
    return ignored, links


def _refuse_unusable_tree(
    root: Path, report: Path, given_report: Path | None = None
) -> None:
    """Refuse a record from a tree whose run would not be the recorded one."""
    status = _status_problems(root, report, given_report)
    if status.untracked_links:
        raise CountError(
            "the working tree has untracked symlink(s) that the record rule "
            "refuses: "
            + ", ".join(status.untracked_links)
            + "; git lists a link as one file entry and never names what is "
            "behind it, so a link can add tests or set configuration under a "
            "name that looks harmless; commit the target or remove the link "
            "before recording"
        )
    if status.untracked:
        raise CountError(
            "the working tree has untracked file(s) that would change what the "
            "suite collects: "
            + ", ".join(status.untracked)
            + "; commit them or add them to .gitignore before recording"
        )
    if status.ignored_links:
        raise CountError(
            "the working tree has ignored symlink(s) that the record rule "
            "refuses: "
            + ", ".join(status.ignored_links)
            + "; git status hides them, so a link can add tests or set "
            "configuration under a name that looks harmless; commit the target "
            "or remove the link before recording"
        )
    if status.ignored:
        raise CountError(
            "the working tree has ignored file(s) that would change what the "
            "suite collects: "
            + ", ".join(status.ignored)
            + "; git status hides them, so commit them or delete them before "
            "recording"
        )
    if status.dirty:
        raise CountError(
            "the working tree has changes outside the generated count pages: "
            + ", ".join(status.dirty)
            + "; commit them so the record names what ran"
        )


def _refuse_report_against_tree(record: Record, path: Path, selected: int) -> None:
    """Refuse a report whose recorded total is not the tree's selected total."""
    if record.passed + record.skipped != selected:
        raise CountError(
            f"the JUnit report {path} records {record.passed:,} passed + "
            f"{record.skipped:,} skipped = {record.passed + record.skipped:,}, "
            f"but the tree selects {selected:,}; run the default suite at this "
            f"head and record that report"
        )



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


def render_full_set_block(counts: Counts) -> str:
    """The shared full-set sentence quoted by the sibling pages."""
    sentence = (
        f"The full-set family has {_number(counts.full_set)} nodes and "
        f"{_number(counts.guarded)} rows behind the guard. Generated by "
        f"`python scripts/refresh_counts.py`; do not edit this block by hand."
    )
    return f"{FULL_SET_BEGIN}\n{_wrap(sentence, subsequent_indent='')}\n{FULL_SET_END}"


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


def _read_optional(root: Path, relative: Path) -> str | None:
    page = root / relative
    try:
        return page.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as error:
        raise CountError(f"cannot read {page}: {error}") from error


def _marked_pattern(begin: str, end: str) -> re.Pattern[str]:
    return re.compile(re.escape(begin) + r".*?" + re.escape(end), re.S)


def extract_marked(text: str, path: Path, begin: str, end: str) -> str | None:
    """Return the marked block, or None when the page has no markers."""
    if begin not in text and end not in text:
        return None
    matches = _marked_pattern(begin, end).findall(text)
    if not matches:
        raise CountError(f"unclosed {begin} ... {end} block in {path}")
    if len(matches) > 1:
        raise CountError(f"more than one {begin} ... {end} block in {path}")
    return matches[0]


def replace_marked(text: str, block: str, path: Path, begin: str, end: str) -> str:
    updated, replacements = _marked_pattern(begin, end).subn(lambda _: block, text, count=1)
    if replacements != 1:
        raise CountError(f"no {begin} ... {end} block to replace in {path}")
    return updated


def _blank_marked(text: str) -> str:
    """Remove generated and historical regions, keeping line numbers stable."""

    def blank(match: re.Match[str]) -> str:
        return "".join("\n" if character == "\n" else " " for character in match.group(0))

    return _MARKED.sub(blank, text)


def scan_unmarked_statement(page: Path, text: str, counts: Counts) -> list[str]:
    """Report every derived count stated outside a generated or historical block."""
    blanked = _blank_marked(text)
    families = dict(counts.families)
    expected_by_kind = {
        "deselected": counts.deselected,
        "guarded": counts.guarded,
        "full-set": counts.full_set,
    }
    problems: list[str] = []
    taken: list[tuple[int, int]] = []
    for pattern, kind in _DERIVED_STATEMENTS:
        for match in pattern.finditer(blanked):
            start, end = match.span()
            if any(start < other_end and other_start < end for other_start, other_end in taken):
                continue
            taken.append((start, end))
            number = int(match.group("number").replace(",", ""))
            family = match.groupdict().get("family")
            expected = families[family] if family is not None else expected_by_kind[kind]
            label = family if family is not None else {
                "deselected": "the deselected total",
                "guarded": "the rows behind the guard",
                "full-set": "the full-set family",
            }[kind]
            line = blanked.count("\n", 0, start) + 1
            problems.append(
                f"{page}:{line}: states {_number(number)} for {label} outside a "
                f"generated block, the collection has {_number(expected)}; move it "
                f"into a generated block or drop the number"
            )
    return problems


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
                problems.append(
                    f"{DOC}: the generated block is stale, expected "
                    f"{counts.collected:,} collected, {counts.selected:,} selected, "
                    f"{counts.deselected:,} deselected and {counts.full_set:,} full-set nodes"
                )
            if record.passed + record.skipped != counts.selected:
                problems.append(
                    f"the recorded run has {record.passed:,} passed + "
                    f"{record.skipped:,} skipped = {record.passed + record.skipped:,}, "
                    f"but the tree selects {counts.selected:,}"
                )
    expected_full_set = render_full_set_block(counts)
    for relative in COUNT_PAGES:
        try:
            page_text = text if relative == DOC else _read_optional(root, relative)
        except CountError as error:
            problems.append(str(error))
            continue
        if page_text is None:
            problems.append(
                f"{relative}: missing; it must carry a {FULL_SET_BEGIN} ... "
                f"{FULL_SET_END} block with {counts.full_set:,} full-set nodes and "
                f"{counts.guarded:,} rows behind the guard"
            )
            continue
        if relative != DOC:
            try:
                page_block = extract_marked(
                    page_text, relative, FULL_SET_BEGIN, FULL_SET_END
                )
            except CountError as error:
                problems.append(str(error))
            else:
                if page_block is None:
                    problems.append(
                        f"{relative}: no {FULL_SET_BEGIN} ... {FULL_SET_END} block, "
                        f"expected {counts.full_set:,} full-set nodes and "
                        f"{counts.guarded:,} rows behind the guard"
                    )
                elif page_block != expected_full_set:
                    problems.append(
                        f"{relative}: the full-set block is stale, expected "
                        f"{counts.full_set:,} full-set nodes and {counts.guarded:,} rows "
                        f"behind the guard"
                    )
        problems.extend(scan_unmarked_statement(relative, page_text, counts))
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        print(
            f"collection: {counts.collected:,} collected, {counts.selected:,} selected, "
            f"{counts.deselected:,} deselected, {counts.full_set:,} full-set nodes, "
            f"{counts.guarded:,} rows behind the guard"
        )
        print(CHECK_FAILURE)
        return 1
    print(
        f"PASS: {counts.collected:,} collected, {counts.selected:,} selected, "
        f"{counts.deselected:,} deselected, {counts.full_set:,} full-set nodes, "
        f"{counts.guarded:,} rows behind the guard, families "
        + ", ".join(f"{family}={count:,}" for family, count in counts.families)
    )
    return 0


def _fsync_directory(directory: Path) -> None:
    """Make a completed rename durable, best effort.

    A platform or filesystem that cannot open or fsync the directory must not
    fail a rewrite whose files are in place.
    """
    if os.name == "nt":
        return
    try:
        descriptor = os.open(
            directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        )
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        try:
            os.close(descriptor)
        except OSError:
            pass


def _remove_temporary(temporary: Path, parent: int | None = None) -> bool:
    """Remove a staged file, retrying a transient failure once.

    Returns True once the path is gone, and reports only after the retry, so a
    transient error does not leave this run's own temporary behind. A failure
    that survives the retry leaves the name to a later sweep.

    With ``parent``, the name is removed inside that already opened directory,
    which is how the caller avoids following a symlink at the parent or at the
    temporary's own name.

    One residual is recorded here rather than fixed. The caller's identity
    check and this unlink are separate steps, so a same-pid, same-parent name
    swap in the microseconds between them can point the unlink at a file this
    run did not create. That is a hostile local racer and is out of scope for
    this tool. O_TMPFILE was rejected because it still needs linkat plus a
    name-based unlink, so the same gap returns, and it is Linux only. A random
    nonce was rejected because it would break the deterministic pid-carrying
    name that lets a later sweep heal a killed run's leftover.
    """
    error = None
    for _ in range(2):
        try:
            if parent is None:
                temporary.unlink(missing_ok=True)
            else:
                os.unlink(temporary.name, dir_fd=parent)
        except FileNotFoundError:
            return True
        except OSError as failure:
            error = failure
        else:
            return True
    print(f"FAIL: cannot remove {temporary}: {error}")
    return False


def _temporary_identity(descriptor: int) -> tuple[int, int]:
    """The device and inode that name the file behind an open descriptor."""
    stats = os.fstat(descriptor)
    return (stats.st_dev, stats.st_ino)


def _create_owned_temporary(
    claims: dict[Path, tuple[int, int]], temporary: Path
) -> int:
    """Create a temporary exclusively, claim it, and return its descriptor.

    The descriptor is closed and the name removed if the new file cannot be
    identified or claimed, so a failed stat or claim leaves neither an open
    handle nor a file for the caller to clean up.
    """
    descriptor = os.open(
        temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
    )
    claimed = False
    try:
        claims[temporary] = _temporary_identity(descriptor)
        claimed = True
    finally:
        if not claimed:
            try:
                os.close(descriptor)
            except OSError:
                pass
            _remove_temporary(temporary)
    return descriptor


def _open_temporary_parent(temporary: Path) -> int | None:
    """Open a temporary's parent without following a symlink at its path."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        return os.open(temporary.parent, flags)
    except OSError as error:
        print(f"FAIL: cannot remove {temporary}: {error}")
        return None


def _remove_owned_temporary_at(
    claims: dict[Path, tuple[int, int]],
    parent: int,
    temporary: Path,
    identity: tuple[int, int],
) -> None:
    """Remove a name inside an opened parent only if it is still this run's."""
    try:
        current = os.stat(
            temporary.name, dir_fd=parent, follow_symlinks=False
        )
    except FileNotFoundError:
        claims.pop(temporary, None)
        return
    except OSError as error:
        print(f"FAIL: cannot remove {temporary}: {error}")
        return
    if (current.st_dev, current.st_ino) != identity:
        # A symlink or another file now sits at the name. Leave it alone.
        claims.pop(temporary, None)
        return
    if _remove_temporary(temporary, parent):
        claims.pop(temporary, None)


def _remove_owned_temporary_by_path(
    claims: dict[Path, tuple[int, int]],
    temporary: Path,
    identity: tuple[int, int],
) -> None:
    """Remove a temporary where the platform has no directory descriptors."""
    try:
        current = os.stat(temporary, follow_symlinks=False)
    except FileNotFoundError:
        claims.pop(temporary, None)
        return
    except OSError as error:
        print(f"FAIL: cannot remove {temporary}: {error}")
        return
    if (current.st_dev, current.st_ino) != identity:
        # A symlink or another file now sits at the name. Leave it alone.
        claims.pop(temporary, None)
        return
    if _remove_temporary(temporary):
        claims.pop(temporary, None)


def _remove_owned_temporary(
    claims: dict[Path, tuple[int, int]], temporary: Path
) -> None:
    """Remove a temporary only while the name refers to this run's file.

    The claim is the identity of the file this run created from its open
    descriptor. The name is checked without following a symlink, so a link
    whose target matches cannot authorise removing the link or its target. A
    replace consumes that file, and a later occupant at the same name has a
    different identity, so it survives here. A transient unlink failure keeps
    the claim until a later removal attempt succeeds; a failure that survives
    is reported and the name is left for a later sweep.
    """
    identity = claims.get(temporary)
    if identity is None:
        return
    if os.name == "nt":
        _remove_owned_temporary_by_path(claims, temporary, identity)
        return
    parent = _open_temporary_parent(temporary)
    if parent is None:
        return
    try:
        _remove_owned_temporary_at(claims, parent, temporary, identity)
    finally:
        try:
            os.close(parent)
        except OSError:
            pass


def _register_staged(staged, target, real, temporary):
    """Record the temporary before it is created, so cleanup owns it."""
    staged.append((target, real, temporary))


def _temporary_prefix(real: Path) -> str:
    """The name prefix shared by this tool's temporaries for one page."""
    return f".{real.name}."


def _temporary_path(real: Path, serial: int) -> Path:
    """The deterministic staging name for one page in its resolved parent."""
    return real.parent / f"{_temporary_prefix(real)}{os.getpid()}-{serial}.tmp"


def _temporary_pattern(real: Path) -> re.Pattern[str]:
    """The exact staged name for one page, matched against a whole name.

    The literal prefix carries the page name, dots and all, so a dotted page
    name such as ``full-set-decomposition-rfc.md`` needs no special case. The
    tail is the full ``<ASCII digits>-<ASCII digits>.tmp`` this tool writes,
    nothing looser. The pid and the serial are captured, so the sweep can ask
    whether the creating run is still alive without parsing the name again.
    """
    return re.compile(
        re.escape(_temporary_prefix(real)) + r"([0-9]+)-([0-9]+)\.tmp"
    )


def _process_is_alive(pid: int) -> bool:
    """Whether ``pid`` names a live process, probed with POSIX signal 0.

    ``ProcessLookupError`` is the only answer that proves the process is gone.
    ``PermissionError`` means the process exists but belongs to another user.
    Any other error, including an out-of-range pid that cannot name a live
    process, is treated as alive, because guessing dead would remove a
    concurrent run's temporary or a hand-made file.
    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError):
        return True
    return True


def _temporary_is_stale(temporary: Path, match: re.Match[str]) -> bool:
    """Whether a temporary with the exact staged shape cannot belong to a live run."""
    if SIGNAL_ZERO_PROBE:
        pid = int(match.group(1))
        if pid == os.getpid():
            return False
        return not _process_is_alive(pid)
    try:
        age = time.time() - temporary.stat().st_mtime
    except OSError:
        # An unreadable age cannot be proven stale, so leave the file alone.
        return False
    return age > STALE_TEMPORARY_GRACE_SECONDS


def _sweep_stale_temporaries(target: Path, real: Path) -> bool:
    """Remove this tool's own temporaries for ``target`` whose run is gone.

    Only the resolved parent is scanned, and only names matching the exact
    staged shape ``.<page>.<ASCII digits>-<ASCII digits>.tmp`` are considered.
    A user file with any other name, and a name that only resembles the shape,
    survives. The whole name is matched against the literal page-name prefix
    plus the ``[0-9]+-[0-9]+\\.tmp`` tail, never by splitting the page name on
    dots, so a dotted page name still works. The pid parsed from the name
    decides on POSIX: ``os.kill(pid, 0)`` raising ``ProcessLookupError`` means
    dead, ``PermissionError`` or no exception means alive, and this process's
    own pid is never swept, so a concurrent run keeps its temporary. Where
    signal 0 is not a safe probe, only a ``st_mtime`` older than
    ``STALE_TEMPORARY_GRACE_SECONDS`` is stale, so a live run's seconds-old
    temporary survives. A removal failure goes through the same write error
    path as staging, and the caller exits 2 before replacing anything.

    The narrowed shape still has limits. A user file whose whole name matches
    ``.<page>.<ASCII digits>-<ASCII digits>.tmp`` is swept once the rule calls
    it stale, while a name of any other shape survives. A reused pid can retain
    a dead run's temporary until that pid dies, and a pid outside the platform's
    range is treated as alive. A leftover whose pid this run reuses is kept by
    the own-pid rule, so the next staging create on that serial fails with
    EEXIST and exits 2 for a manual cleanup. On the age rule a temporary is
    reclaimed only once its ``st_mtime`` is older than the grace period, so a
    killed run's fresh temporary waits, and a live run's temporary older than
    the grace period is swept while that run still holds it. A killed
    ``_restore_bytes`` leaves the same deterministic name as staging, so a later
    run's sweep reclaims it once that writer is gone on POSIX, or after the
    grace period on the age rule. The sweep runs once per page in
    ``COUNT_PAGES``, so a temporary for a page this revision no longer writes is
    left alone until the page returns and the rule then calls that name stale.
    On the signal-0 path a temporary whose recorded pid is still live survives,
    while the age rule never consults the pid, so an old one can still be
    swept. A resolved page parent must be readable: a directory listing failure
    exits 2 before any staging or replace.
    """
    pattern = _temporary_pattern(real)
    try:
        candidates = [
            (child, match)
            for child in real.parent.iterdir()
            if (match := pattern.fullmatch(child.name)) is not None
        ]
    except OSError as error:
        print(f"FAIL: cannot write {target}: {error}")
        return False
    candidates.sort(key=lambda candidate: candidate[0])
    for temporary, match in candidates:
        if not _temporary_is_stale(temporary, match):
            continue
        try:
            temporary.unlink()
        except OSError as error:
            print(f"FAIL: cannot write {target}: {error}")
            return False
        print(f"removed stale temporary {temporary}")
    return True


def _restore_bytes(
    real: Path, original: bytes, serial: int, claims: dict[Path, tuple[int, int]]
) -> None:
    """Put the original bytes back through a temporary file and a rename.

    The temporary carries the same deterministic name a staged page uses, so a
    kill during the restore leaves a name with this run's pid that a later
    run's sweep reclaims. The create is exclusive: an occupied slot is an error
    rather than a file this call writes through, and this call did not create
    the occupant, so it is never removed here. The claim records this call's own
    file, so the cleanup removes the temporary only while the name, checked
    without following a symlink, still refers to it: a replace consumes it, and
    a later occupant at the same name survives.
    """
    temporary = _temporary_path(real, serial)
    # The create stays outside the try/finally. If it raises, the helper has
    # already closed and removed anything it made, so the finally must not
    # unlink a name this call does not own.
    descriptor = _create_owned_temporary(claims, temporary)
    consumed = False
    try:
        try:
            handle = os.fdopen(descriptor, "wb")
        except BaseException:
            # fdopen may already have closed the descriptor before failing;
            # suppress that second close so the original error is not masked.
            try:
                os.close(descriptor)
            except OSError:
                pass
            raise
        with handle:
            handle.write(original)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(temporary, stat.S_IMODE(real.stat().st_mode))
        os.replace(temporary, real)
        consumed = True
        claims.pop(temporary, None)
        _fsync_directory(real.parent)
    finally:
        if not consumed:
            _remove_owned_temporary(claims, temporary)


def refresh(root: Path, counts: Counts, record: Record) -> int:
    """Rewrite every count page only after all of them are staged.

    Stale temporaries from an earlier run whose process is gone are swept from
    each resolved page parent first. Each rendered page is registered under a
    deterministic temporary name before its exclusive create, so a kill between
    the create and the cleanup leaves only a name the next run's sweep knows how
    to remove. The cleanup unlinks a temporary only while the name, checked
    without following a symlink, still names the file this run created, and it
    retries a transient failure once: a replace consumes its temporary, a later
    restore that finds an occupant at the same name leaves that occupant alone,
    and a restore's own temporary is removed only by its own identity.
    The targets are replaced only once every temporary write has succeeded. A
    failure before that point removes the temporary files and leaves every
    target byte-identical. If a replace fails partway through, the pages already
    replaced are restored from bytes kept before the first replace. That
    rollback is best effort: a fault that stops a rename can also stop the write
    that would undo it, so each restore is attempted on its own and the original
    failure is still reported.
    """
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
    try:
        text = read_page(root)
        updated_pages: list[tuple[Path, str]] = []
        for relative in COUNT_PAGES:
            if relative == DOC:
                page_text = replace_block(text, render_block(counts, record))
            else:
                page_text = _read_optional(root, relative)
                if page_text is None:
                    raise CountError(
                        f"{relative}: missing; it must carry a {FULL_SET_BEGIN} ... "
                        f"{FULL_SET_END} block"
                    )
                if extract_marked(
                    page_text, relative, FULL_SET_BEGIN, FULL_SET_END
                ) is None:
                    raise CountError(
                        f"{relative}: no {FULL_SET_BEGIN} ... {FULL_SET_END} block to "
                        f"replace; add one or restore it"
                    )
                page_text = replace_marked(
                    page_text,
                    render_full_set_block(counts),
                    relative,
                    FULL_SET_BEGIN,
                    FULL_SET_END,
                )
            updated_pages.append((relative, page_text))
    except CountError as error:
        print(f"FAIL: {error}")
        return 2
    problems = [
        problem
        for relative, page_text in updated_pages
        for problem in scan_unmarked_statement(relative, page_text, counts)
    ]
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        print(CHECK_FAILURE)
        return 1
    # The display path is the page as the user names it; the real path is what
    # gets replaced. Resolving first keeps a symlinked page a symlink: the old
    # `write_text` followed the link, while `os.replace` on the link would swap
    # it for a regular file.
    staged: list[tuple[Path, Path, Path]] = []
    claims: dict[Path, tuple[int, int]] = {}
    try:
        resolved: list[tuple[Path, Path]] = []
        for relative, _ in updated_pages:
            target = root / relative
            try:
                real = target.resolve()
                exists = real.exists()
            except (OSError, RuntimeError) as error:
                print(f"FAIL: cannot write {target}: {error}")
                return 2
            if not exists:
                print(f"FAIL: cannot write {target}: target disappeared")
                return 2
            resolved.append((target, real))
        for target, real in resolved:
            if not _sweep_stale_temporaries(target, real):
                return 2
        for index, (relative, page_text) in enumerate(updated_pages):
            target, real = resolved[index]
            temporary = _temporary_path(real, index)
            # Register the deterministic path before creating it, so a kill
            # after the create but before the finally can only leave a name the
            # next run's sweep knows how to remove.
            _register_staged(staged, target, real, temporary)
            try:
                descriptor = _create_owned_temporary(claims, temporary)
            except OSError as error:
                # The exclusive create or the claim failed after cleaning up
                # after itself. Drop the registration so the cleanup cannot
                # unlink anything this run does not own.
                staged.pop()
                print(f"FAIL: cannot write {target}: {error}")
                return 2
            try:
                try:
                    handle = os.fdopen(
                        descriptor, "w", encoding="utf-8", newline="\n"
                    )
                except BaseException:
                    # fdopen may already have closed the descriptor before
                    # failing; suppress that second close so the original
                    # error is not masked.
                    try:
                        os.close(descriptor)
                    except OSError:
                        pass
                    raise
                with handle:
                    handle.write(page_text)
                    handle.flush()
                    os.fsync(handle.fileno())
                if os.name != "nt":
                    os.chmod(temporary, stat.S_IMODE(real.stat().st_mode))
            except OSError as error:
                print(f"FAIL: cannot write {target}: {error}")
                return 2
        # Keep what each target held before the first replace, so a replace
        # that fails later can undo the pages already swapped in.
        originals: list[bytes] = []
        for target, real, _ in staged:
            try:
                originals.append(real.read_bytes())
            except OSError as error:
                print(f"FAIL: cannot read {target}: {error}")
                return 2
        replaced: list[tuple[int, Path, bytes]] = []
        for index, (target, real, temporary) in enumerate(staged):
            try:
                os.replace(temporary, real)
            except OSError as error:
                print(f"FAIL: cannot replace {real}: {error}")
                restored = 0
                # Each restored page reuses the slot its own staging create
                # proved free: this run created that exact name exclusively for
                # this page, and this page's replace consumed it, so the
                # rollback can take the name again without a race.
                for done_index, done_real, original in reversed(replaced):
                    try:
                        _restore_bytes(
                            done_real, original, done_index, claims
                        )
                    except OSError as restore_error:
                        print(f"FAIL: cannot restore {done_real}: {restore_error}")
                    else:
                        restored += 1
                print(f"restored {restored} replaced page(s)")
                return 2
            # The replace moved this run's file to the target, so the path is
            # free and this run owns nothing there. A restore that recreates
            # the name claims it again with its own identity.
            claims.pop(temporary, None)
            replaced.append((index, real, originals[index]))
            # A rename is durable only once the parent directory is fsynced.
            _fsync_directory(real.parent)
            print(
                f"wrote {target}: {counts.collected:,} collected, "
                f"{counts.selected:,} selected, {counts.deselected:,} deselected, "
                f"{counts.full_set:,} full-set nodes, {counts.guarded:,} rows behind the guard"
            )
        return 0
    finally:
        for _, _, temporary in staged:
            _remove_owned_temporary(claims, temporary)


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
    try:
        text = read_page(root)
        record = None
        report = None
        if arguments.record is not None:
            report = arguments.record.resolve()
            _refuse_unusable_tree(root, report, arguments.record)
            record = record_from_junit(report)
        else:
            try:
                record = parse_record(extract_block(text))
            except CountError as error:
                print(f"FAIL: {error}")
                print("record a run first: --record <pytest-junit-xml>")
                return 2
        counts = collect_counts(root)
        if report is not None:
            _refuse_report_against_tree(record, report, counts.selected)
        return refresh(root, counts, record)
    except CountError as error:
        print(f"FAIL: {error}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
