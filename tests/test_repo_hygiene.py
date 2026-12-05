"""Static guards over test code that must fail closed.

Every check here reads source text and parses it with `ast`. None of them
imports or runs the module under guard: the shape of the loop is what matters,
not the data it happens to see today.

A guard that walks its inputs and can leave the walk without recording an
outcome passes on an empty or filtered input. That is how the document citation
guard passed in CI while comparing zero citations: the checkout resolved two
documents, every citation left through a bare `continue`, and the job stayed
green. The citation test now counts or reports every outcome and skips when it
saw none, and this module pins that shape against a future edit.

The same rule covers a pinned measurement: the pin must distinguish the cases
its table lists. Two variants that pin the same stdout bytes with no digest, a
total read count with no target/baseline split, and a projection count with no
row count each pass while the behaviour they describe changes. This module
parses the parametrize table and the asserted counter keys, and fails when a
row cannot tell its own cases apart.

The harness owns the fixture deadlines, and the scale page describes them in
prose. A page that folds the five `report --baseline` 250-member rows into the
generic 120 s sentence describes a fixture that no longer exists, so this
module reads the constants from the test's AST and requires the page's own
sentence to quote them.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "tests" / "test_docs_contract.py"
CITATION_TEST = "test_doc_citations_resolve_at_declared_base"
SCALE_MEMORY = ROOT / "tests" / "test_scale_memory.py"
SCALE_PAGE = ROOT / "docs" / "scale-measurement.md"
DECOMPOSITION = ROOT / "tests" / "test_full_set_decomposition.py"
BASELINE_ROWS = "test_full_set_baseline_250_rows"

# A visited citation is accounted for when the iteration records an outcome:
# it was compared, filtered by a declared shape rule, excepted by the baseline,
# or reported in `problems`. `seen` is not here: it counts entries, not
# outcomes, so `seen += 1` followed by a `continue` would still compare nothing.
COUNTERS = frozenset({"compared", "checked", "filtered", "excepted"})

# The counters that may carry the "nothing was compared" skip. `filtered` and
# `excepted` cannot: every citation could be filtered or excepted and the guard
# would still prove nothing.
GUARD_COUNTERS = frozenset({"seen", "checked", "compared"})

FAIL_OPEN_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        token = match.group(1)
        if not token:
            continue
'''

# A `return` skips the final `assert not problems`, and a `break` skips the
# remaining citations. Neither may stand in for an outcome record.
FAIL_OPEN_RETURN_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        token = match.group(1)
        return
    assert not problems
'''

FAIL_OPEN_BREAK_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        token = match.group(1)
        break
    assert not problems
'''

# pytest runs the last definition, so a clean decoy cannot hide a fail-open real
# guard: more than one definition is itself the problem.
DUPLICATE_GUARD_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        seen += 1
    if not seen:
        pytest.skip("nothing to check")


def test_doc_citations_resolve_at_declared_base():
    return
'''

# A skip in a nested def or class never runs as part of this function, even
# when it sits inside the guard body.
NESTED_DEF_GUARD_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        seen += 1
    if not seen:
        def helper():
            pytest.skip("nothing to check")
    assert not problems
'''

NESTED_CLASS_GUARD_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        seen += 1
    if not seen:
        class Helper:
            pytest.skip("nothing to check")
    assert not problems
'''

# The guard exists, but its only skip is behind `if False`, so it never runs.
DEAD_GUARD_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        seen += 1
    if not seen:
        if False:
            pytest.skip("nothing to check")
    assert not problems
'''

# The mirror image: the skip is in the `else` of a branch that is always true.
# It sits under `if not seen:` so it would be read as the zero guard if the
# truthy fold were removed.
TRUTHY_ELSE_GUARD_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        seen += 1
    if not seen:
        if True:
            pass
        else:
            pytest.skip("nothing to check")
    assert not problems
'''

# The same mirror image, but the truthy branch is a container literal that only
# `ast.literal_eval` folds, not an `ast.Constant`. A Constant-only fold walks the
# `else` branch and reads its skip as the zero guard.
LITERAL_FOLD_GUARD_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        seen += 1
    if not seen:
        if [0]:
            pass
        else:
            pytest.skip("nothing to check")
    assert not problems
'''

# An assert that mentions problems but cannot fail is not the final guard.
VACUOUS_ASSERT_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        seen += 1
    if not seen:
        pytest.skip("nothing to check")
    assert not problems or True
'''

# `compared += 0` adds nothing, so it is not an outcome and not an increment.
ZERO_INCREMENT_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    compared = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        token = match.group(1)
        compared += 0
        continue
    if not compared:
        pytest.skip("nothing to check")
    assert not problems
'''

# A `return` after the loop is legal. A `break` is never legal inside the loop,
# even when the current citation was recorded first.
RETURN_AFTER_LOOP_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        seen += 1
    if not seen:
        pytest.skip("nothing to check")
    assert not problems
    return
'''

RECORDED_BREAK_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        token = match.group(1)
        seen += 1
        problems.append(token)
        break
    if not seen:
        pytest.skip("nothing to check")
    assert not problems
'''

# The final `assert not problems` is the guard's last line of defence. A guard
# without it, or with an exit before it, still exits green.
NO_FINAL_ASSERT_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    compared = 0
    for match in DOC_CITATION.finditer(text):
        compared += 1
    if not compared:
        pytest.skip("nothing to check")
'''

RETURN_BEFORE_ASSERT_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    compared = 0
    for match in DOC_CITATION.finditer(text):
        compared += 1
    if not compared:
        pytest.skip("nothing to check")
    return
    assert not problems
'''

ASYNC_DUPLICATE_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    compared = 0
    for match in DOC_CITATION.finditer(text):
        compared += 1
    if not compared:
        pytest.skip("nothing to check")
    assert not problems


async def test_doc_citations_resolve_at_declared_base():
    pass
'''

# One row of each fail-open shape: two variants that pin the same bytes with no
# digest column, a total read count with no split, and a projection count with
# no row count. The checker must report all three.
FAIL_OPEN_PIN_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections",
    [
        pytest.param("identical", 161_424, 500, id="identical"),
        pytest.param("re-pathed", 161_424, 500, id="re-pathed"),
    ],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["parse_manifest_source"] == 750
'''

FAIL_OPEN_DECOMPOSITION_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
)
'''

FAIL_OPEN_DIGEST_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a"), ("re-pathed", 161_424, 500, "b")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
'''

# A bare-name row is not a tuple or pytest.param, so the checker cannot read it.
BARE_NAME_ROW_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [BARE_ROW],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# A tuple row whose digest is computed at import time is not a literal.
NON_LITERAL_ROW_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("re-pathed", 161_424, 500, compute_digest())],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# Two variants share the bytes and the same digest, so the digest column cannot
# tell them apart even though it is read.
DUPLICATE_DIGEST_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a"), ("re-pathed", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# A complete table whose read and parse splits sum. Every new pin gap fixture
# pairs against this one so a single intended problem is reported.
VALID_SCALE_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a"), ("re-pathed", 161_424, 500, "b")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# The read total is required outright: without it the read split would silently
# stop being checked.
MISSING_READ_TOTAL_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# The parse total is required for the same reason: deleting it must fail rather
# than disable the parse split check.
MISSING_PARSE_TOTAL_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# A split of 1 and 1 against 999 has the right keys but not the right total.
BAD_READ_SPLIT_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 999
    assert facts["target_reads"] == 1
    assert facts["baseline_reads"] == 1
    assert facts["parse_manifest_source"] == 999
    assert facts["target_parses"] == 999
    assert facts["baseline_parses"] == 0
    assert facts["output_sha256"] == "a"
'''

# The read split is required, so the parse split must be present and sum too.
# This one drops baseline_parses while the read split still sums.
MISSING_PARSE_SPLIT_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["output_sha256"] == "a"
'''

# Every parse key is present, but the parse split does not add up.
BAD_PARSE_SPLIT_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 249
    assert facts["output_sha256"] == "a"
'''

# The scenario runner pins projection_calls but a second test lends the
# projection_rows key, so the control row's own test never records the rows.
STRAY_PROJECTION_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_head_rows_match_the_pinned_base(scenario):
    head = run(scenario)
    assert head.counts["projection_calls"] == scenario.head_projections


def test_other_scenario(head):
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# Only the first decorator is readable, so a second stacked table would be
# invisible: the duplicate bytes in it are never compared.
STACKED_PARAMETRIZE_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("re-pathed", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# A bare `@parametrize(...)` is a table too. Stacked under the normal decorator
# it used to be invisible, so its duplicate bytes were never compared.
BARE_PARAMETRIZE_STACKED_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
@parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("re-pathed", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

VALID_DECOMPOSITION_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# No function asserts the scenario's projection_calls, so no test owns the row
# count and the guard must say so instead of passing on an empty owner list.
NO_PROJECTION_OWNER_SOURCE = '''
def test_rows(head, base):
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# The owner is found by its assert, so an async def with a renamed parameter
# and a keyword `argnames` table is still the owner that must pin rows.
ASYNC_RENAMED_OWNER_SOURCE = '''
@parametrize(argnames="case", argvalues=SCENARIOS)
async def test_rows(head, base, case):
    assert head.counts["projection_calls"] == case.head_projections


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A total under `if False:` never runs, so its literal cannot pin the read
# count even though the source contains it.
DEAD_BRANCH_TOTAL_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    if False:
        assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# The total lives in a nested helper the test never calls, so it never runs.
NESTED_HELPER_TOTAL_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    def never_called():
        assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# The `.get("key")` read is the same pin as `facts["key"]`.
GET_FORM_TOTALS_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts.get("read_member_manifest") == 750
    assert facts.get("target_reads") == 500
    assert facts.get("baseline_reads") == 250
    assert facts.get("parse_manifest_source") == 750
    assert facts.get("target_parses") == 500
    assert facts.get("baseline_parses") == 250
    assert facts["output_sha256"] == "a"
'''

# `== value or True` is a tautology: the comparison is read but the assert
# cannot fail, so it is not a pin.
BOOLEAN_WRAPPED_SPLIT_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500 or True
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# The live total compares to a name, and the only literal is in a dead branch.
# Reading the dead literal would look like a pin, so the values walk must skip it.
LIVE_TOTAL_NON_LITERAL_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == total
    if False:
        assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# A defaulted `.get` is not a pin: the fallback makes the comparison pass even
# when the key is absent.
DEFAULTED_GET_SPLIT_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts.get("target_reads", 0) == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# A dead `projection_rows` assert is not on the executed path, so the owner
# still lacks the row pin.
OWNER_DEAD_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    if False:
        assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A slice that stops at index 36 drops the four-object control, which the live
# table keeps at index 36, not last, and every row after it, so the slice is
# not the SCENARIOS binding.
OWNER_SLICED_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS[:36])
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# An indirect table passes request names, not the rows, so it is not the
# SCENARIOS binding either. The list and string forms are indirect too, and a
# keyword that is not the literal `False` must not be read as direct.
OWNER_INDIRECT_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS, indirect=True)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

OWNER_INDIRECT_LIST_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS, indirect=["scenario"])
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

OWNER_INDIRECT_STRING_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS, indirect="scenario")
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# pytest 8 reads the third positional argument of `parametrize` as `indirect`;
# pytest 9 makes `indirect` keyword-only, so a third positional is a collection
# error there. Either way a truthy third positional is indirect, not the
# SCENARIOS binding, and must be refused.
OWNER_INDIRECT_POSITIONAL_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS, True)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A `**mapping` can hide `indirect`, so its keys cannot be read statically and
# the table does not bind.
OWNER_INDIRECT_MAPPING_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS, **{"indirect": True})
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# `list(SCENARIOS)` is the same table, so it binds the owner.
OWNER_LIST_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# The owner reads `SCENARIOS[0]` in its body but is not parametrized over the
# table, so the control row never runs in the owner.
OWNER_NOT_PARAMETRIZED_SOURCE = '''
def test_rows(head, base):
    scenario = SCENARIOS[0]
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A parametrize table over a different constant does not bind the owner to
# `SCENARIOS` either.
OWNER_WRONG_TABLE_SOURCE = '''
@pytest.mark.parametrize("scenario", OTHER_SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# The `projection_rows` key is not the pin: a bare truthiness assert passes for
# any non-zero count and never compares the row value.
OWNER_BARE_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"]


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# `== 8 or True` is a `BoolOp`, so the comparison is not the assert's whole
# test and the assert cannot fail.
OWNER_OR_TRUE_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8 or True


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# The conjunction form is the same wrapper: the equality is one operand.
OWNER_AND_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8 and base.stdout == ""


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# The only equality compares another counter; the row count is read but never
# compared. The old key-presence reader accepted the shape, and an equality on
# an unrelated key still does not pin the rows.
OWNER_OTHER_KEY_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"]
    assert head.counts["read_member_manifest"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# `!=` reads the row count, but it is satisfied by every other value, so it
# does not pin the count the scenario declares.
OWNER_NOT_EQUAL_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] != 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# `in` is membership, not an equality, so a set that contains the value reads
# the row count without pinning it to the declared one.
OWNER_IN_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] in {8}


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''


# An attribute with another name is not the row field, even though the shape
# is a comparison to an attribute: the declared row count is the
# `head_projection_rows` field.
OWNER_WRONG_FIELD_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == scenario.head_projections


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# The live shape: the row count is compared to the scenario field on both
# sides, at the top level of its own assert.
OWNER_SCENARIO_FIELD_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections, scenario.name
    assert head.counts["projection_rows"] == scenario.head_projection_rows, scenario.name
    assert base.counts["projection_rows"] == scenario.head_projection_rows, scenario.name


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A module-level `_verify(...)` is never collected as a test, so it cannot be
# the owner even when it asserts the tie; `test_rows` pins nothing and the owner
# list is empty.
OWNER_MODULE_HELPER_SOURCE = '''
def _verify(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    _verify(head, base, scenario)


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A `def` nested inside the collected test is not collected either, so its tie
# cannot be the owner.
OWNER_NESTED_DEF_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    def _check():
        assert head.counts["projection_calls"] == scenario.head_projections
        assert head.counts["projection_rows"] == 8

    _check()


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''


# `!=` mentions the calls key but does not tie it, so the test does not own the
# scenario row even though it pins the row count.
OWNER_NOT_EQUAL_CALLS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] != scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A boolean wrapper can never fail, so it is not the calls tie either.
OWNER_OR_CALLS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections or True
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A later definition with the same name shadows the owner in the module pytest
# collects, so the shadowed first definition cannot own the row.
OWNER_SHADOWED_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


def test_rows():
    pass


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A bool is an int subtype but not a row count, so `== True` does not pin it.
OWNER_TRUE_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == True


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# `== False` is the same bool, not a row count.
OWNER_FALSE_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == False


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A float compares equal to an int count at runtime, but the declared row count
# is an int and the float is not a literal int pin.
OWNER_FLOAT_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8.0


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A name expected value is not a literal and is not the row field, so it cannot
# be tied to the scenario's declared count.
OWNER_NAME_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == expected_rows


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A chained comparison is two comparisons, not one equality at the top level.
OWNER_CHAINED_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert 8 == head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# `not (...)` is a unary negation of the comparison, not the comparison itself.
OWNER_NOT_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert not (head.counts["projection_rows"] == 8)


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A tuple is a container, not the integer count.
OWNER_TUPLE_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == (8,)


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# Reversed sides: the read is the right operand of `==`, which is the same pin.
OWNER_REVERSED_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert 8 == head.counts["projection_rows"]


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# Parentheses around the read do not change the comparison.
OWNER_PARENTHESIZED_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert (head.counts["projection_rows"]) == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# `.get("projection_rows")` names the same counter as a subscript.
OWNER_GET_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts.get("projection_rows") == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''


# A skipped owner may never run, so its pin cannot own the scenario row. Both
# the unconditional and the conditional marker are reported by name.
OWNER_SKIP_SOURCE = '''
@pytest.mark.skip(reason="not collected on this platform")
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

OWNER_SKIPIF_SOURCE = '''
@pytest.mark.skipif(sys.platform == "win32", reason="posix only")
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# An assert after a `return` or `raise` in the same block never runs, so it
# cannot be the rows pin even though the calls tie above it does run.
OWNER_RETURN_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    return
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

OWNER_RAISE_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    raise RuntimeError("unreachable")
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A `while False` body never runs, and neither does a `for` body over a
# statically empty literal iterable.
OWNER_WHILE_FALSE_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    while False:
        assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

OWNER_EMPTY_FOR_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    for _ in ():
        assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A dict-literal read is a tautology: it compares the literal it just built.
# The row pin must read the scenario counts attribute instead.
OWNER_DICT_LITERAL_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert {"projection_rows": 8}["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A read from another receiver is not the scenario counts mapping, even when
# the key and the value are right.
OWNER_OTHER_RECEIVER_ROWS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert facts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A literal non-bool int ties the calls count just as the declared
# `head_projections` field does, so this owner is accepted.
OWNER_LITERAL_CALLS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == 2
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A literal calls tie in a test that is not parametrized over SCENARIOS does
# not own the scenario row: it may be a failure fixture counting its own
# projections, so the literal is only accepted for a bound test.
OWNER_LITERAL_CALLS_UNBOUND_SOURCE = '''
def test_failure_rows(head, base):
    assert head.counts["projection_calls"] == 1
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# A dict-literal calls read is not the counts mapping, so it does not own the
# row even when the test is parametrized over SCENARIOS.
OWNER_DICT_CALLS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert {"projection_calls": 2}["projection_calls"] == 2
    assert head.counts["projection_rows"] == 8


Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
'''

# The page sentence that owns the five baseline 250-member rows. The live page
# writes `report --baseline` with and without backticks, so both are accepted.
BASELINE_DEADLINE = re.compile(
    r"the\s+five\s+`?report --baseline`?\s+250-member\s+rows,?\s+which\s+use\s+"
    r"an?\s+([\d,]+)\s*s\s+preparation\s+budget\s+and\s+an?\s+([\d,]+)\s*s\s+"
    r"operation\s+deadline",
    re.IGNORECASE,
)
# The two generic sentences that cover the 250-member rows: the V7 wording
# lists the row kinds, the V8 wording says "smaller arms". Each must carry the
# baseline exception in its own sentence, not just one of them.
GENERIC_DEADLINES = (
    re.compile(
        r"the\s+250-member[^.]{0,200}?rows\s+use\s+an?\s+([\d,]+)\s*s\s+"
        r"operation\s+deadline",
        re.IGNORECASE,
    ),
    re.compile(
        r"the\s+smaller\s+arms\s+use\s+an?\s+([\d,]+)\s*s\s+operation\s+deadline",
        re.IGNORECASE,
    ),
)
# A sentence ends at a terminator (period, exclamation, question, semicolon,
# colon, or ellipsis), a spaced en or em dash, or a Markdown hard break (two
# spaces or a backslash before a newline, or `<br>`) that starts a new sentence:
# the next line begins with an optional opening quote and then a capital letter,
# so a break before lowercase or a digit stays inside the sentence. Each
# boundary is followed by any run of closing forms (brackets, quotes, the curly
# closing quotes, the guillemets, emphasis marks, tildes, footnote markers with
# or without spaces, numeric references (a single number or a comma-separated
# list, with an optional trailing comma), and HTML superscripts in either case,
# with optional attributes, nested inline tags and a spaced close) and then
# whitespace or the end of the page.
# A decimal point, the interior period of an abbreviation, or a single wrapped
# newline is not a boundary; the final period of an abbreviation still is,
# which fails closed. A colon or a spaced dash is a boundary, so an exception
# introduced by one belongs to the next statement and does not count as this
# statement's exception. The cap bounds the scan when a sentence has no
# terminator at all; an exception beyond it does not belong to this generic
# statement.
EXCEPTION_SENTENCE_CAP = 400
SENTENCE_CLOSERS = r"[)\]}>'\"`*_~\u2019\u201d\u00bb\u203a\u3015\u301e]"
# A Markdown hard break is a sentence boundary only when the next line starts
# a new sentence, meaning an optional opening quote and then a capital letter;
# otherwise it is a line break inside the sentence, as in an exception that
# wraps after a code span. The `\s+` flattening below would erase the break, so
# a boundary break becomes a non-whitespace sentinel plus a separator space,
# and the sentinel is both a terminator and a closing form. A non-boundary
# break becomes a single space. The space keeps the sentinel separate from a
# next line that starts at column zero. U+2029 cannot be used because Python's
# `re` counts it as whitespace.
HARD_BREAK = re.compile(r"(?: {2,}|\\)\n|<br\s*/?>", re.IGNORECASE)
HARD_BREAK_SENTINEL = "\ue000"


def _replace_hard_break(match: re.Match[str]) -> str:
    """A boundary break becomes the sentinel; a line break becomes a space."""
    rest = match.string[match.end() :]
    if re.match(r"\s*[`\"'\u201c\u2018]?[A-Z]", rest) is not None:
        return HARD_BREAK_SENTINEL + " "
    return " "
SENTENCE_MARKERS = (
    rf"(?:{SENTENCE_CLOSERS}|\[\^[^\]]*\]|\[\d+(?:\s*,\s*\d+)*,?\s*\]|"
    rf"(?i:<sup(?:\s[^>]*)?>(?:[^<]|<(?!/?sup[\s>])[^>]*>)*</sup\s*>)|"
    rf"{re.escape(HARD_BREAK_SENTINEL)})*"
)
SENTENCE_END = re.compile(
    rf"(?:[.!?;:\u2026]|{re.escape(HARD_BREAK_SENTINEL)}|(?<=\s)[\u2013\u2014])"
    rf"{SENTENCE_MARKERS}(?=\s|$)"
)
# The pattern this guard used before the closing forms above were added. It is
# kept so a fixture can prove the open shapes fail on it and pass on
# `SENTENCE_END`, rather than only asserting the new pattern.
LEGACY_SENTENCE_END = re.compile(r"[.!?;](?=[)\]}'\"`>*_]*\s|$)")

def _flatten_page(page_source: str) -> str:
    """Collapse the page's whitespace, keeping a hard break visible as a sentinel."""
    return re.sub(r"\s+", " ", HARD_BREAK.sub(_replace_hard_break, page_source))


