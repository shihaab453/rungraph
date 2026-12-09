"""Public docs must keep up with the shipped schemas, flags and migrate targets."""

from __future__ import annotations

import errno
import hashlib
import importlib.util
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from runevidence.migrate import TARGET_VERSIONS

REPO = Path(__file__).resolve().parents[1]
README = (REPO / "README.md").read_text(encoding="utf-8")
GUIDE = (REPO / "docs" / "tensorboard-guide.md").read_text(encoding="utf-8")

# Accepted stale citations, as `doc|path|token|line` keys. An entry is an
# exception, not a fix: adding one needs a reason and a recorded panel approval.
DOC_CITATION_BASELINE = REPO / "tests" / "data" / "doc-citation-baseline.json"

# How a design page names the commit its `path:line` claims are true in.
DOC_BASE_PATTERNS = (
    r"written against `main` at\s+`([0-9a-f]{7,40})`",
    r"based on (?:the )?source(?: review)? of `main` at\s+`([0-9a-f]{7,40})`",
    r"(?i)base `main` at\s+`([0-9a-f]{7,40})`",
    r"(?i)base `main` `([0-9a-f]{7,40})`",
    r"declared `([0-9a-f]{7,40})` base",
    r"`main` at\s+`([0-9a-f]{7,40})`",
)

# `token` at `path:line`: the token is expected on that line of the base blob.
DOC_CITATION = re.compile(
    r"`([^`]+)`\s+at\s+`([\w./-]+\.(?:py|yml|yaml|json|md)):(\d+)`"
)

# A workflow or config key with a non-negative integer value, such as
# `timeout-minutes: 12`. This shape is a checkable code token even though it
# contains a space: an exact base line holds the key and the number. Quoted keys,
# slash keys, units, negatives, decimals and trailing comments stay filtered.
CONFIG_VALUE = re.compile(r"[\w.-]+:[ \t]*\d+")

PAGES = {
    "0.5": "schema-0.5-tensorboard.md",
    "0.6": "schema-0.6-tensorboard-strings.md",
    "0.7": "schema-0.7-tensorboard-histograms.md",
    "0.8": "schema-0.8-tensorboard-media.md",
    "0.9": "schema-0.9-tensorboard-tensors.md",
    "0.10": "schema-0.10-tf2-media.md",
    "0.11": "schema-0.11-tf2-histograms.md",
}


def test_every_released_schema_has_a_page_named_in_the_readme():
    for version, page in PAGES.items():
        assert (REPO / "docs" / page).exists(), f"missing page for schema {version}"
        assert page in README, f"{page} is not linked from README.md"
        assert page in GUIDE, f"{page} is not linked from the guide"
        assert f"Schema {version}" in README, f"schema {version} is not described in README.md"


def test_guide_names_every_init_include_flag():
    for flag in (
        "--include-strings",
        "--include-histograms",
        "--include-images",
        "--include-audio",
        "--include-tensors",
        "--include-tf2-media",
        "--include-tf2-histograms",
    ):
        assert flag in GUIDE, f"{flag} is missing from the TensorBoard guide"
        assert flag in README, f"{flag} is missing from README.md"


def test_readme_names_every_migrate_target():
    listed = "0.2\\|0.3\\|0.4\\|0.5\\|0.6\\|0.7\\|0.8\\|0.9\\|0.10\\|0.11"
    assert f"--to {listed}" in README, "the README migrate row is missing a target"
    assert TARGET_VERSIONS[-1] == "0.11"


def test_guide_locator_kinds_match_the_models():
    from runevidence.models import (
        TensorboardAudioLocator,
        TensorboardHistogramLocator,
        TensorboardImageLocator,
        TensorboardLocator,
        TensorboardStringLocator,
        TensorboardTensorLocator,
    )

    for model in (
        TensorboardLocator,
        TensorboardStringLocator,
        TensorboardHistogramLocator,
        TensorboardImageLocator,
        TensorboardAudioLocator,
        TensorboardTensorLocator,
    ):
        annotation = model.model_fields["kind"].annotation
        kind = annotation.__args__[0]
        assert kind in GUIDE, f"locator kind {kind} is missing from the guide"


def test_guide_lists_every_include_flag_in_the_table():
    table_rows = [line for line in GUIDE.splitlines() if line.startswith("| `")]
    for flag in (
        "--include-strings",
        "--include-histograms",
        "--include-images",
        "--include-audio",
        "--include-tensors",
        "--include-tf2-media",
        "--include-tf2-histograms",
    ):
        assert any(flag in row for row in table_rows), f"{flag} has no guide table row"

def test_workspace_guide_names_every_shipped_route():
    guide = (REPO / "docs" / "rungraph-workspace.md").read_text(encoding="utf-8")
    for route in (
        "discover",
        "init",
        "validate",
        "graph",
        "report",
        "impact",
        "compare",
        "matrix",
        "leaderboard",
        "patch",
        "member",
        "claim",
        "relationship",
    ):
        assert f"rungraph {route}" in guide, f"rungraph {route} is missing from the workspace guide"
    assert "--baseline" in guide
    assert "rungraph-workspace.md" in README, "the README does not link the workspace guide"


def test_workspace_guide_impact_example_uses_generated_member_ids():
    guide = (REPO / "docs" / "rungraph-workspace.md").read_text(encoding="utf-8")

    assert "artifact:prov-" in guide
    assert "artifact:exp-a#test-data" not in guide
    assert "artifact:prov-" in README
    assert "artifact:exp-a#test-data" not in README


def test_readme_names_every_public_cli_route():
    import argparse

    from runevidence.cli import build_parser

    parser = build_parser()
    sub = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
    for route in sub.choices:
        assert f"runevidence {route}" in README, f"runevidence {route} is missing from the README"


def test_guide_names_the_adapter_tags_route():
    assert "runevidence adapter-tags" in GUIDE, "the guide does not name adapter-tags"


def test_readme_names_every_workspace_route():
    import argparse

    from runevidence.rungraph_cli import build_parser

    parser = build_parser()
    sub = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
    for route in sub.choices:
        assert f"rungraph {route}" in README, f"rungraph {route} is missing from the README"


def test_fingerprint_formats_page_is_linked_and_documents_both_routes():
    page = REPO / "docs" / "fingerprint-formats.md"
    assert page.exists(), "the fingerprint formats page is missing"
    assert "docs/fingerprint-formats.md" in README, (
        "docs/fingerprint-formats.md is not linked from README.md"
    )
    text = page.read_text(encoding="utf-8")
    for needle in (
        "runevidence fingerprint",
        "runevidence fingerprint-compare",
        "--expect",
        "--explain",
        "--show-notes",
        "--json",
    ):
        assert needle in text, f"the fingerprint formats page does not name {needle}"


def test_every_public_route_flag_is_named_in_the_reference():
    import argparse

    from runevidence.cli import build_parser
    from runevidence.rungraph_cli import build_parser as build_workspace_parser

    workspace_guide = (REPO / "docs" / "rungraph-workspace.md").read_text(encoding="utf-8")
    for parser, document, prefix in (
        (build_parser(), README, "runevidence"),
        (build_workspace_parser(), workspace_guide, "rungraph"),
    ):
        sub = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
        for route, command in sub.choices.items():
            for action in command._actions:
                for option in action.option_strings:
                    if option in ("-h", "--help"):
                        continue
                    assert option in document, f"{prefix} {route}: {option} is not documented"


def test_qualification_and_completion_documents_stay_distinct():
    qualification = (REPO / "docs" / "qualification.md").read_text(encoding="utf-8")
    completion = (REPO / "docs" / "product-completion.md").read_text(encoding="utf-8")
    assert qualification.startswith("# RunGraph qualification record")
    assert completion.startswith("# RunGraph product completion contract")
    assert "## Capability status" in qualification
    assert "## 2. Capability matrix" in completion
    assert qualification != completion


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    # GIT_NO_LAZY_FETCH keeps a partial clone from fetching a missing blob.
    return subprocess.run(
        ("git", *args),
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
    )


def _declared_base(text: str) -> str | None:
    for pattern in DOC_BASE_PATTERNS:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None


def _base_is_present(base: str) -> bool:
    return _git("cat-file", "-e", f"{base}^{{commit}}").returncode == 0


def _is_checkable_token(token: str) -> bool:
    """True when a token can name code expected on one exact line of the base."""
    if CONFIG_VALUE.fullmatch(token):
        return True
    return " " not in token and any(char in token for char in "(_.")


def _token_present(line: str, token: str) -> bool:
    """True when the line holds the token as a whole, not as a prefix of a longer one.

    A config value needs boundaries on both sides so `timeout-minutes: 1` does
    not match `timeout-minutes: 12`, `minutes: 12` does not match
    `timeout-minutes: 12`, and `timeout-minutes: 12` does not match
    `timeout-minutes: 12.5` or `timeout-minutes: 12-13`. Other tokens keep the
    historical substring rule.
    """
    if not CONFIG_VALUE.fullmatch(token):
        return token in line
    pattern = re.compile(r"(?<![\w.-])" + re.escape(token) + r"(?![\w.-])")
    return pattern.search(line) is not None


def _citation_result(
    source: list[str], token: str, lineno: int, *, real: str, base: str
) -> tuple[bool, str | None]:
    """Resolve one checkable `token` at `path:line` citation against the base blob.

    Returns `(compared, problem)`. `compared` is True when the base gave the
    citation a line to judge. `problem` is None for a correct citation and a
    message for a stale one. A line outside the base file is never a pass: a line
    past the end usually came from a newer, longer revision, and line 0 would
    otherwise read the last line through negative indexing. A token that is absent
    from the base at every line is also a problem, because the citation claims it
    is there; `compared` is False for that case because there was no line to judge.
    """
    if 1 <= lineno <= len(source) and _token_present(source[lineno - 1], token):
        return True, None
    located = [
        number + 1 for number, line in enumerate(source) if _token_present(line, token)
    ]
    if not located:
        return False, (
            f"{token!r} cited at {real}:{lineno}, but base {base[:7]} does not "
            f"contain it"
        )
    if not 1 <= lineno <= len(source):
        return True, (
            f"{token!r} cited at {real}:{lineno}, but base {base[:7]} has "
            f"{len(source)} lines and the token at {located[:3]}"
        )
    return True, (
        f"{token!r} cited at {real}:{lineno}, but base {base[:7]} has it at "
        f"{located[:3]}"
    )


class _BaseTree:
    """Read blobs from one declared base commit, resolving bare file names."""

    def __init__(self, base: str) -> None:
        self.base = base
        self._listing: list[str] | None = None
        self._blobs: dict[str, list[str] | None] = {}

    def blob(self, path: str) -> list[str] | None:
        if path not in self._blobs:
            shown = _git("show", f"{self.base}:{path}")
            self._blobs[path] = shown.stdout.splitlines() if shown.returncode == 0 else None
        return self._blobs[path]

    def resolve(self, path: str) -> str | None:
        if self.blob(path) is not None:
            return path
        if self.blob(f"src/runevidence/{path}") is not None:
            return f"src/runevidence/{path}"
        if self._listing is None:
            self._listing = _git("ls-tree", "-r", "--name-only", self.base).stdout.splitlines()
        matches = [entry for entry in self._listing if entry.endswith("/" + path)]
        return matches[0] if len(matches) == 1 else None


def test_doc_citations_resolve_at_declared_base():
    """A `token` at `path:line` must name a token on that line of the declared base.

    A token that exists on another line of the base is a stale citation: the
    prose was written against a different revision. A cited line outside the base
    file, including line 0, is stale for the same reason and is never a pass. A
    token that is absent from the base, or a path that is not in it, is also a
    problem: the citation claims the token is there. Citations whose shape is not
    a code token (command names, assignments, bare words) are counted as filtered,
    not checked, and the run prints how many it dropped. A config value keeps its
    space and is still checked: the base line must hold that key and number.

    Accepted exceptions live in tests/data/doc-citation-baseline.json; each added
    entry needs a reason and a recorded panel approval. The test counts every
    checkable citation it sees and skips only when it saw none, so a resolved
    document cannot pass without its citations being examined.
    """
    baseline: set[str] = set()
    if DOC_CITATION_BASELINE.exists():
        for entry in json.loads(DOC_CITATION_BASELINE.read_text(encoding="utf-8")):
            baseline.add(entry if isinstance(entry, str) else entry["key"])

    resolved = 0
    seen = 0
    compared = 0
    filtered = 0
    excepted = 0
    skipped: list[str] = []
    problems: list[str] = []
    for doc in sorted((REPO / "docs").glob("*.md")):
        text = doc.read_text(encoding="utf-8")
        base = _declared_base(text)
        if base is None:
            continue
        if not _base_is_present(base):
            skipped.append(f"{doc.name} (base {base[:7]})")
            continue
        resolved += 1
        tree = _BaseTree(base)
        for match in DOC_CITATION.finditer(text):
            token, path, lineno = match.group(1), match.group(2), int(match.group(3))
            if not _is_checkable_token(token):
                # Command names (`db-export`), assignments
                # (`PEAK_BUDGET_MB = 300.0`) and bare words (`try`, `discover`)
                # are not code tokens at an exact line. A config value
                # (`timeout-minutes: 12`) is, even with its space, because the
                # base line must hold that key and number. Keep the filter
                # explicit so a new shape is a decision, and count what it drops
                # so the run cannot look fully covered.
                filtered += 1
                continue
            seen += 1
            docline = text[: match.start()].count("\n") + 1
            real = tree.resolve(path)
            if real is None:
                key = f"{doc.relative_to(REPO)}|{path}|{token}|{lineno}"
                if key in baseline:
                    excepted += 1
                    continue
                problems.append(
                    f"{doc.relative_to(REPO)}:{docline}: {token!r} cited at "
                    f"{path}:{lineno}, but that path is not in base {base[:7]}"
                )
                continue
            source = tree.blob(real)
            if source is None:
                # resolve() listed the path but the blob is unreadable, which only
                # happens in a partial clone.
                key = f"{doc.relative_to(REPO)}|{real}|{token}|{lineno}"
                if key in baseline:
                    excepted += 1
                    continue
                problems.append(
                    f"{doc.relative_to(REPO)}:{docline}: {token!r} cited at "
                    f"{real}:{lineno}, but its blob is unreadable at base {base[:7]}"
                )
                continue
            judged, problem = _citation_result(
                source, token, lineno, real=real, base=base
            )
            if judged:
                compared += 1
            if problem is not None:
                key = f"{doc.relative_to(REPO)}|{real}|{token}|{lineno}"
                if key in baseline:
                    excepted += 1
                else:
                    problems.append(f"{doc.relative_to(REPO)}:{docline}: {problem}")

    print(
        f"doc citations: {seen} seen, {compared} compared, {filtered} filtered "
        f"(non-code shapes), {excepted} excepted, {resolved} document(s) with base "
        f"present, {len(skipped)} skipped (base absent)"
    )
    for name in skipped:
        print(f"  skipped: {name}")
    if not resolved:
        pytest.skip(
            "no declared base commit in docs/*.md is present in this checkout; "
            "fetch a base or run in a full clone"
        )
    if not seen:
        pytest.skip(
            f"no checkable token at path:line citation in the covered documents; "
            f"{filtered} non-code shape(s) were not checked"
        )
    assert not problems, (
        "citations that do not resolve at the declared base; cite the line in the "
        "declared base, or the symbol name:\n" + "\n".join(problems)
    )


@pytest.mark.parametrize(
    ("token", "lineno", "compared", "problem"),
    [
        ("target()", 2, True, None),
        ("target()", 1, True, "has it at [2]"),
        ("target()", 0, True, "has 3 lines"),
        ("target()", -1, True, "has 3 lines"),
        ("target()", 4, True, "has 3 lines"),
        ("target()", 99_999, True, "has 3 lines"),
        ("absent()", 2, False, "does not contain it"),
        ("absent()", 0, False, "does not contain it"),
    ],
)
def test_citation_line_must_be_inside_the_base(
    token: str, lineno: int, compared: bool, problem: str | None
) -> None:
    """A line outside the base file is stale, and an absent token is a problem.

    A line past the end is what a citation copied from a newer, longer revision
    looks like against an older base; line 0 would otherwise index the last line
    of the file through Python's negative indexing. A token that is nowhere in the
    base is a broken citation, not a silent skip.
    """
    source = ["alpha", "target()", "gamma"]
    got_compared, got_problem = _citation_result(
        source, token, lineno, real="src/x.py", base="11432aa"
    )
    assert got_compared is compared
    if problem is None:
        assert got_problem is None
    else:
        assert got_problem is not None
        assert problem in got_problem

    # A config value is checkable only as a whole key and number on the line.
    assert _is_checkable_token("timeout-minutes: 12")
    assert _is_checkable_token("timeout-minutes:12")
    # The gap after the key may be spaces or tabs.
    assert _is_checkable_token("timeout-minutes:\t12")
    assert not _is_checkable_token("timeout-minutes:\n12")
    assert not _is_checkable_token("db-export")
    assert not _is_checkable_token("PEAK_BUDGET_MB = 300.0")
    assert not _is_checkable_token("try")

    config_line = ["    timeout-minutes: 12"]
    assert _citation_result(
        config_line, "timeout-minutes: 12", 1, real="x", base="b"
    ) == (True, None)
    assert (
        _citation_result(
            config_line, "timeout-minutes: 1", 1, real="x", base="b"
        )[0]
        is False
    )
    assert (
        _citation_result(config_line, "minutes: 12", 1, real="x", base="b")[0]
        is False
    )
    # A dot before the key means a longer dotted key holds this number.
    assert (
        _citation_result(
            ["x.timeout-minutes: 12"], "timeout-minutes: 12", 1, real="x", base="b"
        )[0]
        is False
    )
    for tail in ("12.5", "12-13"):
        assert (
            _citation_result(
                [f"timeout-minutes: {tail}"],
                "timeout-minutes: 12",
                1,
                real="x",
                base="b",
            )[0]
            is False
        )


# --- generated full-suite counts ------------------------------------------

REFRESH_COUNTS = REPO / "scripts" / "refresh_counts.py"
COUNTS_FAILURE = (
    "docs/qualification.md counts do not match the tree; "
    "run python scripts/refresh_counts.py"
)


REFERENCE_MODULES = (
    "fcntl",
    "jsonschema",
    "runevidence_tensorboard",
    "runevidence_sacred",
    "runevidence_lightning",
)


def _nested_env() -> dict[str, str]:
    """Environment for a child pytest, without inherited addopts."""
    env = {key: value for key, value in os.environ.items() if key != "PYTEST_ADDOPTS"}
    env["GIT_NO_LAZY_FETCH"] = "1"
    return env


def _reference_collection_problem() -> str | None:
    """Why this platform cannot reproduce the POSIX reference collection, if so.

    The block is the collection of a POSIX checkout with every adapter extra.
    Windows and macOS collect fewer nodes because several modules skip at
    import, and a checkout without an extra does the same, so the guard would
    report a drift that is really a platform or install difference.
    """
    if os.name != "posix":
        return (
            "the counts block is the POSIX collection with fcntl; "
            "this platform skips fcntl-only modules"
        )
    for name in REFERENCE_MODULES:
        if importlib.util.find_spec(name) is None:
            return (
                f"the counts block assumes every adapter extra; {name} is not "
                f"installed in this checkout"
            )
    return None


def test_qualification_counts_match_collection():
    """docs/qualification.md must carry the counts the tree actually collects.

    The script is the single owner: it collects the suite, derives the
    deselected and selected totals and the ten-family breakdown, and compares
    the page. The recorded-run line is checked through its own invariant,
    passed + skipped == selected, so a stale record fails here instead of on a
    later docs refresh. The reference collection is POSIX with every adapter,
    so the check skips where that cannot be reproduced; the required Ubuntu
    jobs still enforce it.
    """
    problem = _reference_collection_problem()
    if problem is not None:
        pytest.skip(problem)
    completed = subprocess.run(
        [sys.executable, str(REFRESH_COUNTS), "--check"],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_nested_env(),
    )
    assert completed.returncode == 0, (
        f"{COUNTS_FAILURE}\n--- stdout ---\n{completed.stdout}\n"
        f"--- stderr ---\n{completed.stderr}"
    )