# Inline fixtures, so the checker is proven without the live tree. One page
# folds the baseline rows into the generic 120 s sentence; one names them but
# quotes the wrong preparation value. The harness source is fixed at 300 s.
FAIL_FOLDED_DEADLINE_PAGE = """
The 250-member, small failed/duplicate, rich-object, near-cap and control rows
use a 120 s operation deadline.
"""

FAIL_STALE_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline, except the five
`report --baseline` 250-member rows, which use a 120 s preparation budget and a
300 s operation deadline.
"""

FAIL_ONE_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline, except the five
`report --baseline` 250-member rows, which use a 300 s preparation budget and a
300 s operation deadline.

The smaller arms use a 120 s operation deadline.
"""

PASS_TWO_PLACES_PAGE = """
The 250-member rows use a 120 s operation deadline, except the five
`report --baseline` 250-member rows, which use a 300 s preparation budget and a
300 s operation deadline.

The smaller arms use a 120 s operation deadline, except the five
`report --baseline` 250-member rows, which use a 300 s preparation budget and a
300 s operation deadline.
"""

# The mirror of the adjacent window: the folded first statement sits directly
# before a second statement that carries the exception. A fixed character
# window would let the first borrow the second's exception; own-sentence scope
# must not.
FAIL_ADJACENT_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.
The smaller arms use a 120 s operation deadline, except the five
`report --baseline` 250-member rows, which use a 300 s preparation budget and a
300 s operation deadline.
"""

PASS_ADJACENT_TWO_PLACES_PAGE = """
The 250-member rows use a 120 s operation deadline, except the five
`report --baseline` 250-member rows, which use a 300 s preparation budget and a
300 s operation deadline.
The smaller arms use a 120 s operation deadline, except the five
`report --baseline` 250-member rows, which use a 300 s preparation budget and a
300 s operation deadline.
"""

# A folded statement whose terminator is followed by a closing character still
# ends its sentence: the period is the boundary, not the quote or bracket.
QUOTED_FOLDED_DEADLINE_PAGE = """
The note says "The 250-member rows use a 120 s operation deadline." The smaller
arms use a 120 s operation deadline, except the five `report --baseline`
250-member rows, which use a 300 s preparation budget and a 300 s operation
deadline.
"""

PARENTHETICAL_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline (the default.) The smaller
arms use a 120 s operation deadline, except the five `report --baseline`
250-member rows, which use a 300 s preparation budget and a 300 s operation
deadline.
"""

# The closer run already covered a bracket and a backtick before the extension,
# but no fixture pinned either. The fold must still be reported.
BRACKET_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.] The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