def _run_refresh(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REFRESH_COUNTS), "--root", str(root), *arguments],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_nested_env(),
    )


_FIXTURE_TESTS = """\
import pytest


def test_one_plain():
    assert True


@pytest.mark.scale
def test_one_scale():
    assert True
"""

_FIXTURE_PAGE = """\
# Fixture qualification record

The generated block follows.

<!-- counts:begin -->
<!-- counts:end -->
"""

_FIXTURE_FULL_SET_PAGE = """\
# Fixture full-set record

<!-- counts:full-set:begin -->
<!-- counts:full-set:end -->
"""


def _write_fixture_tree(root: Path) -> None:
    (root / "tests").mkdir()
    (root / "docs").mkdir()
    (root / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\nmarkers = ["scale: fixture measurement"]\n',
        encoding="utf-8",
    )
    (root / "tests" / "test_scale_memory.py").write_text(_FIXTURE_TESTS, encoding="utf-8")
    (root / "docs" / "qualification.md").write_text(_FIXTURE_PAGE, encoding="utf-8")
    for name in ("scale-measurement.md", "full-set-decomposition-rfc.md"):
        (root / "docs" / name).write_text(_FIXTURE_FULL_SET_PAGE, encoding="utf-8")


_SPLIT_PARENT_FIRST = Path("docs") / "qualification.md"
_SPLIT_PARENT_DOCS_SIBLING = Path("docs") / "parallel-set.md"
_SPLIT_PARENT_EXTRA_PAGE = Path("extra") / "full-set-decomposition-rfc.md"


def _write_split_parent_fixture(
    root: Path, *, with_docs_sibling: bool = False
) -> tuple[Path, ...]:
    """Extend the fixture so the page order is not the shared-parent count.

    The first page stays under ``docs/``. The full-set page moves to a sibling
    ``extra/`` directory. On POSIX the scale page is a ``notes/`` symlink whose
    resolved parent is ``extra/``; the refresh resolves that link and replaces
    the real file, leaving the link in place. The resolved directory set is
    therefore ``{docs, extra}``, while the lexical parents of those pages are
    ``{docs, notes, extra}``. The returned order is installed as ``COUNT_PAGES``
    for one test only, so the earlier pages of the last page resolve to
    ``docs/`` and, through the link, ``extra/``; the earlier-share count is 0
    for the middle page and 1 for the last, not the page index or a constant.

    ``with_docs_sibling`` adds one more ``docs/`` page, placed before the
    ``extra/`` page, for the durability mutation test only. The first page with
    a non-zero earlier share is then that page rather than the last one: the
    zero expectation mutation fails there, while the lexical earlier side still
    agrees there and departs only on the last page, because the symlinked
    earlier page's lexical ``notes/`` parent is not ``extra/``. Every other
    caller keeps the three-page order, so the kill and refresh semantics do not
    move.
    """
    _write_fixture_tree(root)
    notes = root / "notes"
    notes.mkdir()
    extra = root / "extra"
    extra.mkdir()
    (extra / "scale-measurement.md").write_text(
        _FIXTURE_FULL_SET_PAGE, encoding="utf-8"
    )
    (root / "docs" / "scale-measurement.md").unlink()
    (root / "docs" / "full-set-decomposition-rfc.md").unlink()
    (root / _SPLIT_PARENT_EXTRA_PAGE).write_text(
        _FIXTURE_FULL_SET_PAGE, encoding="utf-8"
    )
    scale_page = notes / "scale-measurement.md"
    if os.name == "nt":
        scale_page.write_text(_FIXTURE_FULL_SET_PAGE, encoding="utf-8")
    else:
        scale_page.symlink_to(Path("..") / "extra" / "scale-measurement.md")
    pages: list[Path] = [
        _SPLIT_PARENT_FIRST,
        Path("notes") / "scale-measurement.md",
    ]
    if with_docs_sibling:
        (root / _SPLIT_PARENT_DOCS_SIBLING).write_text(
            _FIXTURE_FULL_SET_PAGE, encoding="utf-8"
        )
        pages.append(_SPLIT_PARENT_DOCS_SIBLING)
    pages.append(_SPLIT_PARENT_EXTRA_PAGE)
    return tuple(pages)


def test_refresh_counts_generates_and_detects_drift_on_a_fixture_tree(tmp_path):
    """The generator is tested on a two-test tree, without the real collection.

    The fixture run produces a real JUnit report, so the recorded line is
    derived rather than typed. Adding one selected test then moves the tree
    count and the recorded sum apart, which must fail with the documented
    message.
    """
    _write_fixture_tree(tmp_path)
    report = tmp_path / "report.xml"
    ran = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-m",
            "not scale",
            "-p",
            "no:cacheprovider",
            f"--junitxml={report}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=_nested_env(),
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr

    recorded = _run_refresh(tmp_path, "--record", str(report))
    assert recorded.returncode == 0, recorded.stdout + recorded.stderr
    page = (tmp_path / "docs" / "qualification.md").read_text(encoding="utf-8")
    assert "2 collected and 1 selected" in page
    assert "1 passed, 0 skipped" in page

    clean = _run_refresh(tmp_path, "--check")
    assert clean.returncode == 0, clean.stdout + clean.stderr

    sibling = tmp_path / "docs" / "scale-measurement.md"
    sibling_text = sibling.read_text(encoding="utf-8")
    sibling.write_text(
        sibling_text.replace("<!-- counts:full-set:begin -->", "").replace(
            "<!-- counts:full-set:end -->", ""
        ),
        encoding="utf-8",
    )
    missing_block = _run_refresh(tmp_path, "--check")
    assert missing_block.returncode != 0
    assert "no <!-- counts:full-set:begin -->" in missing_block.stdout

    sibling.write_text(sibling_text + "\nThe 9 full-set nodes are hand typed.\n", encoding="utf-8")
    hand_typed = _run_refresh(tmp_path, "--check")
    assert hand_typed.returncode != 0
    assert "outside a generated block" in hand_typed.stdout
    sibling.write_text(sibling_text, encoding="utf-8")

    with (tmp_path / "tests" / "test_scale_memory.py").open("a", encoding="utf-8") as handle:
        handle.write("\n\ndef test_two_plain():\n    assert True\n")

    drifted = _run_refresh(tmp_path, "--check")
    assert drifted.returncode != 0
    assert COUNTS_FAILURE in drifted.stdout


def test_refresh_counts_derives_the_ten_families_from_node_ids():
    """Family counts come from node ids, and an unknown file is a refusal."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("refresh_counts_under_test", REFRESH_COUNTS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    node_ids = [
        "tests/test_scale_memory.py::test_v1_check",
        "tests/test_scale_memory.py::test_reset_proof",
        "tests/test_scale_memory.py::test_discover_boundary_json",
        "tests/test_scale_memory.py::test_declared_row_a[2000]",
        "tests/test_scale_memory.py::test_declared_db[db-check-small]",
        "tests/test_scale_memory.py::test_row_route_stats[heavy-1000]",
        "tests/test_scale_memory.py::test_full_set_route_rows[validate-heavy-250]",
        "tests/test_single_pass_detail.py::test_a",
        "tests/test_write_side_cap.py::test_b",
        "tests/test_full_set_base_arm.py::test_c",
        "tests/test_pre_cap_read.py::test_d",
    ]
    assert dict(module.count_families(node_ids)) == {
        "earlier scale": 2,
        "discover preflight": 1,
        "declared-load": 1,
        "declared-db": 1,
        "row-route": 1,
        "full-set": 1,
        "single-pass": 1,
        "write-side cap": 1,
        "full-set base arm": 1,
        "pre-cap read": 1,
    }
    with pytest.raises(module.CountError):
        module.family_of("tests/test_unknown_scale.py::test_x")


# --- atomic count-page writes ---------------------------------------------


def _load_refresh_module():
    """Import scripts/refresh_counts.py from this checkout, without the CLI."""
    spec = importlib.util.spec_from_file_location(
        "refresh_counts_atomic_under_test", REFRESH_COUNTS
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _fixture_counts(module):
    """Two collected nodes, one selected, with a complete family row."""
    return module.Counts(
        collected=2,
        selected=1,
        deselected=1,
        families=tuple(
            (family, 1 if family == "earlier scale" else 0)
            for family in module.FAMILY_ORDER
        ),
        full_set=0,
        guarded=0,
    )


def _fixture_record(module):
    return module.Record(passed=1, skipped=0, subtests=0)


def _page_snapshot(root: Path, module) -> dict[Path, bytes]:
    return {
        relative: (root / relative).read_bytes()
        for relative in module.COUNT_PAGES
    }


def _temporaries(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*") if path.name.endswith(".tmp"))


# A pid above the Linux, macOS and BSD pid ceilings, so a planted temporary
# named with it is stale to the signal 0 probe without a live process to find.
_DEAD_PID = 987654321


def _age_past_the_grace(temporary: Path, module) -> None:
    """Age a planted temporary for the platform that decides stale by mtime.

    The signal 0 probe ignores ``st_mtime`` and the age rule ignores the pid, so
    a plant that must stay sweepable is aged only where the probe is missing.
    Aging it there keeps each platform's reason for staleness visible.
    """
    if module.SIGNAL_ZERO_PROBE:
        return
    when = time.time() - module.STALE_TEMPORARY_GRACE_SECONDS - 60
    os.utime(temporary, (when, when))


class _OsProxy:
    """The real os module with a few names replaced for one refresh call."""

    def __init__(self, **overrides):
        self._overrides = overrides

    def __getattr__(self, name):
        try:
            return self._overrides[name]
        except KeyError:
            return getattr(os, name)


class _WriteFails:
    """A text handle whose first write fails, as a full disk would."""

    def __init__(self, handle):
        self._handle = handle

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return self._handle.__exit__(*exc_info)

    def write(self, text):
        raise OSError("injected staging write failure")


class _RecordWriting:
    """A staging handle that records each write in a shared event log."""

    def __init__(self, handle, record):
        self._handle = handle
        self._record = record

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return self._handle.__exit__(*exc_info)

    def write(self, text):
        written = self._handle.write(text)
        self._record()
        return written

    def flush(self):
        return self._handle.flush()

    def fileno(self):
        return self._handle.fileno()


@pytest.mark.skipif(os.name == "nt", reason="a symlink loop is a POSIX path")
def test_a_page_that_resolves_to_a_symlink_loop_fails_closed(tmp_path, monkeypatch, capsys):
    """A page swapped for a symlink loop after the read exits 2, not with a traceback.

    The loop is introduced after every page has been read, which is the window
    the route opening was written for: the earlier staging files must be
    removed and the pages that are still regular files must keep their bytes.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    before = _page_snapshot(tmp_path, module)
    loop_page = tmp_path / module.FULL_SET_RFC
    real_scan = module.scan_unmarked_statement
    swapped = False

    def scan_then_swap(relative, text, counts):
        nonlocal swapped
        problems = real_scan(relative, text, counts)
        if not swapped:
            loop_page.unlink()
            loop_page.symlink_to(loop_page.name)
            swapped = True
        return problems

    monkeypatch.setattr(module, "scan_unmarked_statement", scan_then_swap)

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    assert swapped
    assert result == 2
    assert f"FAIL: cannot write {loop_page}:" in printed
    assert loop_page.is_symlink()
    assert os.readlink(loop_page) == loop_page.name
    assert (tmp_path / module.DOC).read_bytes() == before[module.DOC]
    assert (tmp_path / module.SCALE_DOC).read_bytes() == before[module.SCALE_DOC]
    assert _temporaries(tmp_path) == []


def test_a_staging_write_failure_leaves_every_page_untouched(tmp_path, monkeypatch, capsys):
    """A failed temporary write exits 2 and removes the file it registered."""
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    before = _page_snapshot(tmp_path, module)
    real_fdopen = os.fdopen

    def write_fails(descriptor, *args, **kwargs):
        return _WriteFails(real_fdopen(descriptor, *args, **kwargs))

    monkeypatch.setattr(module, "os", _OsProxy(fdopen=write_fails))

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    assert result == 2
    assert f"FAIL: cannot write {tmp_path / module.DOC}:" in printed
    assert _page_snapshot(tmp_path, module) == before
    assert _temporaries(tmp_path) == []


def test_a_restore_fdopen_failure_keeps_the_replace_error(tmp_path, monkeypatch, capsys):
    """A rollback that cannot open its temporary reports the leftover and exits 2.

    The first page is replaced, the second replace fails, and the restore of the
    first page then fails in ``fdopen`` after closing the descriptor. The
    replace error and the restore error must both be reported, the temporary
    must be gone, and the failure must not become a traceback.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    real_fdopen = os.fdopen
    real_replace = os.replace
    replace_calls = []

    def replace_then_fail(source, destination):
        replace_calls.append(destination)
        if len(replace_calls) == 2:
            raise OSError("injected replace failure")
        return real_replace(source, destination)

    def fdopen_that_fails_on_restore(descriptor, *args, **kwargs):
        if args and args[0] == "wb":
            # fdopen may consume the descriptor before it fails; closing it here
            # exercises the suppression of the second close in the restore path.
            os.close(descriptor)
            raise OSError("injected restore fdopen failure")
        return real_fdopen(descriptor, *args, **kwargs)

    monkeypatch.setattr(
        module,
        "os",
        _OsProxy(
            fdopen=fdopen_that_fails_on_restore,
            replace=replace_then_fail,
        ),
    )

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    assert result == 2
    assert "FAIL: cannot replace" in printed
    assert "injected replace failure" in printed
    assert "FAIL: cannot restore" in printed
    assert "injected restore fdopen failure" in printed
    assert "restored 1 replaced page(s)" not in printed
    assert _temporaries(tmp_path) == []


def test_a_mid_loop_replace_failure_restores_the_replaced_page(tmp_path, monkeypatch, capsys):
    """A later replace failure rolls the earlier page back to its exact bytes.

    The hash of every page before the call must match the hash after it, and the
    page already swapped in must be counted in the restored line.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    before = _page_snapshot(tmp_path, module)
    before_hashes = {
        relative: hashlib.sha256(payload).hexdigest()
        for relative, payload in before.items()
    }
    real_replace = os.replace
    replace_calls = []

    def replace_then_fail(source, destination):
        replace_calls.append(destination)
        if len(replace_calls) == 2:
            raise OSError("injected replace failure")
        return real_replace(source, destination)

    monkeypatch.setattr(module, "os", _OsProxy(replace=replace_then_fail))

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    assert result == 2
    assert "FAIL: cannot replace" in printed
    assert "restored 1 replaced page(s)" in printed
    after = _page_snapshot(tmp_path, module)
    assert after == before
    assert {
        relative: hashlib.sha256(payload).hexdigest()
        for relative, payload in after.items()
    } == before_hashes
    assert _temporaries(tmp_path) == []


def test_a_restore_collision_keeps_the_occupant_and_leaves_pages_unchanged(
    tmp_path, monkeypatch, capsys
):
    """A restore that collides with an occupant reports and never unlinks it.

    The first refresh writes the current bytes, so the second refresh's first
    replace changes no page content. The second replace then fails after a file
    is planted at the first page's restore name, which is the path this run's
    staging created and that page's replace consumed. The restore's exclusive
    create must fail loudly, the cleanup must leave the planted bytes for a
    later sweep, and every page must keep its bytes.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    settled = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))
    assert settled == 0
    capsys.readouterr()
    before = _page_snapshot(tmp_path, module)
    first_page = (tmp_path / module.COUNT_PAGES[0]).resolve()
    planted = module._temporary_path(first_page, 0)
    planted_bytes = b"occupant this run does not own\n"
    real_replace = os.replace
    replace_calls = []

    def replace_then_plant(source, destination):
        replace_calls.append(destination)
        if len(replace_calls) == 2:
            planted.write_bytes(planted_bytes)
            raise OSError("injected replace failure")
        return real_replace(source, destination)

    monkeypatch.setattr(module, "os", _OsProxy(replace=replace_then_plant))

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    assert result == 2
    assert "FAIL: cannot replace" in printed
    assert "injected replace failure" in printed
    assert "FAIL: cannot restore" in printed
    assert "File exists" in printed
    assert "restored 0 replaced page(s)" in printed
    assert planted.exists(), "the cleanup must keep an occupant it did not create"
    assert planted.read_bytes() == planted_bytes
    assert _page_snapshot(tmp_path, module) == before
    assert _temporaries(tmp_path) == [planted]


@pytest.mark.skipif(
    os.name != "posix", reason="the cleanup uses a parent descriptor on POSIX"
)
def test_a_transient_cleanup_failure_is_retried_and_leaves_no_temporary(
    tmp_path, monkeypatch, capsys
):
    """A transient unlink failure is retried, so this run's restore file goes.

    The second replace fails, the restore of the first page fails at its own
    replace, and the first cleanup unlink raises a transient PermissionError.
    The retry must remove this run's restore temporary, leaving no ``.tmp``
    behind and still exiting 2.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    first_page = (tmp_path / module.COUNT_PAGES[0]).resolve()
    restore_temporary = module._temporary_path(first_page, 0)
    real_replace = os.replace
    real_unlink = os.unlink
    replace_calls = []
    unlink_calls = []

    def replace_then_fail_again(source, destination):
        replace_calls.append(destination)
        if len(replace_calls) == 2:
            raise OSError("injected replace failure")
        if len(replace_calls) == 3:
            raise OSError("injected restore replace failure")
        return real_replace(source, destination)

    def unlink_then_fail_once(name, *args, **kwargs):
        unlink_calls.append((name, kwargs.get("dir_fd")))
        if len(unlink_calls) == 1:
            raise PermissionError("transient unlink failure")
        return real_unlink(name, *args, **kwargs)

    monkeypatch.setattr(
        module,
        "os",
        _OsProxy(
            replace=replace_then_fail_again, unlink=unlink_then_fail_once
        ),
    )

    result = module.refresh(
        tmp_path, _fixture_counts(module), _fixture_record(module)
    )

    printed = capsys.readouterr().out
    assert result == 2
    assert "FAIL: cannot replace" in printed
    assert "injected replace failure" in printed
    assert "FAIL: cannot restore" in printed
    assert "injected restore replace failure" in printed
    assert "restored 0 replaced page(s)" in printed
    assert "FAIL: cannot remove" not in printed
    assert unlink_calls[0][0] == restore_temporary.name
    assert unlink_calls[0][1] is not None
    assert _temporaries(tmp_path) == []