BACKTICK_FOLDED_DEADLINE_PAGE = """
`The 250-member rows use a 120 s operation deadline.` The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

# The closing forms this extension adds. A curly closing quote, a guillemet, a
# footnote marker after the period and a Unicode ellipsis each end the folded
# statement, so the next statement's exception cannot be borrowed.
CURLY_QUOTED_FOLDED_DEADLINE_PAGE = """
The note says “The 250-member rows use a 120 s operation deadline.” The smaller
arms use a 120 s operation deadline, except the five `report --baseline`
250-member rows, which use a 300 s preparation budget and a 300 s operation
deadline.
"""

GUILLEMET_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.» The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

FOOTNOTE_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.[^1] The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.

[^1]: The generic 250-member row deadline.
"""

ELLIPSIS_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline… The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

# Each fixture ends the generic sentence at one closing shape, so the next
# statement's exception cannot be borrowed.
SPACED_FOOTNOTE_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.[^ 1] The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.

[^ 1]: The generic 250-member row deadline.
"""

SECOND_FOOTNOTE_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.[^1][^2] The smaller arms use
a 120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.

[^1]: The generic 250-member row deadline.
[^2]: The generic deadline again.
"""

SINGLE_GUILLEMET_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.› The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

GETA_BRACKET_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.〕 The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

DOUBLE_PRIME_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.〞 The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

STRIKETHROUGH_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.~~ The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

NUMERIC_REFERENCE_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.[1] The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

HTML_SUPERSCRIPT_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.<sup>1</sup> The smaller arms
use a 120 s operation deadline, except the five `report --baseline` 250-member
rows, which use a 300 s preparation budget and a 300 s operation deadline.
"""

# Two closer shapes the earlier set left open: a `<sup>` with any attributes
# (quoted or bare) and a comma-separated numeric reference. Each sits after the
# generic period, so the legacy pattern sees no boundary.
SUP_ATTRIBUTES_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.<sup class="1">1</sup><sup id=ref>2</sup>
The smaller arms use a 120 s operation deadline, except the five
`report --baseline` 250-member rows, which use a 300 s preparation budget and a
300 s operation deadline.
"""

NUMERIC_REFERENCE_LIST_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.[1, 2] The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

# The rendered footnote can be uppercase, carry a nested inline tag, or close
# with a space before the `>`, and a numeric list can end with a trailing comma.
# Each shape ends the generic sentence, so the next statement's exception cannot
# be borrowed.
UPPERCASE_SUP_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.<SUP>1</SUP> The smaller arms
use a 120 s operation deadline, except the five `report --baseline` 250-member
rows, which use a 300 s preparation budget and a 300 s operation deadline.
"""

NESTED_SUP_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.<sup><a href="#fn1">1</a></sup>
The smaller arms use a 120 s operation deadline, except the five
`report --baseline` 250-member rows, which use a 300 s preparation budget and a
300 s operation deadline.
"""

SPACED_SUP_CLOSE_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.<sup>1</sup > The smaller arms
use a 120 s operation deadline, except the five `report --baseline` 250-member
rows, which use a 300 s preparation budget and a 300 s operation deadline.
"""

NUMERIC_REFERENCE_TRAILING_COMMA_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline.[1, 2, ] The smaller arms use
a 120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

COLON_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline: The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

SPACED_DASH_FOLDED_DEADLINE_PAGE = """
The 250-member rows use a 120 s operation deadline — The smaller arms use a
120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline.
"""

# Two trailing spaces before the newline are a Markdown hard break, which the
# whitespace flattening would otherwise erase.
HARD_BREAK_FOLDED_DEADLINE_PAGE = (
    "The 250-member rows use a 120 s operation deadline  \n"
    "The smaller arms use a 120 s operation deadline, except the five "
    "`report --baseline` 250-member rows, which use a 300 s preparation "
    "budget and a 300 s operation deadline.\n"
)

# A period before the hard break is still one boundary, not two. The period
# was already a boundary for the legacy pattern, so this is a control, not a
# shape the legacy pattern misses.
HARD_BREAK_PERIOD_FOLDED_DEADLINE_PAGE = (
    "The 250-member rows use a 120 s operation deadline.  \n"
    "The smaller arms use a 120 s operation deadline, except the five "
    "`report --baseline` 250-member rows, which use a 300 s preparation "
    "budget and a 300 s operation deadline.\n"
)

# A hard break inside the generic statement must not hide it from the word
# patterns: the words are still one sentence, and it has no exception.
HARD_BREAK_IN_GENERIC_DEADLINE_PAGE = (
    "The 250-member rows use a 120 s  \n"
    "operation deadline. The smaller arms use a 120 s operation deadline, "
    "except the five `report --baseline` 250-member rows, which use a 300 s "
    "preparation budget and a 300 s operation deadline.\n"
)

# A break inside the generic statement whose next line starts a capital is a
# boundary, so it becomes a sentinel. The generic words straddle it and only
# the scan copy, where the sentinel is a space, finds the sentence; the page
# still folds the 250-member rows into 120 s.
HARD_BREAK_CAPITAL_IN_GENERIC_DEADLINE_PAGE = (
    "The 250-member rows use a 120 s  \n"
    "Operation deadline. The five `report --baseline` 250-member rows, which "
    "use a 300 s preparation budget and a 300 s operation deadline.\n"
)

# A hard break inside the dedicated exception sentence must not reject valid
# text: the exception is still this statement's own.
HARD_BREAK_IN_EXCEPTION_DEADLINE_PAGE = (
    "The 250-member rows use a 120 s operation deadline, except the five "
    "`report --baseline`  \n250-member rows, which use a 300 s preparation "
    "budget and a 300 s operation deadline.\n"
)

# `<br>` and a backslash break are the other hard-break forms.
BR_TAG_FOLDED_DEADLINE_PAGE = (
    "The 250-member rows use a 120 s operation deadline.<br>"
    "The smaller arms use a 120 s operation deadline, except the five "
    "`report --baseline` 250-member rows, which use a 300 s preparation "
    "budget and a 300 s operation deadline.\n"
)

BACKSLASH_FOLDED_DEADLINE_PAGE = (
    "The 250-member rows use a 120 s operation deadline.\\\n"
    "The smaller arms use a 120 s operation deadline, except the five "
    "`report --baseline` 250-member rows, which use a 300 s preparation "
    "budget and a 300 s operation deadline.\n"
)

FIXTURE_DEADLINES_SOURCE = """
def test_full_set_baseline_250_rows(scale_fixtures):
    _full_set_measure(
        scale_fixtures,
        "fixture",
        root,
        prepare_budget_s=300,
        operation_deadline_s=300,
    )
"""


def _nonzero_literal(node: ast.expr) -> bool:
    """True for a literal number other than zero; `+= 0` records nothing."""
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
        and node.value != 0
    )


def _increments_counter(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.AugAssign)
        and isinstance(statement.op, ast.Add)
        and isinstance(statement.target, ast.Name)
        and statement.target.id in COUNTERS
        and _nonzero_literal(statement.value)
    )


def _appends_problem(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Attribute)
        and statement.value.func.attr == "append"
        and isinstance(statement.value.func.value, ast.Name)
        and statement.value.func.value.id == "problems"
    )


def _records_outcome(statement: ast.stmt | None) -> bool:
    """True when this statement itself counts the citation or reports a problem.

    An `if` does not count: its body runs on one branch only, so it cannot
    account for a `continue` on every path. The guard is written so each
    `continue` is directly preceded by the record it belongs to.
    """
    if statement is None:
        return False
    return _increments_counter(statement) or _appends_problem(statement)


def _statement_blocks(
    loop: ast.AST,
) -> tuple[dict[int, ast.AST], dict[int, tuple[list[ast.stmt], int]]]:
    """Map each statement under the loop to its parent and to its block position."""
    parents: dict[int, ast.AST] = {}
    blocks: dict[int, tuple[list[ast.stmt], int]] = {}
    pending: list[ast.AST] = [loop]
    while pending:
        node = pending.pop()
        for _field, value in ast.iter_fields(node):
            if isinstance(value, list):
                for index, item in enumerate(value):
                    if isinstance(item, ast.stmt):
                        parents[id(item)] = node
                        blocks[id(item)] = (value, index)
                        pending.append(item)
                    elif isinstance(item, ast.AST):
                        parents[id(item)] = node
                        pending.append(item)
            elif isinstance(value, ast.AST):
                parents[id(value)] = node
                pending.append(value)
    return parents, blocks


EXIT_LABELS = {ast.Continue: "continue", ast.Break: "break", ast.Return: "return"}


def _bare_exits(loop: ast.For) -> list[ast.stmt]:
    """Every `continue` without an outcome, plus every `break` and `return`.

    A `continue` is legal when this iteration recorded an outcome first; the
    record must be the previous statement in the same block. A `break` or
    `return` is never legal inside the citation loop: even after recording the
    current citation it drops every remaining citation, and a `return` also
    skips the final `assert not problems`. A `return` after the loop is legal
    and is not visited here.
    """
    _parents, blocks = _statement_blocks(loop)
    offenders: list[ast.stmt] = []
    for node in _walk_own(loop):
        if type(node) not in EXIT_LABELS:
            continue
        if isinstance(node, ast.Continue):
            block, index = blocks[id(node)]
            if index and _records_outcome(block[index - 1]):
                continue
        offenders.append(node)
    return offenders


def _exit_problem(node: ast.stmt, path: str) -> str:
    """The report for one exit, worded by what the exit skips."""
    keyword = EXIT_LABELS[type(node)]
    if keyword == "continue":
        return (
            f"{path}:{node.lineno}: a citation is skipped without being counted "
            f"or reported"
        )
    if keyword == "return":
        return (
            f"{path}:{node.lineno}: a 'return' in the citation loop skips the rest "
            f"of the guard and its final assert"
        )
    return (
        f"{path}:{node.lineno}: a 'break' in the citation loop skips the rest of "
        f"the guard and every remaining citation"
    )


def _incremented_in_loop(loop: ast.For, name: str) -> bool:
    return any(
        isinstance(node, ast.AugAssign)
        and isinstance(node.op, ast.Add)
        and isinstance(node.target, ast.Name)
        and node.target.id == name
        and _nonzero_literal(node.value)
        for node in _walk_own(loop)
    )


NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _branch_truth(test: ast.expr) -> bool | None:
    """The literal truth of a condition, or None when it is not a constant."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = _branch_truth(test.operand)
        return None if inner is None else not inner
    try:
        return bool(ast.literal_eval(test))
    except (ValueError, TypeError):
        return None


def _statically_false(test: ast.expr) -> bool:
    """True for a branch that cannot run: `if False`, `if 0`, `if not True`."""
    return _branch_truth(test) is False


def _statically_empty(test: ast.expr) -> bool:
    """True for a literal iterable with no elements: `()`, `[]`, `""`, `{}`."""
    try:
        value = ast.literal_eval(test)
    except (ValueError, TypeError):
        return False
    return (
        isinstance(value, (str, bytes, list, tuple, dict, set, frozenset))
        and not value
    )


def _child_blocks(node: ast.AST):
    """The statement blocks and expression children under one statement node."""
    for _field, value in ast.iter_fields(node):
        if isinstance(value, list):
            if all(isinstance(item, ast.stmt) for item in value):
                yield value
            else:
                for item in value:
                    if isinstance(item, ast.AST):
                        yield [item]
        elif isinstance(value, ast.AST):
            yield [value]


def _walk_node(node: ast.AST):
    """Yield one reachable node and everything it still runs."""
    if isinstance(node, NESTED_SCOPES):
        return
    if isinstance(node, ast.If):
        truth = _branch_truth(node.test)
        if truth is False:
            yield from _walk_own(node.orelse)
            return
        if truth is True:
            yield from _walk_own(node.body)
            return
    if isinstance(node, ast.While) and _statically_false(node.test):
        yield from _walk_own(node.orelse)
        return
    if isinstance(node, ast.For) and _statically_empty(node.iter):
        yield from _walk_own(node.orelse)
        return
    yield node
    for block in _child_blocks(node):
        yield from _walk_own(block)


def _walk_own(nodes: ast.AST | list[ast.stmt]):
    """Walk the statements this scope can reach, not dead code or a nested scope.

    A guard body is only a guard on the path that runs. A `pytest.skip` inside
    a nested `def`, a nested `class` or under `if False` never runs as part of
    this function, so it cannot stand in for the zero guard. The same holds for
    an assert after a `return` or `raise` in its own block and for the body of
    a `while False` or a `for` over a statically empty literal.
    """
    block = list(nodes) if isinstance(nodes, list) else [nodes]
    for node in block:
        yield from _walk_node(node)
        if isinstance(node, (ast.Return, ast.Raise)):
            return


def _has_zero_guard(function: ast.FunctionDef, loop: ast.For) -> bool:
    """True when a `not <counter>` branch after the loop skips or raises.

    The counter must be incremented inside the citation loop, so a guard on a
    variable that is never updated always skips, and the guard must come after
    the loop so it can see the final count. A guard inside an unused nested
    def, a nested class, or a dead `if False` branch does not count, and neither
    does a skip that only runs inside one of them.
    """
    loop_end = loop.end_lineno or loop.lineno
    for node in _walk_own(function.body):
        if not isinstance(node, ast.If) or not isinstance(node.test, ast.UnaryOp):
            continue
        if not isinstance(node.test.op, ast.Not):
            continue
        if not isinstance(node.test.operand, ast.Name):
            continue
        name = node.test.operand.id
        if name not in GUARD_COUNTERS:
            continue
        if node.lineno <= loop_end:
            continue
        if not _incremented_in_loop(loop, name):
            continue
        for inner in _walk_own(node.body):
            if isinstance(inner, (ast.Raise, ast.Assert)):
                return True
            if (
                isinstance(inner, ast.Call)
                and isinstance(inner.func, ast.Attribute)
                and inner.func.attr in {"skip", "fail"}
                and isinstance(inner.func.value, ast.Name)
                and inner.func.value.id == "pytest"
            ):
                return True
    return False


def _citation_loops(function: ast.FunctionDef) -> list[ast.For]:
    """Every `DOC_CITATION.finditer` loop, matched exactly, not any finditer."""
    loops: list[ast.For] = []
    for node in ast.walk(function):
        if not isinstance(node, ast.For):
            continue
        call = node.iter
        if (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "finditer"
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == "DOC_CITATION"
        ):
            loops.append(node)
    return loops


def _final_assert_problems(
    function: ast.FunctionDef | ast.AsyncFunctionDef, loop: ast.For, path: str
) -> list[str]:
    """The final `assert not problems` must exist and be reachable."""
    loop_end = loop.end_lineno or loop.lineno
    final = None
    for statement in function.body:
        if not isinstance(statement, ast.Assert) or statement.lineno <= loop_end:
            continue
        test = statement.test
        if (
            isinstance(test, ast.UnaryOp)
            and isinstance(test.op, ast.Not)
            and isinstance(test.operand, ast.Name)
            and test.operand.id == "problems"
        ):
            final = statement
            break
    if final is None:
        return [
            f"{path}: {CITATION_TEST} has no final assert on problems after the "
            f"loop, so a recorded problem can still exit green"
        ]
    problems: list[str] = []
    for node in _walk_own(function.body):
        if (
            isinstance(node, (ast.Return, ast.Raise))
            and loop_end < node.lineno < final.lineno
        ):
            problems.append(
                f"{path}:{node.lineno}: a return or raise after the loop and "
                f"before the final assert makes the guard unreachable"
            )
    return problems


def guard_problems(source: str, path: str) -> list[str]:
    """Return every fail-open shape in the citation guard, as `path:line` text."""
    tree = ast.parse(source, filename=path)
    functions = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == CITATION_TEST
    ]
    if not functions:
        return [f"{path}: no {CITATION_TEST} to guard"]
    if len(functions) > 1:
        lines = ", ".join(str(node.lineno) for node in functions)
        return [
            f"{path}: {len(functions)} definitions of {CITATION_TEST} at lines "
            f"{lines}; pytest runs the last one, so a clean decoy can hide a "
            f"fail-open guard"
        ]
    function = functions[0]
    loops = _citation_loops(function)
    if not loops:
        return [f"{path}: {CITATION_TEST} has no DOC_CITATION.finditer loop"]
    if len(loops) > 1:
        return [
            f"{path}:{loop.lineno}: more than one DOC_CITATION.finditer loop; "
            f"the guard must have exactly one"
            for loop in loops[1:]
        ]
    loop = loops[0]
    problems = [_exit_problem(node, path) for node in _bare_exits(loop)]
    if not _has_zero_guard(function, loop):
        problems.append(
            f"{path}: {CITATION_TEST} has no zero-compared guard after the loop "
            f"on a counter the loop increments, so a tree that resolves documents "
            f"but compares no citation passes"
        )
    problems.extend(_final_assert_problems(function, loop, path))
    return problems


def test_docs_contract_guard_fails_closed():
    """Every citation the guard visits records an outcome, never drops it.

    The citation test walks each `token` at `path:line` in the docs. Each visit
    must land in a bucket: compared, filtered by a declared shape rule, excepted
    by the recorded baseline, or reported in `problems`. A bare `continue` is a
    silent fifth bucket, and a `break` or `return` drops every remaining
    citation. The test also has to skip when it saw none, and its final
    `assert not problems` has to exist and be reachable, so an empty, filtered
    or truncated run cannot look green either.
    """
    relative = str(CONTRACT.relative_to(ROOT))
    problems = guard_problems(CONTRACT.read_text(encoding="utf-8"), relative)
    assert not problems, (
        "the citation guard must fail closed: every visited citation must be "
        "counted or reported, and a zero-compared run must skip or fail:\n"
        + "\n".join(problems)
    )

    # The checker is only useful if it rejects the shape it exists to catch. The
    # fixture drops both the counter and the zero guard, so it must report both.
    rejected = guard_problems(FAIL_OPEN_SOURCE, "fixture.py")
    assert "fixture.py:8: a citation is skipped without being counted or reported" in rejected
    assert any("has no zero-compared guard" in problem for problem in rejected)

    zero_guard = (
        "fixture.py: test_doc_citations_resolve_at_declared_base has no "
        "zero-compared guard after the loop on a counter the loop increments, so "
        "a tree that resolves documents but compares no citation passes"
    )

    # A return leaves the loop and the final assert on the same path, and a
    # break drops every remaining citation. Both are silent exits.
    assert guard_problems(FAIL_OPEN_RETURN_SOURCE, "fixture.py") == [
        "fixture.py:7: a 'return' in the citation loop skips the rest of the "
        "guard and its final assert",
        zero_guard,
    ]
    assert guard_problems(FAIL_OPEN_BREAK_SOURCE, "fixture.py") == [
        "fixture.py:7: a 'break' in the citation loop skips the rest of the "
        "guard and every remaining citation",
        zero_guard,
    ]

    # pytest runs the last definition, so a clean decoy must not be allowed to
    # hide a fail-open real guard.
    assert guard_problems(DUPLICATE_GUARD_SOURCE, "fixture.py") == [
        "fixture.py: 2 definitions of test_doc_citations_resolve_at_declared_base "
        "at lines 2, 11; pytest runs the last one, so a clean decoy can hide a "
        "fail-open guard"
    ]

    # A skip in a nested def or class never runs in this function, and a guard
    # whose only skip is behind `if False` never runs either.
    assert guard_problems(NESTED_DEF_GUARD_SOURCE, "fixture.py") == [zero_guard]
    assert guard_problems(NESTED_CLASS_GUARD_SOURCE, "fixture.py") == [zero_guard]
    assert guard_problems(DEAD_GUARD_SOURCE, "fixture.py") == [zero_guard]
    assert guard_problems(TRUTHY_ELSE_GUARD_SOURCE, "fixture.py") == [zero_guard]
    assert guard_problems(LITERAL_FOLD_GUARD_SOURCE, "fixture.py") == [zero_guard]
    assert guard_problems(VACUOUS_ASSERT_SOURCE, "fixture.py") == [
        "fixture.py: test_doc_citations_resolve_at_declared_base has no final "
        "assert on problems after the loop, so a recorded problem can still "
        "exit green"
    ]

    # `compared += 0` adds nothing: it is neither an outcome record nor the
    # increment the zero guard depends on.
    assert guard_problems(ZERO_INCREMENT_SOURCE, "fixture.py") == [
        "fixture.py:8: a citation is skipped without being counted or reported",
        zero_guard,
    ]

    # A return after the loop is legal. A break is not, even when the current
    # citation was recorded first, because it drops the rest.
    assert guard_problems(RETURN_AFTER_LOOP_SOURCE, "fixture.py") == []
    assert guard_problems(RECORDED_BREAK_SOURCE, "fixture.py") == [
        "fixture.py:9: a 'break' in the citation loop skips the rest of the "
        "guard and every remaining citation"
    ]

    # The final assert must exist and must not be preceded by an exit.
    assert guard_problems(NO_FINAL_ASSERT_SOURCE, "fixture.py") == [
        "fixture.py: test_doc_citations_resolve_at_declared_base has no final "
        "assert on problems after the loop, so a recorded problem can still "
        "exit green"
    ]
    assert guard_problems(RETURN_BEFORE_ASSERT_SOURCE, "fixture.py") == [
        "fixture.py:8: a return or raise after the loop and before the final "
        "assert makes the guard unreachable"
    ]
    assert any(
        "2 definitions of test_doc_citations_resolve_at_declared_base" in problem
        for problem in guard_problems(ASYNC_DUPLICATE_SOURCE, "fixture.py")
    )


def _function_named(tree: ast.AST, name: str) -> ast.FunctionDef | None:
    return next(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == name
        ),
        None,
    )


def _row_values(element: ast.expr) -> list[ast.expr] | None:
    """The value expressions of one row, whether a tuple/list or pytest.param."""
    if isinstance(element, (ast.Tuple, ast.List)):
        return list(element.elts)
    if (
        isinstance(element, ast.Call)
        and isinstance(element.func, ast.Attribute)
        and element.func.attr == "param"
    ):
        return list(element.args)
    return None


def _parametrize_table(
    function: ast.FunctionDef, path: str
) -> tuple[list[str], list[tuple], list[str]] | None:
    """The argument names, literal rows and unreadable-row problems."""
    for decorator in function.decorator_list:
        if not isinstance(decorator, ast.Call):
            continue
        if (
            not isinstance(decorator.func, ast.Attribute)
            or decorator.func.attr != "parametrize"
        ):
            continue
        if len(decorator.args) < 2:
            continue
        names, cases = decorator.args[0], decorator.args[1]
        if not isinstance(names, ast.Constant) or not isinstance(names.value, str):
            continue
        if not isinstance(cases, (ast.List, ast.Tuple)):
            continue
        argnames = [name.strip() for name in names.value.split(",")]
        rows: list[tuple] = []
        problems: list[str] = []
        for element in cases.elts:
            values = _row_values(element)
            if values is None:
                problems.append(
                    f"{path}: a row in {BASELINE_ROWS} is not a literal tuple or "
                    f"pytest.param, so it cannot be checked"
                )
                continue
            try:
                rows.append(tuple(ast.literal_eval(value) for value in values))
            except ValueError:
                problems.append(
                    f"{path}: a row in {BASELINE_ROWS} has a non-literal value, "
                    f"so it cannot be checked"
                )
        return argnames, rows, problems
    return None


def _pin_key(node: ast.AST) -> str | None:
    """The string key of `mapping["key"]` or `mapping.get("key")`.

    A `.get("key")` read names the same counter as a subscript, so it is the
    same pin. A defaulted `get("key", fallback)` compares a value that may not
    be the mapping's own, so it is not read as a pin.
    """
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Constant)
        and isinstance(node.slice.value, str)
    ):
        return node.slice.value
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and len(node.args) == 1
        and not node.keywords
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    ):
        return node.args[0].value
    return None


def _counts_read_key(node: ast.AST) -> str | None:
    """The key of a read from an attribute named `counts`, e.g. `head.counts["k"]`.

    `_pin_key` names a mapping access by key alone, which also accepts a dict
    literal such as `{"projection_rows": 8}["projection_rows"]` and any other
    receiver. The owner's row pin must read the scenario counts mapping, so the
    value must be a subscript or `.get` on an attribute named `counts`. The
    scale pins keep reading `facts[...]` through `_pin_key`.
    """
    key = _pin_key(node)
    if key is None:
        return None
    receiver = node.value if isinstance(node, ast.Subscript) else node.func.value
    if isinstance(receiver, ast.Attribute) and receiver.attr == "counts":
        return key
    return None