def test_an_occupant_after_a_successful_restore_replace_survives(
    tmp_path, monkeypatch, capsys
):
    """A file created at the restored temporary's name after its replace stays.

    The second replace fails, the restore of the first page succeeds, and a new
    occupant is created at the restore temporary's name before the finally
    runs. The replace consumed this run's temporary, so the cleanup must not
    unlink the occupant, and every page must return to its earlier bytes. The
    occupant is left for a later sweep, not kept as this run's file.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    before = _page_snapshot(tmp_path, module)
    first_page = (tmp_path / module.COUNT_PAGES[0]).resolve()
    occupant = module._temporary_path(first_page, 0)
    occupant_bytes = b"created after the restore replace\n"
    real_replace = os.replace
    replace_calls = []

    def replace_then_create_occupant(source, destination):
        replace_calls.append(destination)
        if len(replace_calls) == 2:
            raise OSError("injected replace failure")
        replaced = real_replace(source, destination)
        if len(replace_calls) == 3:
            occupant.write_bytes(occupant_bytes)
        return replaced

    monkeypatch.setattr(
        module, "os", _OsProxy(replace=replace_then_create_occupant)
    )

    result = module.refresh(
        tmp_path, _fixture_counts(module), _fixture_record(module)
    )

    printed = capsys.readouterr().out
    assert result == 2
    assert "FAIL: cannot replace" in printed
    assert "injected replace failure" in printed
    assert "restored 1 replaced page(s)" in printed
    assert occupant.exists(), (
        "a file created after the replace must not be unlinked"
    )
    assert occupant.read_bytes() == occupant_bytes
    assert _page_snapshot(tmp_path, module) == before
    assert _temporaries(tmp_path) == [occupant]


@pytest.mark.skipif(os.name != "posix", reason="symlinks and dir_fd are POSIX")
def test_a_symlink_at_a_claimed_name_is_left_alone(tmp_path, capsys):
    """A symlink whose target matches the claim is not removed or followed.

    The claim is the target's identity, so a check that followed the link would
    authorise the unlink. The cleanup must compare the link's own identity,
    leave the link and its target in place, and drop the claim. The link is
    left for a later sweep, not kept as this run's file.
    """
    module = _load_refresh_module()
    target = tmp_path / "target.md"
    target.write_text("the target bytes", encoding="utf-8")
    planted_link = tmp_path / ".qualification.md.1-0.tmp"
    planted_link.symlink_to(target)
    descriptor = os.open(target, os.O_RDONLY)
    try:
        claims = {planted_link: module._temporary_identity(descriptor)}
    finally:
        os.close(descriptor)

    module._remove_owned_temporary(claims, planted_link)

    printed = capsys.readouterr().out
    assert "FAIL: cannot remove" not in printed
    assert claims.get(planted_link) is None
    assert planted_link.is_symlink()
    assert os.readlink(planted_link) == str(target)
    assert target.read_text(encoding="utf-8") == "the target bytes"


def test_a_staging_identity_failure_refuses_and_leaves_nothing(
    tmp_path, monkeypatch, capsys
):
    """A failed fstat during staging exits 2 and keeps no descriptor or file.

    The first staging create succeeds, the identity read fails, and the refusal
    must close that descriptor, remove the new name, and report the reason with
    exit 2 instead of letting the exception escape.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    real_open = os.open
    real_close = os.close
    opened: list[tuple[int, Path]] = []
    closed: list[int] = []

    def record_open(path, flags, *args, **kwargs):
        descriptor = real_open(path, flags, *args, **kwargs)
        opened.append((descriptor, Path(path)))
        return descriptor

    def record_close(descriptor):
        closed.append(descriptor)
        return real_close(descriptor)

    def fail_identity(descriptor):
        raise OSError("injected fstat failure")

    monkeypatch.setattr(
        module, "os", _OsProxy(open=record_open, close=record_close)
    )
    monkeypatch.setattr(module, "_temporary_identity", fail_identity)

    result = module.refresh(
        tmp_path, _fixture_counts(module), _fixture_record(module)
    )

    printed = capsys.readouterr().out
    first_page = (tmp_path / module.COUNT_PAGES[0]).resolve()
    staged_name = module._temporary_path(first_page, 0)
    assert result == 2
    assert f"FAIL: cannot write {tmp_path / module.COUNT_PAGES[0]}:" in printed
    assert "injected fstat failure" in printed
    staged_opens = [
        descriptor for descriptor, path in opened if path == staged_name
    ]
    assert len(staged_opens) == 1
    assert staged_opens[0] in closed
    assert _temporaries(tmp_path) == []


def test_a_rollback_identity_failure_refuses_and_leaves_nothing(
    tmp_path, monkeypatch, capsys
):
    """A failed rollback fstat exits 2 and keeps no descriptor or file.

    The second replace fails, the restore create succeeds, and its identity
    read fails. The refusal must close that descriptor, remove the new name,
    report both the replace failure and the restore failure, and leave no
    temporary behind.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    real_identity = module._temporary_identity
    real_open = os.open
    real_replace = os.replace
    opened: list[tuple[int, Path]] = []
    replace_calls = []
    failed = False

    def record_open(path, flags, *args, **kwargs):
        descriptor = real_open(path, flags, *args, **kwargs)
        opened.append((descriptor, Path(path)))
        return descriptor

    def fail_identity_after_the_replace(descriptor):
        if failed:
            raise OSError("injected fstat failure")
        return real_identity(descriptor)

    def replace_then_fail(source, destination):
        nonlocal failed
        replace_calls.append(destination)
        if len(replace_calls) == 2:
            failed = True
            raise OSError("injected replace failure")
        return real_replace(source, destination)

    monkeypatch.setattr(
        module,
        "os",
        _OsProxy(
            open=record_open,
            replace=replace_then_fail,
        ),
    )
    monkeypatch.setattr(
        module, "_temporary_identity", fail_identity_after_the_replace
    )

    result = module.refresh(
        tmp_path, _fixture_counts(module), _fixture_record(module)
    )

    printed = capsys.readouterr().out
    first_page = (tmp_path / module.COUNT_PAGES[0]).resolve()
    restore_name = module._temporary_path(first_page, 0)
    assert result == 2
    assert "FAIL: cannot replace" in printed
    assert "injected replace failure" in printed
    assert "FAIL: cannot restore" in printed
    assert "injected fstat failure" in printed
    assert "restored 0 replaced page(s)" in printed
    # The staging create and the restore create share this name; the last open
    # at it is the restore's. The number can be reused after a close, so the
    # liveness check below names the descriptor the restore actually opened:
    # a leaked one still answers fstat, while a closed one is EBADF.
    restore_opens = [
        descriptor for descriptor, path in opened if path == restore_name
    ]
    assert len(restore_opens) == 2
    with pytest.raises(OSError) as closed_error:
        os.fstat(restore_opens[-1])
    assert closed_error.value.errno == errno.EBADF
    assert _temporaries(tmp_path) == []


@pytest.mark.skipif(os.name != "posix", reason="read-only directory modes are POSIX")
def test_remove_temporary_reports_a_failure_without_raising(tmp_path, capsys):
    """A leftover the process cannot unlink is reported and exits quiet."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root can unlink inside a read-only directory")
    module = _load_refresh_module()
    directory = tmp_path / "readonly"
    directory.mkdir()
    leftover = directory / "leftover.tmp"
    leftover.write_text("staged", encoding="utf-8")
    directory.chmod(0o555)
    try:
        module._remove_temporary(leftover)
        printed = capsys.readouterr().out
        assert f"FAIL: cannot remove {leftover}:" in printed
        assert leftover.exists()
    finally:
        directory.chmod(0o755)


_KILL_AT_CREATE_CHILD = '''\
import importlib.util
import os
import signal
import sys
from pathlib import Path


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


refresh = load("refresh_counts_kill_child", sys.argv[1])
tests = load("docs_contract_kill_child", sys.argv[2])
root = Path(sys.argv[3])
refresh.COUNT_PAGES = tuple(Path(page) for page in sys.argv[4:])
real_open = os.open
creates = 0


def kill_after_second_create(path, flags, *args, **kwargs):
    global creates
    descriptor = real_open(path, flags, *args, **kwargs)
    if flags & os.O_CREAT:
        creates += 1
        if creates == 2:
            os.kill(os.getpid(), signal.SIGKILL)
    return descriptor


refresh.os.open = kill_after_second_create
raise SystemExit(
    refresh.refresh(root, tests._fixture_counts(refresh), tests._fixture_record(refresh))
)
'''

_KILL_AT_RESTORE_CHILD = '''\
import importlib.util
import os
import signal
import sys
from pathlib import Path


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


refresh = load("refresh_counts_restore_child", sys.argv[1])
tests = load("docs_contract_restore_child", sys.argv[2])
root = Path(sys.argv[3])
refresh.COUNT_PAGES = tuple(Path(page) for page in sys.argv[4:])
real_open = os.open
real_replace = os.replace
replaces = 0
rolled_back = False


def kill_in_the_rollback(path, flags, *args, **kwargs):
    descriptor = real_open(path, flags, *args, **kwargs)
    if rolled_back and flags & os.O_CREAT:
        os.kill(os.getpid(), signal.SIGKILL)
    return descriptor


def fail_second_replace(source, destination):
    global replaces, rolled_back
    replaces += 1
    if replaces == 2:
        rolled_back = True
        raise OSError("injected replace failure")
    return real_replace(source, destination)


refresh.os.open = kill_in_the_rollback
refresh.os.replace = fail_second_replace
raise SystemExit(
    refresh.refresh(root, tests._fixture_counts(refresh), tests._fixture_record(refresh))
)
'''

_WAITING_CHILD = """\
import sys

sys.stdout.write("ready\\n")
sys.stdout.flush()
sys.stdin.read()
"""


def test_a_successful_refresh_writes_three_pages_and_leaves_no_temporary(
    tmp_path, monkeypatch, capsys
):
    """The staging path still reports every page and cleans up its files.

    A real SIGKILL after the second staged create leaves the two temporaries
    created so far, with no page replaced, and the next refresh sweeps them.
    Every staged path is also registered before its exclusive create: a
    recorder sees each name absent at registration, so moving the call after
    the create fails only that assertion.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    wrote = [line for line in printed.splitlines() if line.startswith("wrote ")]
    assert result == 0
    assert len(wrote) == 3
    for relative in module.COUNT_PAGES:
        assert any(line.startswith(f"wrote {tmp_path / relative}:") for line in wrote)
    assert "restored" not in printed
    page = (tmp_path / module.DOC).read_text(encoding="utf-8")
    assert "2 collected and 1 selected" in page
    assert _temporaries(tmp_path) == []

    # A kill after the second staged create leaves one temporary per page
    # staged so far, with no page replaced. The next refresh's sweep owns both
    # exact-shape names, so it removes them and writes every page.
    if os.name == "posix":
        if not hasattr(signal, "SIGKILL"):
            pytest.skip("this platform cannot deliver SIGKILL")
        kill_root = tmp_path / "kill"
        kill_root.mkdir()
        kill_pages = _write_split_parent_fixture(kill_root)
        child = tmp_path / "kill_at_create_child.py"
        child.write_text(_KILL_AT_CREATE_CHILD, encoding="utf-8")
        with monkeypatch.context() as scoped:
            scoped.setattr(module, "COUNT_PAGES", kill_pages)
            kill_before = _page_snapshot(kill_root, module)
            killed = subprocess.run(
                [
                    sys.executable,
                    str(child),
                    str(REFRESH_COUNTS),
                    str(Path(__file__).resolve()),
                    str(kill_root),
                    *(str(page) for page in kill_pages),
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
                env=_nested_env(),
            )
            assert killed.returncode == -signal.SIGKILL, killed.stdout + killed.stderr
            assert _page_snapshot(kill_root, module) == kill_before
            leftovers = _temporaries(kill_root)
            assert len(leftovers) == 2
            names = "|".join(re.escape(page.name) for page in kill_pages)
            for leftover in leftovers:
                assert re.fullmatch(
                    rf"\.(?:{names})\.[0-9]+-[0-9]+\.tmp", leftover.name
                ), leftover
            healed = module.refresh(
                kill_root, _fixture_counts(module), _fixture_record(module)
            )
        healed_output = capsys.readouterr().out
        healed_wrote = [
            line for line in healed_output.splitlines() if line.startswith("wrote ")
        ]
        assert healed == 0
        assert len(healed_wrote) == 3
        for relative in kill_pages:
            assert any(
                line.startswith(f"wrote {kill_root / relative}:")
                for line in healed_wrote
            )
        assert _temporaries(kill_root) == []

    # Registration order: the path is recorded before the exclusive create, so
    # the cleanup owns a name that does not exist yet. The recorder reads
    # existence at registration and sees False for all three pages, which a
    # registration moved after the create would report as True.
    order_root = tmp_path / "order"
    order_root.mkdir()
    _write_fixture_tree(order_root)
    registered: list[tuple[str, bool]] = []
    real_register = module._register_staged

    def record_registration(staged, target, real, temporary):
        registered.append((temporary.name, temporary.exists()))
        real_register(staged, target, real, temporary)

    with monkeypatch.context() as scoped:
        scoped.setattr(module, "_register_staged", record_registration)
        ordered = module.refresh(
            order_root, _fixture_counts(module), _fixture_record(module)
        )
    order_output = capsys.readouterr().out
    assert ordered == 0
    assert "restored" not in order_output
    assert len(registered) == 3
    for (name, existed), relative in zip(registered, module.COUNT_PAGES):
        assert re.fullmatch(
            rf"\.{re.escape((order_root / relative).name)}\.[0-9]+-[0-9]+\.tmp", name
        ), name
        assert existed is False
    assert _temporaries(order_root) == []


@pytest.mark.skipif(
    os.name != "posix", reason="SIGKILL and the pid probe are POSIX"
)
def test_a_killed_restore_leaves_a_sweepable_name_and_the_next_run_heals(
    tmp_path, monkeypatch, capsys
):
    """A SIGKILL inside a restore leaves the deterministic name a sweep owns.

    The child dies on the first exclusive create after the injected replace
    failure, which is the restore's create, so the first page keeps the bytes
    already replaced and exactly one restore temporary is left. Its name must be
    the tool's exact staged shape carrying the child's pid and that page's
    serial, and the next refresh must reclaim it, because the signal 0 probe
    finds the writer gone. The child's transcript must carry the replace
    failure, so the kill is proven to land in the rollback. An anonymous
    ``mkstemp`` name fails the shape assertion and no later sweep can match it.
    """
    if not hasattr(signal, "SIGKILL"):
        pytest.skip("this platform cannot deliver SIGKILL")
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    child_script = tmp_path / "kill_at_restore_child.py"
    child_script.write_text(_KILL_AT_RESTORE_CHILD, encoding="utf-8")
    first_page = (tmp_path / module.COUNT_PAGES[0]).resolve()

    child = subprocess.Popen(
        [
            sys.executable,
            "-u",
            str(child_script),
            str(REFRESH_COUNTS),
            str(Path(__file__).resolve()),
            str(tmp_path),
            *(str(page) for page in module.COUNT_PAGES),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_nested_env(),
    )
    stdout, stderr = child.communicate(timeout=120)

    assert child.returncode == -signal.SIGKILL, stdout + stderr
    assert "FAIL: cannot replace" in stdout, stdout + stderr
    leftovers = _temporaries(tmp_path)
    # The restore temporary and the staged pages after the failed replace are
    # all that a kill can leave; no page was cleaned up by the skipped finally.
    assert len(leftovers) == len(module.COUNT_PAGES), leftovers
    first_leftovers = [
        leftover
        for leftover in leftovers
        if module._temporary_pattern(first_page).fullmatch(leftover.name)
    ]
    assert len(first_leftovers) == 1, leftovers
    leftover = first_leftovers[0]
    assert leftover.parent == first_page.parent
    match = module._temporary_pattern(first_page).fullmatch(leftover.name)
    assert match is not None, leftover.name
    assert int(match.group(1)) == child.pid, leftover.name
    assert int(match.group(2)) == 0, leftover.name

    healed = module.refresh(
        tmp_path, _fixture_counts(module), _fixture_record(module)
    )
    printed = capsys.readouterr().out
    assert healed == 0
    assert f"removed stale temporary {leftover}" in printed
    assert _temporaries(tmp_path) == []
    for relative in module.COUNT_PAGES:
        assert f"wrote {tmp_path / relative}:" in printed


def test_a_staging_fdopen_failure_reports_the_original_error(
    tmp_path, monkeypatch, capsys
):
    """A staging fdopen that fails keeps the original error either way.

    ``fdopen`` may consume the descriptor before it fails, so the guard closes it a
    second time and suppresses that error. When the failure leaves the descriptor
    open instead, the guard closes it. Either way the injected failure, not a
    close error, must be reported, with every page untouched and no temporary left.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    before = _page_snapshot(tmp_path, module)

    def close_then_fail(descriptor, *args, **kwargs):
        os.close(descriptor)
        raise OSError("injected staging fdopen failure")

    monkeypatch.setattr(module, "os", _OsProxy(fdopen=close_then_fail))

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    assert result == 2
    assert f"FAIL: cannot write {tmp_path / module.DOC}:" in printed
    assert "injected staging fdopen failure" in printed
    assert _page_snapshot(tmp_path, module) == before
    assert _temporaries(tmp_path) == []

    # The other half of the guard: the failure leaves the descriptor open, so
    # the guard itself must close it before re-raising the original error.
    real_close = os.close
    seen: list[int] = []
    closed: list[int] = []

    def record_close(descriptor):
        closed.append(descriptor)
        return real_close(descriptor)

    def fail_without_closing(descriptor, *args, **kwargs):
        seen.append(descriptor)
        raise OSError("injected open staging fdopen failure")

    monkeypatch.setattr(
        module,
        "os",
        _OsProxy(fdopen=fail_without_closing, close=record_close),
    )

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    assert result == 2
    assert f"FAIL: cannot write {tmp_path / module.DOC}:" in printed
    assert "injected open staging fdopen failure" in printed
    # The guard closes the descriptor first. A later close of the same number
    # is the cleanup's parent directory, which may reuse the freed number.
    assert seen and closed[0] == seen[0]
    with pytest.raises(OSError):
        os.fstat(seen[0])
    assert _page_snapshot(tmp_path, module) == before
    assert _temporaries(tmp_path) == []


def test_an_originals_read_failure_leaves_every_page_untouched(
    tmp_path, monkeypatch, capsys
):
    """A target that cannot be read before any replace exits 2 without changing a page.

    All three pages are staged first, then their previous bytes are read. A read
    failure there is before the first replace, so the pages stay byte-identical and
    the staged temporary files are removed.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    before = _page_snapshot(tmp_path, module)
    unreadable = (tmp_path / module.SCALE_DOC).resolve()
    real_read_bytes = Path.read_bytes

    def read_bytes_then_fail(path):
        if path == unreadable:
            raise OSError("injected originals read failure")
        return real_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes_then_fail)
    try:
        result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))
        printed = capsys.readouterr().out
    finally:
        monkeypatch.undo()

    assert result == 2
    assert f"FAIL: cannot read {tmp_path / module.SCALE_DOC}:" in printed
    assert "injected originals read failure" in printed
    assert _page_snapshot(tmp_path, module) == before
    assert _temporaries(tmp_path) == []


@pytest.mark.skipif(os.name == "nt", reason="a dangling symlink is a POSIX path")
def test_a_target_that_disappears_after_the_read_fails_closed(
    tmp_path, monkeypatch, capsys
):
    """A page swapped for a dangling link after the read exits 2, not with a traceback.

    The link resolves to a path that does not exist, which is the window the
    existence check before staging was written for. The pages that are still
    regular files keep their bytes and no temporary is left behind.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    before = _page_snapshot(tmp_path, module)
    vanished_page = tmp_path / module.SCALE_DOC
    real_scan = module.scan_unmarked_statement
    swapped = False

    def scan_then_swap(relative, text, counts):
        nonlocal swapped
        problems = real_scan(relative, text, counts)
        if not swapped:
            vanished_page.unlink()
            vanished_page.symlink_to(tmp_path / "missing-page.md")
            swapped = True
        return problems

    monkeypatch.setattr(module, "scan_unmarked_statement", scan_then_swap)

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    assert swapped
    assert result == 2
    assert f"FAIL: cannot write {vanished_page}: target disappeared" in printed
    assert vanished_page.is_symlink()
    assert not vanished_page.exists()
    assert (tmp_path / module.DOC).read_bytes() == before[module.DOC]
    assert (tmp_path / module.FULL_SET_RFC).read_bytes() == before[module.FULL_SET_RFC]
    assert _temporaries(tmp_path) == []


@pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX")
def test_a_successful_refresh_preserves_the_target_mode(tmp_path, capsys):
    """A replaced page keeps the mode the target had before the rewrite."""
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    page = tmp_path / module.SCALE_DOC
    page.chmod(0o640)

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    capsys.readouterr()
    assert result == 0
    assert stat.S_IMODE(page.stat().st_mode) == 0o640
    assert _temporaries(tmp_path) == []