def _asserted_keys(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> set[str]:
    """Every string key read in a reachable assert, not a comment or a dead branch.

    Only the function's own reachable statements are read. A total under
    `if False:` or in an uncalled nested helper never runs, so it cannot pin
    anything. Both `facts["key"]` and `facts.get("key")` name the counter.
    """
    keys: set[str] = set()
    for node in _walk_own(function.body):
        if not isinstance(node, ast.Assert):
            continue
        for child in ast.walk(node.test):
            key = _pin_key(child)
            if key is not None:
                keys.add(key)
    return keys


def _asserted_int_values(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> dict[str, set[int]]:
    """Every literal int a string key is compared to with `==` in a reachable assert.

    The read and parse splits are checked against the values the test actually
    compares, not against a table copied into this checker. Only a comparison
    that is the whole assert test is a pin: `k == 750 or True` is one operand
    of a `BoolOp`, so the assert cannot fail and records no value. A key
    compared to a name or an expression has no literal value either, so the
    split cannot be summed.
    """
    values: dict[str, set[int]] = {}
    for node in _walk_own(function.body):
        if not isinstance(node, ast.Assert):
            continue
        compare = node.test
        if not isinstance(compare, ast.Compare) or len(compare.ops) != 1:
            continue
        if not isinstance(compare.ops[0], ast.Eq):
            continue
        left, right = compare.left, compare.comparators[0]
        for key_node, value_node in ((left, right), (right, left)):
            key = _pin_key(key_node)
            if key is None:
                continue
            if (
                isinstance(value_node, ast.Constant)
                and isinstance(value_node.value, int)
                and not isinstance(value_node.value, bool)
            ):
                values.setdefault(key, set()).add(value_node.value)
    return values


def _single_int(values: dict[str, set[int]], key: str) -> int | None:
    """The one literal int asserted for a key, or None when it is not pinned once."""
    found = values.get(key, set())
    return next(iter(found)) if len(found) == 1 else None


def _parametrize_calls(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[ast.Call]:
    """Every parametrize decorator on the function, bare or attribute-qualified.

    `@pytest.mark.parametrize(...)` and `@parametrize(...)` are both a table.
    A bare decorator used to be invisible, so a stacked bare table escaped the
    one-decorator guard.
    """
    calls: list[ast.Call] = []
    for decorator in function.decorator_list:
        if not isinstance(decorator, ast.Call):
            continue
        func = decorator.func
        if (isinstance(func, ast.Attribute) and func.attr == "parametrize") or (
            isinstance(func, ast.Name) and func.id == "parametrize"
        ):
            calls.append(decorator)
    return calls


def _parametrized_over_scenarios(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> bool:
    """True when the function's table is exactly `SCENARIOS` or `list(SCENARIOS)`.

    The control row is one entry of `SCENARIOS`. An owner that reads
    `SCENARIOS[0]` in its body, or carries a table over a different constant,
    never runs that row, so its projection tie is not the scenario pin. An
    `indirect` keyword, positional third argument or `**mapping` that is not
    the literal `False` also never runs the rows themselves, so it does not
    bind; a `**mapping` is refused because its keys cannot be read statically.
    """
    for decorator in _parametrize_calls(function):
        if any(keyword.arg is None for keyword in decorator.keywords):
            continue
        if any(
            keyword.arg == "indirect"
            and not (
                isinstance(keyword.value, ast.Constant)
                and keyword.value.value is False
            )
            for keyword in decorator.keywords
        ):
            continue
        if len(decorator.args) >= 3 and not (
            isinstance(decorator.args[2], ast.Constant)
            and decorator.args[2].value is False
        ):
            continue
        if len(decorator.args) >= 2:
            argvalues = decorator.args[1]
        else:
            argvalues = next(
                (
                    keyword.value
                    for keyword in decorator.keywords
                    if keyword.arg == "argvalues"
                ),
                None,
            )
        if argvalues is None:
            continue
        if isinstance(argvalues, ast.Name) and argvalues.id == "SCENARIOS":
            return True
        if (
            isinstance(argvalues, ast.Call)
            and isinstance(argvalues.func, ast.Name)
            and argvalues.func.id == "list"
            and len(argvalues.args) == 1
            and not argvalues.keywords
            and isinstance(argvalues.args[0], ast.Name)
            and argvalues.args[0].id == "SCENARIOS"
        ):
            return True
    return False


def _own_body_asserts(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[ast.Assert]:
    """Asserts on the function's own reachable path, not a nested scope.

    This prunes nested scopes (`def`, `async def`, `class` and `lambda`), the
    `if` branch whose test is statically false, and the `else` of an `if` whose
    test is statically true. A block ends at an unconditional `return` or
    `raise`, so an assert after it is not on this path, and the body of
    `while False` or a statically empty `for` is not walked either.
    """
    return [node for node in _walk_own(function.body) if isinstance(node, ast.Assert)]


def _keys_in_assert(node: ast.Assert) -> set[str]:
    """Every string key read in one assert, so a pin is a comparison, not a comment."""
    keys: set[str] = set()
    for child in ast.walk(node.test):
        key = _pin_key(child)
        if key is not None:
            keys.add(key)
    return keys


def _pins_projection_rows(assert_node: ast.Assert) -> bool:
    """True when the assert's whole test compares `projection_rows` for equality.

    The read must be one side of an `==` at the top level of the assert test,
    and the other side must be a literal non-bool int or the
    `head_projection_rows` attribute. A bare
    `assert counts["projection_rows"]` passes for any non-zero count, a
    `BoolOp` wrapper such as `... == 8 or True` can never fail, a comparison of
    another key pins the wrong counter, and `!=`, `in` or a chained comparison
    does not tie the count to one expected value. The read must be a subscript
    or `.get` on an attribute named `counts`, so a dict literal tautology or a
    read from another receiver does not count.
    """
    compare = assert_node.test
    if not isinstance(compare, ast.Compare):
        return False
    if len(compare.ops) != 1 or not isinstance(compare.ops[0], ast.Eq):
        return False
    for read, expected in (
        (compare.left, compare.comparators[0]),
        (compare.comparators[0], compare.left),
    ):
        if _counts_read_key(read) != "projection_rows":
            continue
        if (
            isinstance(expected, ast.Constant)
            and isinstance(expected.value, int)
            and not isinstance(expected.value, bool)
        ):
            return True
        if (
            isinstance(expected, ast.Attribute)
            and expected.attr == "head_projection_rows"
        ):
            return True
    return False


def _module_level_tests(tree: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """The module-level `test_` functions this guard recognizes.

    A helper such as `_verify(...)` or a `def` nested inside a test is never
    collected, so it cannot own the scenario row even when it asserts the tie.
    Pytest also collects shapes this guard ignores, such as a `Test*` class
    method or a name that only starts with `test`; that is a deliberate
    conservative subset, not everything pytest collects.
    """
    if not isinstance(tree, ast.Module):
        return []
    tests: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for node in tree.body:
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
        ):
            # A later definition with the same name shadows an earlier one in
            # the module namespace pytest collects from.
            tests[node.name] = node
    return list(tests.values())


SKIP_MARKS = frozenset({"skip", "skipif"})


def _skip_mark(function: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """The skip marker on a test, when its body may never run.

    `@pytest.mark.skip`, `@pytest.mark.skipif(...)`, `@mark.skip` and a bare
    `@skip` all withhold the body for the selected run, so such a test cannot
    own the scenario row.
    """
    for decorator in function.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Attribute) and target.attr in SKIP_MARKS:
            return target.attr
        if isinstance(target, ast.Name) and target.id in SKIP_MARKS:
            return target.id
    return None


def _pins_projection_calls(assert_node: ast.Assert, allow_literal: bool) -> bool:
    """True when the assert's whole test ties `projection_calls` for equality.

    The row-side pin already requires a top-level `==`; the calls side is the
    same tie, and the expected value is the `head_projections` attribute, or a
    literal non-bool int only when the test is parametrized over `SCENARIOS`.
    The literal is allowed only there, so an unrelated failure fixture that
    counts its own projections cannot become an owner. A bare read, `!=`, a
    boolean wrapper or a comparison to another field does not own the scenario
    row, even though it mentions `projection_calls`.
    """
    compare = assert_node.test
    if not isinstance(compare, ast.Compare):
        return False
    if len(compare.ops) != 1 or not isinstance(compare.ops[0], ast.Eq):
        return False
    for read, expected in (
        (compare.left, compare.comparators[0]),
        (compare.comparators[0], compare.left),
    ):
        if _counts_read_key(read) != "projection_calls":
            continue
        if isinstance(expected, ast.Attribute) and expected.attr == "head_projections":
            return True
        if allow_literal and (
            isinstance(expected, ast.Constant)
            and isinstance(expected.value, int)
            and not isinstance(expected.value, bool)
        ):
            return True
    return False


def _projection_owners(tree: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Collected tests that own the scenario's `projection_calls` pin.

    Only a module-level `test_` function that this guard recognizes can own the
    row, so a helper such as `_verify(...)`, a nested `def`, a `Test*` class
    method or a `test_` inside a block is not an owner even when it asserts the
    tie. The restriction is deliberate: pytest may collect some of those, but a
    loud no-owner failure is safer than a silent pass. The owner is found by its
    assert, not by a parametrize argument name: an equality between
    `projection_calls` and the scenario's declared `head_projections` is the pin
    the four-object control feeds. A literal expected value counts only when the
    test is parametrized over `SCENARIOS`, so an unrelated failure fixture that
    counts its own projections is not an owner. That keeps a renamed parameter,
    a keyword `argnames` table and an `async def` visible. Other tests that pin
    projection counts on their own failure fixtures do not own the scenario row,
    so they are not owners.
    """
    owners: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for node in _module_level_tests(tree):
        bound = _parametrized_over_scenarios(node)
        if any(
            _pins_projection_calls(assert_node, bound)
            for assert_node in _own_body_asserts(node)
        ):
            owners.append(node)
    return owners


def _scenario_named(tree: ast.AST, name: str) -> ast.Call | None:
    """The `Scenario("<name>", ...)` call, if it exists."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not (isinstance(node.func, ast.Name) and node.func.id == "Scenario"):
            continue
        if not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and first.value == name:
            return node
    return None


def pin_problems(
    scale_source: str,
    scale_path: str,
    decomposition_source: str,
    decomposition_path: str,
) -> list[str]:
    """Return every pinned row that cannot distinguish the cases it lists.

    A split is checked against the literals the test asserts. Both totals are
    required outright: `read_member_manifest` and `parse_manifest_source` must
    each be asserted, so deleting a total fails instead of silently disabling
    the split under it. The read split must add up to `read_member_manifest`,
    the parse split must add up to `parse_manifest_source`, only one
    parametrize table is readable, and a collected module-level `test_`
    function that asserts the scenario's `projection_calls` must compare
    `projection_rows` to a literal non-bool int or the `head_projection_rows`
    attribute. That read must be a subscript or `.get` on an attribute named
    `counts`.
    """
    problems: list[str] = []
    scale_tree = ast.parse(scale_source, filename=scale_path)
    function = _function_named(scale_tree, BASELINE_ROWS)
    if function is None:
        return [f"{scale_path}: no {BASELINE_ROWS} to guard"]

    parametrize_calls = _parametrize_calls(function)
    if len(parametrize_calls) > 1:
        problems.append(
            f"{scale_path}: {BASELINE_ROWS} has {len(parametrize_calls)} "
            f"parametrize decorators; only the first table is read, so a stacked "
            f"table is never checked"
        )

    table = _parametrize_table(function, scale_path)
    if table is None:
        problems.append(
            f"{scale_path}: {BASELINE_ROWS} has no readable parametrize table"
        )
    else:
        argnames, rows, row_problems = table
        problems.extend(row_problems)
        digest_names = [
            name
            for name in argnames
            if name.endswith("sha256") or "digest" in name
        ]
        if "output_bytes" in argnames:
            bytes_index = argnames.index("output_bytes")
            variant_index = argnames.index("variant") if "variant" in argnames else 0
            tables_keys = _asserted_keys(function)
            by_bytes: dict[int, list[tuple[str, tuple]]] = {}
            for row in rows:
                if len(row) <= bytes_index:
                    continue
                by_bytes.setdefault(row[bytes_index], []).append(
                    (str(row[variant_index]), row)
                )
            for value, entries in by_bytes.items():
                if len(entries) < 2:
                    continue
                variants = [name for name, _row in entries]
                if not digest_names:
                    problems.append(
                        f"{scale_path}: variants {variants} all pin output_bytes="
                        f"{value} and the table has no digest column, so the row "
                        f"cannot tell them apart"
                    )
                    continue
                for name in digest_names:
                    index = argnames.index(name)
                    digests = [
                        row[index] if index < len(row) else None
                        for _variant, row in entries
                    ]
                    if any(digest is None for digest in digests):
                        problems.append(
                            f"{scale_path}: variants {variants} all pin "
                            f"output_bytes={value} and {name} has no value, so the "
                            f"row cannot tell them apart"
                        )
                        break
                    if len(set(map(str, digests))) != len(digests):
                        problems.append(
                            f"{scale_path}: variants {variants} all pin "
                            f"output_bytes={value} and {name} does not differ, so "
                            f"the row cannot tell them apart"
                        )
                        break
                else:
                    if not any(name in tables_keys for name in digest_names):
                        problems.append(
                            f"{scale_path}: variants {variants} all pin "
                            f"output_bytes={value} and no digest column is asserted, "
                            f"so the digests are never compared"
                        )

    keys = _asserted_keys(function)
    values = _asserted_int_values(function)
    read_split = {"target_reads", "baseline_reads"}
    if "read_member_manifest" not in keys:
        problems.append(
            f"{scale_path}: {BASELINE_ROWS} does not assert "
            f"read_member_manifest, so the read total is not pinned"
        )
    elif not read_split <= keys:
        missing = [
            key for key in ("target_reads", "baseline_reads") if key not in keys
        ]
        problems.append(
            f"{scale_path}: {BASELINE_ROWS} pins the total read_member_manifest but "
            f"not {' and '.join(missing)}, so any split with the same "
            f"total passes"
        )
    else:
        total = _single_int(values, "read_member_manifest")
        target = _single_int(values, "target_reads")
        baseline = _single_int(values, "baseline_reads")
        if total is None or target is None or baseline is None:
            problems.append(
                f"{scale_path}: {BASELINE_ROWS} reads read_member_manifest, "
                f"target_reads and baseline_reads but does not compare each to "
                f"one literal int, so the split cannot be summed"
            )
        elif target + baseline != total:
            problems.append(
                f"{scale_path}: {BASELINE_ROWS} pins read_member_manifest="
                f"{total} but target_reads + baseline_reads = {target} + "
                f"{baseline} = {target + baseline}, so the split does not sum"
            )
    if "parse_manifest_source" not in keys:
        problems.append(
            f"{scale_path}: {BASELINE_ROWS} does not assert "
            f"parse_manifest_source, so the parse total is not pinned"
        )
    elif read_split <= keys:
        parse_keys = {"parse_manifest_source", "target_parses", "baseline_parses"}
        missing = sorted(parse_keys - keys)
        if missing:
            problems.append(
                f"{scale_path}: {BASELINE_ROWS} pins the read split but not "
                f"{', '.join(missing)}, so a parse split with the same total passes"
            )
        else:
            parse_total = _single_int(values, "parse_manifest_source")
            target_parses = _single_int(values, "target_parses")
            baseline_parses = _single_int(values, "baseline_parses")
            if (
                parse_total is None
                or target_parses is None
                or baseline_parses is None
            ):
                problems.append(
                    f"{scale_path}: {BASELINE_ROWS} reads parse_manifest_source, "
                    f"target_parses and baseline_parses but does not compare each to "
                    f"one literal int, so the split cannot be summed"
                )
            elif target_parses + baseline_parses != parse_total:
                problems.append(
                    f"{scale_path}: {BASELINE_ROWS} pins parse_manifest_source="
                    f"{parse_total} but target_parses + baseline_parses = "
                    f"{target_parses} + {baseline_parses} = "
                    f"{target_parses + baseline_parses}, so the split does not sum"
                )

    decomposition_tree = ast.parse(
        decomposition_source, filename=decomposition_path
    )
    owners = _projection_owners(decomposition_tree)
    if not owners:
        problems.append(
            f"{decomposition_path}: no collected test asserts the scenario "
            f"projection_calls against head_projections, so no test owns "
            f"projection_rows"
        )
    for owner in owners:
        skip_mark = _skip_mark(owner)
        if skip_mark is not None:
            problems.append(
                f"{decomposition_path}: {owner.name} is decorated with "
                f"pytest.mark.{skip_mark}, so it may never run and cannot own "
                f"projection_rows"
            )
            continue
        if not any(_pins_projection_rows(node) for node in _own_body_asserts(owner)):
            problems.append(
                f"{decomposition_path}: {owner.name} pins projection_calls but not "
                f"projection_rows; a second test cannot lend its key"
            )
        if not _parametrized_over_scenarios(owner):
            problems.append(
                f"{decomposition_path}: {owner.name} asserts the scenario "
                f"projection_calls but its parametrize table does not reference "
                f"SCENARIOS, so the control row never runs in the owner"
            )

    control = _scenario_named(decomposition_tree, "report-baseline-edge-four-object")
    if control is None:
        problems.append(
            f"{decomposition_path}: no report-baseline-edge-four-object scenario, "
            f"so no row pins projection_rows"
        )
    else:
        keywords = {kw.arg: kw.value for kw in control.keywords if kw.arg}
        rows_value = keywords.get("head_projection_rows")
        pinned = False
        if rows_value is not None:
            try:
                pinned = ast.literal_eval(rows_value) is not None
            except ValueError:
                pinned = False
        if not pinned:
            problems.append(
                f"{decomposition_path}: the four-object control does not set a "
                f"literal head_projection_rows, so the row-count pin never runs"
            )
    return problems


def test_pin_tables_distinguish_their_cases():
    """A pinned row must separate the cases its own table names.

    The `report --baseline` rows pinned output bytes, total reads and the
    projection count. Two variants shared a byte count, so a status swap
    between them was invisible; the read total did not pin its target and
    baseline split, so a redistribution with the same total passed; and the
    projection count did not record rows, so a projection that dropped an
    identical evidence object was invisible. The bytes need a digest per
    variant, both totals must be asserted outright and their splits must sum,
    `projection_rows` must be compared in the function that asserts the
    scenario's `projection_calls` (found by that assert, not a parameter name),
    and a second stacked parametrize table, bare or qualified, must be reported
    rather than ignored.
    """
    problems = pin_problems(
        SCALE_MEMORY.read_text(encoding="utf-8"),
        str(SCALE_MEMORY.relative_to(ROOT)),
        DECOMPOSITION.read_text(encoding="utf-8"),
        str(DECOMPOSITION.relative_to(ROOT)),
    )
    assert not problems, (
        "a pin must distinguish the cases it lists:\n"
        + "\n".join(f"FAIL: {problem}" for problem in problems)
        + "\nFIX: add a digest per variant, pin both totals and their splits, and "
        "record projection_rows in the function that asserts the scenario "
        "projection_calls"
    )

    # The checker is only useful if it rejects the shape it exists to catch.
    rejected = pin_problems(
        FAIL_OPEN_PIN_SOURCE,
        "scale_fixture.py",
        FAIL_OPEN_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert rejected == [
        "scale_fixture.py: variants ['identical', 're-pathed'] all pin "
        "output_bytes=161424 and the table has no digest column, so the row "
        "cannot tell them apart",
        "scale_fixture.py: test_full_set_baseline_250_rows pins the total "
        "read_member_manifest but not target_reads and baseline_reads, so any "
        "split with the same total passes",
        "decomposition_fixture.py: test_rows pins projection_calls but not "
        "projection_rows; a second test cannot lend its key",
        "decomposition_fixture.py: the four-object control does not set a "
        "literal head_projection_rows, so the row-count pin never runs",
    ]

    unasserted_digest = pin_problems(
        FAIL_OPEN_DIGEST_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert unasserted_digest == [
        "scale_fixture.py: variants ['identical', 're-pathed'] all pin "
        "output_bytes=161424 and no digest column is asserted, so the digests "
        "are never compared"
    ]

    # A row the checker cannot read must be reported, not skipped.
    bare_name = pin_problems(
        BARE_NAME_ROW_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert bare_name == [
        "scale_fixture.py: a row in test_full_set_baseline_250_rows is not a "
        "literal tuple or pytest.param, so it cannot be checked"
    ]

    # A tuple row with a non-literal value must be reported, not skipped.
    non_literal = pin_problems(
        NON_LITERAL_ROW_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert non_literal == [
        "scale_fixture.py: a row in test_full_set_baseline_250_rows has a "
        "non-literal value, so it cannot be checked"
    ]

    # A digest column that does not differ inside a shared-bytes group cannot
    # tell the variants apart, even when it is asserted.
    duplicate_digest = pin_problems(
        DUPLICATE_DIGEST_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert duplicate_digest == [
        "scale_fixture.py: variants ['identical', 're-pathed'] all pin "
        "output_bytes=161424 and output_sha256 does not differ, so the row "
        "cannot tell them apart"
    ]

    # A split with the right keys but the wrong total is accepted today. It
    # must fail with the total and both halves named.
    bad_split = pin_problems(
        BAD_READ_SPLIT_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert bad_split == [
        "scale_fixture.py: test_full_set_baseline_250_rows pins "
        "read_member_manifest=999 but target_reads + baseline_reads = 1 + 1 = 2, "
        "so the split does not sum"
    ]

    # A read split without the parse split lets a parse redistribution pass.
    missing_parse = pin_problems(
        MISSING_PARSE_SPLIT_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert missing_parse == [
        "scale_fixture.py: test_full_set_baseline_250_rows pins the read split "
        "but not baseline_parses, so a parse split with the same total passes"
    ]

    # The parse split's total is the parse count, not the read count.
    bad_parse = pin_problems(
        BAD_PARSE_SPLIT_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert bad_parse == [
        "scale_fixture.py: test_full_set_baseline_250_rows pins "
        "parse_manifest_source=750 but target_parses + baseline_parses = 500 + "
        "249 = 749, so the split does not sum"
    ]

    # projection_rows asserted in a second test no longer lends its key to the
    # scenario runner that pins projection_calls.
    stray_rows = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        STRAY_PROJECTION_ROWS_SOURCE,
        "decomposition_fixture.py",
    )
    assert stray_rows == [
        "decomposition_fixture.py: test_head_rows_match_the_pinned_base pins "
        "projection_calls but not projection_rows; a second test cannot lend "
        "its key"
    ]

    # A second stacked parametrize table is invisible to the first-decorator
    # reader, so its duplicate bytes would never be compared. Report it.
    stacked = pin_problems(
        STACKED_PARAMETRIZE_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert stacked == [
        "scale_fixture.py: test_full_set_baseline_250_rows has 2 parametrize "
        "decorators; only the first table is read, so a stacked table is never "
        "checked"
    ]

    # Removing the read total must fail on its own, not silently switch off the
    # split check underneath it.
    missing_read_total = pin_problems(
        MISSING_READ_TOTAL_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert missing_read_total == [
        "scale_fixture.py: test_full_set_baseline_250_rows does not assert "
        "read_member_manifest, so the read total is not pinned"
    ]

    # The same rule for the parse total.
    missing_parse_total = pin_problems(
        MISSING_PARSE_TOTAL_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert missing_parse_total == [
        "scale_fixture.py: test_full_set_baseline_250_rows does not assert "
        "parse_manifest_source, so the parse total is not pinned"
    ]

    # A bare `@parametrize` stacked under the normal decorator is a second table
    # and must be reported, not silently dropped.
    bare_stacked = pin_problems(
        BARE_PARAMETRIZE_STACKED_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert bare_stacked == [
        "scale_fixture.py: test_full_set_baseline_250_rows has 2 parametrize "
        "decorators; only the first table is read, so a stacked table is never "
        "checked"
    ]

    # No function asserts the scenario projection_calls, so the owner list is
    # empty and the guard must report it rather than pass vacuously.
    no_owner = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        NO_PROJECTION_OWNER_SOURCE,
        "decomposition_fixture.py",
    )
    assert no_owner == [
        "decomposition_fixture.py: no collected test asserts the scenario "
        "projection_calls against head_projections, so no test owns "
        "projection_rows"
    ]

    # The owner is found by the assert: an async def, a renamed parameter and a
    # keyword `argnames` table do not hide it.
    async_owner = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        ASYNC_RENAMED_OWNER_SOURCE,
        "decomposition_fixture.py",
    )
    assert async_owner == [
        "decomposition_fixture.py: test_rows pins projection_calls but not "
        "projection_rows; a second test cannot lend its key"
    ]

    # A total in a dead branch never runs, so it cannot pin the read total.
    dead_branch = pin_problems(
        DEAD_BRANCH_TOTAL_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert dead_branch == [
        "scale_fixture.py: test_full_set_baseline_250_rows does not assert "
        "read_member_manifest, so the read total is not pinned"
    ]

    # A total in an uncalled nested helper is not on the executed path either.
    nested_helper = pin_problems(
        NESTED_HELPER_TOTAL_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert nested_helper == [
        "scale_fixture.py: test_full_set_baseline_250_rows does not assert "
        "read_member_manifest, so the read total is not pinned"
    ]

    # `.get("key")` names the same counter as `facts["key"]`, so the whole
    # table is readable and the valid decomposition stays quiet.
    get_form = pin_problems(
        GET_FORM_TOTALS_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert get_form == []

    # A comparison wrapped in `or True` is one operand of a BoolOp, not the
    # assert's whole test, so the split cannot be summed.
    wrapped = pin_problems(
        BOOLEAN_WRAPPED_SPLIT_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert wrapped == [
        "scale_fixture.py: test_full_set_baseline_250_rows reads "
        "read_member_manifest, target_reads and baseline_reads but does not "
        "compare each to one literal int, so the split cannot be summed"
    ]

    # A dead-branch literal must not stand in for a live non-literal total.
    live_non_literal = pin_problems(
        LIVE_TOTAL_NON_LITERAL_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert live_non_literal == [
        "scale_fixture.py: test_full_set_baseline_250_rows reads "
        "read_member_manifest, target_reads and baseline_reads but does not "
        "compare each to one literal int, so the split cannot be summed"
    ]

    # A defaulted `.get` is not a pin, so the split key is missing.
    defaulted_get = pin_problems(
        DEFAULTED_GET_SPLIT_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert defaulted_get == [
        "scale_fixture.py: test_full_set_baseline_250_rows pins the total "
        "read_member_manifest but not target_reads, so any split with the same "
        "total passes"
    ]

    # An owner that reads SCENARIOS in its body but is not parametrized over
    # the table never runs the control row.
    not_parametrized = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_NOT_PARAMETRIZED_SOURCE,
        "decomposition_fixture.py",
    )
    assert not_parametrized == [
        "decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        "but its parametrize table does not reference SCENARIOS, so the control "
        "row never runs in the owner"
    ]

    # A table over a different constant does not bind the owner to SCENARIOS.
    wrong_table = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_WRONG_TABLE_SOURCE,
        "decomposition_fixture.py",
    )
    assert wrong_table == [
        "decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        "but its parametrize table does not reference SCENARIOS, so the control "
        "row never runs in the owner"
    ]

    # A dead `projection_rows` assert is not an owner pin.
    dead_rows = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_DEAD_ROWS_SOURCE,
        "decomposition_fixture.py",
    )
    assert dead_rows == [
        "decomposition_fixture.py: test_rows pins projection_calls but not "
        "projection_rows; a second test cannot lend its key"
    ]

    # Reading the key is not a pin. A bare truthiness assert, a boolean
    # wrapper, a comparison of another key and a non-equality each read
    # `projection_rows` and still cannot fail on a wrong row count.
    owner_rows_message = (
        "decomposition_fixture.py: test_rows pins projection_calls but not "
        "projection_rows; a second test cannot lend its key"
    )
    for source in (
        OWNER_BARE_ROWS_SOURCE,
        OWNER_OR_TRUE_ROWS_SOURCE,
        OWNER_AND_ROWS_SOURCE,
        OWNER_OTHER_KEY_ROWS_SOURCE,
        OWNER_NOT_EQUAL_ROWS_SOURCE,
        OWNER_IN_ROWS_SOURCE,
        OWNER_WRONG_FIELD_ROWS_SOURCE,
    ):
        weak_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert weak_rows == [owner_rows_message]

    # A module-level helper and a nested def are never collected, so neither
    # can be the owner; with no collected test asserting the tie, the owner
    # list is empty and the guard must say so.
    no_owner_message = (
        "decomposition_fixture.py: no collected test asserts the scenario "
        "projection_calls against head_projections, so no test owns "
        "projection_rows"
    )
    for source in (
        OWNER_MODULE_HELPER_SOURCE,
        OWNER_NESTED_DEF_SOURCE,
        OWNER_NOT_EQUAL_CALLS_SOURCE,
        OWNER_OR_CALLS_SOURCE,
        OWNER_SHADOWED_SOURCE,
        OWNER_LITERAL_CALLS_UNBOUND_SOURCE,
        OWNER_DICT_CALLS_SOURCE,
    ):
        uncollected_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert uncollected_owner == [no_owner_message]

    # An expected side that is a bool, a float, a name, a chain, a negation or
    # a tuple does not tie the row count to the scenario's declared int.
    for source in (
        OWNER_TRUE_ROWS_SOURCE,
        OWNER_FALSE_ROWS_SOURCE,
        OWNER_FLOAT_ROWS_SOURCE,
        OWNER_NAME_ROWS_SOURCE,
        OWNER_CHAINED_ROWS_SOURCE,
        OWNER_NOT_ROWS_SOURCE,
        OWNER_TUPLE_ROWS_SOURCE,
    ):
        unpinned_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert unpinned_rows == [owner_rows_message]

    # Reversed sides, redundant parentheses and `.get("projection_rows")` are
    # the same pin as the live subscript form.
    for source in (
        OWNER_REVERSED_ROWS_SOURCE,
        OWNER_PARENTHESIZED_ROWS_SOURCE,
        OWNER_GET_ROWS_SOURCE,
    ):
        same_pin = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert same_pin == []

    # The live scenario-field shape and a direct literal are the accepted
    # forms: an equality at the top level of the owner's own assert.
    for source in (OWNER_SCENARIO_FIELD_ROWS_SOURCE, VALID_DECOMPOSITION_SOURCE):
        strong_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert strong_rows == []

    # A skipped or skipif-decorated test may never run, so it cannot own the
    # scenario row. The guard names the marker instead of accepting the pin.
    for source, mark in (
        (OWNER_SKIP_SOURCE, "skip"),
        (OWNER_SKIPIF_SOURCE, "skipif"),
    ):
        skipped_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert skipped_owner == [
            f"decomposition_fixture.py: test_rows is decorated with "
            f"pytest.mark.{mark}, so it may never run and cannot own "
            f"projection_rows"
        ]

    # Asserts after a return or raise, and inside `while False` or a `for` over
    # a statically empty literal, never run, so none of them is the rows pin.
    for source in (
        OWNER_RETURN_ROWS_SOURCE,
        OWNER_RAISE_ROWS_SOURCE,
        OWNER_WHILE_FALSE_ROWS_SOURCE,
        OWNER_EMPTY_FOR_ROWS_SOURCE,
    ):
        unreachable_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert unreachable_rows == [owner_rows_message]

    # The rows read must name an attribute called `counts`: a dict-literal read
    # is a tautology, and a read from another receiver is not the counts map.
    for source in (
        OWNER_DICT_LITERAL_ROWS_SOURCE,
        OWNER_OTHER_RECEIVER_ROWS_SOURCE,
    ):
        non_counts_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert non_counts_rows == [owner_rows_message]

    # A literal non-bool int on the calls side ties the count exactly as the
    # declared `head_projections` field does, so it is a valid owner.
    literal_calls = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_LITERAL_CALLS_SOURCE,
        "decomposition_fixture.py",
    )
    assert literal_calls == []

    # A slice, an indirect table and any other token shape is not the binding.
    # Every indirect form must be rejected like `indirect=True`, including the
    # positional third argument and a `**mapping` that can hide the keyword.
    for source in (
        OWNER_SLICED_SCENARIOS_SOURCE,
        OWNER_INDIRECT_SOURCE,
        OWNER_INDIRECT_LIST_SOURCE,
        OWNER_INDIRECT_STRING_SOURCE,
        OWNER_INDIRECT_POSITIONAL_SOURCE,
        OWNER_INDIRECT_MAPPING_SOURCE,
    ):
        not_bound = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert not_bound == [
            "decomposition_fixture.py: test_rows asserts the scenario "
            "projection_calls but its parametrize table does not reference "
            "SCENARIOS, so the control row never runs in the owner"
        ]

    # `list(SCENARIOS)` is the same table and binds the owner.
    list_scenarios = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_LIST_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert list_scenarios == []


def _literal_keyword_values(function: ast.AST, keyword_name: str) -> set[int]:
    """Every literal integer passed as `keyword_name` inside the function."""
    values: set[int] = set()
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if keyword.arg != keyword_name:
                continue
            value = keyword.value
            if (
                isinstance(value, ast.Constant)
                and isinstance(value.value, int)
                and not isinstance(value.value, bool)
            ):
                values.add(value.value)
    return values


def measurement_deadline_problems(
    page_source: str,
    page_path: str,
    scale_source: str,
    scale_path: str,
    sentence_end: re.Pattern[str] = SENTENCE_END,
) -> list[str]:
    """Return every page deadline sentence that disagrees with the harness.

    The page is flattened for scanning, but a Markdown hard break that starts a
    new sentence is first replaced by a non-whitespace sentinel and a separator
    space because the flattening would erase it; a break inside a sentence
    becomes a plain space. `SENTENCE_END` treats the sentinel as both a
    terminator and a closing form, so a period immediately before a hard break
    still ends the sentence.
    """
    tree = ast.parse(scale_source, filename=scale_path)
    function = _function_named(tree, BASELINE_ROWS)
    if function is None:
        return [f"{scale_path}: no {BASELINE_ROWS} whose deadlines can be read"]
    prepare = _literal_keyword_values(function, "prepare_budget_s")
    operation = _literal_keyword_values(function, "operation_deadline_s")
    if len(prepare) != 1 or len(operation) != 1:
        return [
            f"{scale_path}: {BASELINE_ROWS} must declare exactly one literal "
            f"prepare_budget_s and one literal operation_deadline_s, found "
            f"prepare={sorted(prepare)} operation={sorted(operation)}"
        ]
    prepare_value = next(iter(prepare))
    operation_value = next(iter(operation))

    flat = _flatten_page(page_source)
    # The sentinel is a boundary but not a word separator, so the word
    # patterns run on a same-length copy where it is a space.
    scan_text = flat.replace(HARD_BREAK_SENTINEL, " ")
    stated = BASELINE_DEADLINE.findall(scan_text)
    problems: list[str] = []
    if not stated:
        problems.append(
            f"{page_path} has no sentence naming the five `report --baseline` "
            f"250-member rows and their deadlines"
        )
    for pattern in GENERIC_DEADLINES:
        for generic in pattern.finditer(scan_text):
            # Only this statement's own sentence can carry its exception. A
            # folded sentence ends at the first terminator after the generic
            # match, long before an adjacent statement's exception, so it fails.
            tail = flat[generic.end() : generic.end() + EXCEPTION_SENTENCE_CAP]
            sentence_end_match = sentence_end.search(tail)
            sentence = (
                tail[: sentence_end_match.start()] if sentence_end_match else tail
            )
            if BASELINE_DEADLINE.search(sentence) is not None:
                continue
            problems.append(
                f"{page_path} folds the five baseline 250-member rows into the "
                f"generic {generic.group(1)} s sentence "
                f"{generic.group(0)!r}, but {scale_path}::{BASELINE_ROWS} uses "
                f"{prepare_value} s / {operation_value} s"
            )
    for stated_prepare, stated_operation in stated:
        numbers = (
            int(stated_prepare.replace(",", "")),
            int(stated_operation.replace(",", "")),
        )
        if numbers != (prepare_value, operation_value):
            problems.append(
                f"{page_path} says {stated_prepare} s preparation and "
                f"{stated_operation} s operation for the five baseline 250-member "
                f"rows, but {scale_path}::{BASELINE_ROWS} uses {prepare_value} s / "
                f"{operation_value} s"
            )
    return problems


def test_measurement_deadlines_quote_the_harness():
    """The page must quote the deadlines the fixture harness actually uses.

    The five `report --baseline` 250-member rows use a 300 s preparation budget
    and a 300 s operation deadline. The page once folded them into the generic
    120 s sentence for the other 250-member rows, and only a later wording PR
    fixed it with no check behind it. The harness is the owner, so this test
    reads the two constants from the test's AST and requires the page's
    dedicated sentence to quote both, naming the page and the test when it does
    not.
    """
    scale_source = SCALE_MEMORY.read_text(encoding="utf-8")
    scale_path = str(SCALE_MEMORY.relative_to(ROOT))
    page_path = str(SCALE_PAGE.relative_to(ROOT))
    problems = measurement_deadline_problems(
        SCALE_PAGE.read_text(encoding="utf-8"),
        page_path,
        scale_source,
        scale_path,
    )
    assert not problems, (
        "the scale page must quote the harness deadlines:\n"
        + "\n".join(f"FAIL: {problem}" for problem in problems)
    )

    # Inline proof: a page that folds the rows into the generic 120 s sentence
    # is rejected without reading the live tree.
    folded = measurement_deadline_problems(
        FAIL_FOLDED_DEADLINE_PAGE,
        "docs/scale-measurement.md",
        FIXTURE_DEADLINES_SOURCE,
        "tests/test_scale_memory.py",
    )
    assert any("has no sentence naming" in problem for problem in folded)
    assert sum(
        "folds the five baseline 250-member rows" in problem for problem in folded
    ) == 1
    assert all(
        "uses 300 s / 300 s" in problem
        for problem in folded
        if "folds the five baseline 250-member rows" in problem
    )

    # The rule appears twice on the page. Folding only one of the two places
    # must fail, and both places carrying the exception must pass.
    one_folded = measurement_deadline_problems(
        FAIL_ONE_FOLDED_DEADLINE_PAGE,
        "docs/scale-measurement.md",
        FIXTURE_DEADLINES_SOURCE,
        "tests/test_scale_memory.py",
    )
    assert len(one_folded) == 1
    assert "smaller arms use a 120 s operation deadline" in one_folded[0]
    assert "uses 300 s / 300 s" in one_folded[0]

    two_places = measurement_deadline_problems(
        PASS_TWO_PLACES_PAGE,
        "docs/scale-measurement.md",
        FIXTURE_DEADLINES_SOURCE,
        "tests/test_scale_memory.py",
    )
    assert two_places == []

    # Each of the two live statements owns its exception. Folding one place at
    # a time, with the other place left correct, must report exactly that place
    # and not the other.
    live_flat = _flatten_page(SCALE_PAGE.read_text(encoding="utf-8"))
    live_scan = live_flat.replace(HARD_BREAK_SENTINEL, " ")
    live_generics = [
        generic
        for pattern in GENERIC_DEADLINES
        for generic in pattern.finditer(live_scan)
    ]
    assert len(live_generics) >= 2
    for generic in live_generics:
        tail = live_flat[generic.end() : generic.end() + EXCEPTION_SENTENCE_CAP]
        sentence_end = SENTENCE_END.search(tail)
        assert sentence_end is not None
        before = live_scan[: generic.end()]
        after = live_scan[generic.end() + sentence_end.start() :]
        folded = measurement_deadline_problems(
            f"{before}{after}",
            "docs/scale-measurement.md",
            FIXTURE_DEADLINES_SOURCE,
            "tests/test_scale_memory.py",
        )
        assert len(folded) == 1
        assert generic.group(0) in folded[0]
        assert "uses 300 s / 300 s" in folded[0]

    # Adjacent mirror: the first statement is folded and the second carries
    # the exception. A fixed character window accepts that page; own-sentence
    # scope must report the first statement alone.
    adjacent_folded = measurement_deadline_problems(
        FAIL_ADJACENT_FOLDED_DEADLINE_PAGE,
        "docs/scale-measurement.md",
        FIXTURE_DEADLINES_SOURCE,
        "tests/test_scale_memory.py",
    )
    assert len(adjacent_folded) == 1
    assert "250-member rows use a 120 s operation deadline" in adjacent_folded[0]
    assert "smaller arms" not in adjacent_folded[0]

    # A terminator followed by a closing quote or bracket is still a sentence
    # end, so the next statement's exception cannot be borrowed.
    for page in (QUOTED_FOLDED_DEADLINE_PAGE, PARENTHETICAL_FOLDED_DEADLINE_PAGE):
        closed_folded = measurement_deadline_problems(
            page,
            "docs/scale-measurement.md",
            FIXTURE_DEADLINES_SOURCE,
            "tests/test_scale_memory.py",
        )
        assert len(closed_folded) == 1
        assert "250-member rows use a 120 s operation deadline" in closed_folded[0]
    adjacent_two_places = measurement_deadline_problems(
        PASS_ADJACENT_TWO_PLACES_PAGE,
        "docs/scale-measurement.md",
        FIXTURE_DEADLINES_SOURCE,
        "tests/test_scale_memory.py",
    )
    assert adjacent_two_places == []

    # Every closing form ends the folded statement. `]` and a backtick were
    # already in the closer run and are pinned here; the curly quote, guillemet,
    # footnote marker and ellipsis are the shapes that used to fail open.
    def folded_count(page: str, pattern: re.Pattern[str]) -> int:
        found = measurement_deadline_problems(
            page,
            "docs/scale-measurement.md",
            FIXTURE_DEADLINES_SOURCE,
            "tests/test_scale_memory.py",
            sentence_end=pattern,
        )
        return sum("folds the five baseline 250-member rows" in p for p in found)

    for page in (BRACKET_FOLDED_DEADLINE_PAGE, BACKTICK_FOLDED_DEADLINE_PAGE):
        # Handled before this change, so both patterns must report the fold.
        assert folded_count(page, LEGACY_SENTENCE_END) == 1
        assert folded_count(page, SENTENCE_END) == 1

    for page in (
        CURLY_QUOTED_FOLDED_DEADLINE_PAGE,
        GUILLEMET_FOLDED_DEADLINE_PAGE,
        FOOTNOTE_FOLDED_DEADLINE_PAGE,
        ELLIPSIS_FOLDED_DEADLINE_PAGE,
    ):
        # The old pattern sees no sentence end and borrows the next statement's
        # exception, so it reports zero; the extended pattern reports one.
        assert folded_count(page, LEGACY_SENTENCE_END) == 0
        assert folded_count(page, SENTENCE_END) == 1

    # Each fixture must report exactly the folded statement and nothing else.
    for page in (
        BRACKET_FOLDED_DEADLINE_PAGE,
        BACKTICK_FOLDED_DEADLINE_PAGE,
        CURLY_QUOTED_FOLDED_DEADLINE_PAGE,
        GUILLEMET_FOLDED_DEADLINE_PAGE,
        FOOTNOTE_FOLDED_DEADLINE_PAGE,
        ELLIPSIS_FOLDED_DEADLINE_PAGE,
    ):
        closed = measurement_deadline_problems(
            page,
            "docs/scale-measurement.md",
            FIXTURE_DEADLINES_SOURCE,
            "tests/test_scale_memory.py",
        )
        assert len(closed) == 1
        assert "250-member rows use a 120 s operation deadline" in closed[0]
        assert "smaller arms" not in closed[0]

    # The closer shapes the earlier extension left open, plus the attribute and
    # comma-list forms. Each fixture must report exactly its own fold, and the
    # legacy pattern must report none.
    extended_closer_pages = (
        SPACED_FOOTNOTE_FOLDED_DEADLINE_PAGE,
        SECOND_FOOTNOTE_FOLDED_DEADLINE_PAGE,
        SINGLE_GUILLEMET_FOLDED_DEADLINE_PAGE,
        GETA_BRACKET_FOLDED_DEADLINE_PAGE,
        DOUBLE_PRIME_FOLDED_DEADLINE_PAGE,
        STRIKETHROUGH_FOLDED_DEADLINE_PAGE,
        NUMERIC_REFERENCE_FOLDED_DEADLINE_PAGE,
        HTML_SUPERSCRIPT_FOLDED_DEADLINE_PAGE,
        SUP_ATTRIBUTES_FOLDED_DEADLINE_PAGE,
        NUMERIC_REFERENCE_LIST_FOLDED_DEADLINE_PAGE,
        UPPERCASE_SUP_FOLDED_DEADLINE_PAGE,
        NESTED_SUP_FOLDED_DEADLINE_PAGE,
        SPACED_SUP_CLOSE_FOLDED_DEADLINE_PAGE,
        NUMERIC_REFERENCE_TRAILING_COMMA_FOLDED_DEADLINE_PAGE,
        COLON_FOLDED_DEADLINE_PAGE,
        SPACED_DASH_FOLDED_DEADLINE_PAGE,
        HARD_BREAK_FOLDED_DEADLINE_PAGE,
        BR_TAG_FOLDED_DEADLINE_PAGE,
        BACKSLASH_FOLDED_DEADLINE_PAGE,
    )
    for page in extended_closer_pages:
        assert folded_count(page, LEGACY_SENTENCE_END) == 0
        assert folded_count(page, SENTENCE_END) == 1
        closed = measurement_deadline_problems(
            page,
            "docs/scale-measurement.md",
            FIXTURE_DEADLINES_SOURCE,
            "tests/test_scale_memory.py",
        )
        assert len(closed) == 1
        assert "250-member rows use a 120 s operation deadline" in closed[0]
        assert "smaller arms" not in closed[0]

    # The extension must not swallow ordinary text. An unclosed `<sup`, a
    # `<supx>` tag, a bracketed word, an unclosed numeric list and a decimal are
    # not closers, so the period before one does not end the sentence; the
    # legacy pattern agrees, so this is the existing behavior, not a new
    # boundary.
    for text in (
        'The rows use a 120 s deadline.<sup class="1">1 and the text runs on',
        "The rows use a 120 s deadline.[note] and the text runs on",
        "The rows use a 120 s deadline.<supx>1</sup> and the text runs on",
        "The rows use a 120 s deadline.[1,2 and the text runs on",
        "The rows use a 120 s deadline.[1.5] and the text runs on",
    ):
        assert LEGACY_SENTENCE_END.search(text) is None
        assert SENTENCE_END.search(text) is None

    # A period immediately before a hard break is one boundary, not two, and
    # the period is the boundary the search finds, not the sentinel. The
    # flattened page carries the sentinel after the period, and dropping the
    # sentinel from the closing-form run makes the sentinel the first boundary
    # character instead. The period already closed this page for the legacy
    # pattern, so it is a control.
    period_break = HARD_BREAK_PERIOD_FOLDED_DEADLINE_PAGE
    period_flat = _flatten_page(period_break)
    period_match = SENTENCE_END.search(period_flat)
    assert period_match is not None
    assert period_flat[period_match.start()] == "."
    assert period_flat[period_match.start() + 1] == HARD_BREAK_SENTINEL
    without_sentinel_markers = SENTENCE_MARKERS.replace(
        "|" + re.escape(HARD_BREAK_SENTINEL), ""
    )
    assert without_sentinel_markers != SENTENCE_MARKERS
    without_sentinel_end = re.compile(
        rf"(?:[.!?;:\u2026]|{re.escape(HARD_BREAK_SENTINEL)}|"
        rf"(?<=\s)[\u2013\u2014]){without_sentinel_markers}(?=\s|$)"
    )
    sentinel_match = without_sentinel_end.search(period_flat)
    assert sentinel_match is not None
    assert period_flat[sentinel_match.start()] == HARD_BREAK_SENTINEL
    closed_period_break = measurement_deadline_problems(
        period_break,
        "docs/scale-measurement.md",
        FIXTURE_DEADLINES_SOURCE,
        "tests/test_scale_memory.py",
    )
    assert len(closed_period_break) == 1

    # A break inside the generic statement is still one sentence with no
    # exception, so the fold is reported; a break inside the exception is
    # still this statement's own exception, so nothing is reported.
    in_generic = measurement_deadline_problems(
        HARD_BREAK_IN_GENERIC_DEADLINE_PAGE,
        "docs/scale-measurement.md",
        FIXTURE_DEADLINES_SOURCE,
        "tests/test_scale_memory.py",
    )
    assert len(in_generic) == 1
    assert "folds the five baseline" in in_generic[0]
    in_exception = measurement_deadline_problems(
        HARD_BREAK_IN_EXCEPTION_DEADLINE_PAGE,
        "docs/scale-measurement.md",
        FIXTURE_DEADLINES_SOURCE,
        "tests/test_scale_memory.py",
    )
    assert in_exception == []

    # A boundary break inside the generic statement leaves a sentinel where a
    # word separator belongs. Only the scan copy, which turns the sentinel into
    # a space, can find the generic words; reverting the copy to the flattened
    # text makes this page report no fold.
    capital_break = measurement_deadline_problems(
        HARD_BREAK_CAPITAL_IN_GENERIC_DEADLINE_PAGE,
        "docs/scale-measurement.md",
        FIXTURE_DEADLINES_SOURCE,
        "tests/test_scale_memory.py",
    )
    assert len(capital_break) == 1
    assert "folds the five baseline 250-member rows" in capital_break[0]
    assert "120 s" in capital_break[0]

    # A dedicated sentence with the wrong numbers is reported stale, naming
    # both files.
    stale = measurement_deadline_problems(
        FAIL_STALE_DEADLINE_PAGE,
        "docs/scale-measurement.md",
        FIXTURE_DEADLINES_SOURCE,
        "tests/test_scale_memory.py",
    )
    assert stale == [
        "docs/scale-measurement.md says 120 s preparation and 300 s operation "
        "for the five baseline 250-member rows, but tests/test_scale_memory.py::"
        "test_full_set_baseline_250_rows uses 300 s / 300 s"
    ]

    # The constants are the harness contract; a function that does not declare
    # both fails loudly instead of passing on an empty read.
    unreadable = measurement_deadline_problems(
        FAIL_FOLDED_DEADLINE_PAGE,
        "docs/scale-measurement.md",
        "def test_full_set_baseline_250_rows():\n    pass\n",
        "tests/test_scale_memory.py",
    )
    assert unreadable == [
        "tests/test_scale_memory.py: test_full_set_baseline_250_rows must "
        "declare exactly one literal prepare_budget_s and one literal "
        "operation_deadline_s, found prepare=[] operation=[]"
    ]