def test_a_successful_refresh_fsyncs_each_staged_file_and_its_parent(
    tmp_path, monkeypatch, capsys
):
    """Every staged file and its parent directory is fsynced around its replace.

    A page's staged file is fsynced after its temporary is written and before
    its replace, and the parent directory is fsynced after the replace. The
    fsynced file descriptor belongs to that page's own temporary and the
    directory path is that page's parent.

    The fixture puts the first page in ``docs/``, the last page in ``extra/``,
    and reaches the next page through a ``notes/`` symlink into ``extra/``, so
    the earlier pages of the last page resolve into ``docs/`` and ``extra/``
    rather than ``notes/``. A fourth page, under ``docs/`` and before the last
    page, shares the first page's parent. Counting the earlier pages that share
    the parent is then 0 for the symlinked page, 1 for the ``docs/`` page and
    1 for the last page, not the page index or a constant, and both sides of
    that compare resolve the full page path, so the symlink counts as its target
    directory. Those counts are pinned per page below, so a mutation that
    departs on one page is named on that page's line: the zero expectation is
    named on the ``docs/`` page, the first page with a non-zero count, and the
    lexical earlier side agrees there and departs only on the last page.

    Two further roots pin the staging error branches. A failed exclusive create
    must keep its planted temporary and leave every page untouched, and a
    directory under a page's exact staged name must stop the sweep before any
    replace happens.

    The sweep owns only the exact staged shape, so a swept parent also holds
    files the tool never creates under the page's dotted prefix: a
    ``.<page>.notes.tmp`` user file, a ``.<page>.<digits>.tmp`` near miss with
    no hyphen, a ``.<page>.<digits>-<digits>.tmp.bak`` near miss with a foreign
    suffix, and a ``.<page>.<Arabic-Indic digits>-<Arabic-Indic digits>.tmp``
    near miss the ASCII digit class must not match. All four must survive
    untouched and stay out of the transcript, while the exact-shape stale
    temporary beside them is removed and reported.

    Liveness decides which exact-shape plants are stale. On POSIX a temporary
    whose pid is a live child survives the sweep and is removed and reported
    once that child exits. Where signal 0 is not a safe probe, a fresh
    temporary survives and one aged past the grace period is removed and
    reported.
    """
    module = _load_refresh_module()
    pages = _write_split_parent_fixture(tmp_path, with_docs_sibling=True)
    monkeypatch.setattr(module, "COUNT_PAGES", pages)
    # A stale temporary in each resolved page parent must be swept, while the
    # same name outside those parents must survive. The planted pid is dead on
    # POSIX, and the age rule platform gets the aged mtime it reads instead.
    stale_here = tmp_path / "docs" / f".qualification.md.{_DEAD_PID}-0.tmp"
    stale_here.write_text("stale", encoding="utf-8")
    _age_past_the_grace(stale_here, module)
    # The scale page resolves to extra/ behind a symlink on POSIX and stays in
    # notes/ on Windows, so plant the stale in whichever parent it resolves to.
    stale_parent = (tmp_path / pages[1]).resolve().parent
    stale_extra = stale_parent / f".scale-measurement.md.{_DEAD_PID}-1.tmp"
    stale_extra.write_text("stale", encoding="utf-8")
    _age_past_the_grace(stale_extra, module)
    outside = tmp_path / "outside"
    outside.mkdir()
    untouched = outside / f".qualification.md.{_DEAD_PID}-2.tmp"
    untouched.write_text("keep", encoding="utf-8")
    # The same swept parent also holds names the tool never stages. Only the
    # exact `.<page>.<ASCII digits>-<ASCII digits>.tmp` shape is owned, so these
    # survive.
    user_notes = tmp_path / "docs" / ".qualification.md.notes.tmp"
    user_notes.write_text("user notes", encoding="utf-8")
    near_digits = tmp_path / "docs" / ".qualification.md.4242.tmp"
    near_digits.write_text("near miss, no hyphen", encoding="utf-8")
    near_suffix = tmp_path / "docs" / ".qualification.md.4242-7.tmp.bak"
    near_suffix.write_text("near miss, foreign suffix", encoding="utf-8")
    # The tail is ASCII digits only, so a name with Arabic-Indic decimal digits
    # is not this tool's staged shape and must survive.
    near_unicode = tmp_path / "docs" / ".qualification.md.\u0664\u0662-\u0667.tmp"
    near_unicode.write_text("near miss, non-ASCII digits", encoding="utf-8")
    real_open = os.open
    real_fsync = os.fsync
    real_close = os.close
    real_fdopen = os.fdopen
    real_replace = os.replace
    open_directories: dict[int, Path] = {}
    file_fsynced: list[int] = []
    directory_fsynced: list[Path] = []
    before_counts: list[int] = []
    expected_counts: list[int] = []
    events: list[tuple] = []
    staged_fds: list[int] = []
    staged_identity: list[tuple[int, int]] = []
    created: list[tuple[Path, int, int]] = []
    replace_identity: dict[Path, tuple[int, int]] = {}

    def record_open(path, flags, *args, **kwargs):
        descriptor = real_open(path, flags, *args, **kwargs)
        if flags & getattr(os, "O_DIRECTORY", 0):
            open_directories[descriptor] = Path(path)
        else:
            created.append((Path(path), flags, args[0] if args else 0))
        return descriptor

    def record_fsync(descriptor):
        if descriptor in open_directories:
            path = open_directories[descriptor]
            directory_fsynced.append(path)
            events.append(("directory fsync", path))
        else:
            file_fsynced.append(descriptor)
            stats = os.fstat(descriptor)
            events.append(("file fsync", descriptor, (stats.st_dev, stats.st_ino)))
        return real_fsync(descriptor)

    def record_close(descriptor):
        open_directories.pop(descriptor, None)
        return real_close(descriptor)

    def record_fdopen(descriptor, *args, **kwargs):
        handle = real_fdopen(descriptor, *args, **kwargs)
        stats = os.fstat(descriptor)
        staged_fds.append(descriptor)
        staged_identity.append((stats.st_dev, stats.st_ino))
        index = len(staged_fds) - 1
        return _RecordWriting(handle, lambda: events.append(("write", index)))

    def record_replace(source, destination):
        stats = os.stat(source)
        replace_identity[Path(destination)] = (stats.st_dev, stats.st_ino)
        events.append(("replace", Path(source), Path(destination)))
        return real_replace(source, destination)

    monkeypatch.setattr(
        module,
        "os",
        _OsProxy(
            open=record_open,
            fsync=record_fsync,
            close=record_close,
            fdopen=record_fdopen,
            replace=record_replace,
        ),
    )

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    assert result == 0
    assert len(staged_fds) == len(module.COUNT_PAGES)
    assert len(file_fsynced) == len(module.COUNT_PAGES)
    replaces = [event for event in events if event[0] == "replace"]
    assert len(replaces) == len(module.COUNT_PAGES)
    for index, relative in enumerate(module.COUNT_PAGES):
        page = (tmp_path / relative).resolve()
        descriptor = staged_fds[index]
        identity = staged_identity[index]
        _, temporary, destination = replaces[index]
        writes = [
            position
            for position, event in enumerate(events)
            if event == ("write", index)
        ]
        assert len(writes) == 1
        write_at = writes[0]
        fsyncs = [
            event
            for event in events
            if event[0] == "file fsync" and event[2] == identity
        ]
        assert len(fsyncs) == 1
        # The descriptor number may be reused after a handle closes, so the
        # inode identity, not the number alone, ties the fsync to this page.
        assert fsyncs[0][1] == descriptor
        fsync_at = events.index(fsyncs[0])
        replace_at = events.index(replaces[index])
        assert write_at < fsync_at < replace_at
        assert Path(destination) == page
        assert Path(temporary).parent == page.parent
        assert Path(temporary).name.startswith(f".{page.name}.")
        assert Path(temporary).name.endswith(".tmp")
        assert replace_identity[Path(destination)] == identity
        if os.name != "nt":
            directory_positions = [
                position
                for position, event in enumerate(events)
                if event == ("directory fsync", page.parent)
            ]
            # Exactly the earlier pages that share this parent have been
            # fsynced so far, so this page's directory fsync still follows its
            # own replace.
            before = [
                position for position in directory_positions if position < replace_at
            ]
            expected_before = sum(
                1
                for earlier in module.COUNT_PAGES[:index]
                if (tmp_path / earlier).resolve().parent == page.parent
            )
            before_counts.append(len(before))
            expected_counts.append(expected_before)
            assert any(position > replace_at for position in directory_positions)
    if os.name != "nt":
        # Only a directory a page resolves into may be fsynced. A lexical
        # parent that no page resolves into is still a real directory, so it is
        # named here, before the exact set equality below.
        assert {path.resolve() for path in directory_fsynced} <= {
            (tmp_path / relative).resolve().parent for relative in module.COUNT_PAGES
        }
        assert len(directory_fsynced) == len(module.COUNT_PAGES)
        assert {path.resolve() for path in directory_fsynced} == {
            (tmp_path / relative).resolve().parent for relative in module.COUNT_PAGES
        }
        # The symlinked page is still a link; the refresh replaced its target,
        # so its parent is the target extra/ directory, not notes/.
        link = tmp_path / "notes" / "scale-measurement.md"
        assert link.is_symlink()
        assert os.readlink(link) == str(Path("..") / "extra" / "scale-measurement.md")
        assert link.resolve().parent == (tmp_path / "extra").resolve()
        # The count each page expects is the fixture's, not the page index or a
        # constant: the symlinked page has no earlier page resolved into
        # extra/, the docs/ page shares the first page's parent, and the last
        # page follows the symlinked page into extra/. Each page is pinned on
        # its own line.
        assert expected_counts[0] == 0
        assert expected_counts[1] == 0
        assert expected_counts[2] == 1
        assert expected_counts[3] == 1
        # The run fsynced each parent at exactly that point and no later, so the
        # observed counts, which never come from the expectation above, are the
        # same fixture figures.
        assert before_counts == [0, 0, 1, 1]
    # Only the planted survivors and the out-of-parent exact-shape file remain;
    # no staged temporary leaked. The survivors are excluded here so a reverted
    # matcher fails on the user-file assertion below, not on this list.
    assert [
        path
        for path in _temporaries(tmp_path)
        if path not in (user_notes, near_digits, near_unicode)
    ] == [untouched]

    # A stale temporary in each resolved page parent is removed and reported,
    # while the same name outside those parents survives.
    assert not stale_here.exists()
    assert not stale_extra.exists()
    assert untouched.read_text(encoding="utf-8") == "keep"
    assert f"removed stale temporary {stale_here}" in printed
    assert f"removed stale temporary {stale_extra}" in printed
    assert f"removed stale temporary {untouched}" not in printed

    # Inside a swept parent, only the exact staged shape is owned. The user
    # file is asserted first, so a matcher reverted to the old prefix-plus-
    # suffix form fails here on an explicit survival check, not a read error.
    assert user_notes.exists(), "the sweep must not remove a user file"
    assert near_digits.exists(), "the sweep must not remove a digits-only near miss"
    assert near_suffix.exists(), "the sweep must not remove a foreign-suffix near miss"
    assert near_unicode.exists(), "the sweep must not remove a non-ASCII digit near miss"
    assert user_notes.read_text(encoding="utf-8") == "user notes"
    assert near_digits.read_text(encoding="utf-8") == "near miss, no hyphen"
    assert near_suffix.read_text(encoding="utf-8") == "near miss, foreign suffix"
    assert near_unicode.read_text(encoding="utf-8") == "near miss, non-ASCII digits"
    assert f"removed stale temporary {user_notes}" not in printed
    assert f"removed stale temporary {near_digits}" not in printed
    assert f"removed stale temporary {near_suffix}" not in printed
    assert f"removed stale temporary {near_unicode}" not in printed

    # Every page is registered under the tool's deterministic name pattern and
    # created exclusively with the private mode before its write.
    assert len(created) == len(module.COUNT_PAGES)
    for index, relative in enumerate(module.COUNT_PAGES):
        page = (tmp_path / relative).resolve()
        temporary, flags, mode = created[index]
        assert temporary.parent == page.parent
        assert temporary.name.startswith(f".{page.name}.")
        assert temporary.name.endswith(".tmp")
        assert re.fullmatch(
            rf"\.{re.escape(page.name)}\.\d+-\d+\.tmp", temporary.name
        )
        assert all(flags & flag for flag in (os.O_CREAT, os.O_EXCL, os.O_WRONLY))
        assert mode == 0o600

    # A failed exclusive create must drop that page's registration, or the
    # cleanup would unlink the file the create refused to overwrite.
    exclusive_root = tmp_path / "exclusive"
    exclusive_root.mkdir()
    _write_split_parent_fixture(exclusive_root, with_docs_sibling=True)
    exclusive_before = _page_snapshot(exclusive_root, module)
    exclusive_page = (exclusive_root / pages[1]).resolve()
    planted = module._temporary_path(exclusive_page, 1)
    planted_bytes = b"planted before the exclusive create\n"
    planted.write_bytes(planted_bytes)
    with monkeypatch.context() as scoped:
        scoped.setattr(module, "_sweep_stale_temporaries", lambda target, real: True)
        refused_create = module.refresh(
            exclusive_root, _fixture_counts(module), _fixture_record(module)
        )
    create_output = capsys.readouterr().out
    assert refused_create == 2
    assert "FAIL: cannot write" in create_output
    assert planted.read_bytes() == planted_bytes
    assert _page_snapshot(exclusive_root, module) == exclusive_before
    assert _temporaries(exclusive_root) == [planted]

    # A directory under a page's temporary name makes the sweep's unlink fail,
    # which must stop the run before any page is replaced. The name carries a
    # dead pid on POSIX and this process's own pid with an aged mtime where the
    # age rule decides, so the sweep still reaches the failing unlink.
    sweep_root = tmp_path / "sweep"
    sweep_root.mkdir()
    _write_split_parent_fixture(sweep_root, with_docs_sibling=True)
    sweep_before = _page_snapshot(sweep_root, module)
    sweep_page = (sweep_root / pages[0]).resolve()
    blocked_pid = _DEAD_PID if module.SIGNAL_ZERO_PROBE else os.getpid()
    blocked = sweep_page.parent / f".{sweep_page.name}.{blocked_pid}-99.tmp"
    blocked.mkdir()
    _age_past_the_grace(blocked, module)
    replaces_before = len([event for event in events if event[0] == "replace"])
    refused_sweep = module.refresh(
        sweep_root, _fixture_counts(module), _fixture_record(module)
    )
    sweep_output = capsys.readouterr().out
    assert refused_sweep == 2
    assert "FAIL: cannot write" in sweep_output
    assert _page_snapshot(sweep_root, module) == sweep_before
    assert blocked.is_dir()
    assert len([event for event in events if event[0] == "replace"]) == replaces_before
    assert _temporaries(sweep_root) == [blocked]

    # A live run's temporary must survive the sweep, and the same name must be
    # reclaimed once that run exits. The child writes a readiness line and then
    # blocks on its stdin, so the live window is a handshake, not a sleep race.
    if os.name == "posix":
        liveness_root = tmp_path / "liveness"
        liveness_root.mkdir()
        _write_fixture_tree(liveness_root)
        live_target = liveness_root / module.DOC
        live_real = live_target.resolve()
        child = subprocess.Popen(
            [sys.executable, "-c", _WAITING_CHILD],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert child.stdout is not None
            assert child.stdout.readline().strip() == "ready"
            live = live_real.parent / f".{live_real.name}.{child.pid}-0.tmp"
            live.write_text("live", encoding="utf-8")
            capsys.readouterr()
            assert module._sweep_stale_temporaries(live_target, live_real)
            alive_output = capsys.readouterr().out
            assert live.exists(), "a live run's temporary must survive the sweep"
            assert f"removed stale temporary {live}" not in alive_output
        finally:
            assert child.stdin is not None
            child.stdin.close()
            child.wait(timeout=60)
            assert child.stdout is not None
            child.stdout.close()
        capsys.readouterr()
        assert module._sweep_stale_temporaries(live_target, live_real)
        exited_output = capsys.readouterr().out
        assert not live.exists(), "a dead run's temporary must be reclaimed"
        assert f"removed stale temporary {live}" in exited_output
        # This process's own pid is alive by definition, so the signal 0 probe
        # treats it as live even if the explicit own-pid guard is deleted. This
        # pins own-pid survival, not the guard.
        own = live_real.parent / f".{live_real.name}.{os.getpid()}-7.tmp"
        own.write_text("own", encoding="utf-8")
        capsys.readouterr()
        assert module._sweep_stale_temporaries(live_target, live_real)
        own_output = capsys.readouterr().out
        assert own.exists(), "this process's own temporary must survive the sweep"
        assert f"removed stale temporary {own}" not in own_output
        own.unlink()

    # Where signal 0 is not a safe probe the age rule decides: a fresh
    # temporary survives and one aged past the grace period is reclaimed.
    if os.name != "posix":
        age_root = tmp_path / "age"
        age_root.mkdir()
        _write_fixture_tree(age_root)
        age_target = age_root / module.DOC
        age_real = age_target.resolve()
        fresh = age_real.parent / ".qualification.md.424242-0.tmp"
        fresh.write_text("fresh", encoding="utf-8")
        old = age_real.parent / ".qualification.md.424242-1.tmp"
        old.write_text("old", encoding="utf-8")
        when = time.time() - module.STALE_TEMPORARY_GRACE_SECONDS - 60
        os.utime(old, (when, when))
        capsys.readouterr()
        assert module._sweep_stale_temporaries(age_target, age_real)
        age_output = capsys.readouterr().out
        assert fresh.exists(), "a fresh temporary must survive the age rule"
        assert f"removed stale temporary {fresh}" not in age_output
        assert not old.exists(), "an aged temporary must be reclaimed"
        assert f"removed stale temporary {old}" in age_output


def test_a_total_restore_failure_reports_restored_zero(tmp_path, monkeypatch, capsys):
    """When no rolled-back page can be restored, the transcript still says so.

    The third replace fails after two pages were swapped in, and both restores
    then fail. Each per-page failure is reported and the summary line states that
    zero pages were restored, rather than staying silent.
    """
    module = _load_refresh_module()
    _write_fixture_tree(tmp_path)
    real_fdopen = os.fdopen
    real_replace = os.replace
    replace_calls = []

    def replace_then_fail(source, destination):
        replace_calls.append(destination)
        if len(replace_calls) == 3:
            raise OSError("injected replace failure")
        return real_replace(source, destination)

    def fdopen_that_fails_on_restore(descriptor, *args, **kwargs):
        if args and args[0] == "wb":
            os.close(descriptor)
            raise OSError("injected restore failure")
        return real_fdopen(descriptor, *args, **kwargs)

    monkeypatch.setattr(
        module,
        "os",
        _OsProxy(
            fdopen=fdopen_that_fails_on_restore,
            replace=replace_then_fail,
        ),
    )

    result = module.refresh(tmp_path, _fixture_counts(module), _fixture_record(module))

    printed = capsys.readouterr().out
    assert result == 2
    assert "FAIL: cannot replace" in printed
    assert "injected replace failure" in printed
    assert printed.count("FAIL: cannot restore") == 2
    assert "injected restore failure" in printed
    assert "restored 0 replaced page(s)" in printed
    assert "restored 1 replaced page(s)" not in printed
    assert _temporaries(tmp_path) == []


@pytest.mark.skipif(
    os.name == "nt", reason="_fsync_directory returns before the close on Windows"
)
def test_fsync_directory_survives_a_close_error(tmp_path, monkeypatch):
    """A close failure after the directory fsync is suppressed, not raised.

    The helper is best effort by contract: a platform that cannot close the
    descriptor must not turn a completed rewrite into a traceback.
    """
    module = _load_refresh_module()
    real_close = os.close

    def close_then_fail(descriptor):
        real_close(descriptor)
        raise OSError("injected close failure")

    monkeypatch.setattr(module, "os", _OsProxy(close=close_then_fail))

    module._fsync_directory(tmp_path)

