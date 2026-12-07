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
import builtins
import re
from collections.abc import Callable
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

# A non-pytest `.skip` and a raise caught by a typed handler do not end the
# block, so the `continue` after them must still be reported.
SUPPRESSING_EXIT_GUARD_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        token = match.group(1)
        tree.skip(path)
        continue
    if not seen:
        pytest.skip("nothing to check")
    assert not problems
'''

TRY_RAISE_GUARD_SOURCE = '''
def test_doc_citations_resolve_at_declared_base():
    seen = 0
    problems: list[str] = []
    for match in DOC_CITATION.finditer(text):
        token = match.group(1)
        try:
            raise LookupError
        except LookupError:
            pass
        continue
    if not seen:
        pytest.skip("nothing to check")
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

SCALE_MODULE_TEST_FALSE_SOURCE = "__test__ = False\n" + VALID_SCALE_SOURCE

SCALE_REBOUND_SKIP_SOURCE = (
    VALID_SCALE_SOURCE
    + '\ntest_full_set_baseline_250_rows = pytest.mark.skip(reason="late")(\n'
    '    test_full_set_baseline_250_rows\n)\n'
)

SCALE_FOR_TARGET_SOURCE = (
    VALID_SCALE_SOURCE
    + "\nfor test_full_set_baseline_250_rows in [None]:\n    pass\n"
)

SCALE_GLOBAL_DEL_SOURCE = (
    VALID_SCALE_SOURCE
    + "\ndef _hide():\n    global test_full_set_baseline_250_rows\n"
    "    del test_full_set_baseline_250_rows\n_hide()\n"
)

SCALE_NESTED_DEF_REBIND_SOURCE = (
    VALID_SCALE_SOURCE
    + "\nif True:\n    def test_full_set_baseline_250_rows():\n        pass\n"
)
SCALE_ASYNC_DEF_SOURCE = (
    VALID_SCALE_SOURCE
    + "\nasync def test_full_set_baseline_250_rows():\n    pass\n"
)
SCALE_NESTED_DEF_SOURCE = (
    "if False:\n"
    + "\n".join("    " + line for line in VALID_SCALE_SOURCE.splitlines())
    + "\n"
)
SCALE_SYSMODULES_ATTR_SOURCE = (
    VALID_SCALE_SOURCE
    + "\nimport sys\nsys.modules[__name__].test_full_set_baseline_250_rows = None\n"
)

SCALE_MODULE_TEST_ZERO_SOURCE = "__test__ = 0\n" + VALID_SCALE_SOURCE
SCALE_IMPORTLIB_AS_SOURCE = (
    VALID_SCALE_SOURCE
    + "\nimport importlib as il\n"
    + "il.import_module(__name__).__test__ = False\n"
)
SCALE_CLASS_SLICE_THEN_LOCAL_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_SCALE_SOURCE
    + "\nclass H:\n    pytestmark[:] = [pytest.mark.skip]\n    pytestmark = None\n"
)
SCALE_PYTESTMARK_WALRUS_ASSIGN_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_SCALE_SOURCE
    + "\n_hidden = (pytestmark := [pytest.mark.skip])\n"
)
SCALE_PYTESTMARK_SETATTR_CONCAT_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_SCALE_SOURCE
    + '\nMOD = sys.modules[__name__]\n'
    + 'setattr(MOD, "pytest" + "mark", [pytest.mark.skip])\n'
)
SCALE_MODULE_IF_CLASS_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_SCALE_SOURCE
    + "\nif True:\n    class C:\n        pytestmark.append(pytest.mark.skip)\n"
)
SCALE_HELPER_LOCAL_NESTED_GLOBAL_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_SCALE_SOURCE
    + "\ndef h():\n    pytestmark = []\n    def inner():\n"
    + "        global pytestmark\n"
    + "        pytestmark.append(pytest.mark.skip)\n    inner()\nh()\n"
)
SCALE_PYTESTMARK_GLOBALS_ITEM_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_SCALE_SOURCE
    + '\nglobals()["pytestmark"].append(pytest.mark.skip)\n'
)
SCALE_CLASS_LOCAL_IF_DEF_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_SCALE_SOURCE
    + "\nclass H:\n    pytestmark = []\n    if True:\n"
    + "        def m(): pytestmark.append(pytest.mark.skip)\n        m()\n"
)
SCALE_HELPER_COMP_STORE_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_SCALE_SOURCE
    + "\ndef _h():\n    [0 for pytestmark in []]\n"
    + "    pytestmark.append(pytest.mark.skip)\n_h()\n"
)
SCALE_CLASS_LOCAL_LISTCOMP_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_SCALE_SOURCE
    + "\nclass H:\n    pytestmark = []\n"
    + "    y = [pytestmark.append(pytest.mark.skip) for _ in [1]]\n"
)
SCALE_LAMBDA_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_SCALE_SOURCE
    + "\n_f = lambda: pytestmark.append(pytest.mark.skip)\n_f()\n"
)
SCALE_CLASS_APPEND_PYTESTMARK_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_SCALE_SOURCE
    + "\nclass Holder:\n    pytestmark.append(pytest.mark.skip)\n"
)
SCALE_HELPER_GLOBALS_TEST_SOURCE = (
    'def _hide():\n    globals()["__test__"] = False\n_hide()\n'
    + VALID_SCALE_SOURCE
)
SCALE_PYTESTMARK_SETDEFAULT_SOURCE = (
    'globals().setdefault("pytestmark", [pytest.mark.skip])\n'
    + VALID_SCALE_SOURCE
)
SCALE_MODULE_HANDLE_ATTR_SOURCE = (
    VALID_SCALE_SOURCE
    + "\nimport sys\nMOD = sys.modules[__name__]\nMOD.__test__ = False\n"
)
SCALE_FOR_DEAD_BREAK_RETURN_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    for _ in [1]:\n        if False:\n            break\n        return\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_WHILE_DEAD_BREAK_SKIP_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    while True:\n        if 0:\n            break\n'
    '        pytest.skip("no rows")\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_FOR_ASSIGN_EXIT_BREAK_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    for _ in [1]:\n        x = pytest.skip("no rows")\n        break\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_TRY_RETURN_BREAK_REJECTS_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    while True:\n        try:\n            f()\n            break\n'
    '        except ValueError:\n            pass\n        return\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_TRY_CONTINUE_ACCEPT_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    while True:\n        try:\n            f()\n            break\n'
    '        except ValueError:\n            continue\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_TRY_RETURN_BREAK_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    for _ in [1]:\n        try:\n            return\n            break\n'
    '        except BaseException:\n            pass\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_TRY_LITERAL_EMPTY_BREAK_ELSE_RETURN_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    for _ in [1]:\n        try:\n            x = 1\n'
    '        except BaseException:\n            break\n        else:\n            return\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_MATCH_FALSE_GUARD_BREAK_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    while True:\n        match 1:\n            case _ if False:\n'
    '                break\n        return\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_FOR_TRY_SKIP_EXCEPT_VALUE_BREAK_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    for _ in [1]:\n        try:\n            pytest.skip("no rows")\n'
    '        except ValueError:\n            break\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_HELPER_GLOBAL_TEST_SOURCE = (
    VALID_SCALE_SOURCE
    + "\ndef _hide():\n    global __test__\n    __test__ = False\n_hide()\n"
)
SCALE_WHILE_ASSIGN_EXIT_BREAK_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    while True:\n        x = pytest.skip("no rows")\n        break\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_TRY_SKIP_EXCEPT_FAILED_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    try:\n        pytest.skip("no rows")\n    except Failed:\n        pass\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_FOR_ELSE_SKIP_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    for _ in [1]:\n        pass\n    else:\n        pytest.skip("no rows")\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_NAMESPACE_HANDLE_SOURCE = (
    "G = globals()\n"
    + VALID_SCALE_SOURCE
    + "\nG.update(test_full_set_baseline_250_rows=None)\n"
)
SCALE_CLASS_BODY_SKIP_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    class Inner:\n        pytest.skip("no rows")\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_DEF_DEFAULT_SKIP_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    def inner(value=pytest.skip("no rows")):\n        pass\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)

SCALE_ROW_SKIP_SOURCE = VALID_SCALE_SOURCE.replace(
    '[("identical", 161_424, 500, "a"), ("re-pathed", 161_424, 500, "b")]',
    '[pytest.param("identical", 161_424, 500, "a", marks=pytest.mark.skip(reason="row")), '
    '("re-pathed", 161_424, 500, "b")]',
    1,
)

SCALE_ROW_ALIAS_SKIP_SOURCE = (
    "SKIP = pytest.mark.skip\n"
    + VALID_SCALE_SOURCE.replace(
        '[("identical", 161_424, 500, "a"), ("re-pathed", 161_424, 500, "b")]',
        '[pytest.param("identical", 161_424, 500, "a", marks=SKIP), '
        '("re-pathed", 161_424, 500, "b")]',
        1,
    )
)
SCALE_ROW_GETATTR_SKIP_SOURCE = VALID_SCALE_SOURCE.replace(
    '[("identical", 161_424, 500, "a"), ("re-pathed", 161_424, 500, "b")]',
    '[pytest.param("identical", 161_424, 500, "a", '
    'marks=getattr(pytest.mark, "skip")), '
    '("re-pathed", 161_424, 500, "b")]',
    1,
)
SCALE_ROW_LIST_SKIP_SOURCE = (
    "MARKS = [pytest.mark.skip]\n"
    + VALID_SCALE_SOURCE.replace(
        '[("identical", 161_424, 500, "a"), ("re-pathed", 161_424, 500, "b")]',
        '[pytest.param("identical", 161_424, 500, "a", marks=MARKS), '
        '("re-pathed", 161_424, 500, "b")]',
        1,
    )
)

SCALE_ROW_STAR_MARKS_SOURCE = VALID_SCALE_SOURCE.replace(
    '[("identical", 161_424, 500, "a"), ("re-pathed", 161_424, 500, "b")]',
    '[pytest.param("identical", 161_424, 500, "a", '
    '**{"marks": pytest.mark.skip}), ("re-pathed", 161_424, 500, "b")]',
    1,
)
SCALE_ROW_XFAIL_SOURCE = VALID_SCALE_SOURCE.replace(
    '[("identical", 161_424, 500, "a"), ("re-pathed", 161_424, 500, "b")]',
    '[pytest.param("identical", 161_424, 500, "a", '
    'marks=pytest.mark.xfail(run=False)), ("re-pathed", 161_424, 500, "b")]',
    1,
)
SCALE_ROW_SKIPIF_SOURCE = VALID_SCALE_SOURCE.replace(
    '[("identical", 161_424, 500, "a"), ("re-pathed", 161_424, 500, "b")]',
    '[pytest.param("identical", 161_424, 500, "a", '
    'marks=pytest.mark.skipif(True, reason="row")), '
    '("re-pathed", 161_424, 500, "b")]',
    1,
)

# A hiding mark on the scale module is as fatal as one on the decomposition
# module: the scale fixture may not run, so its pins cannot be verified.
SKIPPED_SCALE_SOURCE = (
    'pytestmark = pytest.mark.skip(reason="whole module is skipped")\n'
    + VALID_SCALE_SOURCE
)
XFAILED_SCALE_MODULE_SOURCE = (
    'pytestmark = pytest.mark.xfail(reason="whole module is expected to fail")\n'
    + VALID_SCALE_SOURCE
)
SKIPPED_SCALE_FUNCTION_SOURCE = (
    '@pytest.mark.skip(reason="scale function is skipped")\n' + VALID_SCALE_SOURCE
)
SCALE_ALIAS_SKIP_SOURCE = (
    'full_set = pytest.mark.skip(reason="alias")\n'
    + VALID_SCALE_SOURCE.replace(
        "@pytest.mark.parametrize", "@full_set\n@pytest.mark.parametrize", 1
    )
)
SCALE_ALIAS_XFAIL_SOURCE = (
    'full_set = pytest.mark.xfail(run=False)\n'
    + VALID_SCALE_SOURCE.replace(
        "@pytest.mark.parametrize", "@full_set\n@pytest.mark.parametrize", 1
    )
)
SCALE_ALIAS_SKIPIF_TRUE_SOURCE = (
    'full_set = pytest.mark.skipif(True, reason="alias")\n'
    + VALID_SCALE_SOURCE.replace(
        "@pytest.mark.parametrize", "@full_set\n@pytest.mark.parametrize", 1
    )
)

SCALE_ALIAS_SKIPIF_SPLAT_SOURCE = (
    'CONDS = (True,)\n'
    'full_set = pytest.mark.skipif(*CONDS, reason="alias")\n'
    + VALID_SCALE_SOURCE.replace(
        "@pytest.mark.parametrize", "@full_set\n@pytest.mark.parametrize", 1
    )
)

SCALE_ALIAS_WITH_ARGS_SKIPIF_SOURCE = (
    'full_set = pytest.mark.skipif(True, reason="alias").with_args(False)\n'
    + VALID_SCALE_SOURCE.replace(
        "@pytest.mark.parametrize", "@full_set\n@pytest.mark.parametrize", 1
    )
)

SCALE_GETATTR_WITH_ARGS_SKIPIF_SOURCE = VALID_SCALE_SOURCE.replace(
    "@pytest.mark.parametrize",
    '@getattr(pytest.mark, "skipif")(True).with_args(False)\n'
    "@pytest.mark.parametrize",
    1,
)

SCALE_ALIAS_CALL_SOURCE = (
    'full_set = pytest.mark.skipif(platform.system() != "linux", reason="linux")\n'
    + VALID_SCALE_SOURCE.replace(
        "@pytest.mark.parametrize", "@full_set(True)\n@pytest.mark.parametrize", 1
    )
)
SCALE_ALIAS_WITH_ARGS_DECORATOR_SOURCE = (
    'full_set = pytest.mark.skipif(platform.system() != "linux", reason="linux")\n'
    + VALID_SCALE_SOURCE.replace(
        "@pytest.mark.parametrize",
        "@full_set.with_args(True)\n@pytest.mark.parametrize",
        1,
    )
)
SCALE_SKIPIF_CALL_CHAIN_SOURCE = VALID_SCALE_SOURCE.replace(
    "@pytest.mark.parametrize",
    '@pytest.mark.skipif(False, reason="r")(True)\n@pytest.mark.parametrize',
    1,
)
SCALE_PARAMETRIZE_WITH_ARGS_ALIAS_SOURCE = (
    'parametrize = pytest.mark.skipif(True).with_args(False)\n'
    + VALID_SCALE_SOURCE.replace("@pytest.mark.parametrize", "@parametrize", 1)
)
SCALE_DIRECT_WITH_ARGS_SKIPIF_SOURCE = VALID_SCALE_SOURCE.replace(
    "@pytest.mark.parametrize",
    "@pytest.mark.skipif(True).with_args(False)\n@pytest.mark.parametrize",
    1,
)
XFAILED_SCALE_FUNCTION_SOURCE = (
    '@pytest.mark.xfail(run=False)\n' + VALID_SCALE_SOURCE
)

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

# A total whose assert sits in a handler that can catch AssertionError never
# fails the test, so it cannot pin the read total. The same exclusion must hold
# for every other key the total reader collects, or a swallowed read total would
# still stand in for the pin.
SWALLOWED_READ_TOTAL_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    try:
        assert facts["read_member_manifest"] == 750
    except AssertionError:
        pass
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# The same read total in a `try/except* AssertionError`: a bare assert raises a
# plain AssertionError, so the `except*` handler catches it and cancels the pin.
SWALLOWED_READ_TOTAL_EXCEPT_STAR_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    try:
        assert facts["read_member_manifest"] == 750
    except* AssertionError:
        pass
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# `contextlib.suppress(AssertionError)` is the context form of the same catcher.
SWALLOWED_READ_TOTAL_SUPPRESS_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    with contextlib.suppress(AssertionError):
        assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# A store on `builtins` can rewrite `open`, so a bare `open(...)` context is no
# longer a known control even when its argument is not a catcher.
SCALE_BUILTINS_STORE_TOTAL_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "builtins.open = contextlib.suppress\n"
    + VALID_SCALE_SOURCE.replace(
        '    assert facts["read_member_manifest"] == 750',
        "    with open(ValueError):\n"
        '        assert facts["read_member_manifest"] == 750',
        1,
    )
)

# A swallowed parse total cannot pin the parse count either.
SWALLOWED_PARSE_TOTAL_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    try:
        assert facts["parse_manifest_source"] == 750
    except AssertionError:
        pass
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# The key is read by a live assert, but its only literal is inside the handler.
# The swallowed literal must not lend the split a value it never pins.
SWALLOWED_SPLIT_LITERAL_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    assert facts["read_member_manifest"] == 750
    assert facts["target_reads"] == expected_reads
    assert facts["baseline_reads"] == 250
    try:
        assert facts["target_reads"] == 500
    except AssertionError:
        pass
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# A `ValueError` handler cannot catch an AssertionError, so the read total in
# it is a live pin and the whole table stays accepted.
SWALLOWED_READ_TOTAL_VALUE_ERROR_CONTROL_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [("identical", 161_424, 500, "a")],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):
    facts = {}
    try:
        assert facts["read_member_manifest"] == 750
    except ValueError:
        pass
    assert facts["target_reads"] == 500
    assert facts["baseline_reads"] == 250
    assert facts["parse_manifest_source"] == 750
    assert facts["target_parses"] == 500
    assert facts["baseline_parses"] == 250
    assert facts["output_sha256"] == "a"
'''

# The digest key is read by `_asserted_keys` alone, not by the literal reader,
# so a swallowed digest assert isolates the key filter: without it the two
# shared-byte variants have no asserted digest column.
SWALLOWED_DIGEST_SOURCE = '''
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
    try:
        assert facts["output_sha256"] == "a"
    except AssertionError:
        pass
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

# The counts receiver must be a name the owning test binds. An unbound name
# and a module-level object own nothing, while a parameter and the live local
# `head` do. The `.get` spelling is the same read as a subscript.
# The attribute form `head.counts.projection_rows` is a deliberate refusal:
# the guard does not resolve attribute values, so the subscript form is needed.
OWNER_ATTRIBUTE_READ_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts.projection_rows == 8',
    1,
)
OWNER_OTHER_COUNTS_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    assert other.counts["projection_rows"] == 8',
    1,
)
OWNER_MODULE_COUNTS_ROWS_SOURCE = (
    "COUNTS = object()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    assert COUNTS.counts["projection_rows"] == 8',
        1,
    )
)

# An exception alias is a catcher in a context. A module assignment, a local
# assignment and a `from builtins import ... as ...` import all swallow the
# rows assert; an alias of ValueError does not.
OWNER_MODULE_ALIAS_SUPPRESS_ROWS_SOURCE = (
    "ERR = AssertionError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_LOCAL_ALIAS_SUPPRESS_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    ERR = AssertionError\n'
    '    with contextlib.suppress(ERR):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_IMPORT_ALIAS_SUPPRESS_ROWS_SOURCE = (
    "from builtins import AssertionError as ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_VALUE_ERROR_ALIAS_SUPPRESS_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_SUPPRESS_VALUE_ERROR_CONTROL_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with contextlib.suppress(ValueError):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)

# An alias is read at the line of its `suppress` call, so a rebind after the
# call does not change the classification. A rebind to an unclassifiable value
# makes the name unknown, which still fails closed in a suppressor call.
OWNER_LOCAL_ALIAS_LATE_REBIND_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    ERR = AssertionError\n'
    '    with contextlib.suppress(ERR):\n'
    '        assert head.counts["projection_rows"] == 8\n'
    '    ERR = ValueError',
    1,
)
OWNER_VALUE_ERROR_ALIAS_LATE_REBIND_ROWS_SOURCE = (
    VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    ERR = ValueError\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8\n'
        '    ERR = AssertionError',
        1,
    )
)
OWNER_UNKNOWN_REBIND_ROWS_SOURCE = (
    "ERR = ValueError\n"
    "ERR = pick()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A one-line alias from an attribute is unknown, so the suppressed rows assert
# is refused: `other.ERR` may be a catcher even when the runtime value is not.
OWNER_ATTRIBUTE_ALIAS_SUPPRESS_ROWS_SOURCE = (
    "ERR = other.ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_ALIAS_LATE_REBIND_ROWS_SOURCE = (
    "ERR = AssertionError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
    + "\nERR = ValueError\n"
)

# A module alias resolves to the last module binding, because the module runs
# fully before pytest calls a test. A same-line rebind after the suppress call
# does not count, so the value in effect at the call is the earlier binding.
OWNER_MODULE_ALIAS_LATE_CATCHER_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
    + "\nERR = AssertionError\n"
)
OWNER_LOCAL_ALIAS_SAME_LINE_REBIND_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    ERR = AssertionError\n'
    '    with contextlib.suppress(ERR): assert head.counts["projection_rows"] == 8; '
    'ERR = ValueError',
    1,
)
OWNER_LOCAL_ALIAS_SAME_LINE_VALUE_CONTROL_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    ERR = ValueError\n'
    '    with contextlib.suppress(ERR): assert head.counts["projection_rows"] == 8; '
    'ERR = AssertionError',
    1,
)
SCALE_MODULE_ALIAS_LATE_CATCHER_TOTAL_SOURCE = (
    "ERR = ValueError\n"
    + VALID_SCALE_SOURCE.replace(
        '    assert facts["read_member_manifest"] == 750',
        '    with contextlib.suppress(ERR):\n'
        '        assert facts["read_member_manifest"] == 750',
        1,
    )
    + "\nERR = AssertionError\n"
)

# A renamed suppressor is still a suppressor: an import alias of `suppress`
# makes `quiet(ERR)` a suppressor call, so an unresolved `ERR` fails closed on
# the owner and scale sides.
OWNER_RENAMED_SUPPRESSOR_IMPORTED_CATCHER_SOURCE = (
    "from helpers import ERR\n"
    "from contextlib import suppress as quiet\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
SCALE_RENAMED_SUPPRESSOR_IMPORTED_CATCHER_TOTAL_SOURCE = (
    "from helpers import ERR\n"
    "from contextlib import suppress as quiet\n"
    + VALID_SCALE_SOURCE.replace(
        '    assert facts["read_member_manifest"] == 750',
        '    with quiet(ERR):\n'
        '        assert facts["read_member_manifest"] == 750',
        1,
    )
)

# A conditional, loop or with target rebind makes the name unknown, so an
# earlier non-catcher classification does not survive.
OWNER_MODULE_CONDITIONAL_CATCHER_ROWS_SOURCE = (
    "ERR = ValueError\n"
    "if FLAG:\n"
    "    ERR = AssertionError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_CONDITIONAL_NON_CATCHER_ROWS_SOURCE = (
    "ERR = AssertionError\n"
    "if FLAG:\n"
    "    ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A catcher bound through a tuple, list or starred target hides a module
# non-catcher, so the suppressed rows assert is refused. A literal tuple of the
# same length is classified element-wise, so an unpacked non-catcher accepts.
OWNER_TUPLE_TARGET_CATCHER_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    ERR, = (AssertionError,)\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_LIST_TARGET_CATCHER_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    [ERR] = (AssertionError,)\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_STARRED_TARGET_CATCHER_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    *ERR, = (AssertionError,)\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_TUPLE_TARGET_VALUE_ERROR_CONTROL_ROWS_SOURCE = (
    "ERR = AssertionError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    ERR, = (ValueError,)\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# An import inside a guarded module block is recorded as unknown at its line,
# so an earlier non-catcher does not survive it.
OWNER_MODULE_CONDITIONAL_IMPORT_ROWS_SOURCE = (
    "ERR = ValueError\n"
    "if FLAG:\n"
    "    from builtins import AssertionError as ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_CONDITIONAL_IMPORT_UNBOUND_ROWS_SOURCE = (
    "if FLAG:\n"
    "    from builtins import AssertionError as ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# An `async with` exit can suppress the failure, and this reader does not
# resolve the exit, so the rows assert is not a pin.
OWNER_ASYNC_WITH_ROWS_SOURCE = (
    "class Quiet:\n"
    "    async def __aenter__(self):\n"
    "        return self\n"
    "    async def __aexit__(self, *exc):\n"
    "        return True\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        "def test_rows(",
        "async def test_rows(",
        1,
    ).replace(
        '    assert head.counts["projection_rows"] == 8',
        '    async with Quiet():\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A sync context is safe only as a call to an unshadowed builtin `open` or as
# a known `suppress` or `raises` call whose arguments are known non-catchers.
# A bare name, a zero-argument call, an attribute, a subscript, a conditional,
# a possible suppressor call and any other expression may return true from
# `__exit__`, so each refuses the rows assert. The cost is a false rejection of
# a benign manager such as `mock.patch("f")`; the accepted rewrite is to open
# the manager outside the rows assert.
OWNER_SYNC_QUIET_CALL_ROWS_SOURCE = (
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with Quiet():\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_SYNC_QUIET_NAME_ROWS_SOURCE = (
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    "QUIET = Quiet()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with QUIET:\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_SYNC_MANAGER_CALL_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with manager():\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_SYNC_MANAGER_ARGUMENT_ROWS_SOURCE = (
    "target = object()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with manager(target):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_SYNC_ATTRIBUTE_ROWS_SOURCE = (
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    "class Holder:\n"
    "    manager = Quiet()\n"
    "obj = Holder()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with obj.manager:\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_SYNC_SUBSCRIPT_ROWS_SOURCE = (
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    "managers = [Quiet()]\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with managers[0]:\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_SYNC_CONDITIONAL_ROWS_SOURCE = (
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    "a = Quiet()\n"
    "b = Quiet()\n"
    "flag = True\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with a if flag else b:\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
# A possible suppressor whose keyword argument is a non-catcher still leaves
# the callee's exit behavior undecided, so it is refused.
OWNER_SYNC_KEYWORD_CALL_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    with manager(kind='x'):\n"
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_OPEN_PATH_CONTROL_SOURCE = (
    "path = 'f'\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with open(path):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A mention of `builtins` can rewrite any builtin name, so a bare `open(...)`
# control is no longer known. Each accepted spelling of the store, and the one
# per-name exemption, refuses the rows assert even when the context argument is
# a non-catcher, because the manager `open` names at runtime is unknown.
OWNER_BUILTINS_ATTR_LITERAL_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "builtins.open = contextlib.suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(AssertionError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_ATTR_NAME_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "ERR = ValueError\n"
    "builtins.open = contextlib.suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(ERR):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_ATTR_TUPLE_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "builtins.open = contextlib.suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    ERR, = (AssertionError,)\n"
        "    with open(ERR):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_ALIAS_ATTR_ROWS_SOURCE = (
    "import builtins as b\n"
    "import contextlib\n"
    "b.open = contextlib.suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_DICT_ITEM_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.__dict__["open"] = contextlib.suppress\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_VARS_ITEM_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'vars(builtins)["open"] = contextlib.suppress\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_SETATTR_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'setattr(builtins, "open", contextlib.suppress)\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_SETATTR_ALIAS_ROWS_SOURCE = (
    "import builtins as b\n"
    "import contextlib\n"
    'setattr(b, "open", contextlib.suppress)\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_FROM_DICT_ROWS_SOURCE = (
    "from builtins import __dict__ as d\n"
    "import contextlib\n"
    'd["open"] = contextlib.suppress\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_LOCAL_STORE_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    builtins.open = contextlib.suppress\n"
        "    with open(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
# At import time the bare `__builtins__` name is the builtins dict, so an item
# store through it rewrites `open` just like `builtins.open` does. Both
# item-store shapes are read in any scope, with no import of the module.
OWNER_BUILTINS_DUNDER_ITEM_ROWS_SOURCE = (
    "import contextlib\n"
    '__builtins__["open"] = contextlib.suppress\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_DUNDER_DICT_ITEM_ROWS_SOURCE = (
    "import contextlib\n"
    '__builtins__.__dict__["open"] = contextlib.suppress\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
# Reading the namespace through the bare name is a mention, so the namespace is
# untrusted wholesale and the `open` control is refused as unproven. Revision 4
# stopped calling a read safe: only the one exempt store is per name.
OWNER_BUILTINS_DUNDER_READ_ROWS_SOURCE = (
    "path = 'f'\n"
    'open_impl = __builtins__["open"]\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with open(path):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# The rule is per name only for the single exemption. `builtins.print =
# printing` rewrites only `print`, so the bare `open(path)` control in the same
# module stays known and the rows pin is accepted. This is the
# `tests/scale_vectors.py` pattern.
OWNER_BUILTINS_UNRELATED_STORE_CONTROL_SOURCE = (
    "import builtins\n"
    "def printing(*args, **kwargs):\n"
    "    return None\n"
    "builtins.print = printing\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
# Some store shapes do name the builtin, through a target form or a call the
# reader did not read before. Each one rewrites `open` at runtime, so the
# `open(path)` control stops being known and the rows pin is refused as
# unproven, not as a context that catches. The same prefixes are the cases the
# blast radius used.
OWNER_BUILTINS_TUPLE_TARGET_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "builtins.open, = (contextlib.suppress,)\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_STARRED_TARGET_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "*ignored, builtins.open = (None, contextlib.suppress)\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_FOR_TARGET_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "for builtins.open in (contextlib.suppress,):\n"
    "    pass\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_WITH_TARGET_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "with contextlib.nullcontext(contextlib.suppress) as builtins.open:\n"
    "    pass\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SETATTR_STARRED_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'setattr(*(builtins, "open", contextlib.suppress))\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SETATTR_ARG_STARRED_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'setattr(builtins, *("open", contextlib.suppress))\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MODULE_SETATTR_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.setattr(builtins, "open", contextlib.suppress)\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DUNDER_SETATTR_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.__setattr__("open", contextlib.suppress)\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_SETITEM_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.__dict__.__setitem__("open", contextlib.suppress)\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_SETITEM_NAME_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'name = "open"\n'
    "builtins.__dict__.__setitem__(name, contextlib.suppress)\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_DUNDER_SETITEM_ROWS_SOURCE = (
    "import contextlib\n"
    'dict.__setitem__(__builtins__, "open", contextlib.suppress)\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_DUNDER_UPDATE_ROWS_SOURCE = (
    "import contextlib\n"
    'dict.update(__builtins__, {"open": contextlib.suppress})\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_UPDATE_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.__dict__.update({"open": contextlib.suppress})\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_VARS_UPDATE_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'vars(builtins).update({"open": contextlib.suppress})\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MODULE_UPDATE_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.update({"open": contextlib.suppress})\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DUNDER_UPDATE_ROWS_SOURCE = (
    "import contextlib\n"
    '__builtins__.update({"open": contextlib.suppress})\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DUNDER_IOR_ROWS_SOURCE = (
    "import contextlib\n"
    '__builtins__ |= {"open": contextlib.suppress}\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_ALIAS_ASSIGN_ATTR_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "b = builtins\n"
    "b.open = contextlib.suppress\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_ALIAS_ITEM_ROWS_SOURCE = (
    "import contextlib\n"
    "d = __builtins__\n"
    'd["open"] = contextlib.suppress\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_ALIAS_ITEM_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "d = builtins.__dict__\n"
    'd["open"] = contextlib.suppress\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_IMPORT_CALL_ROWS_SOURCE = (
    "import contextlib\n"
    '__import__("builtins").open = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_NAME_REBIND_ROWS_SOURCE = (
    "builtins = object()\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DUNDER_REBIND_ROWS_SOURCE = (
    "__builtins__ = {}\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
# `from .builtins import ...` names a module of this package, not the builtins
# module, so its item store marks nothing unknown and the control is accepted.
OWNER_RELATIVE_BUILTINS_IMPORT_CONTROL_SOURCE = (
    "from .builtins import __dict__ as d\n"
    "import contextlib\n"
    'd["open"] = contextlib.suppress\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
# A rewritten builtin exception name is not a known non-catcher any more, so a
# `ValueError` handler that now names `AssertionError` is a catcher.
OWNER_BUILTINS_EXCEPTION_NAME_TRY_ROWS_SOURCE = (
    "import builtins\n"
    "builtins.ValueError = AssertionError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    try:\n"
        '        assert head.counts["projection_rows"] == 8\n'
        "    except ValueError:\n"
        "        pass",
        1,
    )
)
OWNER_BUILTINS_EXCEPTION_NAME_SUPPRESS_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "builtins.ValueError = AssertionError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with contextlib.suppress(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
# `pytest.raises` and a catcher alias resolve the same rewritten name, so both
# are trusted points for the same store.
OWNER_BUILTINS_EXCEPTION_NAME_RAISES_ROWS_SOURCE = (
    "import builtins\n"
    "builtins.ValueError = AssertionError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with pytest.raises(ValueError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_EXCEPTION_NAME_ALIAS_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "builtins.ValueError = AssertionError\n"
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with contextlib.suppress(ERR):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# Revision 3 treated the builtins namespace as one untrusted object, through a
# namespace expression resolved across every binding form, and every store or
# mutating call rooted in one marked the name it named, or the whole namespace,
# unknown. Revision 4 replaced that resolver with the mention rule; these
# shapes stay as regression cases. Each rewrites `open` at runtime except the
# module `|=` spellings, which raise `TypeError`; those are refused too,
# because the reader cannot prove the store is inert.
OWNER_BUILTINS_MODULE_IOR_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins |= {"open": contextlib.suppress}\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_ALIAS_IOR_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "b = builtins\n"
    'b |= {"open": contextlib.suppress}\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_ALIAS_IOR_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "d = builtins.__dict__\n"
    'd |= {"open": contextlib.suppress}\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_IOR_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.__dict__.__ior__({"open": contextlib.suppress})\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_DUNDER_IOR_ROWS_SOURCE = (
    "import contextlib\n"
    'dict.__ior__(__builtins__, {"open": contextlib.suppress})\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_VARS_IMPORT_ITEM_ROWS_SOURCE = (
    "import contextlib\n"
    'vars(__import__("builtins"))["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_VARS_IMPORT_UPDATE_ROWS_SOURCE = (
    "import contextlib\n"
    'vars(__import__("builtins")).update({"open": contextlib.suppress})\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_SETITEM_STARRED_ROWS_SOURCE = (
    "import contextlib\n"
    'dict.__setitem__(*(__builtins__, "open", contextlib.suppress))\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_UPDATE_STARRED_ROWS_SOURCE = (
    "import contextlib\n"
    'dict.update(*(__builtins__, {"open": contextlib.suppress}))\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MODULE_DICT_SETITEM_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.dict.__setitem__(builtins.__dict__, "open", '
    "contextlib.suppress)\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_OBJECT_SETATTR_ROWS_SOURCE = (
    "import contextlib\n"
    'object.__setattr__(__builtins__, "open", contextlib.suppress)\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MODULE_VARS_ITEM_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.vars(builtins)["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MODULE_IMPORT_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.__import__("builtins").open = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_IMPORT_KEYWORD_ROWS_SOURCE = (
    "import contextlib\n"
    'm = __import__(name="builtins")\n'
    "m.open = contextlib.suppress\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_TUPLE_ALIAS_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "b, = (builtins,)\n"
    "b.open = contextlib.suppress\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_FOR_ALIAS_ROWS_SOURCE = (
    "import contextlib\n"
    "for d in (__builtins__,):\n"
    "    pass\n"
    'd["open"] = contextlib.suppress\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_WITH_ALIAS_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "from contextlib import nullcontext\n"
    "with nullcontext(builtins) as b:\n"
    "    pass\n"
    "b.open = contextlib.suppress\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_GETATTR_ITEM_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'getattr(builtins, "__dict__")["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
# Revision 3 still accepts an unrelated per-name store, a mutating call that
# does not involve the namespace and the relative import of this package's own
# `builtins` module.
OWNER_FOREIGN_STARRED_SETATTR_CONTROL_SOURCE = (
    "class Box:\n"
    "    pass\n"
    "box = Box()\n"
    'setattr(box, *("x", 1))\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)

# Revision 4 stops resolving expressions and reads mentions. A mention is any
# occurrence of a namespace spelling (`builtins`, `__builtins__` or
# `f_builtins`) in an identifier field, or a string constant equal to
# `"builtins"` or `"__builtins__"`. Only a direct `<ns>.<attr>`,
# `<ns>.__dict__["<key>"]` or `<ns>["<key>"]` store target is per name; every
# other mention marks the whole namespace unknown, and a module with no mention
# invalidates nothing. These shapes are the fourth-round blockers: a `for` tuple
# binding, a comprehension, a default parameter, a `match` capture, a starred or
# compound right-hand side, a bound mutator method, a wrapped, starred or
# unpacked call argument, and every aliased import route. Each is refused, and
# the ones that only read
# the namespace are refused as untrusted wholesale rather than as stores. The
# accepted controls are the single per-name store, an `import builtins` with no
# use, a module with no mention and the relative import below. Revision 5
# widens the same mention test to every other AST field that can carry a
# spelling, which is the block of fixtures after the fourth-round ones.
OWNER_BUILTINS_READ_ATTR_ROWS_SOURCE = (
    "import builtins\n"
    "open_impl = builtins.open\n"
    "builtins.print is not None\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_READ_CALL_ROWS_SOURCE = (
    "import builtins\n"
    'builtins.print("x")\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_FOR_TUPLE_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "for namespace, names in ((builtins, ('open',)),):\n"
    "    for name in names:\n"
    "        setattr(namespace, name, contextlib.suppress)\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_COMPREHENSION_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "[setattr(ns, 'open', contextlib.suppress) for ns in (builtins,)]\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_GENERATOR_ROWS_SOURCE = (
    "import contextlib\n"
    "tuple(setattr(ns, 'open', contextlib.suppress) for ns in (__builtins__,))\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DEFAULT_PARAMETER_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "def rewrite(target=builtins):\n"
    "    target.open = contextlib.suppress\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_PARAMETER_ROWS_SOURCE = (
    "import contextlib\n"
    "def rewrite(builtins):\n"
    "    return builtins\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_EXCEPT_TARGET_ROWS_SOURCE = (
    "import contextlib\n"
    "try:\n"
    "    pass\n"
    "except Exception as builtins:\n"
    "    pass\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MATCH_CAPTURE_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "match None:\n"
    "    case builtins:\n"
    "        builtins.open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MATCH_STAR_ROWS_SOURCE = (
    "import contextlib\n"
    "match []:\n"
    "    case [*builtins]:\n"
    "        pass\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MATCH_MAPPING_ROWS_SOURCE = (
    "import contextlib\n"
    "match {}:\n"
    "    case {**builtins}:\n"
    "        pass\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_WALRUS_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "(target := builtins)\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_STARRED_VALUE_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "names = (*builtins.__dict__,)\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_COMPOUND_VALUE_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "first = builtins.__dict__ or {}\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_BOUND_MUTATOR_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "put = builtins.__dict__.update\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_IFEXP_ARGUMENT_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "setattr(builtins if True else None, 'open', contextlib.suppress)\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_BOOLOP_ARGUMENT_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "setattr(builtins or None, 'open', contextlib.suppress)\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_STARRED_BINOP_ROWS_SOURCE = (
    "import contextlib\n"
    "dict.__setitem__(*((__builtins__,) + ('open', contextlib.suppress)))\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_STARRED_GENERATOR_ROWS_SOURCE = (
    "import contextlib\n"
    "dict.__setitem__(*(x for x in (__builtins__, 'open', contextlib.suppress)))\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_UNPACK_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "setattr(**{'object': builtins, 'name': 'open', 'value': contextlib.suppress})\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SYS_ALIAS_ROWS_SOURCE = (
    "import sys as system\n"
    "import contextlib\n"
    "system.modules['builtins'].open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_FROM_SYS_MODULES_ROWS_SOURCE = (
    "from sys import modules\n"
    "import contextlib\n"
    "modules['builtins'].open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SYS_MODULES_GET_ROWS_SOURCE = (
    "import sys\n"
    "import contextlib\n"
    "sys.modules.get('builtins').open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_IMPORTLIB_ALIAS_ROWS_SOURCE = (
    "import importlib as il\n"
    "import contextlib\n"
    "il.import_module('builtins').open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_FROM_IMPORTLIB_ROWS_SOURCE = (
    "from importlib import import_module\n"
    "import contextlib\n"
    "import_module('builtins').open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_FROM_IMPORT_ALIAS_ROWS_SOURCE = (
    "from builtins import __import__ as imp\n"
    "import contextlib\n"
    "imp('builtins').open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_STARRED_IMPORT_ROWS_SOURCE = (
    "import contextlib\n"
    "__import__(*('builtins',)).open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_IMPORT_AS_MODULE_ROWS_SOURCE = (
    "import contextlib\n"
    "import os as builtins\n"
    "builtins.open = contextlib.suppress\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
# A definite catcher wins the diagnostics even when the same assert is also
# inside a context whose builtin manager cannot be shown to be the builtin,
# because the module mentions the builtins namespace.
# The handler below catches the failure outright, so the report says the
# context catches rather than that it cannot be proven not to.
OWNER_BUILTINS_CATCHER_WITH_ROWS_SOURCE = (
    "import builtins\n"
    'builtins.print("x")\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    try:\n"
        "        with open(AssertionError):\n"
        '            assert head.counts["projection_rows"] == 8\n'
        "    except AssertionError:\n"
        "        pass",
        1,
    )
)
# The `import builtins` statement alone is not a mention, so an unrelated
# `open("f")` control stays accepted.
OWNER_BUILTINS_IMPORT_ONLY_CONTROL_SOURCE = (
    "import builtins\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with open("f"):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# Revision 5 widens the mention test to every AST field that can carry a
# spelling. Revision 4 read a `Name` use and the string constant `"builtins"`,
# so the same class of store survived in other fields: a string constant
# `"__builtins__"`, an attribute name, a `match` class keyword attribute, an
# import whose `asname` is set, a keyword argument and a definition name. Each
# fixture below reaches the real builtins mapping or module through one of
# those spellings and rewrites `open`, so the `open(path)` control is no longer
# known and the rows assert is refused as unproven.
OWNER_BUILTINS_GLOBALS_DUNDER_ITEM_ROWS_SOURCE = (
    "import contextlib\n"
    'globals()["__builtins__"]["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_VARS_DUNDER_ITEM_ROWS_SOURCE = (
    "import contextlib\n"
    'vars()["__builtins__"]["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MODULE_DICT_DUNDER_ITEM_ROWS_SOURCE = (
    "import sys\n"
    "import contextlib\n"
    'sys.modules[__name__].__dict__["__builtins__"]["open"] = '
    "contextlib.suppress\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MODULE_ATTR_DUNDER_STORE_ROWS_SOURCE = (
    "import contextlib\n"
    'contextlib.__builtins__["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_LAMBDA_DUNDER_STORE_ROWS_SOURCE = (
    "import contextlib\n"
    '(lambda: None).__builtins__["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_FOREIGN_MODULE_ATTR_ROWS_SOURCE = (
    "import contextlib\n"
    "import inspect\n"
    "inspect.builtins.open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_FRAME_F_BUILTINS_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    'sys._getframe().f_builtins["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MATCH_CLASS_KWD_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    "match sys.modules[__name__]:\n"
    "    case object(__builtins__=mapping):\n"
    '        mapping["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_IMPORT_FROM_CONTEXTLIB_DUNDER_ROWS_SOURCE = (
    "import contextlib\n"
    "from contextlib import __builtins__ as mapping\n"
    'mapping["open"] = contextlib.suppress\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_IMPORT_FROM_INSPECT_BUILTINS_ROWS_SOURCE = (
    "import contextlib\n"
    "from inspect import builtins as namespace\n"
    "namespace.open = contextlib.suppress\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_GLOBALS_UPDATE_KEYWORD_ROWS_SOURCE = (
    "import contextlib\n"
    'globals().update(__builtins__={"open": contextlib.suppress})\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DECORATED_DEF_ROWS_SOURCE = (
    "import contextlib\n"
    "def keep(function):\n"
    "    return function\n"
    "@keep\n"
    "def __builtins__():\n"
    "    return None\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
# A longer token that contains a spelling is not a token, so an ordinary
# string, attribute, class member, parameter, keyword or function name built
# from one stays accepted. This is the accept direction for the widened reader.
OWNER_BUILTINS_LIKE_STRING_CONTROL_SOURCE = (
    'BUILTINS_LABEL = "builtins_like"\n'
    "builtins_like = BUILTINS_LABEL\n"
    "class Holder:\n"
    "    builtins_like = builtins_like\n"
    "holder = Holder()\n"
    "holder.builtins_like = builtins_like\n"
    "def builtins_like_function(builtins_like=builtins_like):\n"
    "    return builtins_like\n"
    "builtins_like_function(builtins_like=builtins_like)\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
# A `.__module__` attribute is ordinary on a non-builtin object and is not a
# mention, and a `sys.modules` key that is a string literal is left to the token
# rule, so `sys.modules['json']` names no builtins namespace spelling. Revision 7
# reads `print.__module__` narrowly, so the control object here is a class and a
# call result, never a bare builtin name.
OWNER_MODULE_DUNDER_CONTROL_SOURCE = (
    "class Holder:\n"
    "    pass\n"
    "MODULE = Holder.__module__\n"
    "OWNER = type(print).__module__\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_SYS_MODULES_STRING_KEY_CONTROL_SOURCE = (
    "import sys\n"
    "MODULE = sys.modules['json']\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)

# Revision 6 widens the mention test a third time. Every string constant is
# split into identifier tokens, so a qualified or colon-separated target names
# the namespace; `.__self__` names the module that owns a bound builtin; and a
# `sys.modules` key that is not a string literal is a possible namespace
# lookup. Each shape below rewrites the namespace at runtime, so the
# `open(path)` control stops being known and the rows assert is refused as
# unproven. The exact string forms are the targets `monkeypatch.setattr`,
# `unittest.mock.patch`, `patch.dict`, `pkgutil.resolve_name` and a dotted
# `operator.attrgetter` receive.
OWNER_BUILTINS_FRAME_GETATTR_F_BUILTINS_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    'getattr(sys._getframe(), "f_builtins")["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_ATTRGETTER_F_BUILTINS_ROWS_SOURCE = (
    "import contextlib\n"
    "import operator\n"
    "import sys\n"
    'operator.attrgetter("f_builtins")(sys._getframe())["open"] = '
    "contextlib.suppress\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MONKEYPATCH_STRING_ROWS_SOURCE = (
    "import contextlib\n"
    "def rewrite(monkeypatch):\n"
    '    monkeypatch.setattr("builtins.open", contextlib.suppress)\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_PATCH_VALUE_ERROR_STRING_ROWS_SOURCE = (
    "from unittest import mock\n"
    "def rewrite():\n"
    '    mock.patch("builtins.ValueError", AssertionError).start()\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_PATCH_DICT_STRING_ROWS_SOURCE = (
    "from unittest import mock\n"
    "def rewrite():\n"
    '    mock.patch.dict("builtins.__dict__", {"open": object()}, clear=True)\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_RESOLVE_NAME_STRING_ROWS_SOURCE = (
    "import contextlib\n"
    "import pkgutil\n"
    'pkgutil.resolve_name("builtins:__dict__")["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_ATTRGETTER_DOTTED_STRING_ROWS_SOURCE = (
    "import inspect\n"
    "import operator\n"
    'NAMESPACE = operator.attrgetter("builtins.open")(inspect)\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_CONTEXTLIB_DUNDER_STRING_ROWS_SOURCE = (
    "import contextlib\n"
    "from unittest import mock\n"
    "def rewrite():\n"
    '    mock.patch.dict("contextlib.__builtins__", {"open": object()})\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_F_BACK_F_BUILTINS_STRING_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    "FIELDS = ['f_back.f_builtins']\n"
    "frame = sys._getframe()\n"
    'getattr(frame.f_back, FIELDS[0].split(".", 1)[1])["open"] = '
    "contextlib.suppress\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SELF_ATTR_ROWS_SOURCE = (
    "import contextlib\n"
    "print.__self__.open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SELF_DICT_ITEM_ROWS_SOURCE = (
    "import contextlib\n"
    'print.__self__.__dict__["open"] = contextlib.suppress\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SYS_MODULES_DYNAMIC_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    "sys.modules[print.__module__].open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SYS_MODULES_GET_DYNAMIC_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    "sys.modules.get(print.__module__).open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SYS_ALIAS_MODULES_DYNAMIC_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys as system\n"
    "system.modules[print.__module__].open = contextlib.suppress\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)

# Revision 7 closes three routes the sixth round proved. The owner spellings
# `__self__` and `__module__` are read as string tokens and as `match` class
# keyword attributes, so `getattr`, `operator.attrgetter` and `case
# object(__self__=m)` reach the module that owns or defines a builtin. Every
# `sys.modules` use beyond a literal-key subscript is a mention, so a method
# call, a `.get`, a mapping passed to `dict.get` or `operator.getitem`, and a
# computed key all mark the namespace. The `print.__module__` route through
# `__import__`, `importlib.import_module` and a `mock.patch` f-string does too.
# Each shape below rewrites the namespace at runtime, so the `open(path)`
# control stops being known and the rows assert is refused as unproven.
OWNER_BUILTINS_GETATTR_SELF_STRING_ROWS_SOURCE = (
    "import contextlib\n"
    'getattr(object(), "__self__")\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_ATTRGETTER_SELF_STRING_ROWS_SOURCE = (
    "import contextlib\n"
    "import operator\n"
    'operator.attrgetter("__self__")(object())\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MATCH_CLASS_SELF_KWD_ROWS_SOURCE = (
    "import contextlib\n"
    "match object():\n"
    "    case object(__self__=m):\n"
    "        pass\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_GETATTR_MODULE_STRING_ROWS_SOURCE = (
    "import contextlib\n"
    'getattr(print, "__module__")\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_ATTRGETTER_MODULE_STRING_ROWS_SOURCE = (
    "import contextlib\n"
    "import operator\n"
    'operator.attrgetter("__module__")(print)\n'
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SYS_MODULES_GETITEM_METHOD_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    "sys.modules.__getitem__('builtins')\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SYS_MODULES_SETDEFAULT_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    "sys.modules.setdefault('builtins', None)\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SYS_MODULES_POP_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    "sys.modules.pop('builtins', None)\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_SYS_MODULES_ITEMS_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    "sys.modules.items()\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DICT_GET_SYS_MODULES_ROWS_SOURCE = (
    "import contextlib\n"
    "import sys\n"
    "dict.get(sys.modules, 'builtins')\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_OPERATOR_GETITEM_SYS_MODULES_ROWS_SOURCE = (
    "import contextlib\n"
    "import operator\n"
    "import sys\n"
    "operator.getitem(sys.modules, 'builtins')\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_FROM_SYS_MODULES_GETITEM_METHOD_ROWS_SOURCE = (
    "import contextlib\n"
    "from sys import modules\n"
    "modules.__getitem__('builtins')\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_IMPORTLIB_MODULE_ATTR_ROWS_SOURCE = (
    "import contextlib\n"
    "import importlib\n"
    "importlib.import_module(print.__module__)\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_DUNDER_IMPORT_MODULE_ATTR_ROWS_SOURCE = (
    "import contextlib\n"
    "__import__(print.__module__)\n" + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_MOCK_PATCH_FSTRING_MODULE_ROWS_SOURCE = (
    "import contextlib\n"
    "from unittest import mock\n"
    'mock.patch(f"{print.__module__}.open")\n' + OWNER_OPEN_PATH_CONTROL_SOURCE
)
# The import alias is restricted to the namespace object. An imported builtin
# such as `ValueError` or `open` is an ordinary value, so a `suppress(VE)`
# context and a `with open(path):` control stay accepted, while the
# `from builtins import __dict__ as d` refusal above still holds.
OWNER_BUILTINS_FROM_VALUE_ERROR_ALIAS_CONTROL_SOURCE = (
    "from builtins import ValueError as VE\n"
    "import contextlib\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with contextlib.suppress(VE):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTINS_FROM_OPEN_NAME_CONTROL_SOURCE = (
    "from builtins import open\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
# The unproven sentence is only for an unshadowed bare builtin `open`. A local
# `def open` and a non-`open` context are refused for other reasons and keep
# the catching sentence, which is the exact one this reader can support.
OWNER_BUILTINS_SHADOWED_OPEN_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.print("x")\n'
    "def open(path):\n"
    "    return contextlib.suppress(AssertionError)\n"
    + OWNER_OPEN_PATH_CONTROL_SOURCE
)
OWNER_BUILTINS_NON_OPEN_CONTEXT_ROWS_SOURCE = (
    "import builtins\n"
    'builtins.print("x")\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with int(1):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A definite catcher keeps the catching sentence even when a mention of the
# builtins namespace rewrote the same rows assert's context. Revision 4 asked
# whether any rows assert was unproven, so a definite catcher lost precedence
# whenever another assert or the same manager looked unproven. Revision 5
# decides per assert.
#
# `from contextlib import suppress as open` binds a known suppressor to the
# builtin spelling, so the context catches by binding, not by the builtin the
# name would have been. The refusal must say it catches.
OWNER_BUILTINS_SUPPRESS_AS_OPEN_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    "from contextlib import suppress as open\n"
    'builtins.print("x")\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with open(AssertionError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
# One owner, two rows asserts: a known suppressor catches the first outright
# and the second's builtin manager cannot be shown to be the builtin because
# the module mentions the builtins namespace. The report carries both facts,
# catching first, and never labels the definite catcher as unproven.
OWNER_BUILTINS_DEFINITE_AND_UNPROVEN_ROWS_SOURCE = (
    "import builtins\n"
    "import contextlib\n"
    'builtins.print("x")\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        "    with contextlib.suppress(AssertionError):\n"
        '        assert head.counts["projection_rows"] == 8\n'
        "    with open(AssertionError):\n"
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A context spelled `suppress` on a holder, or a bare `suppress` rebound to a
# factory, swallows the rows assert at runtime. The spelling alone does not
# prove the call is `contextlib` or `pytest`, so both are not known and the
# context is refused even with a non-catcher argument. A tracked module alias
# keeps `c.suppress(ValueError)` accepted, while a catcher argument through it
# is still refused like `contextlib.suppress(AssertionError)`.
OWNER_HOLDER_SUPPRESS_ROWS_SOURCE = (
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    "class Holder:\n"
    "    def suppress(self, *errors):\n"
    "        return Quiet()\n"
    "holder = Holder()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with holder.suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_HOLDER_RAISES_ROWS_SOURCE = (
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    "class Holder:\n"
    "    def raises(self, *errors):\n"
    "        return Quiet()\n"
    "holder = Holder()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with holder.raises(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_REBOUND_SUPPRESS_FACTORY_ROWS_SOURCE = (
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    "def factory(*errors):\n"
    "    return Quiet()\n"
    "suppress = factory\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_ALIAS_SUPPRESS_CATCHER_ROWS_SOURCE = (
    "import contextlib as c\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with c.suppress(AssertionError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
# Revision 2 resolves an alias right-hand side through the binding state at its
# line, not by spelling. Each route below returns a context whose exit swallows
# the rows assert, so the call target must not be known even when the argument
# is a non-catcher. `quiet = holder.suppress` and `quiet = holder.raises` are
# refused in the module scope and in the test body; a factory chain, a rebound
# `contextlib` and a rebound `pytest` are refused too. A star import after a
# known binding makes the bare name and the module alias unknown, a guarded
# import after a rebound factory stays unknown, and a foreign
# `from helpers import suppress` is unknown because its module is not a
# suppressor module.
ALIAS_QUIET_DEFINITIONS = (
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
)
ALIAS_HOLDER_DEFINITIONS = ALIAS_QUIET_DEFINITIONS + (
    "class Holder:\n"
    "    def suppress(self, *errors):\n"
    "        return Quiet()\n"
    "    def raises(self, *errors):\n"
    "        return Quiet()\n"
    "holder = Holder()\n"
)
ALIAS_FACTORY_DEFINITIONS = ALIAS_QUIET_DEFINITIONS + (
    "def factory(*errors):\n"
    "    return Quiet()\n"
    "suppress = factory\n"
)
ALIAS_FAKE_CONTEXTLIB_DEFINITIONS = ALIAS_QUIET_DEFINITIONS + (
    "class Fake:\n"
    "    def suppress(self, *errors):\n"
    "        return Quiet()\n"
    "contextlib = Fake()\n"
)
ALIAS_FAKE_PYTEST_DEFINITIONS = ALIAS_QUIET_DEFINITIONS + (
    "class Fake:\n"
    "    def raises(self, *errors):\n"
    "        return Quiet()\n"
    "pytest = Fake()\n"
)
OWNER_ALIAS_HOLDER_SUPPRESS_ROWS_SOURCE = (
    ALIAS_HOLDER_DEFINITIONS
    + "quiet = holder.suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_LOCAL_ALIAS_HOLDER_SUPPRESS_ROWS_SOURCE = (
    ALIAS_HOLDER_DEFINITIONS
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    quiet = holder.suppress\n'
        '    with quiet(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_ALIAS_HOLDER_RAISES_ROWS_SOURCE = (
    ALIAS_HOLDER_DEFINITIONS
    + "quiet = holder.raises\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_LOCAL_ALIAS_HOLDER_RAISES_ROWS_SOURCE = (
    ALIAS_HOLDER_DEFINITIONS
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    quiet = holder.raises\n'
        '    with quiet(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_ALIAS_FACTORY_CHAIN_ROWS_SOURCE = (
    ALIAS_FACTORY_DEFINITIONS
    + "quiet = suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_LOCAL_ALIAS_FACTORY_CHAIN_ROWS_SOURCE = (
    ALIAS_FACTORY_DEFINITIONS
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    quiet = suppress\n'
        '    with quiet(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_ALIAS_CONTEXTLIB_REBIND_ROWS_SOURCE = (
    ALIAS_FAKE_CONTEXTLIB_DEFINITIONS
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    c = contextlib\n'
        '    with c.suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_ALIAS_PYTEST_REBIND_ROWS_SOURCE = (
    ALIAS_FAKE_PYTEST_DEFINITIONS
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    q = pytest\n'
        '    with q.raises(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_STAR_AFTER_KNOWN_IMPORT_ROWS_SOURCE = (
    "from contextlib import suppress\n"
    "from decoy import *\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_STAR_AFTER_KNOWN_MODULE_ALIAS_ROWS_SOURCE = (
    "import contextlib as c\n"
    "from decoy import *\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with c.suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_GUARDED_SUPPRESS_ALIAS_ROWS_SOURCE = (
    "FLAG = True\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    if FLAG:\n'
        '        suppress = contextlib.suppress\n'
        '    quiet = suppress\n'
        '    with quiet(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_GUARDED_IMPORT_REBOUND_FACTORY_ROWS_SOURCE = (
    "flag = True\n"
    + ALIAS_FACTORY_DEFINITIONS
    + "if flag:\n"
    "    from contextlib import suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_FOREIGN_IMPORT_SUPPRESS_ROWS_SOURCE = (
    "from helpers import suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
# The legitimate alias forms stay accepted: a renamed import, a module alias in
# the module or the test body, a `pytest` module alias, an alias of a real
# suppressor, and a fresh explicit import after a star.
OWNER_RENAMED_SUPPRESS_IMPORT_VALUE_ERROR_CONTROL_SOURCE = (
    "from contextlib import suppress as quiet\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_ALIAS_VALUE_ERROR_CONTROL_SOURCE = (
    "import contextlib\n"
    "c = contextlib\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with c.suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_LOCAL_MODULE_ALIAS_VALUE_ERROR_CONTROL_SOURCE = (
    "import contextlib\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    c = contextlib\n'
        '    with c.suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_PYTEST_MODULE_ALIAS_VALUE_ERROR_CONTROL_SOURCE = (
    "import pytest\n"
    "q = pytest\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with q.raises(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_ALIAS_OF_SUPPRESSOR_VALUE_ERROR_CONTROL_SOURCE = (
    "from contextlib import suppress\n"
    "quiet = suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_STAR_THEN_REIMPORT_VALUE_ERROR_CONTROL_SOURCE = (
    "from contextlib import suppress\n"
    "from decoy import *\n"
    "from contextlib import suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_CONTEXTLIB_ALIAS_VALUE_ERROR_CONTROL_SOURCE = (
    "import contextlib as c\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with c.suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_PYTEST_ALIAS_VALUE_ERROR_CONTROL_SOURCE = (
    "import pytest as pt\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with pt.raises(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BARE_SUPPRESS_VALUE_ERROR_CONTROL_SOURCE = (
    "from contextlib import suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BARE_RAISES_VALUE_ERROR_CONTROL_SOURCE = (
    "from pytest import raises\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with raises(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# L8: a runtime rebind the reader cannot see. The static binding is the
# `from contextlib import suppress` import, but the helper rebinds the module
# name through `global` before the rows assert. The reader skips nested bodies,
# so the call is still read as a known suppressor and the rows assert is
# counted as a pin even though the runtime value swallows. This is a recorded
# residual, not a correct pin: avoid rebinding the module name, or use a
# statically bound module alias such as `c = contextlib`.
OWNER_RUNTIME_GLOBAL_REBIND_ACCEPT_SOURCE = (
    "from contextlib import suppress\n"
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    "class Holder:\n"
    "    def suppress(self, *errors):\n"
    "        return Quiet()\n"
    "holder = Holder()\n"
    "def install():\n"
    "    global suppress\n"
    "    suppress = holder.suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    install()\n'
        '    with suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
# L8: the same static binding survives a `globals()` item store, because a
# subscript target is not a plain-name store. The rebind runs when the module
# loads, so the helper is not needed. This is a recorded residual, not a
# correct pin; the accepted rewrite avoids rebinding the module name.
OWNER_RUNTIME_GLOBALS_STORE_ACCEPT_SOURCE = (
    "from contextlib import suppress\n"
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    "class Holder:\n"
    "    def suppress(self, *errors):\n"
    "        return Quiet()\n"
    "holder = Holder()\n"
    "globals()[\"suppress\"] = holder.suppress\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
# L8: a `setattr` on the module is an expression, not a binding target, so it
# is not read either and the static import binding remains in effect. This is a
# recorded residual, not a correct pin; a statically bound module alias is the
# accepted rewrite. The module is reached through a literal module-name key
# rather than `sys.modules[__name__]`, because a dynamic `sys.modules` key is
# now read as a possible namespace lookup, which would refuse the context for
# the other reason and hide the L8 route this fixture isolates.
OWNER_RUNTIME_SETATTR_REBIND_ACCEPT_SOURCE = (
    "import sys\n"
    "from contextlib import suppress\n"
    "class Quiet:\n"
    "    def __enter__(self):\n"
    "        return self\n"
    "    def __exit__(self, *exc):\n"
    "        return True\n"
    "class Holder:\n"
    "    def suppress(self, *errors):\n"
    "        return Quiet()\n"
    "holder = Holder()\n"
    "MODULE = sys.modules['decomposition_fixture']\n"
    "setattr(MODULE, \"suppress\", holder.suppress)\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with suppress(ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A decoy assigned on the calls assert's own line, before it, is still a rebind.
OWNER_DECOY_SAME_LINE_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    head = build_decoy(); '
    'assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)

# A decoy receiver that is not the scenario parameter, and not built from it,
# cannot own either the calls tie or the rows pin. The live owner binds
# `head, _head_dir = head_for(scenario)` and stays accepted.
OWNER_DECOY_RECEIVER_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    other = build_decoy()\n'
    '    assert other.counts["projection_calls"] == scenario.head_projections\n'
    '    assert other.counts["projection_rows"] == 8',
    1,
)
OWNER_DECOY_HEAD_BEFORE_TIE_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    head = build_decoy()\n'
    '    assert head.counts["projection_calls"] == 8\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)

# A helper that receives the scenario is trusted provenance, so a local
# `build_decoy(scenario)` that forwards it stays accepted even though its body
# is not read. `head` is not a parameter here, so tightening the rule to a bare
# parameter refuses this fixture.
OWNER_DECOY_SCENARIO_PROVENANCE_SOURCE = (
    VALID_DECOMPOSITION_SOURCE.replace(
        "def test_rows(head, base, scenario):",
        "def test_rows(base, scenario):",
        1,
    )
    .replace(
        '    assert head.counts["projection_calls"] == scenario.head_projections',
        "    def build_decoy(scenario):\n"
        "        return scenario\n"
        "\n"
        "    head = build_decoy(scenario)\n"
        '    assert head.counts["projection_calls"] == scenario.head_projections',
        1,
    )
)

# A helper that takes no scenario argument is not provenance. The calls assert
# still ties `scenario.head_projections` through `other`, and the rows assert
# reads `other`, so the calls tie selects the decoy while the rows gate refuses.
OWNER_DECOY_NO_ARGUMENT_TIE_SOURCE = (
    VALID_DECOMPOSITION_SOURCE.replace(
        "def test_rows(head, base, scenario):",
        "def test_rows(base, scenario):",
        1,
    )
    .replace(
        '    assert head.counts["projection_calls"] == scenario.head_projections',
        "    def build_decoy():\n"
        "        return object()\n"
        "\n"
        "    other = build_decoy()\n"
        '    assert other.counts["projection_calls"] == scenario.head_projections',
        1,
    )
    .replace(
        '    assert head.counts["projection_rows"] == 8',
        '    assert other.counts["projection_rows"] == 8',
        1,
    )
)

# The handler and context classifiers use one rule for an attribute: a name
# that is not a known non-catcher is a possible catcher. `errors.ASSERTION`
# swallows on both paths and `errors.ValueError` is accepted on both.
OWNER_TRY_ATTRIBUTE_CATCHER_ROWS_SOURCE = (
    "errors = object()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    try:\n        assert head.counts["projection_rows"] == 8\n'
        '    except errors.ASSERTION:\n        pass',
        1,
    )
)
OWNER_SUPPRESS_ATTRIBUTE_CATCHER_ROWS_SOURCE = (
    "errors = object()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(errors.ASSERTION):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_TRY_ATTRIBUTE_VALUE_ERROR_CONTROL_SOURCE = (
    "errors = object()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    try:\n        assert head.counts["projection_rows"] == 8\n'
        '    except errors.ValueError:\n        pass',
        1,
    )
)
OWNER_SUPPRESS_ATTRIBUTE_VALUE_ERROR_CONTROL_SOURCE = (
    "errors = object()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(errors.ValueError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A real rows pin under `mock.patch.object(...)` is refused: an attribute call
# target is a possible suppressor and `target` is an unclassifiable object.
# Recognizing the patch factories is not attempted, so the false rejection is
# a named limit, pinned here so a change to it is deliberate.
OWNER_PATCH_OBJECT_CONTROL_SOURCE = (
    "from unittest import mock\n"
    "target = object()\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with mock.patch.object(target, "field"):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_FOR_TARGET_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    for ERR in (AssertionError,):\n'
        '        pass\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_WITH_TARGET_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with manager() as ERR:\n'
        '        pass\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A non-builtins import that rebinds an earlier alias is unknown, so the older
# classification does not survive.
OWNER_IMPORT_REBIND_ROWS_SOURCE = (
    "ERR = ValueError\n"
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A non-builtins import with no earlier binding is not classified either, so
# the imported name is unresolved and the suppressed rows assert is refused
# even when the imported value is a non-catcher.
OWNER_NON_BUILTINS_IMPORT_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A match body and a match capture are guarded like an if or a loop body: the
# binding may not run, so an earlier classification does not survive.
OWNER_MATCH_BODY_REBIND_ROWS_SOURCE = (
    "ERR = ValueError\n"
    "match FLAG:\n"
    "    case 1:\n"
    "        ERR = AssertionError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MATCH_MAPPING_CAPTURE_ROWS_SOURCE = (
    "ERR = ValueError\n"
    "match FLAG:\n"
    "    case {**ERR}:\n"
    "        pass\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_MATCH_CAPTURE_ROWS_SOURCE = (
    "ERR = ValueError\n"
    "match FLAG:\n"
    "    case ERR:\n"
    "        pass\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MATCH_CAPTURE_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    match FLAG:\n'
        '        case ERR:\n'
        '            pass\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MATCH_LIST_CAPTURE_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    match FLAG:\n'
        '        case [ERR]:\n'
        '            pass\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# The rows receiver must be the same name the calls tie reads, and must not be
# rebound between the two asserts.
OWNER_ROWS_OTHER_RECEIVER_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    other = object()\n'
    '    assert other.counts["projection_rows"] == 8',
    1,
)
OWNER_ROWS_HEAD_REBOUND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    head = build_decoy()\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# The rows assert may come first. A rebind between the two asserts must be
# caught in either order.
OWNER_ROWS_BEFORE_CALLS_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_rows"] == 8\n'
    '    head = build_decoy()\n'
    '    assert head.counts["projection_calls"] == scenario.head_projections',
    1,
)

# Every binding form rebinds the receiver name in the owner's own scope. The
# scan reads imports, nested def and class names, a match mapping rest and a
# walrus inside a comprehension, not only a plain store.
OWNER_ROWS_IMPORT_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    import decoy as head\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ROWS_FROM_IMPORT_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    from decoys import decoy as head\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ROWS_DEF_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    def head():\n'
    '        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ROWS_CLASS_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    class head:\n'
    '        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ROWS_MATCH_MAPPING_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    match FLAG:\n'
    '        case {**head}:\n'
    '            pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ROWS_COMP_WALRUS_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    [head := build_decoy() for _ in (0,)]\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)

# A nested def's default or decorator, a class base and a lambda default run in
# the owner's scope, so a walrus there rebinds the receiver.
OWNER_ROWS_DEF_DEFAULT_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    def f(x=(head := build_decoy())):\n'
    '        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ROWS_DECORATOR_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    @(head := build_decoy())\n'
    '    def f():\n'
    '        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ROWS_CLASS_BASE_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    class C((head := build_decoy())):\n'
    '        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ROWS_LAMBDA_DEFAULT_REBIND_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    g = lambda x=(head := build_decoy()): x\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)

# A walrus rebinds an earlier alias to a catcher. It is recorded as unknown, so
# the suppressor call fails closed.
OWNER_WALRUS_CATCHER_REBIND_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    (ERR := AssertionError)\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_COMPREHENSION_WALRUS_CATCHER_REBIND_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    [ERR := AssertionError for _ in (0,)]\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A walrus in a nested def's default or decorator, a class base or a lambda
# default runs in the owner's scope, so it can rebind the alias to a catcher.
OWNER_DEF_DEFAULT_CATCHER_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    def f(x=(ERR := AssertionError)):\n'
        '        pass\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_DECORATOR_CATCHER_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    @(ERR := AssertionError)\n'
        '    def f():\n'
        '        pass\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_CLASS_BASE_CATCHER_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    class C((ERR := AssertionError)):\n'
        '        pass\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_LAMBDA_DEFAULT_CATCHER_ROWS_SOURCE = (
    "ERR = ValueError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    g = lambda x=(ERR := AssertionError): x\n'
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_DEF_DEFAULT_CATCHER_ROWS_SOURCE = (
    "ERR = ValueError\n"
    "def f(x=(ERR := AssertionError)):\n"
    "    pass\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with contextlib.suppress(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A suppressor alias bound through a tuple target or a walrus is read too.
OWNER_TUPLE_SUPPRESSOR_ALIAS_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    quiet, _ = contextlib.suppress, None\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_WALRUS_SUPPRESSOR_ALIAS_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    (quiet := contextlib.suppress)\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A suppressor alias bound by a walrus in a comprehension or a nested default,
# and a conditional or list value, is read too.
OWNER_DEF_DEFAULT_WALRUS_SUPPRESSOR_ALIAS_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    def helper(x=(quiet := contextlib.suppress)):\n'
        '        pass\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_COMP_WALRUS_SUPPRESSOR_ALIAS_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    [(quiet := contextlib.suppress) for _ in (0,)]\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_COMP_WALRUS_SUPPRESSOR_ALIAS_ROWS_SOURCE = (
    "from errs import ERR\n"
    "[(quiet := contextlib.suppress) for _ in (0,)]\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_IFEXP_SUPPRESSOR_ALIAS_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    quiet = (contextlib.suppress if FLAG else contextlib.suppress)\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_LIST_TUPLE_SUPPRESSOR_ALIAS_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    quiet, _ = [contextlib.suppress, None]\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A call through a name bound by a form the reader cannot classify is a
# possible suppressor, so an unresolved argument there fails closed. The six
# binding forms below are all unclassified.
OWNER_LIST_TARGET_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    [quiet, other] = contextlib.suppress, None\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_NESTED_TARGET_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    (a, (quiet, b)) = (1, (contextlib.suppress, 2))\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_STARRED_TARGET_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    *rest, quiet = 1, 2, contextlib.suppress\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_FOR_TARGET_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    for quiet in (contextlib.suppress,):\n'
        '        pass\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_SUBSCRIPT_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    quiet = [contextlib.suppress][0]\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BOOLOP_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    quiet = FLAG or contextlib.suppress\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A wrapper def binds a callable the reader cannot classify, so a call through
# it is a possible suppressor.
OWNER_WRAPPER_DEF_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    def quiet(error):\n'
        '        return contextlib.suppress(error)\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# A parameter is a call target the reader cannot classify, so a call through it
# is a possible suppressor. An unresolved import, a match binding, an attribute
# and a subscript call are possible suppressors too.
OWNER_PARAMETER_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        'def test_rows(head, base, scenario):',
        'def test_rows(head, base, scenario, quiet):',
        1,
    ).replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_PARAMETER_DEFAULT_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        'def test_rows(head, base, scenario):',
        'def test_rows(head, base, scenario, quiet=contextlib.suppress):',
        1,
    ).replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_STAR_IMPORT_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    "from helpers import *\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MATCH_BIND_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    match contextlib.suppress:\n'
        '        case quiet:\n'
        '            pass\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_ATTRIBUTE_CALL_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with helpers.quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_SUBSCRIPT_CALL_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with TABLE[0](ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

# An `except ... as` target, an import alias and an augmented assignment are
# all call targets the reader cannot classify, so a call through them is a
# possible suppressor and an unresolved imported catcher fails closed.
OWNER_EXCEPT_TARGET_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    try:\n'
        '        pass\n'
        '    except ValueError as quiet:\n'
        '        pass\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_IMPORT_AS_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    "import helpers as quiet\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_AUGMENTED_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    quiet = 0\n'
        '    quiet += contextlib.suppress\n'
        '    with quiet(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
SCALE_PARAMETER_SUPPRESSOR_TOTAL_SOURCE = (
    "from errs import ERR\n"
    + VALID_SCALE_SOURCE.replace(
        'def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256):',
        'def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections, output_sha256, quiet):',
        1,
    ).replace(
        '    assert facts["read_member_manifest"] == 750',
        '    with quiet(ERR):\n'
        '        assert facts["read_member_manifest"] == 750',
        1,
    )
)

# A builtin name is safe only when nothing binds it and there is no star import.
# A parameter, a match capture or a star import can make a builtin a suppressor.
OWNER_BUILTIN_PARAMETER_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        'def test_rows(head, base, scenario):',
        'def test_rows(head, base, scenario, input):',
        1,
    ).replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with input(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_BUILTIN_PARAMETER_DEFAULT_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        'def test_rows(head, base, scenario):',
        'def test_rows(head, base, scenario, vars=contextlib.suppress):',
        1,
    ).replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with vars(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_STAR_IMPORT_BUILTIN_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    "from helpers import *\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with print(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_MATCH_BUILTIN_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    "match contextlib.suppress:\n"
    "    case print:\n"
    "        pass\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with print(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_LOCAL_MATCH_BUILTIN_SUPPRESSOR_ROWS_SOURCE = (
    "from errs import ERR\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    match contextlib.suppress:\n'
        '        case print:\n'
        '            pass\n'
        '    with print(ERR):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
SCALE_STAR_IMPORT_BUILTIN_SUPPRESSOR_TOTAL_SOURCE = (
    "from errs import ERR\n"
    "from helpers import *\n"
    + VALID_SCALE_SOURCE.replace(
        '    assert facts["read_member_manifest"] == 750',
        '    with print(ERR):\n'
        '        assert facts["read_member_manifest"] == 750',
        1,
    )
)

# A compound scale comparison is a deliberate refusal: each key must be
# compared to its own literal in a single comparison.
COMPOUND_SCALE_PIN_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["read_member_manifest"] == 750',
    '    assert facts["read_member_manifest"] == 750 and '
    'facts["target_reads"] == 500',
    1,
)

# The scale reader shares the catcher classifier and now runs the dynamic
# filter with no accepted presence guard, so an aliased suppress and a total
# under a dynamic `if` or a may-not-run loop body do not pin the total.
SCALE_MODULE_ALIAS_SUPPRESS_TOTAL_SOURCE = (
    "ERR = AssertionError\n"
    + VALID_SCALE_SOURCE.replace(
        '    assert facts["read_member_manifest"] == 750',
        '    with contextlib.suppress(ERR):\n'
        '        assert facts["read_member_manifest"] == 750',
        1,
    )
)
SCALE_VALUE_ERROR_ALIAS_SUPPRESS_TOTAL_SOURCE = (
    "ERR = ValueError\n"
    + VALID_SCALE_SOURCE.replace(
        '    assert facts["read_member_manifest"] == 750',
        '    with contextlib.suppress(ERR):\n'
        '        assert facts["read_member_manifest"] == 750',
        1,
    )
)
SCALE_DYNAMIC_IF_TOTAL_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["read_member_manifest"] == 750',
    '    if FLAG:\n        assert facts["read_member_manifest"] == 750',
    1,
)
SCALE_FOR_BODY_TOTAL_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["read_member_manifest"] == 750',
    '    for _ in ITEMS:\n        assert facts["read_member_manifest"] == 750',
    1,
)
SCALE_STATIC_BRANCH_TOTAL_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["read_member_manifest"] == 750',
    '    if True:\n        assert facts["read_member_manifest"] == 750',
    1,
)

OWNER_MODULE_TEST_FALSE_SOURCE = "__test__ = False\n" + VALID_DECOMPOSITION_SOURCE
OWNER_LOCALS_ACCESS_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + '\nlocals()["test_rows"] = None\n'
)
OWNER_SYS_MODULES_IMPORT_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\nfrom sys import modules\nsetattr(modules[__name__], "test_rows", None)\n'
)

OWNER_MODULE_TEST_FALSY_SOURCES = tuple(
    "__test__ = " + value + "\n" + VALID_DECOMPOSITION_SOURCE
    for value in ("0", "None", "''", "()", "not True")
)
OWNER_MODULE_TEST_TUPLE_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\n__test__, _x = False, 1\n"
)
OWNER_MODULE_TEST_WALRUS_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\n(__test__ := False)\n"
)
OWNER_MODULE_TEST_IF_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\nif True:\n    __test__ = False\n"
)
OWNER_MODULE_TEST_GLOBALS_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + '\nglobals()["__test__"] = False\n'
)
OWNER_MODULE_TEST_UPDATE_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\nglobals().update(__test__=False)\n"
)
OWNER_MODULE_TEST_SETATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\nsetattr(sys.modules[__name__], "__test__", False)\n'
)
OWNER_MODULE_TEST_EXEC_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + '\nexec("__test__ = False")\n'
)
OWNER_MODULE_TEST_IMPORT_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\nfrom helpers import __test__\n"
)
OWNER_MODULE_TEST_TRUE_SOURCE = "__test__ = True\n" + VALID_DECOMPOSITION_SOURCE
OWNER_NAMESPACE_HANDLE_SOURCE = (
    "G = globals()\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nG.update(test_rows=None)\n"
)
OWNER_MODULE_HANDLE_SOURCE = (
    "MOD = sys.modules[__name__]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nMOD.__dict__.update(test_rows=None)\n"
)
OWNER_IMPORTLIB_HANDLE_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nimportlib.import_module(__name__).__dict__.update(test_rows=None)\n"
)

OWNER_MODULE_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nimport sys\nMOD = sys.modules[__name__]\nMOD.__test__ = False\n"
)
OWNER_MODULE_IMPORTLIB_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nimport importlib\n"
    + "importlib.import_module(__name__).__test__ = False\n"
)
OWNER_MODULE_SYSMODULES_ALIAS_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nimport sys\nS = sys.modules\nS[__name__].__test__ = False\n"
)
OWNER_MODULE_HANDLE_PYTESTMARK_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nimport sys\nMOD = sys.modules[__name__]\n"
    + "MOD.pytestmark = [pytest.mark.skip(reason=\"module attribute\")]\n"
)

OWNER_IMPORTLIB_FROM_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nfrom importlib import import_module\n"
    + "import_module(__name__).__test__ = False\n"
)
OWNER_IMPORTLIB_AS_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nimport importlib as il\n"
    + "il.import_module(__name__).__test__ = False\n"
)
OWNER_IF_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nif True:\n    MOD = sys.modules[__name__]\nMOD.__test__ = False\n"
)
OWNER_TRY_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\ntry:\n    MOD = sys.modules[__name__]\n"
    + "except Exception:\n    MOD = None\nMOD.__test__ = False\n"
)
OWNER_FOR_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nfor MOD in [sys.modules[__name__]]:\n    pass\n"
    + "MOD.__test__ = False\n"
)
OWNER_WITH_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nfrom contextlib import nullcontext\n"
    + "with nullcontext(sys.modules[__name__]) as MOD:\n    pass\n"
    + "MOD.__test__ = False\n"
)
OWNER_TUPLE_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nMOD, X = sys.modules[__name__], 1\nMOD.__test__ = False\n"
)
OWNER_MODULES_GET_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nM = sys.modules.get(__name__)\nM.__test__ = False\n"
)
OWNER_IF_HANDLE_SETATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nif True:\n    MOD = sys.modules[__name__]\n"
    + 'setattr(MOD, "__test__", False)\n'
)
OWNER_IF_HANDLE_PYTESTMARK_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nif True:\n    MOD = sys.modules[__name__]\n"
    + "MOD.pytestmark = [pytest.mark.skip]\n"
)
OWNER_MATCH_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nmatch sys.modules[__name__]:\n    case MOD:\n        pass\n"
    + "MOD.__test__ = False\n"
)
OWNER_HELPER_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\nM = helper()\nM.__test__ = False\n"
)

OWNER_GETATTR_MODULES_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nM = getattr(sys, \"modules\")[__name__]\nM.__test__ = False\n"
)
OWNER_GETATTR_GET_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nM = getattr(sys, \"modules\").get(__name__)\nM.__test__ = False\n"
)
OWNER_IFEXP_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nM = sys.modules[__name__] if True else None\nM.__test__ = False\n"
)
OWNER_OR_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nM = sys.modules[__name__] or None\nM.__test__ = False\n"
)
OWNER_LIST_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nM = [sys.modules[__name__]][0]\nM.__test__ = False\n"
)
OWNER_NEXT_ITER_HANDLE_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nM = next(iter([sys.modules[__name__]]))\nM.__test__ = False\n"
)
OWNER_HELPER_GLOBAL_TEST_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\ndef _hide():\n    global __test__\n    __test__ = False\n_hide()\n"
)
OWNER_HELPER_GLOBAL_PYTESTMARK_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\npytestmark = []\ndef _hide():\n    pytestmark.append(pytest.mark.skip)\n"
    + "_hide()\n"
)
OWNER_LOCAL_PYTESTMARK_CONTROL_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\ndef _helper():\n    pytestmark = [pytest.mark.skip]\n"
    + "    return pytestmark\n"
)
OWNER_SHADOWED_BASE_EXCEPTION_SOURCE = (
    "BaseException = ValueError\n" + VALID_DECOMPOSITION_SOURCE
)
OWNER_IMPORTLIB_ALIAS_HANDLE_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nfrom importlib import import_module as im\n"
    + "M = im(__name__)\n"
    + "M.pytestmark = [pytest.mark.skip(reason=\"alias handle\")]\n"
)

OWNER_REBOUND_SKIP_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\ntest_rows = pytest.mark.skip(reason="late")(test_rows)\n'
)
OWNER_DELETED_SOURCE = VALID_DECOMPOSITION_SOURCE + "\ndel test_rows\n"
OWNER_DISABLED_TEST_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\ntest_rows.__test__ = False\n"
)
OWNER_PYTESTMARK_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\ntest_rows.pytestmark = [pytest.mark.skip]\n"
)
OWNER_APPEND_PYTESTMARK_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\ntest_rows.pytestmark.append(pytest.mark.skip(reason="late"))\n'
)
OWNER_SETATTR_TEST_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + '\nsetattr(test_rows, "__test__", False)\n'
)
OWNER_FOR_TARGET_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\nfor test_rows in [None]:\n    pass\n"
)
OWNER_WALRUS_REBIND_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\n(test_rows := None)\n"
)
OWNER_CLASS_BODY_REBIND_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nclass _X:\n    test_rows.__test__ = False\n"
)
OWNER_GLOBAL_DEL_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\ndef _hide():\n    global test_rows\n    del test_rows\n_hide()\n"
)
OWNER_DEFAULT_REBIND_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\ndef _x(a=setattr(test_rows, "__test__", False)):\n    pass\n'
)
OWNER_GLOBALS_ACCESS_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\nglobals()['test_' + 'rows'] = None\n"
)
OWNER_SYSMODULES_ATTR_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nimport sys\nsys.modules[__name__].test_rows = None\n"
)
OWNER_IMPORT_ALIAS_REBIND_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\nimport os as test_rows\n"
)
OWNER_STAR_IMPORT_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\nfrom unknown import *\n"
)
OWNER_FUNC_GLOBALS_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\ndef _f():\n    globals()["test_rows"] = None\n_f()\n'
)

OWNER_CLASS_NAME_REBIND_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + "\nclass test_rows:\n    pass\n"
)
OWNER_WITH_TARGET_REBIND_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nwith open(__file__) as test_rows:\n    pass\n"
)
OWNER_MATCH_TARGET_REBIND_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nmatch None:\n    case test_rows:\n        pass\n"
)
OWNER_EXEC_REBIND_SOURCE = (
    VALID_DECOMPOSITION_SOURCE + '\nexec("test_rows = None")\n'
)

OWNER_NESTED_DEF_REBIND_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nif True:\n    def test_rows():\n        pass\n"
)

OWNER_CLASS_DECORATOR_REBIND_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\ndef _hide(target):\n    target.__test__ = False\n    return lambda cls: cls\n"
    "@_hide(test_rows)\nclass _X:\n    pass\n"
)

OWNER_ASSIGN_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    hidden = pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ASSERT_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    assert pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TERNARY_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    pytest.skip("no rows") if 1 else None\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_CLASS_BODY_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    class Inner:\n        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_CLASS_BASE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    class Inner(pytest.skip("no rows")):\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_DEF_DEFAULT_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    def inner(value=pytest.skip("no rows")):\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_DEF_DECORATOR_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    @pytest.skip("no rows")\n    def inner():\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_SUBSCRIPT_ASSIGN_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    d[pytest.skip("no rows")] = 1\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_SUBSCRIPT_AUGASSIGN_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    d[pytest.skip("no rows")] += 1\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WITH_TARGET_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with open(__file__) as d[pytest.skip("no rows")]:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_DEL_TARGET_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    del [pytest.skip("no rows")][0]\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_MATCH_GUARD_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    match 1:\n        case _ if pytest.skip("no rows"):\n            pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_ZERO_DIVISION_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n    except ZeroDivisionError:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_KEYBOARD_INTERRUPT_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n    except KeyboardInterrupt:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_SYSTEM_EXIT_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n    except SystemExit:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_ATTRIBUTE_EXCEPTION_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n    except builtins.Exception:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_TUPLE_NONCATCH_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n    except (ZeroDivisionError,):\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_ELSE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        x = 0\n    except BaseException:\n        raise\n    else:\n        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_ELSE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pass\n    except ValueError:\n        pass\n    else:\n        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_ELSE_LITERAL_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        x = 0\n    except BaseException:\n        pass\n    else:\n        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_FILE_NOT_FOUND_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n'
    '    except FileNotFoundError:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_STOP_ITERATION_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n'
    '    except StopIteration:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_BASE_PASS_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n'
    '    except BaseException:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_ELSE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        pass\n    else:\n        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_ELSE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while False:\n        pass\n    else:\n        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_ELSE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        pass\n    else:\n        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_DEAD_BREAK_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        if False:\n            break\n        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_DEAD_BREAK_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        if False:\n            break\n        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_DEAD_BREAK_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while True:\n        if 0:\n            break\n        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_DEAD_BREAK_ELSE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        if 0:\n            break\n        pass\n    else:\n        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_SKIP_EXCEPT_FAILED_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n    except Failed:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_SKIP_EXCEPT_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n    except Exit:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_FAIL_EXCEPT_SKIPPED_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.fail("no rows")\n    except Skipped:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_ASSIGN_EXIT_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        x = pytest.skip("no rows")\n        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_ASSERT_EXIT_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        assert pytest.skip("no rows")\n        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_ALIAS_EXIT_BREAK_SOURCE = (
    "bail = pytest.skip\n" + VALID_DECOMPOSITION_SOURCE
).replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        bail("no rows")\n        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_IF_RETURN_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        if True:\n            return\n        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_IF_SKIP_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        if True:\n            pytest.skip("no rows")\n        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_WITH_RETURN_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        with ctx:\n            return\n        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_TRY_SKIP_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        try:\n            pytest.skip("no rows")\n        finally:\n            pass\n        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_TRY_RETURN_EXCEPT_BASE_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        try:\n            return\n        except BaseException:\n            break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_TRY_SKIP_EXCEPT_VALUE_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        try:\n            pytest.skip("no rows")\n        except ValueError:\n            break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_TRY_RETURN_EXCEPT_EXC_PASS_ELSE_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        try:\n            return\n        except Exception:\n            pass\n        else:\n            break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_SKIP_EXCEPT_HELPERS_BASE_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n    except Helpers.BaseException:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_BREAK_ACCEPT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while True:\n        try:\n            break\n        except ValueError:\n            pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_CALL_BREAK_ACCEPT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while True:\n        try:\n            f()\n            break\n        except ValueError:\n            pass\n        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_BREAK_FINALLY_ACCEPT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        try:\n            break\n        finally:\n            pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_RETURN_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        try:\n            return\n            break\n        except BaseException:\n            pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_LITERAL_EMPTY_BREAK_ELSE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        try:\n            x = 1\n        except BaseException:\n            break\n        else:\n            return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_PASS_VALUE_BREAK_ELSE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        try:\n            pass\n        except ValueError:\n            break\n        else:\n            pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_TRY_PASS_BASE_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while True:\n        try:\n            pass\n        except BaseException:\n            break\n    return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_TRY_LITERAL_VALUE_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        try:\n            x = 1\n        except ValueError:\n            break\n    return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_MATCH_FALSE_GUARD_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while True:\n        match 1:\n            case _ if False:\n                break\n        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_MATCH_TRUE_GUARD_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        match 1:\n            case _ if True:\n                break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_RAISING_ELSE_CONTROL_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        something()\n    except ValueError:\n        pass\n'
    '    else:\n        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_ELSE_DIV_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        x = 1 / 1\n    except ValueError:\n        pass\n    else:\n        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_ASSIGN_EXIT_BREAK_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while True:\n        x = pytest.skip("no rows")\n        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_SYS_EXIT_EXCEPT_OUTCOME_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        sys.exit(1)\n    except OutcomeException:\n        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# A rows assert whose failure is caught still reads the key but never fails the
# test, so it is not a pin.
OWNER_TRY_ASSERTION_ERROR_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        assert head.counts["projection_rows"] == 8\n'
    '    except AssertionError:\n        pass',
    1,
)
OWNER_TRY_EXCEPTION_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        assert head.counts["projection_rows"] == 8\n'
    '    except Exception:\n        pass',
    1,
)
OWNER_TRY_BARE_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        assert head.counts["projection_rows"] == 8\n'
    '    except:\n        pass',
    1,
)
OWNER_TRY_TUPLE_ASSERTION_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        assert head.counts["projection_rows"] == 8\n'
    '    except (ValueError, AssertionError):\n        pass',
    1,
)
OWNER_SUPPRESS_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with contextlib.suppress(AssertionError):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_SUPPRESS_EXCEPTION_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with contextlib.suppress(Exception):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)

OWNER_TRY_ALIAS_ASSERTION_ROWS_SOURCE = (
    "AE = AssertionError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    try:\n        assert head.counts["projection_rows"] == 8\n'
        '    except AE:\n        pass',
        1,
    )
)
OWNER_SUPPRESS_ALIAS_ROWS_SOURCE = (
    "import contextlib as ctx\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with ctx.suppress(AssertionError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)

OWNER_SUPPRESS_RENAMED_SOURCE = (
    "from contextlib import suppress as ignore\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    with ignore(AssertionError):\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_PYTEST_RAISES_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with pytest.raises(AssertionError):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)

OWNER_PYTEST_RAISES_KEYWORD_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with pytest.raises(expected_exception=AssertionError):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
# A subscript handler type and a starred suppress argument cannot be read
# statically, so both are assumed to catch the assert and are refused.
OWNER_TRY_SUBSCRIPT_ERRORS_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        assert head.counts["projection_rows"] == 8\n'
    '    except ERRORS[0]:\n        pass',
    1,
)
OWNER_SUPPRESS_STARRED_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with contextlib.suppress(*ERRORS):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
# A handler type the reader cannot classify may be `AssertionError`, so a call,
# an attribute lookup built by `getattr` and a conditional expression each fail
# closed. A subscript context argument is the same kind of unreadable value.
OWNER_TRY_CALL_ERRORS_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        assert head.counts["projection_rows"] == 8\n'
    '    except pick(0):\n        pass',
    1,
)
OWNER_TRY_GETATTR_ERRORS_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        assert head.counts["projection_rows"] == 8\n'
    '    except getattr(builtins, "AssertionError"):\n        pass',
    1,
)
OWNER_TRY_IFEXP_ERRORS_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        assert head.counts["projection_rows"] == 8\n'
    '    except (A if X else B):\n        pass',
    1,
)
OWNER_SUPPRESS_SUBSCRIPT_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with contextlib.suppress(ERRORS[0]):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_OPEN_CONTROL_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with open(__file__):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
# `with mock.patch("__name__"):` around a real rows assert is now refused: the
# call target is not a known suppress or raises call, so its exit behavior is
# undecided even though its argument is a string. Recognizing the patch
# factories is not attempted, so the false rejection is a named cost, pinned
# here so a change to it is deliberate.
OWNER_PATCH_CONTROL_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with mock.patch("__name__"):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_MARK_STATEMENT_ACCEPT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    pytest.mark.skip(reason="a mark, not an exit")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_PYTEST_RAISES_VALUE_ERROR_CONTROL_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with pytest.raises(ValueError):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_STAR_ASSERTION_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        assert head.counts["projection_rows"] == 8\n'
    '    except* AssertionError:\n        pass',
    1,
)
OWNER_VALUE_ERROR_REBOUND_SOURCE = (
    "ValueError = AssertionError\n"
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    try:\n        assert head.counts["projection_rows"] == 8\n'
        '    except ValueError:\n        pass',
        1,
    )
)
# A handler that cannot catch AssertionError does not swallow the pin. A
# dynamic `if` may skip its body, so an assert under one is not a pin either,
# unless the guard is the control row's own `scenario.<field> is not None`
# presence check, which runs the body for the control row. The platform check
# here is no such guard and is now refused.
OWNER_TRY_VALUE_ERROR_ROWS_CONTROL_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        assert head.counts["projection_rows"] == 8\n'
    '    except ValueError:\n        pass',
    1,
)
OWNER_DYNAMIC_CONDITIONAL_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if SOME_FLAG:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_DYNAMIC_CONDITIONAL_CALLS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    if SOME_FLAG:\n'
    '        assert head.counts["projection_calls"] == scenario.head_projections\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_DYNAMIC_PLATFORM_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if sys.platform == "win32":\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
# The live owner's guard: the four-object control row sets the field, so the
# guarded rows assert still runs for that row and remains a pin.
OWNER_CONTROL_ROW_PRESENCE_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if scenario.head_projection_rows is not None:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
# The same guard on a renamed SCENARIOS parameter is still the live shape.
OWNER_RENAMED_PRESENCE_ROWS_SOURCE = (
    VALID_DECOMPOSITION_SOURCE.replace(
        '@pytest.mark.parametrize("scenario", SCENARIOS)',
        '@pytest.mark.parametrize("row", SCENARIOS)',
        1,
    )
    .replace(
        'assert head.counts["projection_calls"] == scenario.head_projections',
        'assert head.counts["projection_calls"] == row.head_projections',
        1,
    )
    .replace(
        '    assert head.counts["projection_rows"] == 8',
        '    if row.head_projection_rows is not None:\n'
        '        assert head.counts["projection_rows"] == 8',
        1,
    )
)
# The else branch of the presence guard runs only when the control row leaves
# the field unset, so it is not the guard. Nor is the same attribute read on a
# response object instead of the scenario parameter.
OWNER_PRESENCE_GUARD_ELSE_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if scenario.head_projection_rows is not None:\n'
    '        pass\n'
    '    else:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_RESPONSE_PRESENCE_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if head.head_projection_rows is not None:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
# Rebinding the SCENARIOS parameter replaces the row the guard or the calls tie
# reads, so the guard is no longer the control row's presence check and the tie
# no longer names that row. A direct assignment and a `dataclasses.replace`
# call are both a rebind; assigning another name is the control.
OWNER_SCENARIO_REBIND_GUARD_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    scenario = OTHER\n'
    '    if scenario.head_projection_rows is not None:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_SCENARIO_REPLACE_GUARD_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    scenario = dataclasses.replace(scenario, head_projection_rows=8)\n'
    '    if scenario.head_projection_rows is not None:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_SCENARIO_REBIND_CALLS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections',
    '    scenario = OTHER\n'
    '    assert head.counts["projection_calls"] == scenario.head_projections',
    1,
)
# A tuple table is read by both classifiers, so its presence guard is accepted
# and a scenario rebind disqualifies it exactly as a list table does.
OWNER_TUPLE_SCENARIOS_PRESENCE_ROWS_SOURCE = (
    OWNER_CONTROL_ROW_PRESENCE_ROWS_SOURCE.replace(
        '@pytest.mark.parametrize("scenario", SCENARIOS)',
        '@pytest.mark.parametrize("scenario", tuple(SCENARIOS))',
        1,
    )
)
OWNER_TUPLE_SCENARIOS_REBIND_CALLS_SOURCE = (
    OWNER_SCENARIO_REBIND_CALLS_SOURCE.replace(
        '@pytest.mark.parametrize("scenario", SCENARIOS)',
        '@pytest.mark.parametrize("scenario", tuple(SCENARIOS))',
        1,
    )
)

OWNER_SCENARIO_REPLACE_CALLS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections',
    '    scenario = dataclasses.replace(scenario, head_projections=2)\n'
    '    assert head.counts["projection_calls"] == scenario.head_projections',
    1,
)
OWNER_SCENARIO_NO_REBIND_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    other = scenario\n'
    '    if scenario.head_projection_rows is not None:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
# A rows or calls assert inside a loop that may run zero times, a handler that
# runs only on an exception, a match arm that may not match, or after a dynamic
# `if` that returns may not run, so none of them is a pin.
OWNER_WHILE_DYNAMIC_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while FLAG:\n'
    '        assert head.counts["projection_rows"] == 8\n'
    '        break',
    1,
)
OWNER_FOR_DYNAMIC_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_EXCEPT_DYNAMIC_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n'
    '        pass\n'
    '    except ValueError:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_MATCH_DYNAMIC_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    match FLAG:\n'
    '        case 1:\n'
    '            assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_DYNAMIC_IF_RETURN_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if FLAG:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_DYNAMIC_CALLS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    while FLAG:\n'
    '        assert head.counts["projection_calls"] == scenario.head_projections\n'
    '        assert head.counts["projection_rows"] == 8\n'
    '        break',
    1,
)
OWNER_DYNAMIC_IF_RETURN_CALLS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    if FLAG:\n'
    '        return\n'
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)

# A return in the accepted presence guard's body ends the test for the control
# row, so the rows assert after it may not run. A return also carries out of a
# `with` body, a `try` body or a static branch. A skip or exit call nested one
# block down does not carry, because a handler may catch the exception it
# raises; that form is a named limit.
OWNER_GUARD_BODY_RETURN_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if scenario.head_projection_rows is not None:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WITH_DYNAMIC_EXIT_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with open(__file__):\n'
    '        if FLAG:\n'
    '            return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WITH_DYNAMIC_EXIT_CALLS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    with open(__file__):\n'
    '        if FLAG:\n'
    '            return\n'
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_FINALLY_EXIT_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n'
    '        if FLAG:\n'
    '            return\n'
    '    finally:\n'
    '        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_STATIC_TRUE_NESTED_EXIT_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if True:\n'
    '        if FLAG:\n'
    '            return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_DYNAMIC_EXIT_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while FLAG:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_DYNAMIC_EXIT_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_HANDLER_EXIT_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n'
    '        f()\n'
    '    except ValueError:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# A skip or exit call inside a `try` body may be suppressed by a handler, so it
# is not carried out; the rows assert after it stays a named limit and is
# accepted rather than reported as dynamic.
OWNER_TRY_NESTED_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n'
    '        if FLAG:\n'
    '            pytest.skip("no rows")\n'
    '    except ValueError:\n'
    '        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WITH_PASS_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    with open(__file__):\n'
    '        pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# A break does not stop a return: the return may still end the test before the
# statement after the loop runs. A direct skip in a loop body or in a with body
# ends the test too. A skip in a handler or a try `else` is a named limit,
# because a sibling handler or the `else` runs on a path the reader cannot
# prove.
OWNER_WHILE_BREAK_RETURN_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while True:\n'
    '        if FLAG:\n'
    '            return\n'
    '        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_ITEMS_BREAK_RETURN_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        if FLAG:\n'
    '            return\n'
    '        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_LITERAL_BREAK_RETURN_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n'
    '        if FLAG:\n'
    '            return\n'
    '        break\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_DYNAMIC_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_DYNAMIC_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while FLAG:\n'
    '        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_HANDLER_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n'
    '        f()\n'
    '    except ValueError:\n'
    '        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_ELSE_NESTED_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n'
    '        f()\n'
    '    except ValueError:\n'
    '        pass\n'
    '    else:\n'
    '        if FLAG:\n'
    '            pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# An earlier possible exit still guards an assert wrapped in a `with` body: the
# walker must record the body even when the block already may exit. A dynamic
# loop may finish without breaking, so its `else` runs; a loop whose every path
# breaks never runs its `else`.
OWNER_WITH_AFTER_IF_RETURN_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if FLAG:\n'
    '        return\n'
    '    with open(__file__):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WITH_AFTER_IF_RETURN_CALLS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_calls"] == scenario.head_projections\n'
    '    assert head.counts["projection_rows"] == 8',
    '    if FLAG:\n'
    '        return\n'
    '    with open(__file__):\n'
    '        assert head.counts["projection_calls"] == scenario.head_projections\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WITH_AFTER_WHILE_RETURN_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while FLAG:\n'
    '        return\n'
    '    with open(__file__):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WITH_AFTER_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        pytest.skip("no rows")\n'
    '    with open(__file__):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WITH_AFTER_GUARD_RETURN_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if scenario.head_projection_rows is not None:\n'
    '        return\n'
    '    with open(__file__):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_ELSE_DYNAMIC_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while FLAG:\n'
    '        if X:\n'
    '            break\n'
    '    else:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_ELSE_DYNAMIC_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        if X:\n'
    '            break\n'
    '    else:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_ALWAYS_BREAK_ELSE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n'
    '        break\n'
    '    else:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# A loop that may run zero times still runs its `else`, so a return or skip
# there carries; only `while True` or a statically non-empty `for` whose every
# path breaks can prove the `else` never runs.
OWNER_FOR_ITEMS_BREAK_ELSE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        break\n'
    '    else:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_FLAG_BREAK_ELSE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while FLAG:\n'
    '        break\n'
    '    else:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_ITEMS_STATIC_BREAK_ELSE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        if True:\n'
    '            break\n'
    '    else:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WITH_AFTER_FOR_BREAK_ELSE_RETURN_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        break\n'
    '    else:\n'
    '        return\n'
    '    with open(__file__):\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_ITEMS_ELSE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        pass\n'
    '    else:\n'
    '        if FLAG:\n'
    '            pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_LITERAL_COND_BREAK_ELSE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n'
    '        if X:\n'
    '            break\n'
    '    else:\n'
    '        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_COND_BREAK_ELSE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    while FLAG:\n'
    '        if X:\n'
    '            break\n'
    '    else:\n'
    '        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# A continue reaches the next iteration before the trailing break, so the loop
# can finish without breaking and its else runs. A direct exit in a finally runs
# on every path, and this try's handlers cannot catch it.
OWNER_FOR_CONTINUE_BREAK_ELSE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n'
    '        if FLAG:\n'
    '            continue\n'
    '        break\n'
    '    else:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_CONTINUE_BREAK_ELSE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n'
    '        if FLAG:\n'
    '            continue\n'
    '        break\n'
    '    else:\n'
    '        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_TRY_CONTINUE_BREAK_ELSE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n'
    '        try:\n'
    '            f()\n'
    '        except ValueError:\n'
    '            continue\n'
    '        break\n'
    '    else:\n'
    '        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_FINALLY_DYNAMIC_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n'
    '        f()\n'
    '    finally:\n'
    '        if FLAG:\n'
    '            pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# A `finally` inside a loop or a static branch still runs on every path, so a
# direct exit there carries out of the enclosing block.
OWNER_FOR_TRY_FINALLY_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        try:\n'
    '            f()\n'
    '        finally:\n'
    '            pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_STATIC_TRUE_TRY_FINALLY_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if True:\n'
    '        try:\n'
    '            f()\n'
    '        finally:\n'
    '            if FLAG:\n'
    '                pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# A match inside a loop or a finally runs its case body, and a skip there ends
# the test before the rows assert.
OWNER_FOR_MATCH_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        match FLAG:\n'
    '            case 1:\n'
    '                pytest.skip("no rows")\n'
    '            case _:\n'
    '                pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_MATCH_TRY_FINALLY_SKIP_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in ITEMS:\n'
    '        match FLAG:\n'
    '            case 1:\n'
    '                try:\n'
    '                    f()\n'
    '                finally:\n'
    '                    pytest.skip("no rows")\n'
    '            case _:\n'
    '                pass\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_CONTROL_NONE_FIELD_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if scenario.head_reads is not None:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
).replace(
    "head_projection_rows=8,",
    "head_projection_rows=8,\n    head_reads=None,",
    1,
)
OWNER_CONTROL_NAME_FIELD_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if scenario.head_reads is not None:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
).replace(
    "head_projection_rows=8,",
    "head_projection_rows=8,\n    head_reads=READS,",
    1,
)
OWNER_STACKED_SCENARIO_PARAM_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    '@pytest.mark.parametrize("other", [1])\n'
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    1,
).replace(
    '    assert head.counts["projection_rows"] == 8',
    '    if other.head_projection_rows is not None:\n'
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_BREAK_ELSE_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    for _ in [1]:\n        break\n    else:\n        pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_BASE_RETURN_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n'
    '    except BaseException:\n        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_BARE_RETURN_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n'
    '    except:\n        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_MIXED_RETURN_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n'
    '    except ValueError:\n        pass\n'
    '    except BaseException:\n        return\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_BASE_SKIP_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    try:\n        pytest.skip("no rows")\n'
    '    except BaseException:\n        pytest.skip("caught")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
SCALE_TRY_ELSE_SKIP_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    try:\n        x = 0\n    except BaseException:\n        raise\n'
    '    else:\n        pytest.skip("no rows")\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
SCALE_TRY_BASE_RETURN_SKIP_SOURCE = VALID_SCALE_SOURCE.replace(
    '    assert facts["output_sha256"] == "a"',
    '    try:\n        pytest.skip("no rows")\n'
    '    except BaseException:\n        return\n'
    '    assert facts["output_sha256"] == "a"',
    1,
)
OWNER_MODULE_CLASS_SKIP_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\nclass _X:\n    pytest.skip("module", allow_module_level=True)\n'
)
OWNER_MODULE_DEFAULT_SKIP_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\ndef _inner(value=pytest.skip("module", allow_module_level=True)):\n'
    + "    pass\n"
)
OWNER_MODULE_DEL_TARGET_SKIP_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\ndel [pytest.skip("module", allow_module_level=True)][0]\n'
)
OWNER_CONTROL_DUPLICATE_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nif False:\n"
    "    Scenario(\n"
    '        "report-baseline-edge-four-object",\n'
    "        fixture,\n        command,\n        1,\n"
    '        "report-baseline",\n'
    "        head_projections=2,\n        head_projection_rows=8,\n    )\n"
)
OWNER_SETATTR_PYTESTMARK_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\nsetattr(sys.modules[__name__], "pytestmark", [pytest.mark.skip])\n'
)
OWNER_UPDATE_PYTESTMARK_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nglobals().update(pytestmark=[pytest.mark.skip])\n"
)
OWNER_EXEC_PYTESTMARK_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\nexec("pytestmark = [pytest.mark.skip]")\n'
)

OWNER_PYTESTMARK_SETDEFAULT_SOURCE = (
    'globals().setdefault("pytestmark", [pytest.mark.skip])\n'
    + VALID_DECOMPOSITION_SOURCE
)
OWNER_PYTESTMARK_SETITEM_SOURCE = (
    'globals().__setitem__("pytestmark", [pytest.mark.skip])\n'
    + VALID_DECOMPOSITION_SOURCE
)
OWNER_PYTESTMARK_UPDATE_SPLAT_SOURCE = (
    'globals().update(**{"pytestmark": [pytest.mark.skip]})\n'
    + VALID_DECOMPOSITION_SOURCE
)
OWNER_PYTESTMARK_HANDLE_SETDEFAULT_SOURCE = (
    'g = globals()\ng.setdefault("pytestmark", [pytest.mark.skip])\n'
    + VALID_DECOMPOSITION_SOURCE
)
OWNER_PYTESTMARK_GETATTR_APPEND_SOURCE = (
    'getattr(globals(), "pytestmark").append(pytest.mark.skip)\n'
    + VALID_DECOMPOSITION_SOURCE
)
OWNER_HELPER_GLOBAL_PYTESTMARK_ASSIGN_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\ndef hide():\n    global pytestmark\n"
    + "    pytestmark = [pytest.mark.skip]\nhide()\n"
)
OWNER_CLASS_GLOBAL_PYTESTMARK_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nclass C:\n    global pytestmark\n"
    + "    pytestmark = [pytest.mark.skip]\n"
)
OWNER_CLASS_GLOBAL_TEST_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + "\nclass C:\n    global __test__\n    __test__ = False\n"
)

OWNER_CLASS_APPEND_PYTESTMARK_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass Holder:\n    pytestmark.append(pytest.mark.skip)\n"
)
OWNER_CLASS_EXTEND_PYTESTMARK_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass Holder:\n    pytestmark.extend([pytest.mark.skip])\n"
)
OWNER_CLASS_SUBSCRIPT_PYTESTMARK_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + '\nclass Holder:\n    globals()["pytestmark"] = [pytest.mark.skip]\n'
)
OWNER_CLASS_SLICE_PYTESTMARK_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass Holder:\n    pytestmark[:] = [pytest.mark.skip]\n"
)
OWNER_CLASS_LOCAL_PYTESTMARK_CONTROL_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass Holder:\n    pytestmark = [pytest.mark.skip]\n"
)
OWNER_HELPER_GLOBALS_TEST_SOURCE = (
    'def _hide():\n    globals()["__test__"] = False\n_hide()\n'
    + VALID_DECOMPOSITION_SOURCE
)
OWNER_HELPER_GLOBALS_PYTESTMARK_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\ndef _hide():\n    globals()["pytestmark"] = [pytest.mark.skip]\n_hide()\n'
)
OWNER_HELPER_LOCAL_SUBSCRIPT_CONTROL_SOURCE = (
    VALID_DECOMPOSITION_SOURCE
    + '\ndef _helper():\n    d = {}\n    d["pytestmark"] = 1\n    return d\n'
)

OWNER_CLASS_SLICE_THEN_LOCAL_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark[:] = [pytest.mark.skip]\n    pytestmark = None\n"
)
OWNER_CLASS_APPEND_THEN_LOCAL_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark.append(pytest.mark.skip)\n    pytestmark = []\n"
)
OWNER_CLASS_AUGASSIGN_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark += [pytest.mark.skip]\n"
)
OWNER_CLASS_SELF_THEN_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = pytestmark\n"
    + "    pytestmark.append(pytest.mark.skip)\n"
)
OWNER_CLASS_BASE_EXPR_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H(object if pytestmark.append(pytest.mark.skip) else object):\n"
    + "    pass\n"
)
OWNER_CLASS_DECORATOR_EXPR_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + "def deco(cls):\n    return cls\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\n@(pytestmark.append(pytest.mark.skip) or deco)\nclass H:\n    pass\n"
)
OWNER_CLASS_NESTED_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass A:\n    class B:\n        pytestmark.append(pytest.mark.skip)\n"
)
OWNER_METHOD_DEFAULT_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass A:\n    def m(self, x=pytestmark.append(pytest.mark.skip)):\n"
    + "        pass\n"
)
OWNER_LAMBDA_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\n_f = lambda: pytestmark.append(pytest.mark.skip)\n_f()\n"
)
OWNER_LAMBDA_UNUSED_CONTROL_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\n_f = lambda: 1\n"
)

OWNER_CLASS_METHOD_CALLED_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass Outer:\n    def m(self):\n"
    + "        pytestmark.append(pytest.mark.skip)\n    m()\n"
)
OWNER_METHOD_LOCAL_CONTROL_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass A:\n    def m(self):\n        pytestmark = []\n"
    + "        return pytestmark\n"
)

OWNER_CLASS_LOCAL_LISTCOMP_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n"
    + "    y = [pytestmark.append(pytest.mark.skip) for _ in [1]]\n"
)
OWNER_CLASS_LOCAL_GENEXP_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n"
    + "    y = any(pytestmark.append(pytest.mark.skip) for _ in [1])\n"
)
OWNER_CLASS_LOCAL_LAMBDA_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n"
    + "    f = lambda: pytestmark.append(pytest.mark.skip)\n    f()\n"
)
OWNER_CLASS_LOCAL_METHOD_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n"
    + "    def m(): pytestmark.append(pytest.mark.skip)\n    m()\n"
)
OWNER_CLASS_LOCAL_NESTED_CLASS_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass A:\n    pytestmark = []\n    class B:\n"
    + "        pytestmark.append(pytest.mark.skip)\n"
)
OWNER_CLASS_LOCAL_DEL_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n    del pytestmark\n"
    + "    pytestmark.append(pytest.mark.skip)\n"
)
OWNER_CLASS_LOCAL_ONLY_CONTROL_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n"
)
OWNER_CLASS_LOCAL_APPEND_CONTROL_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n"
    + "    pytestmark.append(pytest.mark.skip)\n"
)

OWNER_CLASS_LOCAL_IF_DEF_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n    if True:\n"
    + "        def m(): pytestmark.append(pytest.mark.skip)\n        m()\n"
)
OWNER_CLASS_LOCAL_TRY_DEF_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n    try:\n"
    + "        def m(): pytestmark.append(pytest.mark.skip)\n        m()\n"
    + "    finally:\n        pass\n"
)
OWNER_CLASS_LOCAL_IF_CLASS_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n    if True:\n"
    + "        class B: pytestmark.append(pytest.mark.skip)\n"
)
OWNER_CLASS_LOCAL_IF_DEL_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n    if True:\n        del pytestmark\n"
    + "    pytestmark.append(pytest.mark.skip)\n"
)
OWNER_CLASS_DEL_TUPLE_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n    del (pytestmark,)\n"
    + "    pytestmark.append(pytest.mark.skip)\n"
)
OWNER_CLASS_DEL_LIST_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n    del [pytestmark]\n"
    + "    pytestmark.append(pytest.mark.skip)\n"
)
OWNER_HELPER_COMP_STORE_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ndef _h():\n    [0 for pytestmark in []]\n"
    + "    pytestmark.append(pytest.mark.skip)\n_h()\n"
)
OWNER_HELPER_NESTED_DEF_STORE_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ndef _h():\n    def g(): pytestmark = 1\n"
    + "    pytestmark.append(pytest.mark.skip)\n_h()\n"
)
OWNER_HELPER_NESTED_CLASS_STORE_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ndef _h():\n    class C: pytestmark = 1\n"
    + "    pytestmark.append(pytest.mark.skip)\n_h()\n"
)
OWNER_HELPER_LOCAL_CLOSURE_CONTROL_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ndef _h():\n    pytestmark = []\n"
    + "    f = lambda: pytestmark.append(pytest.mark.skip)\n_h()\n"
)

OWNER_PYTESTMARK_GLOBALS_ITEM_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + '\nglobals()["pytestmark"].append(pytest.mark.skip)\n'
)
OWNER_PYTESTMARK_GLOBALS_GET_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + '\nglobals().get("pytestmark").append(pytest.mark.skip)\n'
)
OWNER_PYTESTMARK_GLOBALS_CONCAT_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + '\nglobals()["pytest" + "mark"].append(pytest.mark.skip)\n'
)
OWNER_PYTESTMARK_VARS_ITEM_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + '\nvars()["pytestmark"].append(pytest.mark.skip)\n'
)
OWNER_CLASS_LOCAL_GLOBALS_ITEM_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.user]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nclass H:\n    pytestmark = []\n"
    + '    globals()["pytestmark"].append(pytest.mark.skip)\n'
)

OWNER_MODULE_IF_CLASS_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nif True:\n    class C:\n        pytestmark.append(pytest.mark.skip)\n"
)
OWNER_MODULE_IF_HELPER_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nif True:\n    def h():\n        pytestmark.append(pytest.mark.skip)\n"
    + "    h()\n"
)
OWNER_MODULE_TRY_HELPER_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ntry:\n    def h():\n        pytestmark.append(pytest.mark.skip)\n"
    + "    h()\nfinally:\n    pass\n"
)
OWNER_HELPER_LOCAL_NESTED_GLOBAL_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ndef h():\n    pytestmark = []\n    def inner():\n"
    + "        global pytestmark\n"
    + "        pytestmark.append(pytest.mark.skip)\n    inner()\nh()\n"
)
OWNER_HELPER_LOCAL_NESTED_GLOBAL_TEST_SOURCE = (
    "__test__ = True\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ndef h():\n    __test__ = True\n    def inner():\n"
    + "        global __test__\n        __test__ = False\n    inner()\nh()\n"
)

OWNER_PYTESTMARK_WALRUS_ASSIGN_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\n_hidden = (pytestmark := [pytest.mark.skip])\n"
)
OWNER_PYTESTMARK_WALRUS_COMP_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nrows = [(pytestmark := [pytest.mark.skip]) for _ in [1]]\n"
)
OWNER_PYTESTMARK_WALRUS_DEFAULT_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ndef helper(x=(pytestmark := [pytest.mark.skip])):\n    pass\n"
)
OWNER_PYTESTMARK_WALRUS_DECORATOR_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ndef deco(x):\n    return lambda f: f\n"
    + "@deco(x=(pytestmark := [pytest.mark.skip]))\ndef helper():\n    pass\n"
)
OWNER_PYTESTMARK_DEFAULT_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ndef helper(x=pytestmark.append(pytest.mark.skip)):\n    pass\n"
)
OWNER_PYTESTMARK_DECORATOR_APPEND_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\ndef deco(f):\n    return f\n"
    + "@(pytestmark.append(pytest.mark.skip) or deco)\ndef helper():\n    pass\n"
)
OWNER_PYTESTMARK_MATCH_CAPTURE_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nmatch [pytest.mark.skip]:\n    case pytestmark:\n        pass\n"
)
OWNER_PYTESTMARK_MATCH_STAR_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nmatch [pytest.mark.skip]:\n    case [*pytestmark]:\n        pass\n"
)
OWNER_PYTESTMARK_SETATTR_CONCAT_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + '\nMOD = sys.modules[__name__]\n'
    + 'setattr(MOD, "pytest" + "mark", [pytest.mark.skip])\n'
)
OWNER_PYTESTMARK_TYPE_SETATTR_SOURCE = (
    "pytestmark = [pytest.mark.slow]\n"
    + VALID_DECOMPOSITION_SOURCE
    + "\nMOD = sys.modules[__name__]\n"
    + 'type(MOD).__setattr__(MOD, "pytestmark", [pytest.mark.skip])\n'
)
OWNER_TEST_SETATTR_CONCAT_SOURCE = (
    "MOD = sys.modules[__name__]\n"
    + 'setattr(MOD, "__test" + "__", False)\n'
    + VALID_DECOMPOSITION_SOURCE
)

OWNER_CONTROL_ROW_SKIP_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8


SCENARIOS = [
    pytest.param(
        Scenario(
            "report-baseline-edge-four-object",
            fixture,
            command,
            1,
            "report-baseline",
            head_projections=2,
            head_projection_rows=8,
        ),
        marks=pytest.mark.skip(reason="row"),
    )
]
'''

OWNER_CONTROL_ALIAS_SOURCE = '''
CONTROL = Scenario(
    "report-baseline-edge-four-object",
    fixture,
    command,
    1,
    "report-baseline",
    head_projections=2,
    head_projection_rows=8,
)
SCENARIOS = [pytest.param(CONTROL, marks=pytest.mark.skip)]


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8
'''

OWNER_CONTROL_STAR_MARKS_SOURCE = '''
SCENARIOS = [
    pytest.param(
        Scenario(
            "report-baseline-edge-four-object",
            fixture,
            command,
            1,
            "report-baseline",
            head_projections=2,
            head_projection_rows=8,
        ),
        **{"marks": pytest.mark.skip},
    )
]


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    assert head.counts["projection_rows"] == 8
'''
OWNER_DIRECT_WITH_ARGS_SKIPIF_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    "@pytest.mark.skipif(True).with_args(False)\n"
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    1,
)
OWNER_ALIAS_SKIP_SOURCE = (
    'hide = pytest.mark.skip(reason="alias")\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '@pytest.mark.parametrize("scenario", SCENARIOS)',
        '@hide\n@pytest.mark.parametrize("scenario", SCENARIOS)',
        1,
    )
)

OWNER_TRY_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    try:\n        return\n    finally:\n        pass\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_SKIP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    try:\n        pytest.skip(\"no rows\")\n    except Exception:\n        pass\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WITH_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    with open(__file__):\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_TRUE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    while True:\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_IF_COMPARE_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    if 1 == 1:\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_IF_BOOLOP_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    if True and True:\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_IF_ARITH_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    if 1 + 1:\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ALIAS_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    import pytest as p\n    p.skip(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_GETATTR_XFAIL_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    '@getattr(pytest.mark, "xfail")\n@pytest.mark.parametrize("scenario", SCENARIOS)',
    1,
)

OWNER_TRY_RETURN_BASE_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    try:\n        return\n    except BaseException:\n        pass\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)

OWNER_ANN_ALIAS_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    bail: object = pytest.skip\n    bail(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)

OWNER_ALIAS_CHAIN_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    first = pytest.skip\n    second = first\n    second(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_IF_ALIAS_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    if FLAG:\n        bail = pytest.skip\n    bail(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TRY_ALIAS_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    try:\n        bail = pytest.skip\n    finally:\n        pass\n"
    "    bail(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_CHAINED_ALIAS_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    bail = after = pytest.skip\n    bail(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_TUPLE_ALIAS_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    (bail,) = (pytest.skip,)\n    bail(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WALRUS_ALIAS_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    (bail := pytest.skip)(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_IF_TRUE_ALIAS_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    if True:\n        bail = pytest.skip\n    bail(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_BREAK_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    for _ in [1]:\n        break\n"
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_CONTINUE_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    for _ in [1]:\n        continue\n"
    '        assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_WHILE_BREAK_ROWS_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    while True:\n        break\n"
    '        assert head.counts["projection_rows"] == 8',
    1,
)

OWNER_PARAMETRIZE_ALIAS_SOURCE = (
    'parametrize = pytest.mark.skip(reason="alias")\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '@pytest.mark.parametrize("scenario", SCENARIOS)', '@parametrize', 1
    )
)
SCALE_PARAMETRIZE_ALIAS_SOURCE = (
    'parametrize = pytest.mark.skip(reason="alias")\n'
    + VALID_SCALE_SOURCE.replace('@pytest.mark.parametrize', '@parametrize', 1)
)
OWNER_MODULE_ALIAS_LOCAL_SOURCE = (
    'bail = pytest.skip\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    bail("no rows")\n    assert head.counts["projection_rows"] == 8',
        1,
    )
)
OWNER_MODULE_ALIAS_IMPORT_SOURCE = (
    'from pytest import skip as bail\n'
    + VALID_DECOMPOSITION_SOURCE.replace(
        '    assert head.counts["projection_rows"] == 8',
        '    bail("no rows")\n    assert head.counts["projection_rows"] == 8',
        1,
    )
)

OWNER_FOR_ONE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    for _ in [1]:\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_RANGE_ONE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    for _ in range(1):\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_RANGE_TWO_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    for _ in range(0, 2):\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_RANGE_STEP_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    for _ in range(2, 5, 2):\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# `range(0)` is empty, so its body never runs and the rows assert after it stays
# live.
OWNER_FOR_RANGE_ZERO_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    for _ in range(0):\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)

OWNER_FOR_RANGE_NEGATIVE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    for _ in range(5, 0, -1):\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_FOR_RANGE_TRUE_RETURN_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    for _ in range(True):\n        return\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# A mark builder in expression position builds a mark; it does not exit, so the
# rows assert stays live.
OWNER_MARK_VALUE_ACCEPT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    marker = pytest.mark.skip(reason="a mark, not an exit")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
# A two-level attribute can hold the exit, so its call ends the block even when
# it is the value of an assignment.
OWNER_TWO_LEVEL_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    '    marker = helpers.pytest.skip("no rows")\n'
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ALIAS_LOCAL_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    quit_now = pytest.skip\n    quit_now(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_ALIAS_IMPORT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    from pytest import skip as s\n    s(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)
OWNER_GETATTR_EXIT_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '    assert head.counts["projection_rows"] == 8',
    "    getattr(pytest, \"skip\")(\"no rows\")\n"
    '    assert head.counts["projection_rows"] == 8',
    1,
)

SCALE_BELOW_XFAIL_SOURCE = (
    'full_set = pytest.mark.skipif(platform.system() != "linux", reason="linux")\n'
    + VALID_SCALE_SOURCE.replace(
        "@pytest.mark.parametrize",
        "@full_set\n@pytest.mark.xfail(run=False)\n@pytest.mark.parametrize",
        1,
    )
)
SCALE_ALIAS_REASSIGNED_SOURCE = (
    'full_set = pytest.mark.skip(reason="alias")\n'
    + VALID_SCALE_SOURCE.replace(
        "@pytest.mark.parametrize", "@full_set\n@pytest.mark.parametrize", 1
    )
    + '\nfull_set = pytest.mark.skipif(platform.system() != "linux", reason="later")\n'
)
OWNER_HELPERS_ATTR_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    "@helpers.SKIP_ALL\n@pytest.mark.parametrize(\"scenario\", SCENARIOS)",
    1,
)
OWNER_HELPERS_CALL_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    "@helpers.make_marks()\n@pytest.mark.parametrize(\"scenario\", SCENARIOS)",
    1,
)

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

# A bound at or above the control includes it, so the reason hedges that the
# bound may include or drop it. This fixture and the one above share the same
# wording.
OWNER_SLICE_37_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS[:37])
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

# A nested slice still references SCENARIOS, so its reason names the nesting
# rather than claiming the table has no SCENARIOS reference.
OWNER_NESTED_SLICE_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS[:2][:1])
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

# A full slice copies every row, so it is named as a full slice and not as a
# computed bound. `[:]` and `[::]` parse to the same node.
OWNER_FULL_SLICE_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS[:])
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
OWNER_FULL_STEP_SLICE_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS[::])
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

# A computed bound may include the control, so its reason names the bound
# instead of claiming the table has no SCENARIOS reference.
OWNER_COMPUTED_SLICE_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS[:WINDOW])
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

# A start or a step may skip the control, so each reason names the shape.
OWNER_START_SLICE_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS[1:])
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
OWNER_STEP_SLICE_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS[::2])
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

# A single index runs one row that is not the control, so the reason says it
# indexes SCENARIOS instead of using the table.
OWNER_INDEX_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS[0])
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

# A module-qualified table reads SCENARIOS through an attribute, so the reader
# cannot confirm the row set.
OWNER_ATTRIBUTE_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", module.SCENARIOS)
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

# A keyword `argvalues` table is the same direct table, so a slice passed that
# way must get the slice reason too.
OWNER_KEYWORD_SLICED_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", argvalues=SCENARIOS[:2])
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

# An empty slice binds no row at all, so its reason names the empty table
# rather than the dropped control row.
OWNER_EMPTY_SLICE_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS[:0])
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

# `tuple(SCENARIOS)` has the same rows as `list(SCENARIOS)`, so it binds the
# owner too.
OWNER_TUPLE_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", tuple(SCENARIOS))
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

# `enumerate(SCENARIOS)` produces index-row pairs, not the scenario rows, so it
# is refused and named as a conversion rather than accepted as a copy.
OWNER_ENUMERATE_SCENARIOS_SOURCE = '''
@pytest.mark.parametrize("scenario", enumerate(SCENARIOS))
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

# A literal list, tuple, string, dict or set is its own table, not the scenario
# rows, so each reason names the literal branch.
OWNER_LITERAL_LIST_TABLE_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    '@pytest.mark.parametrize("scenario", [scenario_a])',
    1,
)
OWNER_LITERAL_TUPLE_TABLE_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    '@pytest.mark.parametrize("scenario", (scenario_a,))',
    1,
)
OWNER_LITERAL_STRING_TABLE_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    '@pytest.mark.parametrize("scenario", "scenario_a")',
    1,
)
OWNER_LITERAL_DICT_TABLE_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    '@pytest.mark.parametrize("scenario", {"scenario": scenario_a})',
    1,
)
OWNER_LITERAL_SET_TABLE_SOURCE = VALID_DECOMPOSITION_SOURCE.replace(
    '@pytest.mark.parametrize("scenario", SCENARIOS)',
    '@pytest.mark.parametrize("scenario", {scenario_a})',
    1,
)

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

# A statically false condition proves the test runs, so the owner is accepted.
OWNER_SKIPIF_FALSE_SOURCE = '''
@pytest.mark.skipif(False, reason="not skipped")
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

OWNER_SKIPIF_FALSE_KEYWORD_SOURCE = '''
@pytest.mark.skipif(condition=False, reason="not skipped")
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

# A dynamic condition may not run, so the owner is reported as conditionally
# marked, not as an unconditional skip.
OWNER_SKIPIF_TRUE_SOURCE = '''
@pytest.mark.skipif(True, reason="always skipped")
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

OWNER_SKIPIF_DYNAMIC_KEYWORD_SOURCE = '''
@pytest.mark.skipif(condition=sys.platform == "win32", reason="posix only")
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

# An xfail is never an owner: run=False never executes the body, and the plain
# form turns a failing rows pin into an expected failure the suite accepts.
OWNER_XFAIL_SOURCE = '''
@pytest.mark.xfail(reason="known flake")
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

OWNER_XFAIL_RUN_FALSE_SOURCE = '''
@pytest.mark.xfail(run=False, reason="body never runs")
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

# A bare imported mark is the same skip, and the report must name `skip`, not
# invent a `pytest.mark.` prefix the source does not use.
OWNER_BARE_SKIP_SOURCE = '''
@skip(reason="not collected on this platform")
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

# Current pytest rejects `marks=` on `parametrize` at collection, so this form
# cannot hide an owner. The guard still reads it conservatively, and the check
# is harmless if an older pytest applies it like a decorator.
OWNER_PARAMETRIZE_SKIP_SOURCE = '''
@pytest.mark.parametrize(
    "scenario", SCENARIOS, marks=pytest.mark.skip(reason="not collected here")
)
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

# A module-level `pytestmark` skip applies to every test in the module, so no
# collected test can own the row. The report names the module, not a missing
# assert in one function.
OWNER_MODULE_SKIP_SOURCE = '''
pytestmark = pytest.mark.skip(reason="whole module is skipped")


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

OWNER_MODULE_SKIP_LIST_SOURCE = '''
pytestmark = [pytest.mark.scale, pytest.mark.skip(reason="whole module is skipped")]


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

# A module-level xfail marks every test, so a failing rows pin becomes an
# expected failure and the suite stays green.
OWNER_MODULE_XFAIL_SOURCE = '''
pytestmark = pytest.mark.xfail(reason="whole module is expected to fail")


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

OWNER_MODULE_XFAIL_LIST_SOURCE = '''
pytestmark = [pytest.mark.scale, pytest.mark.xfail(run=False)]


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

# A module skipif hides every test only when its condition is true; a
# statically true condition is a skip, a false one is ignored, and an
# unreadable one fails closed.
OWNER_MODULE_SKIPIF_TRUE_SOURCE = '''
pytestmark = pytest.mark.skipif(True, reason="never runs")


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

OWNER_MODULE_SKIPIF_FALSE_SOURCE = '''
pytestmark = pytest.mark.skipif(False, reason="always runs")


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

# The last `pytestmark` assignment wins at runtime, so a later unrelated mark
# clears an earlier skip.
OWNER_MODULE_SKIP_THEN_SCALE_SOURCE = '''
pytestmark = pytest.mark.skip(reason="temporary")
pytestmark = pytest.mark.scale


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

# A module mark that cannot be read statically might skip every test, so the
# guard fails closed instead of assuming the module runs.
OWNER_MODULE_ALIAS_SOURCE = '''
SKIP_ALL = pytest.mark.skip(reason="whole module is skipped")
pytestmark = SKIP_ALL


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

OWNER_MODULE_CALL_SOURCE = '''
pytestmark = make_module_marks()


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

# An attribute alias, an attribute call, a conditional binding, an import and a
# tuple target all fail closed: the module mark cannot be read.
OWNER_MODULE_ATTR_ALIAS_SOURCE = '''
pytestmark = helpers.SKIP_ALL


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

OWNER_MODULE_ATTR_CALL_SOURCE = '''
pytestmark = helpers.make_module_marks()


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

OWNER_MODULE_IF_SOURCE = '''
if True:
    pytestmark = pytest.mark.skip(reason="whole module is skipped")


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

OWNER_MODULE_IMPORT_SOURCE = '''
from conftest import pytestmark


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

OWNER_MODULE_TUPLE_SOURCE = '''
pytestmark, other = pytest.mark.skip(reason="whole module is skipped"), None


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

# A bare annotation after a skip does not rebind `pytestmark` at runtime, so
# the skip still applies.
OWNER_MODULE_ANNOTATION_RESET_SOURCE = '''
pytestmark = pytest.mark.skip(reason="whole module is skipped")
pytestmark: list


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

# A dynamic skipif may still run, as the live Linux-only scale module does, so
# it does not hide the owner.
OWNER_MODULE_DYNAMIC_SKIPIF_SOURCE = '''
pytestmark = pytest.mark.skipif(platform.system() != "Linux", reason="linux only")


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

# A module skipif is unconditional with no condition or any true condition.
OWNER_MODULE_SKIPIF_NO_CONDITION_SOURCE = '''
pytestmark = pytest.mark.skipif(reason="no condition means skip")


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

OWNER_MODULE_SKIPIF_KEYWORD_TRUE_SOURCE = '''
pytestmark = pytest.mark.skipif(condition=True, reason="always skips")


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

OWNER_MODULE_SKIPIF_MULTI_SOURCE = '''
pytestmark = pytest.mark.skipif(False, True, reason="one condition is true")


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

# Mutating the module mark after assigning it can add a skip, so a read of the
# name outside a scope fails closed.
OWNER_MODULE_APPEND_SOURCE = '''
pytestmark = []
pytestmark.append(pytest.mark.skip(reason="added later"))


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

OWNER_MODULE_EXTEND_SOURCE = '''
pytestmark = []
pytestmark.extend([pytest.mark.skip(reason="added later")])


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

# A `with_args` chain still names the mark it builds.
OWNER_MARK_WITH_ARGS_SOURCE = '''
pytestmark = pytest.mark.skip.with_args(reason="whole module is skipped")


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

OWNER_XFAIL_WITH_ARGS_SOURCE = '''
@pytest.mark.xfail.with_args(run=False)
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

# A top-level `pytest.skip(..., allow_module_level=True)` skips the module
# without a pytestmark.
OWNER_MODULE_SKIP_CALL_SOURCE = '''
pytest.skip("skip the module", allow_module_level=True)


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

OWNER_MODULE_SKIP_IF_SOURCE = '''
if True:
    pytest.skip("skip the module", allow_module_level=True)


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

# A module skip inside a try still skips every test.
OWNER_MODULE_SKIP_TRY_SOURCE = '''
try:
    pytest.skip("skip the module", allow_module_level=True)
except Exception:
    pass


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

# A local `pytestmark` inside a helper or class is a different scope and does
# not bind the module, so it does not hide the owner.
OWNER_MODULE_LOCAL_MARK_SOURCE = '''
def _build_marks():
    pytestmark = []
    return pytestmark


class Holder:
    pytestmark = []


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

# A with_args chain merges the arguments of every call, so a skipif chain fails
# closed.
OWNER_MODULE_SKIPIF_WITH_ARGS_SOURCE = '''
pytestmark = pytest.mark.skipif(True, reason="chain").with_args(False)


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

# A positional splat in a skipif can hide a true condition, so it fails closed.
OWNER_MODULE_SKIPIF_SPLAT_SOURCE = '''
CONDITIONS = (True,)
pytestmark = pytest.mark.skipif(*CONDITIONS)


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

# A `**` mapping in a skipif can hide a true condition, so it fails closed.
OWNER_MODULE_SKIPIF_STAR_SOURCE = '''
pytestmark = [pytest.mark.skipif(False, **{"condition": True, "reason": "hidden"})]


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

# A bare skip, fail, `sys.exit` or `quit` before the rows assert always ends the
# test, so the assert after it never runs.
OWNER_IN_BODY_SKIP_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    pytest.skip("no rows to check")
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

OWNER_IN_BODY_FAIL_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    pytest.fail("no rows to check")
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

OWNER_IN_BODY_EXIT_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    sys.exit(0)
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

OWNER_IN_BODY_QUIT_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    quit()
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

OWNER_IN_BODY_XFAIL_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    pytest.xfail("known rows difference")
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

OWNER_IN_BODY_PYTEST_EXIT_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    pytest.exit("stop here")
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

# `if True: return` and `if 1: return` always exit, so the rows assert after
# the `if` is dead even though the walker sees only an `If` node.
OWNER_TRUE_IF_RETURN_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    if True:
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

OWNER_ONE_IF_RETURN_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    if 1:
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

# A conditional return and a skip inside an `if` are dynamic: either may run,
# so the rows assert after them may not run. The owner is refused; only a rows
# pin that always runs can tie the control row.
OWNER_CONDITIONAL_RETURN_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    if scenario.head_rows:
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

OWNER_SKIP_IN_IF_SOURCE = '''
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_rows(head, base, scenario):
    assert head.counts["projection_calls"] == scenario.head_projections
    if scenario.head_projections:
        pytest.skip("only the control row has projections")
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
    for node in _walk_own(loop, definite_only=True):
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
        for node in _walk_own(loop, definite_only=True)
    )


NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


_COMPARE_OPS = {
    ast.Eq: lambda left, right: left == right,
    ast.NotEq: lambda left, right: left != right,
    ast.Lt: lambda left, right: left < right,
    ast.LtE: lambda left, right: left <= right,
    ast.Gt: lambda left, right: left > right,
    ast.GtE: lambda left, right: left >= right,
    ast.Is: lambda left, right: left is right,
    ast.IsNot: lambda left, right: left is not right,
    ast.In: lambda left, right: left in right,
    ast.NotIn: lambda left, right: left not in right,
}
_BIN_OPS = {
    ast.Add: lambda left, right: left + right,
    ast.Sub: lambda left, right: left - right,
    ast.Mult: lambda left, right: left * right,
    ast.FloorDiv: lambda left, right: left // right,
    ast.Mod: lambda left, right: left % right,
    ast.Div: lambda left, right: left / right,
}


def _constant_truth(test: ast.expr) -> bool | None:
    """The truth of a constant expression, or None when it is not a constant.

    This folds literal comparisons, boolean joins, integer arithmetic, `bool()`
    and literal subscripts as well as plain literals, so `if 1 == 1: return`
    and `if True and True: return` are known unconditional.
    """
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = _constant_truth(test.operand)
        return None if inner is None else not inner
    try:
        return bool(ast.literal_eval(test))
    except (ValueError, TypeError):
        pass
    if isinstance(test, ast.BoolOp):
        values = [_constant_truth(value) for value in test.values]
        if isinstance(test.op, ast.And):
            if any(value is False for value in values):
                return False
            return True if all(value is True for value in values) else None
        if any(value is True for value in values):
            return True
        return False if all(value is False for value in values) else None
    if isinstance(test, ast.Compare):
        try:
            left = ast.literal_eval(test.left)
        except (ValueError, TypeError):
            return None
        result = True
        for operator, right_node in zip(test.ops, test.comparators):
            try:
                right = ast.literal_eval(right_node)
                operation = _COMPARE_OPS[type(operator)]
            except (ValueError, TypeError, KeyError):
                return None
            try:
                result = result and operation(left, right)
            except TypeError:
                return None
            left = right
        return result
    if isinstance(test, ast.BinOp):
        operation = _BIN_OPS.get(type(test.op))
        if operation is None:
            return None
        try:
            return bool(
                operation(ast.literal_eval(test.left), ast.literal_eval(test.right))
            )
        except (ValueError, TypeError, ZeroDivisionError):
            return None
    if (
        isinstance(test, ast.Call)
        and isinstance(test.func, ast.Name)
        and test.func.id == "bool"
        and len(test.args) == 1
        and not test.keywords
    ):
        return _constant_truth(test.args[0])
    if isinstance(test, ast.Subscript):
        try:
            return bool(ast.literal_eval(test.value)[ast.literal_eval(test.slice)])
        except (ValueError, TypeError, KeyError, IndexError):
            return None
    return None


def _branch_truth(test: ast.expr) -> bool | None:
    """The constant truth of a condition, or None when it is not constant."""
    return _constant_truth(test)


def _statically_false(test: ast.expr) -> bool:
    """True for a branch that cannot run: `if False`, `if 0`, `if not True`."""
    return _branch_truth(test) is False


def _literal_int(node: ast.AST) -> int | None:
    """The value of a literal int, including a negative or a bool, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return int(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _literal_int(node.operand)
        return -inner if inner is not None else None
    return None


def _range_nonempty(call: ast.Call) -> bool:
    """True for a `range(...)` call whose literals prove at least one element.

    `range(stop)` counts when `stop > 0`, `range(start, stop)` and
    `range(start, stop, step)` count when the step walks from `start` to a
    `stop` beyond it. A zero step raises at runtime, so it proves nothing.
    """
    if call.keywords or not 1 <= len(call.args) <= 3:
        return False
    literals = [_literal_int(argument) for argument in call.args]
    if any(value is None for value in literals):
        return False
    if len(literals) == 1:
        start, stop, step = 0, literals[0], 1
    elif len(literals) == 2:
        start, stop, step = literals[0], literals[1], 1
    else:
        start, stop, step = literals
    if step == 0:
        return False
    return (stop - start) * step > 0


def _statically_nonempty(test: ast.expr) -> bool:
    """True for a literal iterable with at least one element.

    A one-element `range(...)` call over literal ints is folded too, so
    `for _ in range(1): return` is an unconditional exit and `range(0)` stays
    empty. A locally shadowed `range` is treated as the builtin; that is a named
    limit.
    """
    if (
        isinstance(test, ast.Call)
        and isinstance(test.func, ast.Name)
        and test.func.id == "range"
    ):
        return _range_nonempty(test)
    try:
        value = ast.literal_eval(test)
    except (ValueError, TypeError):
        return False
    return (
        isinstance(value, (str, bytes, list, tuple, dict, set, frozenset))
        and bool(value)
    )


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


def _iter_never_runs(test: ast.expr) -> bool:
    """True for a literal iterable that yields nothing, including `range(0)`.

    `_statically_empty` folds a literal collection; a `range(...)` call over
    literal ints that cannot step from its start to its stop is empty too, and
    the body of a `for` over it never runs.
    """
    if _statically_empty(test):
        return True
    if (
        isinstance(test, ast.Call)
        and isinstance(test.func, ast.Name)
        and test.func.id == "range"
        and not test.keywords
        and test.args
    ):
        if all(_literal_int(argument) is not None for argument in test.args):
            return not _range_nonempty(test)
    return False


EXIT_NAMES = frozenset({"skip", "fail", "xfail", "exit", "_exit", "quit"})


def _is_exit_callable(node: ast.AST) -> bool:
    """True for a value that is an exit function: `pytest.skip`, `getattr(...)`.

    A two-level attribute such as `a.b.skip` is read too, because a module or
    object handle can hold the exit. `pytest.mark.skip` and `mark.skip` build a
    mark and do not exit, so the mark-builder chains are excluded. The `mark.`
    exclusion also hides a real exit reached through `import pytest as mark;`
    that alias form is a named limit; the intended mark spelling is
    `from pytest import mark`. A callable that is not one of the exit names,
    such as `pytest.importorskip`, is not read.
    """
    if isinstance(node, ast.Attribute):
        # `pytest.skip` and `sys.exit` are exits; `pytest.mark.skip` builds a
        # mark and does not exit.
        if node.attr not in EXIT_NAMES:
            return False
        chain = _call_chain(node)
        if chain.startswith(("pytest.mark.", "mark.")):
            return False
        return isinstance(node.value, (ast.Name, ast.Attribute))
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value in EXIT_NAMES
    ):
        return True
    return False


def _collect_exit_bindings(
    block: list[ast.stmt], pairs: list[tuple[ast.AST, ast.AST]]
) -> None:
    """Collect (target, value) bindings from a block and its compound bodies."""
    for statement in block:
        if isinstance(statement, ast.Assign):
            for target in statement.targets:
                if isinstance(target, (ast.Tuple, ast.List)) and isinstance(
                    statement.value, (ast.Tuple, ast.List)
                ) and len(target.elts) == len(statement.value.elts):
                    for inner_target, inner_value in zip(
                        target.elts, statement.value.elts
                    ):
                        pairs.append((inner_target, inner_value))
                else:
                    pairs.append((target, statement.value))
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            pairs.append((statement.target, statement.value))
        elif isinstance(statement, ast.ImportFrom):
            for alias in statement.names:
                if alias.name in EXIT_NAMES:
                    # Represent an import as a synthetic binding.
                    pairs.append(
                        (
                            ast.Name(id=alias.asname or alias.name, ctx=ast.Store()),
                            ast.Name(id=alias.name, ctx=ast.Load()),
                        )
                    )
        for node in ast.walk(statement):
            if isinstance(node, ast.NamedExpr):
                pairs.append((node.target, node.value))
        if isinstance(statement, ast.If):
            _collect_exit_bindings(statement.body, pairs)
            _collect_exit_bindings(statement.orelse, pairs)
        elif isinstance(statement, (ast.Try, *(() if not hasattr(ast, "TryStar") else (ast.TryStar,)))):
            _collect_exit_bindings(statement.body, pairs)
            for handler in statement.handlers:
                _collect_exit_bindings(handler.body, pairs)
            _collect_exit_bindings(statement.orelse, pairs)
            _collect_exit_bindings(statement.finalbody, pairs)
        elif isinstance(statement, (ast.With, ast.For, ast.While)):
            _collect_exit_bindings(statement.body, pairs)
            if isinstance(statement, (ast.For, ast.While)):
                _collect_exit_bindings(statement.orelse, pairs)
        elif isinstance(statement, ast.Match):
            for case in statement.cases:
                _collect_exit_bindings(case.body, pairs)


def _target_names(target: ast.AST) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        names: list[str] = []
        for element in target.elts:
            names.extend(_target_names(element))
        return names
    return []


def _exit_aliases(
    block: list[ast.stmt], outer: frozenset[str] = frozenset()
) -> frozenset[str]:
    """The local names in this block that are bound to an exit function.

    Bindings are followed transitively (`second = first`) and through compound
    bodies, and a binding in a conditional or `try` body counts conservatively:
    an alias that may be an exit is treated as one, which fails closed.
    """
    pairs: list[tuple[ast.AST, ast.AST]] = []
    _collect_exit_bindings(block, pairs)
    aliases = set(outer)
    changed = True
    while changed:
        changed = False
        for target, value in pairs:
            is_exit = _is_exit_callable(value) or (
                isinstance(value, ast.Name) and value.id in aliases
            ) or (isinstance(value, ast.Name) and value.id in EXIT_NAMES)
            if not is_exit:
                continue
            for name in _target_names(target):
                if name not in aliases:
                    aliases.add(name)
                    changed = True
    return frozenset(aliases)


def _is_exit_statement(
    node: ast.stmt, aliases: frozenset[str] = frozenset()
) -> bool:
    """True for a bare exit call, including through a local alias.

    The call must be a whole expression statement in the block, not the value
    of an `if` test or an argument, so only a top-level `pytest.skip`,
    `pytest.fail`, `pytest.xfail`, `pytest.exit`, `sys.exit`, `quit`,
    `os._exit`, a local alias, a renamed import or a `getattr(pytest, "skip")`
    call ends it.
    """
    if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)):
        return False
    func = node.value.func
    if isinstance(func, ast.NamedExpr):
        func = func.value
    if isinstance(func, ast.Attribute):
        if func.attr not in EXIT_NAMES:
            return False
        return not _call_chain(func).startswith(("pytest.mark.", "mark."))
    if isinstance(func, ast.Name):
        return func.id in EXIT_NAMES or func.id in aliases
    if isinstance(func, ast.Call):
        return _is_exit_callable(func)
    return False


def _block_has_break(
    block: list[ast.stmt], aliases: frozenset[str] = frozenset()
) -> bool:
    """True when this block can reach a `break` for the enclosing loop."""
    local = _exit_aliases(block, aliases)
    for statement in block:
        if _statement_has_break(statement, local):
            return True
        if isinstance(statement, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
            return False
        if _block_exits([statement], local):
            return False
    return False


def _statement_has_break(
    statement: ast.stmt, aliases: frozenset[str] = frozenset()
) -> bool:
    """True when this statement can reach a break for the enclosing loop.

    A break under `if False` or `if 0` is dead, and a break inside a nested
    loop belongs to that loop, except in its `else`, which belongs to the
    enclosing loop. A break in a handler of a nested `try` counts as live
    unless the body is known not to raise; a body that only appears to raise
    keeps a dead handler break counted. That is an accepted fail-open direction
    for this guard, named as a limit: the loop may not exit, so the rows assert
    may never run.
    """
    if isinstance(statement, ast.Break):
        return True
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return False
    if isinstance(statement, ast.If):
        truth = _branch_truth(statement.test)
        if truth is False:
            return _block_has_break(statement.orelse, aliases)
        if truth is True:
            return _block_has_break(statement.body, aliases)
        return _block_has_break(statement.body, aliases) or _block_has_break(
            statement.orelse, aliases
        )
    if isinstance(statement, (ast.For, ast.AsyncFor, ast.While)):
        return _block_has_break(statement.orelse, aliases)
    if isinstance(statement, (ast.With, ast.AsyncWith)):
        return _block_has_break(statement.body, aliases)
    if isinstance(
        statement,
        (ast.Try, *(() if not hasattr(ast, "TryStar") else (ast.TryStar,))),
    ):
        if _block_has_break(statement.body, aliases):
            return True
        if _block_returns(statement.body, aliases):
            # A return is not an exception, so no handler runs.
            return _block_has_break(statement.finalbody, aliases)
        if _block_exits(statement.body, aliases):
            # Only a handler that can catch the exit runs, and the `else` does
            # not run because the body did not finish normally.
            return any(
                _block_has_break(handler.body, aliases)
                for handler in statement.handlers
                if _catches_base_exception(handler.type)
            ) or _block_has_break(statement.finalbody, aliases)
        if _block_has_break(statement.body, aliases):
            return True
        if _cannot_raise(statement.body):
            # No handler can run; only the `else` and the final body do.
            return (
                _block_has_break(statement.orelse, aliases)
                or _block_has_break(statement.finalbody, aliases)
            )
        return (
            any(
                _block_has_break(handler.body, aliases)
                for handler in statement.handlers
            )
            or _block_has_break(statement.orelse, aliases)
            or _block_has_break(statement.finalbody, aliases)
        )
    if isinstance(statement, ast.Match):
        return any(
            _block_has_break(case.body, aliases)
            for case in statement.cases
            if case.guard is None or _branch_truth(case.guard) is not False
        )
    return False


def _loop_has_break(
    loop: ast.While | ast.For | ast.AsyncFor,
    aliases: frozenset[str] = frozenset(),
) -> bool:
    """True when this loop body can break out before its `else` runs."""
    return _block_has_break(loop.body, aliases)


def _block_returns(
    block: list[ast.stmt], aliases: frozenset[str] = frozenset()
) -> bool:
    """True when this block cannot fall through except by a `return`."""
    local = _exit_aliases(block, aliases)
    for statement in block:
        if isinstance(statement, ast.Return):
            return True
        if isinstance(statement, ast.If):
            truth = _branch_truth(statement.test)
            if truth is True and _block_returns(statement.body, local):
                return True
            if truth is False and _block_returns(statement.orelse, local):
                return True
            if (
                truth is None
                and _block_returns(statement.body, local)
                and _block_returns(statement.orelse, local)
            ):
                return True
        if isinstance(statement, ast.While):
            if (
                _branch_truth(statement.test) is True
                and not _loop_has_break(statement, local)
                and _block_returns(statement.body, local)
            ):
                return True
            if (
                statement.orelse
                and _block_returns(statement.orelse, local)
                and not _loop_has_break(statement, local)
            ):
                return True
        if isinstance(statement, ast.For):
            if _statically_empty(statement.iter):
                if _block_returns(statement.orelse, local):
                    return True
            elif (
                _statically_nonempty(statement.iter)
                and not _loop_has_break(statement, local)
                and _block_returns(statement.body, local)
            ):
                return True
            if (
                statement.orelse
                and _block_returns(statement.orelse, local)
                and not _loop_has_break(statement, local)
            ):
                return True
        if isinstance(statement, ast.With):
            if _block_returns(statement.body, local):
                return True
        if isinstance(statement, (ast.Try, *(() if not hasattr(ast, "TryStar") else (ast.TryStar,)))):
            if statement.finalbody and _block_returns(statement.finalbody, local):
                return True
            if _block_returns(statement.body, local):
                return True
            if (
                statement.orelse
                and _block_returns(statement.orelse, local)
                and (
                    _cannot_raise(statement.body)
                    or all(
                        _block_returns(handler.body, local)
                        for handler in statement.handlers
                    )
                )
            ):
                return True
        if isinstance(statement, ast.Match) and statement.cases:
            live = [
                case
                for case in statement.cases
                if case.guard is None or _branch_truth(case.guard) is not False
            ]
            if live and all(_block_returns(case.body, local) for case in live):
                return True
    return False


def _expression_exits(expression: ast.AST, aliases: frozenset[str]) -> bool:
    """True when an expression calls an exit function when it is evaluated.

    The body of a lambda does not run when the lambda object is created, so it
    is skipped; its defaults and annotations do run.
    """
    if isinstance(expression, ast.Lambda):
        return any(
            _expression_exits(value, aliases)
            for value in (
                *expression.args.defaults,
                *(default for default in expression.args.kw_defaults if default),
                *(
                    argument.annotation
                    for argument in (
                        *expression.args.posonlyargs,
                        *expression.args.args,
                        *expression.args.kwonlyargs,
                        expression.args.vararg,
                        expression.args.kwarg,
                    )
                    if argument is not None and argument.annotation is not None
                ),
            )
        )
    if isinstance(expression, ast.Call):
        if _is_exit_callable(expression.func):
            return True
        if isinstance(expression.func, ast.Name) and expression.func.id in aliases:
            return True
    return any(
        _expression_exits(child, aliases)
        for child in ast.iter_child_nodes(expression)
    )


def _argument_expressions(arguments: ast.arguments) -> list[ast.AST]:
    """The default values and annotations an `arguments` object evaluates."""
    values: list[ast.AST] = list(arguments.defaults)
    values.extend(
        default for default in arguments.kw_defaults if default is not None
    )
    for argument in (
        *arguments.posonlyargs,
        *arguments.args,
        *arguments.kwonlyargs,
        arguments.vararg,
        arguments.kwarg,
    ):
        if argument is not None and argument.annotation is not None:
            values.append(argument.annotation)
    return values


def _statement_exit_expressions(statement: ast.stmt) -> list[ast.AST]:
    """The expressions a statement evaluates whatever branch it takes.

    A class body, a decorator, a default value, an annotation, a base class, an
    assignment target, a `del` target and a match guard all run when the
    statement is reached, so they are included. The body of a nested `def` or a
    lambda, the body of an `if`/`for`/`while`/`with`/`try` branch, and an
    assert's message do not run unconditionally and are handled separately or
    not at all.
    """
    if isinstance(statement, ast.Expr):
        return [statement.value]
    if isinstance(statement, ast.Assign):
        return [statement.value, *statement.targets]
    if isinstance(statement, ast.AnnAssign):
        values: list[ast.AST] = [statement.target, statement.annotation]
        if statement.value is not None:
            values.append(statement.value)
        return values
    if isinstance(statement, ast.AugAssign):
        return [statement.value, statement.target]
    if isinstance(statement, ast.Assert):
        return [statement.test]
    if isinstance(statement, (ast.If, ast.While)):
        return [statement.test]
    if isinstance(statement, (ast.For, ast.AsyncFor)):
        return [statement.iter, statement.target]
    if isinstance(statement, (ast.With, ast.AsyncWith)):
        values = []
        for item in statement.items:
            values.append(item.context_expr)
            if item.optional_vars is not None:
                values.append(item.optional_vars)
        return values
    if isinstance(statement, ast.Return) and statement.value:
        return [statement.value]
    if isinstance(statement, ast.Raise) and statement.exc:
        return [statement.exc]
    if isinstance(statement, ast.Delete):
        return list(statement.targets)
    if isinstance(statement, ast.Match):
        values = [statement.subject]
        values.extend(
            case.guard for case in statement.cases if case.guard is not None
        )
        return values
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
        values = [*statement.decorator_list, *_argument_expressions(statement.args)]
        if statement.returns is not None:
            values.append(statement.returns)
        return values
    if isinstance(statement, ast.ClassDef):
        values = [*statement.decorator_list, *statement.bases]
        values.extend(keyword.value for keyword in statement.keywords)
        return values
    return []


_BASE_EXIT_EXCEPTIONS = frozenset({"BaseException"})


def _catches_base_exception(node: ast.AST | None) -> bool:
    """True when a handler type can catch a skip or fail.

    `pytest.skip` and `pytest.fail` raise a `BaseException` subclass, so
    `except Exception` and its subclasses do not catch them. Only a bare
    handler or `BaseException` is a catcher. A named outcome exception
    (`Skipped`, `Failed`, `Exit`, `OutcomeException`) is not assumed to match
    the exit inside the `try`, because the matching class differs by exit and
    `Exit` is an `Exception` subclass. An unknown name is assumed not to catch,
    which reports a skipped test rather than accepting one.
    """
    if node is None:
        return True
    if isinstance(node, ast.Tuple):
        return any(_catches_base_exception(element) for element in node.elts)
    if isinstance(node, ast.Name):
        return node.id in _BASE_EXIT_EXCEPTIONS
    if isinstance(node, ast.Attribute):
        return (
            isinstance(node.value, ast.Name)
            and node.value.id == "builtins"
            and node.attr == "BaseException"
        )
    return False


def _cannot_raise(block: list[ast.stmt]) -> bool:
    """True when this block contains no statement that can raise in practice.

    Only `pass`, an import, a literal assignment and a literal expression are
    accepted. Anything else may raise, so a `try` body's exception path stays
    open and its handlers decide whether the block can fall through.
    """
    if not block:
        return False
    for statement in block:
        if isinstance(statement, (ast.Pass, ast.Global, ast.Nonlocal, ast.Import)):
            continue
        if isinstance(statement, ast.If):
            truth = _branch_truth(statement.test)
            if truth is False:
                if not statement.orelse or _cannot_raise(statement.orelse):
                    continue
                return False
            if truth is True and (
                not statement.body or _cannot_raise(statement.body)
            ):
                continue
            return False
        if (
            isinstance(statement, ast.Assign)
            and _constant_truth(statement.value) is not None
        ):
            continue
        if (
            isinstance(statement, ast.AnnAssign)
            and statement.value is not None
            and _constant_truth(statement.value) is not None
        ):
            continue
        if isinstance(statement, ast.Expr) and isinstance(
            statement.value, ast.Constant
        ):
            continue
        return False
    return True


def _block_exits(
    block: list[ast.stmt], aliases: frozenset[str] = frozenset()
) -> bool:
    """True when this block cannot fall through to the statement after it.

    A `return`, `raise` or exit call ends it. So does a compound statement whose
    reachable path always exits: an `if` whose taken branch exits, a `while True`,
    a `with`, a `try` (a return is not catchable; other exits are not caught by a
    handler that cannot catch `BaseException`), an all-exiting `match`, or a
    `for` over a statically empty literal. A conditional branch may not run, so
    it never ends the enclosing block by itself.
    """
    local = _exit_aliases(block, aliases)
    for statement in block:
        if isinstance(statement, (ast.Return, ast.Raise, ast.Break, ast.Continue)) or _is_exit_statement(
            statement, local
        ):
            return True
        if any(
            _expression_exits(expression, local)
            for expression in _statement_exit_expressions(statement)
        ):
            return True
        if isinstance(statement, ast.If):
            truth = _branch_truth(statement.test)
            if truth is True and _block_exits(statement.body, local):
                return True
            if truth is False and _block_exits(statement.orelse, local):
                return True
            if (
                truth is None
                and _block_exits(statement.body, local)
                and _block_exits(statement.orelse, local)
            ):
                return True
        if isinstance(statement, ast.While):
            if (
                _branch_truth(statement.test) is True
                and not _loop_has_break(statement, local)
                and _block_exits(statement.body, local)
            ):
                return True
            if (
                statement.orelse
                and _block_exits(statement.orelse, local)
                and not _loop_has_break(statement, local)
            ):
                return True
        if isinstance(statement, ast.For):
            if _statically_empty(statement.iter):
                if _block_exits(statement.orelse, local):
                    return True
            elif (
                _statically_nonempty(statement.iter)
                and not _loop_has_break(statement, local)
                and _block_exits(statement.body, local)
            ):
                return True
            if (
                statement.orelse
                and _block_exits(statement.orelse, local)
                and not _loop_has_break(statement, local)
            ):
                return True
        if isinstance(statement, ast.With):
            if _block_exits(statement.body, local):
                return True
        if isinstance(statement, ast.ClassDef):
            if _block_exits(statement.body, local):
                return True
        if isinstance(statement, (ast.Try, *(() if not hasattr(ast, "TryStar") else (ast.TryStar,)))):
            if statement.finalbody and _block_exits(statement.finalbody, local):
                return True
            if _block_returns(statement.body, local):
                return True
            catchers = [
                handler
                for handler in statement.handlers
                if _catches_base_exception(handler.type)
            ]
            if _block_exits(statement.body, local):
                if not catchers or all(
                    _block_exits(handler.body, local) for handler in catchers
                ):
                    return True
            elif (
                statement.orelse
                and _block_exits(statement.orelse, local)
                and (
                    _cannot_raise(statement.body)
                    or all(
                        _block_exits(handler.body, local)
                        for handler in statement.handlers
                    )
                )
            ):
                return True
        if isinstance(statement, ast.Match) and statement.cases:
            live = [
                case
                for case in statement.cases
                if case.guard is None or _branch_truth(case.guard) is not False
            ]
            if live and all(_block_exits(case.body, local) for case in live):
                return True
    return False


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


def _walk_node(
    node: ast.AST,
    definite_only: bool = False,
    aliases: frozenset[str] = frozenset(),
):
    """Yield one reachable node and everything it still runs."""
    if isinstance(node, NESTED_SCOPES):
        return
    if isinstance(node, ast.If):
        truth = _branch_truth(node.test)
        if truth is False:
            yield from _walk_own(node.orelse, definite_only, aliases)
            return
        if truth is True:
            yield from _walk_own(node.body, definite_only, aliases)
            return
    if isinstance(node, ast.While) and _statically_false(node.test):
        yield from _walk_own(node.orelse, definite_only, aliases)
        return
    if isinstance(node, ast.For) and _statically_empty(node.iter):
        yield from _walk_own(node.orelse, definite_only, aliases)
        return
    yield node
    for block in _child_blocks(node):
        yield from _walk_own(block, definite_only, aliases)


def _walk_own(
    nodes: ast.AST | list[ast.stmt],
    definite_only: bool = False,
    aliases: frozenset[str] = frozenset(),
):
    """Walk the statements this scope can reach, not dead code or a nested scope.

    A guard body is only a guard on the path that runs. A `pytest.skip` inside
    a nested `def` body, a lambda body or under `if False` never runs as part of
    this function, so it cannot stand in for the zero guard. A nested class
    body, a decorator and a default value do run, but they are still not on the
    test's own path, so they cannot be its guard. The same holds for an assert
    after a `return`, `raise`, bare `pytest.skip`, `pytest.fail`, `sys.exit`
    or `quit` in its own block, after a statically true `if` whose body exits,
    and in the body of a `while False` or a `for` over a statically empty
    literal.
    """
    block = list(nodes) if isinstance(nodes, list) else [nodes]
    local = _exit_aliases(block, aliases)
    for node in block:
        yield from _walk_node(node, definite_only, local)
        if definite_only:
            if isinstance(node, (ast.Return, ast.Raise)):
                return
        elif isinstance(node, (ast.Break, ast.Continue)):
            return
        elif _block_exits([node], local):
            return


def _has_zero_guard(function: ast.FunctionDef, loop: ast.For) -> bool:
    """True when a `not <counter>` branch after the loop skips or raises.

    The counter must be incremented inside the citation loop, so a guard on a
    variable that is never updated always skips, and the guard must come after
    the loop so it can see the final count. A guard inside an unused nested
    `def`, a class body, or a dead `if False` branch is not on the test's own
    path and does not count, and neither does a skip that only runs inside one
    of them.
    """
    loop_end = loop.end_lineno or loop.lineno
    for node in _walk_own(function.body, definite_only=True):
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
        for inner in _walk_own(node.body, definite_only=True):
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
    for node in _walk_own(function.body, definite_only=True):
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
    assert guard_problems(SUPPRESSING_EXIT_GUARD_SOURCE, "fixture.py") == [
        "fixture.py:8: a citation is skipped without being counted or reported",
        zero_guard,
    ]
    assert guard_problems(TRY_RAISE_GUARD_SOURCE, "fixture.py") == [
        "fixture.py:11: a citation is skipped without being counted or reported",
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
    """The last module-level definition of `name`, or None.

    Only a module-level def is the baseline. A def under `if False`,
    `TYPE_CHECKING` or a `try` is refused conservatively: it may or may not bind
    the module name, so the guard does not read its pins.
    """
    if not isinstance(tree, ast.Module):
        return None
    matches = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == name
    ]
    return matches[-1] if matches else None


UNREADABLE_ROW_MARK = "<unreadable>"


def _row_mark_hides(value: ast.AST, tree: ast.AST) -> str | None:
    """The hiding mark on a row mark value, or None when it may run."""
    mark, kind = _decorator_mark(value, tree)
    if kind in ("skip", "xfail"):
        return mark
    if kind == "unreadable":
        return UNREADABLE_ROW_MARK
    return None


def _row_param_call(node: ast.AST) -> bool:
    """True for a `pytest.param(...)` or bare `param(...)` call."""
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Attribute) and node.func.attr == "param")
        or (isinstance(node.func, ast.Name) and node.func.id == "param")
    )


def _param_row_mark(element: ast.expr, tree: ast.AST) -> str | None:
    """The hiding mark on one `pytest.param(..., marks=...)` row, if any."""
    if not _row_param_call(element):
        return None
    for keyword in element.keywords:
        if keyword.arg is None:
            # A `**` mapping can hide a `marks` key, so the row fails closed.
            return UNREADABLE_ROW_MARK
        if keyword.arg != "marks":
            continue
        values = (
            keyword.value.elts
            if isinstance(keyword.value, (ast.List, ast.Tuple))
            else [keyword.value]
        )
        for value in values:
            if isinstance(value, ast.Starred):
                return UNREADABLE_ROW_MARK
            hiding = _row_mark_hides(value, tree)
            if hiding is not None:
                return hiding
    return None


def _control_row_mark(tree: ast.AST) -> str | None:
    """The hiding mark on a `param` row that could wrap the control Scenario."""
    for node in ast.walk(tree):
        hiding = _param_row_mark(node, tree)
        if hiding is None:
            continue
        scenario = node.args[0] if node.args else None
        if (
            isinstance(scenario, ast.Call)
            and isinstance(scenario.func, ast.Name)
            and scenario.func.id == "Scenario"
            and scenario.args
            and isinstance(scenario.args[0], ast.Constant)
            and scenario.args[0].value == "report-baseline-edge-four-object"
        ):
            return hiding
        # A param row with a hiding mark over a name or call could be the
        # control, so it fails closed.
        return UNREADABLE_ROW_MARK
    return None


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
    function: ast.FunctionDef, path: str, tree: ast.AST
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
            hiding = _param_row_mark(element, tree)
            if hiding is not None:
                label = (
                    values[0].value
                    if values and isinstance(values[0], ast.Constant)
                    else "a"
                )
                if hiding == UNREADABLE_ROW_MARK:
                    problems.append(
                        f"{path}: the {label!r} row in {BASELINE_ROWS} has a mark "
                        f"that cannot be read statically, so its pin cannot be "
                        f"verified"
                    )
                else:
                    problems.append(
                        f"{path}: the {label!r} row in {BASELINE_ROWS} is marked "
                        f"with {hiding}, so its pin never runs"
                    )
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


def _own_bound_names(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> frozenset[str]:
    """Every name the function's own scope binds: parameters and local stores.

    This is the receiver test for a counts read. A name the test never bound,
    such as `other` or a module-level object, cannot be the row the test built,
    so its `.counts` read is refused. The reader does not prove that a locally
    bound name is the scenario's counts mapping; it only proves the test itself
    bound the receiver. That is a named limit, and so is a receiver reached
    through another attribute, which is refused outright.
    """
    names: set[str] = set()
    arguments = function.args
    for argument in (
        *arguments.posonlyargs,
        *arguments.args,
        *arguments.kwonlyargs,
    ):
        names.add(argument.arg)
    if arguments.vararg is not None:
        names.add(arguments.vararg.arg)
    if arguments.kwarg is not None:
        names.add(arguments.kwarg.arg)
    for node in _own_scope_nodes(function):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[0])
    return frozenset(names)


def _counts_read_receiver(
    node: ast.AST, bound_names: frozenset[str] = frozenset()
) -> str | None:
    """The receiver name of a read from `counts` on a name the test binds.

    `_pin_key` names a mapping access by key alone, which also accepts a dict
    literal such as `{"projection_rows": 8}["projection_rows"]` and any other
    receiver. The owner's row pin must read the scenario counts mapping, so the
    value must be a subscript or `.get` on `name.counts`, where `name` is bound
    in the owning test's own scope. An unbound name such as `other` and a
    module-level object are not bound there, so neither owns the row. A
    receiver reached through another attribute, such as `state.head.counts`, is
    refused; only the direct `name.counts` form is read.
    """
    key = _pin_key(node)
    if key is None:
        return None
    receiver = node.value if isinstance(node, ast.Subscript) else node.func.value
    if (
        isinstance(receiver, ast.Attribute)
        and receiver.attr == "counts"
        and isinstance(receiver.value, ast.Name)
        and receiver.value.id in bound_names
    ):
        return receiver.value.id
    return None


def _counts_read_key(
    node: ast.AST, bound_names: frozenset[str] = frozenset()
) -> str | None:
    """The key of a read from `counts` on a name the owning test binds.

    The row pin must read the scenario counts mapping through the same
    receiver name the calls tie reads, and the reader proves only that the
    name is bound there and not rebound between the two asserts. It does not
    prove the name is the scenario head at runtime, which is a named limit.
    The scale pins keep reading `facts[...]` through `_pin_key`.
    """
    if _counts_read_receiver(node, bound_names) is None:
        return None
    return _pin_key(node)


def _asserted_keys(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    aliases: frozenset[str] = frozenset(),
    catcher_aliases: _CatcherAliases | None = None,
) -> set[str]:
    """Every string key read in a reachable assert, not a comment or a dead branch.

    Only the function's own reachable statements are read. A total under
    `if False:` or in an uncalled nested helper never runs, so it cannot pin
    anything. A total under a dynamic `if` or in a may-not-run loop body does
    not pin anything either: the dynamic filter runs with no accepted presence
    guard, because the scale reader has no control row to make a branch run. An
    assert whose failure a handler or `suppress` context catches is not a pin
    either, so a swallowed total is not read. Both `facts["key"]` and
    `facts.get("key")` name the counter.
    """
    keys: set[str] = set()
    for node in _own_body_asserts(
        function, aliases, frozenset(), catcher_aliases
    ):
        for child in ast.walk(node.test):
            key = _pin_key(child)
            if key is not None:
                keys.add(key)
    return keys


def _asserted_int_values(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    aliases: frozenset[str] = frozenset(),
    catcher_aliases: _CatcherAliases | None = None,
) -> dict[str, set[int]]:
    """Every literal int a string key is compared to with `==` in a reachable assert.

    The read and parse splits are checked against the values the test actually
    compares, not against a table copied into this checker. Only a comparison
    that is the whole assert test is a pin: `k == 750 or True` is one operand
    of a `BoolOp`, so the assert cannot fail and records no value. A key
    compared to a name or an expression has no literal value either, so the
    split cannot be summed. A total under a dynamic `if` or in a may-not-run
    loop body records nothing, because the dynamic filter runs with no accepted
    presence guard. A swallowed assert is not a pin, so its literal is not
    read either.

    A compound comparison such as
    `facts["read_member_manifest"] == 750 and facts["target_reads"] == 500` is
    a deliberate fail-closed refusal: it is not read as two pins. Each key must
    be compared to its own literal int in a single comparison, as in
    `assert facts["read_member_manifest"] == 750`.
    """
    values: dict[str, set[int]] = {}
    for node in _own_body_asserts(
        function, aliases, frozenset(), catcher_aliases
    ):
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


def _indirect_parametrize(decorator: ast.Call) -> bool:
    """True when a parametrize decorator passes request names, not the rows.

    A `**mapping` can hide `indirect`; an `indirect` keyword that is not the
    literal `False`; and a third positional argument that is not `False`
    (pytest 8 read it as `indirect`) all make the table indirect. Its keys or
    request names cannot be read as the scenario rows.
    """
    if any(keyword.arg is None for keyword in decorator.keywords):
        return True
    if any(
        keyword.arg == "indirect"
        and not (
            isinstance(keyword.value, ast.Constant)
            and keyword.value.value is False
        )
        for keyword in decorator.keywords
    ):
        return True
    return len(decorator.args) >= 3 and not (
        isinstance(decorator.args[2], ast.Constant)
        and decorator.args[2].value is False
    )


def _direct_parametrize_cases(decorator: ast.Call) -> ast.expr | None:
    """The cases expression of a direct parametrize table, or None.

    The binding check and the diagnostic both read the table through this
    helper, so a direct shape cannot be recognized by one and misread by the
    other. An indirect table and a decorator without `argvalues` return None.
    """
    if _indirect_parametrize(decorator):
        return None
    if len(decorator.args) >= 2:
        return decorator.args[1]
    return next(
        (
            keyword.value
            for keyword in decorator.keywords
            if keyword.arg == "argvalues"
        ),
        None,
    )


def _parametrized_over_scenarios(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> bool:
    """True when the table is exactly `SCENARIOS`, `list(SCENARIOS)` or
    `tuple(SCENARIOS)`.

    The control row is one entry of `SCENARIOS`. An owner that reads
    `SCENARIOS[0]` in its body, or carries a table over a different constant,
    never runs that row, so its projection tie is not the scenario pin. An
    `indirect` keyword, positional third argument or `**mapping` that is not
    the literal `False` also never runs the rows themselves, so it does not
    bind; a `**mapping` is refused because its keys cannot be read statically.
    A `list` or `tuple` call is a same-rows copy; another call such as
    `enumerate(SCENARIOS)` does not produce the same rows and does not bind.
    """
    for decorator in _parametrize_calls(function):
        if _direct_scenarios_table(_direct_parametrize_cases(decorator)):
            return True
    return False


def _scenarios_table_reason(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> str | None:
    """Name why a table is not the scenario rows, or None when unreadable.

    A direct table is read through `_direct_parametrize_cases`, the same helper
    the binding check uses. A direct `SCENARIOS[:N]` slice may include or drop
    the control row, because a bound can fall on either side of it;
    `SCENARIOS[:0]` runs no row at all, and a full `SCENARIOS[:]` or
    `SCENARIOS[::]` copy is named as a full slice, not a computed bound. A
    nested slice such as `SCENARIOS[:2][:1]` is named. An indirect table passes
    request names instead of the rows, a literal list, tuple, string, dict or
    set is its own table that may still name the control row, and a different
    simple constant is named. A computed bound, a start, a step, an index, a
    conversion call and an attribute table are each named, and a non-simple
    expression or a missing `argvalues` keeps the generic message. Every reason
    names what the shape does to the control row.
    """
    indirect = False
    for decorator in _parametrize_calls(function):
        if _indirect_parametrize(decorator):
            indirect = True
            continue
        cases = _direct_parametrize_cases(decorator)
        if isinstance(cases, ast.Subscript):
            base = cases.value
            if isinstance(base, ast.Subscript):
                root: ast.expr = base
                while isinstance(root, ast.Subscript):
                    root = root.value
                if isinstance(root, ast.Name) and root.id == "SCENARIOS":
                    return (
                        "uses a nested slice of SCENARIOS, so the control row "
                        "may not run in the owner"
                    )
                continue
            if not (isinstance(base, ast.Name) and base.id == "SCENARIOS"):
                continue
            index = cases.slice
            if not isinstance(index, ast.Slice):
                return (
                    "indexes SCENARIOS instead of using the table, so the "
                    "control row may not run in the owner"
                )
            if index.step is not None:
                return (
                    "uses a slice with a step, so the control row may not run "
                    "in the owner"
                )
            if index.lower is not None:
                return (
                    "uses a slice with a start, so the control row may not run "
                    "in the owner"
                )
            bound = index.upper
            if bound is None:
                return (
                    "uses a full slice of SCENARIOS, so the control row may not "
                    "run in the owner"
                )
            if not (
                isinstance(bound, ast.Constant)
                and isinstance(bound.value, int)
                and not isinstance(bound.value, bool)
            ):
                return (
                    "uses a computed slice bound, so the control row may not "
                    "run in the owner"
                )
            if bound.value == 0:
                return "is an empty slice SCENARIOS[:0], so no row runs in the owner"
            return (
                f"uses the slice SCENARIOS[:{bound.value}], which may include or "
                f"drop the control row, so the control row may not run in the owner"
            )
        if (
            isinstance(cases, ast.Call)
            and isinstance(cases.func, ast.Name)
            and len(cases.args) == 1
            and not cases.keywords
            and isinstance(cases.args[0], ast.Name)
            and cases.args[0].id == "SCENARIOS"
        ):
            return (
                f"converts SCENARIOS with {cases.func.id}(), so the control row "
                f"may not run in the owner"
            )
        if isinstance(cases, ast.Name):
            if cases.id == "SCENARIOS":
                continue
            return (
                f"uses the {cases.id} table, not SCENARIOS, so the control row "
                f"never runs in the owner"
            )
        if isinstance(cases, ast.Attribute) and cases.attr == "SCENARIOS":
            return (
                "reads SCENARIOS through an attribute, so the control row may "
                "not run in the owner"
            )
        if isinstance(cases, (ast.List, ast.Tuple, ast.Dict, ast.Set)) or (
            isinstance(cases, ast.Constant) and isinstance(cases.value, str)
        ):
            return (
                "is a literal table, not the scenario rows, so the control row "
                "may not run in the owner"
            )
    if indirect:
        return (
            "is an indirect table, not the scenario rows, so the control row "
            "never runs in the owner"
        )
    return None


ASSERTION_ERROR_NAMES = frozenset({"AssertionError", "Exception", "BaseException"})
NON_ASSERTION_EXCEPTIONS = frozenset(
    {
        "ValueError",
        "TypeError",
        "KeyError",
        "IndexError",
        "AttributeError",
        "RuntimeError",
        "OSError",
        "IOError",
        "StopIteration",
        "ImportError",
        "NameError",
        "ArithmeticError",
        "LookupError",
    }
)


def _catches_assertion_error(
    node: ast.AST | None,
    builtins_stores: _BuiltinsStores | None = None,
) -> bool:
    """True when a handler type may catch an `AssertionError`.

    A bare handler, `AssertionError`, a base exception class or a tuple that
    names one catches it. A known unrelated type such as `ValueError` does not,
    unless a mention of the `builtins` namespace may have rewritten that name,
    as `builtins.ValueError = AssertionError` or any other use of the
    namespace does, because then the spelled non-catcher is unknown. An alias
    or custom class this guard cannot
    resolve is assumed to catch it, because treating a swallowing handler as a
    live pin is the unsafe direction; the cost is a false rejection for an
    unknown class that cannot catch an assert. A subscript such as `ERRORS[0]`,
    a call such as `pick(0)`, a conditional such as `(A if X else B)` and any
    other expression this guard cannot classify are assumed to catch it too:
    the value may be `AssertionError`, and refusing an unreadable handler costs
    only a false rejection.
    """
    if node is None:
        return True
    if isinstance(node, ast.Tuple):
        return any(
            _catches_assertion_error(element, builtins_stores)
            for element in node.elts
        )
    if isinstance(node, ast.Name):
        if builtins_stores is not None and builtins_stores.invalidates(
            node.id
        ):
            return True
        return node.id not in NON_ASSERTION_EXCEPTIONS
    if isinstance(node, ast.Attribute):
        if builtins_stores is not None and builtins_stores.invalidates(
            node.attr
        ):
            return True
        return node.attr not in NON_ASSERTION_EXCEPTIONS
    return True


def _append_catcher_binding(
    bindings: dict[str, list[tuple[int, bool | None]]],
    name: str,
    line: int,
    value: bool | None,
) -> None:
    """Append one binding with the line it takes effect, so a use can resolve it."""
    bindings.setdefault(name, []).append((line, value))


def _alias_at(
    bindings: list[tuple[int, bool | None]], line: int
) -> bool | None:
    """The alias value in effect at `line`, or None when no value is bound yet."""
    value: bool | None = None
    for bound_line, bound_value in bindings:
        if bound_line >= line:
            break
        value = bound_value
    return value


class _CatcherAliases:
    """Catcher aliases resolved at the line each name is used.

    Each binding records its line. A function-local alias resolves to the last
    binding strictly before the `suppress` or `raises` call, so an assignment
    after the call cannot change how that call is read, and a same-line binding
    is not counted. A module alias resolves to the last binding in the file,
    because the module finishes before pytest calls a test. A function-local
    name hides the module's binding for the whole function, so a use before the
    first local binding is unknown. An unknown value is a catcher only in a
    suppressor call.

    A suppressor alias is a name imported from `suppress` or `raises` or
    assigned one of those call targets, in the module or the function scope.
    The assignment right-hand side is resolved through the binding state at its
    own line, so an alias of `holder.suppress`, a factory chain, a guarded
    binding or a star-invalidated name is not a suppressor. A call through a
    known alias is read as a suppressor call, so an unresolved argument in it
    fails closed.
    """

    def __init__(
        self,
        module: dict[str, list[tuple[int, bool | None]]],
        local: dict[str, list[tuple[int, bool | None]]] | None = None,
        local_names: set[str] | None = None,
        module_suppressors: set[str] | None = None,
        local_suppressors: set[str] | None = None,
        module_unknown: set[str] | None = None,
        local_unknown: set[str] | None = None,
        module_shadowed: frozenset[str] | None = None,
        local_shadowed: frozenset[str] | None = None,
        star_import: bool = False,
        star_line: int | None = None,
        module_suppressor_events: dict[str, list[tuple[int, bool]]] | None = None,
        local_suppressor_events: dict[str, list[tuple[int, bool]]] | None = None,
        module_module_events: dict[str, list[tuple[int, bool]]] | None = None,
        local_module_events: dict[str, list[tuple[int, bool]]] | None = None,
        builtins_stores: _BuiltinsStores | None = None,
    ) -> None:
        self._module = module
        self._local = local if local is not None else {}
        self._local_names = local_names if local_names is not None else set()
        self._module_suppressors = (
            module_suppressors if module_suppressors is not None else set()
        )
        self._local_suppressors = (
            local_suppressors if local_suppressors is not None else set()
        )
        self._module_unknown = (
            module_unknown if module_unknown is not None else set()
        )
        self._local_unknown = (
            local_unknown if local_unknown is not None else set()
        )
        self._module_shadowed = (
            module_shadowed if module_shadowed is not None else frozenset()
        )
        self._local_shadowed = (
            local_shadowed if local_shadowed is not None else frozenset()
        )
        self._star_import = star_import
        self._star_line = star_line
        self._module_suppressor_events = (
            module_suppressor_events if module_suppressor_events is not None else {}
        )
        self._local_suppressor_events = (
            local_suppressor_events if local_suppressor_events is not None else {}
        )
        self._module_module_events = (
            module_module_events if module_module_events is not None else {}
        )
        self._local_module_events = (
            local_module_events if local_module_events is not None else {}
        )
        self._builtins = (
            builtins_stores
            if builtins_stores is not None
            else _BuiltinsStores()
        )

    def builtin_invalidated(self, name: str) -> bool:
        """True when a namespace mention may have rewritten this builtin name.

        One exempt per-name store leaves every other name known, so
        `builtins.print = printing` does not disturb an `open` control. A
        mention of the namespace in any other shape marks every name unknown.
        """
        return self._builtins.invalidates(name)

    @property
    def builtins_stores(self) -> _BuiltinsStores:
        """The builtin names a mention of the module's namespace may rewrite."""
        return self._builtins

    def bound(self, name: str) -> bool:
        """True when the name has any local or module binding."""
        return (
            name in self._local_names
            or name in self._local
            or name in self._module
        )

    def shadowed(self, name: str) -> bool:
        """True when a local or module binding can replace this builtin name.

        A local or module store, def, class, import, handler target or `match`
        capture hides the builtin for the whole scope, and a star import can
        bind any name, so none of those counts as the bare builtin. The
        diagnostic uses this to separate a context whose manager really is the
        builtin `open` from one whose name is only spelled `open`.
        """
        return (
            name in self._local_names
            or name in self._local_shadowed
            or name in self._module_shadowed
            or self._star_import
        )

    def suppresses(self, func: ast.AST) -> bool:
        """True when a call target may be a suppressor.

        A known alias is a suppressor. A name bound in this scope, including a
        parameter, an import or a local store, may be a suppressor, and so may
        a name this reader cannot resolve, because a star import can bind it.
        An unresolved argument in such a call fails closed. A builtin name is
        safe only when no module or local form binds it, the module has no
        star import, and no mention of the `builtins` namespace may have
        rewritten that name; otherwise a builtin can be shadowed by a
        suppressor, so it is a possible one. The rule is per name only for the
        single exempt store, so `builtins.print = ...` leaves `open(...)` a
        control while any other mention marks every name. An unshadowed
        builtin keeps `open(...)` and `mock.patch(...)` as controls. An
        attribute or computed call target may be a suppressor too; a known
        non-catcher argument still accepts.
        """
        if isinstance(func, ast.Attribute):
            return True
        if not isinstance(func, ast.Name):
            return True
        name = func.id
        if self._builtins.invalidates(name):
            return True
        if name in {"suppress", "raises"}:
            return True
        if name in self._local_suppressors or name in self._local_unknown:
            return True
        if name in self._local_names or name in self._local_shadowed:
            return True
        if name in self._module_suppressors or name in self._module_unknown:
            return True
        if name in self._module_shadowed:
            return True
        if self._star_import:
            return True
        return not hasattr(builtins, name)

    def _local_hides(self, name: str) -> bool:
        """True when a function-local binding hides the module binding."""
        return (
            name in self._local_names
            or name in self._local
            or name in self._local_shadowed
            or name in self._local_unknown
            or name in self._local_suppressor_events
            or name in self._local_module_events
        )

    def _star_invalidates(
        self,
        entries: list[tuple[int, bool]],
        line: int,
        final: bool,
    ) -> bool:
        """True when a star import can rebind the last binding after it.

        The last binding strictly before the use line is the value in effect.
        A star import at a later line in the same scope rebinds every bare name
        it can, so the earlier binding is unknown until an explicit later
        binding. The builders also record the star as an unknown event, so this
        check keeps the star flag authoritative for a literal module name that
        has no binding event at all.
        """
        if self._star_line is None:
            return False
        resolved = 1 << 60 if final else line
        last_line: int | None = None
        for bound_line, _ in entries:
            if bound_line < resolved:
                last_line = bound_line
            else:
                break
        return last_line is None or last_line <= self._star_line

    def known_suppressor(self, name: str, line: int) -> bool:
        """True when `name` is a known `suppress` or `raises` target at `line`.

        The name must be bound to a suppressor by an import or assignment that
        is in effect at the call, and an assignment right-hand side is resolved
        through the bindings at its own line, not by spelling. A bare name is
        not known on its spelling alone: a local parameter, a def, a `for` or
        `with` target, a rebind, a guarded binding or a binding this reader
        cannot classify makes it unknown, so a call through it stays a possible
        catcher. An alias of `holder.suppress`, of a rebound factory or of a
        name rebound from `contextlib`/`pytest` is unknown too. A function-local
        binding hides the module's binding for the whole function, and a module
        binding resolves to the last binding in the file because the module
        finishes first. A star import after the last binding makes the name
        unknown until an explicit later binding.
        """
        if self._local_hides(name):
            return (
                _alias_at(self._local_suppressor_events.get(name, []), line)
                is True
            )
        entries = self._module_suppressor_events.get(name, [])
        if _alias_at(entries, 1 << 60) is not True:
            return False
        return not self._star_invalidates(entries, line, True)

    def known_suppressor_module(self, name: str, line: int) -> bool:
        """True when `name` names `contextlib` or `pytest` at `line`.

        The bare module names are known even without a visible import, because
        the module fixtures spell `contextlib.suppress` directly. An import
        alias such as `import contextlib as c` binds one too, as does an
        assignment from a name that still resolves to a module at that line,
        so `c = contextlib` keeps `c.suppress(ValueError)` accepted. A shadowing
        parameter, a local store, a def, a rebind or a guarded binding makes
        the name unknown, so an attribute call through it is not known. A star
        import after the last binding, or before a literal name with no binding
        event at all, closes the literal fallback until an explicit later
        binding.
        """
        if self._local_hides(name):
            events = self._local_module_events.get(name)
            if events:
                return _alias_at(events, line) is True
            return False
        events = self._module_module_events.get(name)
        if events:
            if _alias_at(events, 1 << 60) is not True:
                return False
            return not self._star_invalidates(events, line, True)
        if self._star_line is not None:
            return False
        return name in SUPPRESSOR_MODULES

    def resolve(self, name: str, line: int) -> bool | None:
        """The alias value this use sees, or None when it is unknown.

        A module binding is looked up by the last assignment in the file,
        because Python runs the whole module before pytest calls a test, so the
        last module binding is the one the test sees. A function-local binding
        is looked up strictly before the use line: a binding on the same line
        as the call is after it in the bytecode this guard cannot see, so it is
        not counted and the value is unknown.
        """
        if name in self._local_names or name in self._local:
            return _alias_at(self._local.get(name, []), line)
        return _alias_at(self._module.get(name, []), 1 << 60)


def _assignment_targets_and_value(
    node: ast.Assign | ast.AnnAssign,
) -> tuple[list[str], ast.AST | None]:
    """The plain-name targets and the value node of one assignment."""
    if isinstance(node, ast.Assign):
        return (
            [target.id for target in node.targets if isinstance(target, ast.Name)],
            node.value,
        )
    if isinstance(node.target, ast.Name) and node.value is not None:
        return [node.target.id], node.value
    return [], None


def _module_scope_names(tree: ast.Module) -> tuple[frozenset[str], int | None]:
    """Every name bound at module scope and the first star import's line.

    A module-level def, class, import, store, `except ... as` or match capture
    binds the name; a nested scope body does not. A star import can bind any
    name, so a builtin is not safe when one is present and the literal
    `contextlib` or `pytest` name is not trusted after it.
    """
    names: set[str] = set()
    star_line: int | None = None
    for node in tree.body:
        stack = [node]
        while stack:
            current = stack.pop()
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(current.name)
                continue
            if isinstance(current, ast.Lambda):
                continue
            if isinstance(
                current, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
            ):
                continue
            if isinstance(current, ast.Import):
                for alias in current.names:
                    names.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(current, ast.ImportFrom):
                for alias in current.names:
                    if alias.name == "*":
                        line = getattr(current, "lineno", 0)
                        if star_line is None or line < star_line:
                            star_line = line
                    elif (
                        current.level == 0
                        and current.module == "builtins"
                        and (alias.asname is None or alias.asname == alias.name)
                    ):
                        # `from builtins import open` binds the builtin itself,
                        # so it does not shadow the name for an `open` control.
                        continue
                    else:
                        names.add(alias.asname or alias.name)
            elif isinstance(current, ast.Name) and isinstance(
                current.ctx, (ast.Store, ast.Del)
            ):
                names.add(current.id)
            elif isinstance(current, ast.ExceptHandler) and current.name:
                names.add(current.name)
            elif isinstance(current, (ast.MatchAs, ast.MatchStar)) and current.name:
                names.add(current.name)
            elif isinstance(current, ast.MatchMapping) and current.rest:
                names.add(current.rest)
            stack.extend(ast.iter_child_nodes(current))
    return frozenset(names), star_line


def _suppressor_alias_nodes(roots: list[ast.AST]) -> list[ast.AST]:
    """The alias bindings in this scope, including comprehension and nested parts.

    A walrus in a comprehension binds the enclosing scope, and a nested def,
    class or lambda evaluates its decorators, defaults, annotations, bases and
    keywords here, so those parts are walked too. The bodies of a nested scope
    are not entered.
    """
    found: list[ast.AST] = []
    stack = list(roots)
    while stack:
        node = stack.pop()
        if isinstance(node, NESTED_SCOPES):
            if not isinstance(node, ast.Lambda):
                found.append(node)
            stack.extend(_nested_scope_expressions(node))
            continue
        if isinstance(
            node,
            (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp),
        ):
            stack.extend(ast.iter_child_nodes(node))
            continue
        if isinstance(
            node,
            (
                ast.Import,
                ast.ImportFrom,
                ast.Assign,
                ast.AnnAssign,
                ast.NamedExpr,
                ast.For,
                ast.AsyncFor,
                ast.With,
                ast.AsyncWith,
            ),
        ):
            found.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return found


def _possibly_suppressor_value(value: ast.AST, names: set[str]) -> bool:
    """True when a value may name `suppress`, `raises` or an alias of one.

    This is the broad fail-closed classifier behind `suppresses()`: a spelling
    that might be a suppressor makes a call through the name a possible
    suppressor, so an unresolved argument fails closed. It is not the known
    classification. Whether a context is accepted is decided by the binding
    state at each line in `_suppressor_binding_events` and
    `_suppressor_module_binding_events`, so a spelling such as
    `holder.suppress` is possible here and still refused.
    """
    if isinstance(value, ast.Attribute):
        return value.attr in {"suppress", "raises"}
    if isinstance(value, ast.Name):
        return value.id in {"suppress", "raises"} or value.id in names
    if isinstance(value, ast.IfExp):
        return _possibly_suppressor_value(
            value.body, names
        ) or _possibly_suppressor_value(value.orelse, names)
    return False


def _all_target_names(node: ast.AST) -> list[str]:
    """Every name a binding target binds, including a list, tuple or starred."""
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        names: list[str] = []
        for element in node.elts:
            names.extend(_all_target_names(element))
        return names
    if isinstance(node, ast.Starred):
        return _all_target_names(node.value)
    return []


def _unknown_suppressor_names(roots: list[ast.AST]) -> set[str]:
    """Names bound by a form this reader cannot classify as a suppressor.

    A call through such a name is a possible suppressor, so an unresolved
    argument fails closed. A known suppressor value or a literal constant is
    classified and not included. A non-builtins import is unclassified. A
    nested or module `def` or `class` name is unclassified, so a call through a
    wrapper or a class is a possible suppressor. A `for` or `with` target is
    unclassified. A list, nested tuple or starred
    target is unclassified even when one element is a known suppressor.
    """
    unknown: set[str] = set()
    for node in _suppressor_alias_nodes(roots):
        if isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            if not _possibly_suppressor_value(node.value, set()) and not isinstance(
                node.value, ast.Constant
            ):
                unknown.add(node.target.id)
        elif isinstance(node, ast.Assign):
            if _possibly_suppressor_value(node.value, set()) or isinstance(
                node.value, ast.Constant
            ):
                continue
            for target in node.targets:
                unknown.update(_all_target_names(target))
        elif isinstance(node, ast.AnnAssign):
            if (
                node.value is not None
                and not _possibly_suppressor_value(node.value, set())
                and not isinstance(node.value, ast.Constant)
            ):
                unknown.update(_all_target_names(node.target))
        elif isinstance(node, ast.ImportFrom):
            if node.module != "builtins":
                for alias in node.names:
                    unknown.add(alias.asname or alias.name)
        elif isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            unknown.add(node.name)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            unknown.update(_all_target_names(node.target))
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    unknown.update(_all_target_names(item.optional_vars))
    return unknown


def _suppressor_alias_names(nodes: list[ast.AST]) -> set[str]:
    """Names bound to a `suppress` or `raises` call target in one scope.

    A `from contextlib import suppress as quiet` or `from pytest import raises
    as expect` import binds the alias directly. An assignment such as `quiet =
    contextlib.suppress` binds it through an attribute, through the bare name,
    or through another alias already read. A tuple assignment pairs each target
    with its value, and a walrus binds its target. An `import contextlib as c`
    needs no entry: a call through `c.suppress` is an attribute call and already
    reads as a suppressor.
    """
    names: set[str] = set()
    ordered = sorted(
        nodes,
        key=lambda item: (
            getattr(item, "lineno", 0),
            getattr(item, "col_offset", 0),
        ),
    )
    for node in ordered:
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in {"suppress", "raises"}:
                    names.add(alias.asname or alias.name)
            continue
        if isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            if _possibly_suppressor_value(node.value, names):
                names.add(node.target.id)
            continue
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        if isinstance(node, ast.Assign) and isinstance(
            node.value, (ast.Tuple, ast.List)
        ):
            for target in node.targets:
                if not isinstance(target, ast.Tuple):
                    continue
                if len(target.elts) != len(node.value.elts):
                    continue
                for element, value in zip(target.elts, node.value.elts):
                    if isinstance(element, ast.Name) and _possibly_suppressor_value(
                        value, names
                    ):
                        names.add(element.id)
            continue
        targets, value = _assignment_targets_and_value(node)
        if value is None:
            continue
        if _possibly_suppressor_value(value, names):
            names.update(targets)
    return names


SUPPRESSOR_MODULES = frozenset({"contextlib", "pytest"})
SUPPRESSOR_ATTRIBUTES = frozenset({"suppress", "raises"})


def _append_suppressor_event(
    events: dict[str, list[tuple[int, bool]]],
    name: str,
    line: int,
    known: bool,
) -> None:
    """Record that `name` is bound at `line` to a known suppressor or not."""
    events.setdefault(name, []).append((line, known))


def _sort_suppressor_events(
    events: dict[str, list[tuple[int, bool]]],
) -> None:
    """Order each name's bindings by line so the last one in effect wins."""
    for entries in events.values():
        entries.sort(key=lambda entry: entry[0])


def _module_name_is_known(
    name: str,
    line: int,
    module_events: dict[str, list[tuple[int, bool]]],
    star_line: int | None,
    final: bool,
) -> bool:
    """True when `name` names `contextlib` or `pytest` at `line`.

    A name with a binding event resolves through the last event in effect: the
    event before `line` in module source order, or the last event in the file
    when `final` is true because the module runs fully before pytest calls a
    test. The literal `contextlib` and `pytest` names are a fallback only when
    the scope has no binding event for the name at all and no star import can
    rebind it, so `from decoy import *` closes that fallback.
    """
    events = module_events.get(name)
    if events:
        return _alias_at(events, 1 << 60 if final else line) is True
    if star_line is not None:
        return False
    return name in SUPPRESSOR_MODULES


def _suppressor_rhs_known(
    value: ast.AST,
    line: int,
    events: dict[str, list[tuple[int, bool]]],
    module_known: Callable[[str, int], bool],
) -> bool:
    """True when an assignment right-hand side names a suppressor at `line`.

    A bare name is known only when its last binding event before `line` is a
    suppressor, so the spelling alone never proves it. An attribute is known
    only when its name is `suppress` or `raises` and its base resolves to a
    suppressor module at `line`, so `holder.suppress` is not known. A
    conditional is known only when both branches are known, because one branch
    could be another callable. Nothing else is known.
    """
    if isinstance(value, ast.Attribute):
        if value.attr not in SUPPRESSOR_ATTRIBUTES:
            return False
        if not isinstance(value.value, ast.Name):
            return False
        return module_known(value.value.id, line)
    if isinstance(value, ast.Name):
        return _alias_at(events.get(value.id, []), line) is True
    if isinstance(value, ast.IfExp):
        return _suppressor_rhs_known(
            value.body, line, events, module_known
        ) and _suppressor_rhs_known(value.orelse, line, events, module_known)
    return False


def _suppressor_binding_events(
    roots: list[ast.AST],
    block: list[ast.stmt],
    module_known: Callable[[str, int], bool],
) -> dict[str, list[tuple[int, bool]]]:
    """Every bare-name binding in this scope, with whether it is a suppressor.

    A `from contextlib import suppress` or `from pytest import raises` import
    binds a known suppressor. An assignment binds one only when its right-hand
    side resolves to a suppressor at that line through the binding state this
    builder has already seen: `contextlib.suppress` when `contextlib` still
    names the module, `quiet` when `quiet` still names a suppressor. A
    spelling such as `holder.suppress`, a rebound `suppress` factory and an
    alias of either are unknown. Every other import, assignment, `for` or
    `with` target, walrus, def or class binds the name to a value this reader
    cannot classify, so a later call through it is not known.

    A binding inside an `if`, loop, `with`, `try`, handler or match is recorded
    as unknown at its own line before any later alias is read, so a guarded
    suppressor rebind cannot make a later alias known. A star import records
    every name bound so far as unknown at the star's line, because it can
    rebind any of them, and a later explicit binding is read again. The line
    lets a function-local use resolve the binding in effect at its call; a
    module use resolves the last binding in the file, because the module runs
    fully before pytest calls a test.
    """
    events: dict[str, list[tuple[int, bool]]] = {}
    guarded_entries = _guarded_binding_names(block)
    guarded = set(guarded_entries)
    for name, line in guarded_entries:
        _append_suppressor_event(events, name, line, False)

    def record(name: str, line: int, known: bool) -> None:
        if (name, line) in guarded:
            known = False
        _append_suppressor_event(events, name, line, known)

    ordered = sorted(
        _suppressor_alias_nodes(roots),
        key=lambda item: (
            getattr(item, "lineno", 0),
            getattr(item, "col_offset", 0),
        ),
    )
    for node in ordered:
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Import):
            for alias in node.names:
                record(alias.asname or alias.name.split(".")[0], line, False)
            continue
        if isinstance(node, ast.ImportFrom):
            if any(alias.name == "*" for alias in node.names):
                for name in sorted(events):
                    _append_suppressor_event(events, name, line, False)
                continue
            for alias in node.names:
                name = alias.asname or alias.name
                known = (
                    node.module in SUPPRESSOR_MODULES
                    and alias.name in SUPPRESSOR_ATTRIBUTES
                )
                record(name, line, known)
            continue
        if isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            known = _suppressor_rhs_known(
                node.value, line, events, module_known
            )
            record(node.target.id, line, known)
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            record(node.name, line, False)
            continue
        if isinstance(node, (ast.For, ast.AsyncFor)):
            for name in _all_target_names(node.target):
                record(name, line, False)
            continue
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    for name in _all_target_names(item.optional_vars):
                        record(name, line, False)
            continue
        if isinstance(node, ast.Assign):
            value: ast.AST | None = node.value
            targets: list[ast.AST] = list(node.targets)
        elif isinstance(node, ast.AnnAssign):
            value = node.value
            targets = [node.target]
        else:
            continue
        if value is None:
            continue
        if isinstance(value, (ast.Tuple, ast.List)):
            for target in targets:
                if (
                    isinstance(target, ast.Tuple)
                    and len(target.elts) == len(value.elts)
                ):
                    for element, element_value in zip(target.elts, value.elts):
                        known = _suppressor_rhs_known(
                            element_value, line, events, module_known
                        )
                        for name in _all_target_names(element):
                            record(name, line, known)
                else:
                    for name in _all_target_names(target):
                        record(name, line, False)
            continue
        known = _suppressor_rhs_known(value, line, events, module_known)
        for target in targets:
            for name in _all_target_names(target):
                record(name, line, known)
    _sort_suppressor_events(events)
    return events


def _suppressor_module_binding_events(
    roots: list[ast.AST],
    block: list[ast.stmt],
    module_base_known: Callable[[str, int], bool],
) -> dict[str, list[tuple[int, bool]]]:
    """Every bare-name binding in this scope, with whether it names a module.

    A known suppressor module is `contextlib` or `pytest`, imported directly,
    imported through an alias, or assigned from a name that resolves to one at
    that line. A bare-name right-hand side is read through the bindings this
    builder has already seen and then through `module_base_known`, which is the
    literal module fallback for the module scope and the final module bindings
    for a function scope. An attribute is never a module. A star import records
    every module alias bound so far as unknown at its line, because it can
    rebind any of them. A conditional binding is recorded as unknown at its own
    line, so a guarded import or assignment cannot make a later alias known.
    """
    events: dict[str, list[tuple[int, bool]]] = {}
    guarded_entries = _guarded_binding_names(block)
    guarded = set(guarded_entries)
    for name, line in guarded_entries:
        _append_suppressor_event(events, name, line, False)

    def record(name: str, line: int, known: bool) -> None:
        if (name, line) in guarded:
            known = False
        _append_suppressor_event(events, name, line, known)

    def value_known(value: ast.AST, line: int) -> bool:
        if isinstance(value, ast.Name):
            current = _alias_at(events.get(value.id, []), line)
            if current is not None:
                return current
            return module_base_known(value.id, line)
        if isinstance(value, ast.IfExp):
            return value_known(value.body, line) and value_known(
                value.orelse, line
            )
        return False

    ordered = sorted(
        _suppressor_alias_nodes(roots),
        key=lambda item: (
            getattr(item, "lineno", 0),
            getattr(item, "col_offset", 0),
        ),
    )
    for node in ordered:
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Import):
            for alias in node.names:
                known = alias.name in SUPPRESSOR_MODULES
                name = alias.asname or alias.name.split(".")[0]
                record(name, line, known)
            continue
        if isinstance(node, ast.ImportFrom):
            if any(alias.name == "*" for alias in node.names):
                for name in sorted(events):
                    _append_suppressor_event(events, name, line, False)
                continue
            for alias in node.names:
                record(alias.asname or alias.name, line, False)
            continue
        if isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            record(node.target.id, line, value_known(node.value, line))
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            record(node.name, line, False)
            continue
        if isinstance(node, (ast.For, ast.AsyncFor)):
            for name in _all_target_names(node.target):
                record(name, line, False)
            continue
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    for name in _all_target_names(item.optional_vars):
                        record(name, line, False)
            continue
        if isinstance(node, ast.Assign):
            value: ast.AST | None = node.value
            targets: list[ast.AST] = list(node.targets)
        elif isinstance(node, ast.AnnAssign):
            value = node.value
            targets = [node.target]
        else:
            continue
        if value is None:
            continue
        known = value_known(value, line)
        for target in targets:
            if not isinstance(target, ast.Name):
                for name in _all_target_names(target):
                    record(name, line, False)
                continue
            record(target.id, line, known)
    _sort_suppressor_events(events)
    return events


def _guarded_binding_names(block: list[ast.stmt]) -> list[tuple[str, int]]:
    """Name bindings an `if`, loop, `with`, `try`, handler or match can skip.

    A binding inside one of those constructs may not run, or may run in only
    one branch, so its value is not readable statically. Each binding is
    reported with its line so it can be recorded as unknown there. An import
    inside a guarded block is reported by the name each alias binds, because a
    conditional import can replace an earlier binding. A store in a nested def,
    class, lambda or comprehension is a different scope and is skipped.
    """
    guarded_nodes: tuple[type[ast.AST], ...] = (
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.With,
        ast.AsyncWith,
        ast.Try,
        ast.Match,
    )
    if hasattr(ast, "TryStar"):
        guarded_nodes += (ast.TryStar,)
    skip = NESTED_SCOPES + (
        ast.ListComp,
        ast.SetComp,
        ast.DictComp,
        ast.GeneratorExp,
    )
    found: list[tuple[str, int]] = []
    stack: list[tuple[ast.AST, bool]] = [(node, False) for node in block]
    while stack:
        node, guarded = stack.pop()
        if isinstance(node, skip):
            continue
        line = getattr(node, "lineno", 0)
        if guarded:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                found.append((node.id, line))
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    found.append(
                        (alias.asname or alias.name.split(".")[0], line)
                    )
            elif isinstance(node, ast.ExceptHandler) and node.name:
                found.append((node.name, line))
            elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
                found.append((node.name, line))
            elif isinstance(node, ast.MatchMapping) and node.rest:
                found.append((node.rest, line))
        child_guarded = guarded or isinstance(node, guarded_nodes)
        for child in ast.iter_child_nodes(node):
            stack.append((child, child_guarded))
    return found


def _record_guarded_bindings(
    block: list[ast.stmt],
    bindings: dict[str, list[tuple[int, bool | None]]],
) -> None:
    """Record every conditional binding as unknown at its own line."""
    for name, line in _guarded_binding_names(block):
        _append_catcher_binding(bindings, name, line, None)


def _sort_bindings(
    bindings: dict[str, list[tuple[int, bool | None]]],
) -> None:
    """Order each name's bindings by line so the last one in effect wins."""
    for entries in bindings.values():
        entries.sort(key=lambda entry: entry[0])


def _record_catcher_import(
    node: ast.Import | ast.ImportFrom,
    aliases: dict[str, list[tuple[int, bool | None]]],
    builtins_names: set[str],
    line: int,
    builtins_stores: _BuiltinsStores,
) -> None:
    """Record the catcher aliases and builtins module aliases one import binds.

    A non-builtins import that rebinds a name already carrying a catcher
    classification is recorded as unknown, because the imported value cannot be
    read here and the earlier classification must not survive. A builtins
    import of a non-catcher is recorded as unknown when a namespace mention may
    have rewritten that name, so an earlier `AssertionError` store does not
    leave `suppress(ValueError)` looking safe.
    """
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name == "builtins":
                builtins_names.add(alias.asname or alias.name)
                continue
            name = alias.asname or alias.name.split(".")[0]
            if name in aliases:
                _append_catcher_binding(aliases, name, line, None)
        return
    if node.module != "builtins":
        for alias in node.names:
            name = alias.asname or alias.name
            if name in aliases:
                _append_catcher_binding(aliases, name, line, None)
        return
    for alias in node.names:
        name = alias.asname or alias.name
        if alias.name in ASSERTION_ERROR_NAMES:
            _append_catcher_binding(aliases, name, line, True)
        elif alias.name in NON_ASSERTION_EXCEPTIONS:
            value = None if builtins_stores.invalidates(alias.name) else False
            _append_catcher_binding(aliases, name, line, value)


def _catcher_alias_value(
    node: ast.AST,
    aliases: _CatcherAliases,
    builtins_names: set[str],
    line: int,
) -> bool | None:
    """True or False when an expression names a class this guard can classify.

    A builtin non-catcher name is unknown instead when a mention of the
    `builtins` namespace may have rewritten it, so `ERR = ValueError` after
    `builtins.ValueError = AssertionError` or any other use of the namespace
    does not leave `suppress(ERR)` looking safe.
    """
    if isinstance(node, ast.Name):
        if aliases.bound(node.id):
            return aliases.resolve(node.id, line)
        if aliases.builtin_invalidated(node.id):
            return None
        if node.id in ASSERTION_ERROR_NAMES:
            return True
        if node.id in NON_ASSERTION_EXCEPTIONS:
            return False
        return None
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in builtins_names
    ):
        if aliases.builtin_invalidated(node.attr):
            return None
        if node.attr in ASSERTION_ERROR_NAMES:
            return True
        if node.attr in NON_ASSERTION_EXCEPTIONS:
            return False
    return None


def _record_catcher_assignment(
    node: ast.Assign | ast.AnnAssign,
    bindings: dict[str, list[tuple[int, bool | None]]],
    builtins_names: set[str],
    aliases: _CatcherAliases,
) -> None:
    """Record the alias value one assignment binds at its own line.

    Every name a target binds is recorded, including the names inside a tuple,
    list or starred target, so `ERR, = (AssertionError,)`,
    `[ERR] = (AssertionError,)` and `*ERR, = (AssertionError,)` rebind the
    name. A value that cannot be classified is recorded as unknown when the
    assignment rebinds a name, so an earlier classification does not survive.
    A single tuple or list target whose value is a literal tuple or list of the
    same length is classified element-wise, so a target element takes the value
    of the element it unpacks.
    """
    if isinstance(node, ast.Assign):
        targets: list[ast.AST] = list(node.targets)
        value_node: ast.AST = node.value
    elif isinstance(node.target, ast.Name) and node.value is not None:
        targets = [node.target]
        value_node = node.value
    else:
        return
    line = node.lineno or 0
    if (
        len(targets) == 1
        and isinstance(targets[0], (ast.Tuple, ast.List))
        and isinstance(value_node, (ast.Tuple, ast.List))
        and len(targets[0].elts) == len(value_node.elts)
    ):
        for element, element_value in zip(targets[0].elts, value_node.elts):
            value = _catcher_alias_value(
                element_value, aliases, builtins_names, line
            )
            for name in _all_target_names(element):
                _append_catcher_binding(bindings, name, line, value)
        return
    value = _catcher_alias_value(value_node, aliases, builtins_names, line)
    for target in targets:
        for name in _all_target_names(target):
            _append_catcher_binding(bindings, name, line, value)


def _local_catcher_names(function: ast.AST) -> set[str]:
    """Every name a local import or assignment binds, before values are read.

    A tuple, list or starred target is read too, so a local
    `ERR, = (AssertionError,)` hides a module binding for the whole function.
    """
    names: set[str] = set()
    for node in _own_scope_nodes(function):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(alias.asname or alias.name for alias in node.names)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                names.update(_all_target_names(target))
        elif isinstance(node, ast.AnnAssign):
            names.update(_all_target_names(node.target))
    return names


def _record_namedexpr_bindings(
    roots: list[ast.AST],
    bindings: dict[str, list[tuple[int, bool | None]]],
) -> None:
    """Record every walrus binding in this scope as unknown at its line.

    A walrus binds the enclosing scope even inside a comprehension. A nested
    def, class or lambda body binds its own scope, but its decorators, defaults,
    annotations, bases and keywords evaluate here, so a walrus in those parts is
    recorded too. The binding is unknown at its line so an earlier
    classification does not survive it, which is the fail-closed direction when
    the walrus value is a catcher.
    """
    stack = list(roots)
    while stack:
        node = stack.pop()
        if isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda),
        ):
            stack.extend(_nested_scope_expressions(node))
            continue
        if isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            _append_catcher_binding(
                bindings, node.target.id, node.lineno or 0, None
            )
        stack.extend(ast.iter_child_nodes(node))


_NAMESPACE_NAME_LITERALS = frozenset({"builtins", "__builtins__"})
_NAMESPACE_SPELLINGS = frozenset({"builtins", "__builtins__", "f_builtins"})
# `__self__` names the module that owns a bound builtin and `__module__` names
# the module a builtin was defined in, so both are read as a spelling in a
# string token and in a `match` class keyword attribute. As a plain attribute
# they are read only after a bare builtin name, because `.__module__` on an
# ordinary object is not a route to the builtins namespace.
_NAMESPACE_OWNER_ATTRIBUTES = frozenset({"__self__", "__module__"})
_NAMESPACE_ATTRIBUTE_SPELLINGS = _NAMESPACE_SPELLINGS
_NAMESPACE_STRING_TOKENS = _NAMESPACE_SPELLINGS | _NAMESPACE_OWNER_ATTRIBUTES
_NAMESPACE_IDENTIFIER_SPELLINGS = _NAMESPACE_SPELLINGS | _NAMESPACE_OWNER_ATTRIBUTES
# `from builtins import X` binds the namespace object only for these two names.
# Any other imported builtin, such as `ValueError`, `open` or `__import__`, is
# an ordinary value and its name is never a namespace name.
_NAMESPACE_IMPORT_NAMES = frozenset({"__dict__", "__builtins__"})
_STRING_TOKEN_SEPARATORS = re.compile(r"[^A-Za-z0-9_]+")


def _namespace_string_mention(value: str) -> bool:
    """True when a string constant names the builtins namespace by a token.

    The string is split on every character that is not an identifier
    character, and a token equal to `builtins`, `__builtins__`, `f_builtins`,
    `__self__` or `__module__` makes it a mention. That reads a qualified or
    separated target such as `"builtins.open"`, `"builtins.ValueError"`,
    `"builtins.__dict__"`, `"builtins:__dict__"`, `"contextlib.__builtins__"`,
    `"f_back.f_builtins"`, `"__self__"` and `"__module__"`, while a longer
    token such as `"builtins_like"` stays benign. The split runs on every
    string because the owner spellings carry no `builtins` substring to gate
    on; an identifier field such as a `match` class keyword attribute is read
    through the same split.
    """
    return any(
        token in _NAMESPACE_STRING_TOKENS
        for token in _STRING_TOKEN_SEPARATORS.split(value)
    )


class _BuiltinsStores:
    """The builtin names a builtins namespace mention may have rewritten.

    A mention is any occurrence of a namespace spelling, `builtins`,
    `__builtins__` or `f_builtins`, in an identifier field the AST can carry,
    any string constant whose identifier tokens include one of those spellings
    or an owner spelling, `__self__` or `__module__`, a `__self__` or
    `__module__` attribute whose base is a bare unshadowed builtin name, and
    any use of `sys.modules` other than a literal-key subscript. One
    mention is exempt: a direct, simple `Assign` or `AnnAssign` target shaped
    `<namespace>.<attr>`, `<namespace>.__dict__["<key>"]` or
    `<namespace>["<key>"]` with a literal attribute or key, and with no other
    spelling in that target, marks that one name, so
    `builtins.print = printing` invalidates only `print` and leaves an `open`
    control known. Every other mention marks the whole namespace unknown: a
    call, a read, an attribute or keyword name, a definition or parameter
    name, an alias, an augmented store, a delete, a rebind, an import route and
    any other occurrence of a spelling. The reader is module wide and order
    independent, so an unknown mark anywhere refuses every bare builtin
    control in the module.
    """

    def __init__(
        self,
        names: set[str] | frozenset[str] | None = None,
        whole_namespace: bool = False,
    ) -> None:
        self.names = frozenset(names) if names is not None else frozenset()
        self.whole_namespace = whole_namespace

    def invalidates(self, name: str) -> bool:
        """True when a namespace mention may have rewritten this builtin name."""
        return self.whole_namespace or name in self.names


def _builtins_namespace_mentions(tree: ast.AST) -> _BuiltinsStores:
    """The builtin names a builtins namespace mention may have rewritten.

    The reader does not resolve expressions. It collects the namespace names
    first: the literals `builtins` and `__builtins__`, an `import builtins as
    b` alias, and a `from builtins import __dict__ as x` alias. A
    `from builtins import ...` import of anything else binds an ordinary value,
    so `from builtins import ValueError as VE` leaves `VE` an ordinary name and
    `suppress(VE)` accepted, while `from builtins import __dict__ as d` still
    makes `d` a namespace name. A relative `from .builtins import ...` names a
    module of this package, so a relative import binds no namespace name. It
    also collects the `sys` names bound by `import sys` or `import sys as
    system`, and the `modules` names bound by `from sys import modules`, so a
    lookup through any of them can be read. Then it walks the module and keys
    on the spelling anywhere the AST can carry one: `Name.id`, `Attribute.attr`,
    both `alias.name` and `alias.asname`, `keyword.arg`, a function, async
    function or class name, a parameter name, an `except ... as` name, a `match`
    capture, star, rest or class keyword-attribute name, a `global`/`nonlocal`
    declaration, any other identifier field with a plain string `name`, and a
    string constant. The namespace spellings are `builtins`, `__builtins__` and
    `f_builtins`; the owner spellings `__self__` and `__module__` name the
    module that owns or defines a builtin, and a string constant is a mention
    when any of its identifier tokens is one of the five, so
    `"builtins.open"`, `"builtins.ValueError"`, `"builtins.__dict__"`,
    `"builtins:__dict__"`, `"contextlib.__builtins__"`, `"f_back.f_builtins"`,
    `"__self__"` and `"__module__"` all count while `"builtins_like"` does not.

    A `__self__` or `__module__` attribute is read narrowly: the base must be a
    bare `Name` the reader treats as the builtin of that name, meaning nothing
    in the module binds the spelling and `hasattr(builtins, name)` is true. So
    `print.__self__` and `print.__module__` are mentions, while
    `type(print).__module__`, `Holder.__module__` and any other
    `.__module__` on a non-builtin object stay accepted.

    A `sys.modules` use, or a use of a visible alias such as `from sys import
    modules`, is a mention unless it is a subscript with a literal string key.
    That covers every method route, `sys.modules.__getitem__(key)`,
    `sys.modules.setdefault(key)`, `sys.modules.pop(key)`, `sys.modules.items()`
    and the `.get(...)` call; a call that receives `sys.modules` as an argument,
    as `dict.get(sys.modules, key)` and `operator.getitem(sys.modules, key)`
    do; and a call on it with a non-literal key. The key may be a computed name
    such as `print.__module__`, which is exactly the argument
    `unittest.mock.patch` and `pytest.MonkeyPatch` receive, so
    `sys.modules[print.__module__].open = ...` marks the namespace without
    spelling any of the three namespace names. A literal key is left to the
    token rule, so `sys.modules["builtins"]` is already a mention and
    `sys.modules["json"]` is not.

    The rule keys on the spelling anywhere in the module, not on expression
    resolution, so a plain read or call still counts: `builtins.print("x")`, a
    bare `open_impl = builtins.open`, `contextlib.__builtins__`,
    `inspect.builtins`, `sys._getframe().f_builtins`,
    `globals()["__builtins__"]`, `globals().update(__builtins__=...)` and a
    `match` class keyword such as `case object(__builtins__=d)` each mark the
    namespace untrusted wholesale.

    The `import builtins` and `from builtins import ...` statements are not
    mentions themselves. With no mention, nothing is invalidated and every
    control stays accepted. The single exemption is a direct, simple `Assign`
    or `AnnAssign` target shaped `<namespace>.<attr>`,
    `<namespace>.__dict__["<key>"]` or `<namespace>["<key>"]` with a literal
    attribute or key and no other spelling in that target. Such a store
    invalidates exactly that one name, so `builtins.print = printing` leaves an
    `open` control known. That store is the pattern `tests/scale_vectors.py`
    uses. Every other mention marks the whole namespace unknown, and
    `invalidates` then answers true for every name.

    The walk covers every scope, so a mention inside an uncalled helper or
    after the control counts, and the rule is order independent on purpose:
    there is no dataflow pass, so a mention anywhere refuses every bare builtin
    control in that module.

    The fail-closed costs are named, not hidden. A module that merely reads or
    calls into the namespace, a harmless `builtins.print("x")` or
    `hasattr(builtins, name)`, is treated as untrusted wholesale. A local name,
    attribute, keyword or definition spelled like the namespace is read as one,
    and so is an ordinary module that happens to name a parameter `builtins`. A
    `__self__` or `__module__` attribute of a bare unshadowed builtin name is
    read as the module that owns or defines that builtin, so `print.__self__`
    and `print.__module__` mark the whole namespace, while the same attribute on
    an ordinary object, `type(print).__module__` or `Holder.__module__`, is
    accepted. Every `sys.modules` use other than a literal-key subscript is read
    as a possible namespace lookup: `sys.modules[name]`, `sys.modules.get(name)`,
    `sys.modules.items()`, `sys.modules.__getitem__(name)` and passing
    `sys.modules` to a helper all mark it. A string constant that carries a
    spelling as one of its identifier tokens is read as a mention, so a message
    such as `"builtins.open failed"` and the owner spellings `"__self__"` and
    `"__module__"` do as well. A mention anywhere refuses a control anywhere,
    and the result is order independent.

    The reflection boundary is explicit and is not a completeness claim. The
    reader reads spellings and the two shapes above, not values. An object-graph
    route that spells none of the names stays unread: a module attribute alias
    such as `enum.bltns` (a name this reader does not know refers to the
    builtins module) reached through `getattr`, a rewritten namespace returned
    by a helper, `exec`, a string computed at runtime that names the module
    (`"".join(["built", "ins"])`), a store made by a cross-module helper that
    received the namespace, and a namespace rebound through a star import all
    leave a bare builtin control accepted. The accepted rewrite is to avoid
    naming the namespace and to pass the namespace to no helper.
    """
    namespace_names: set[str] = set(_NAMESPACE_NAME_LITERALS)
    import_aliases: set[int] = set()
    sys_names: set[str] = set()
    modules_names: set[str] = set()
    # Every name any scope binds. An owner attribute is read only after a bare
    # name no scope binds, so a local `print = ...` keeps `print.__module__`
    # outside the builtin route.
    bound_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound_names.add(node.id)
        elif isinstance(node, ast.arg):
            bound_names.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound_names.add(node.name)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound_names.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            bound_names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bound_names.add(node.rest)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "builtins":
                    namespace_names.add(alias.asname or alias.name)
                    import_aliases.add(id(alias))
                elif alias.name == "sys":
                    sys_names.add(alias.asname or alias.name)
                bound_names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            if node.module == "builtins":
                # `from .builtins import ...` names a module of this package,
                # not the builtins module, so its level is not 0 and it binds
                # nothing. Only the namespace object imports name the
                # namespace; every other imported builtin is an ordinary value.
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    import_aliases.add(id(alias))
                    name = alias.asname or alias.name
                    if alias.name in _NAMESPACE_IMPORT_NAMES:
                        namespace_names.add(name)
                    elif alias.asname is None or alias.asname == alias.name:
                        # The name still carries the same builtin, so it does
                        # not shadow the spelling for the owner rule.
                        continue
                    else:
                        bound_names.add(name)
            elif node.module == "sys":
                for alias in node.names:
                    if alias.name == "modules":
                        modules_names.add(alias.asname or alias.name)
                    bound_names.add(alias.asname or alias.name)

    def is_sys_modules(expression: ast.AST) -> bool:
        """True when this expression is `sys.modules` or a bound alias of it."""
        if isinstance(expression, ast.Attribute) and expression.attr == "modules":
            return (
                isinstance(expression.value, ast.Name)
                and expression.value.id in sys_names
            )
        return isinstance(expression, ast.Name) and expression.id in modules_names

    # A literal-key subscript is the only accepted `sys.modules` use. Every
    # other node that spells the mapping is a mention, so a method call,
    # `.get(...)`, an attribute access and a mapping passed to a helper are all
    # read without naming any method.
    accepted_modules_subscripts: set[int] = set()
    parent_of: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent_of[id(child)] = node
        if (
            isinstance(node, ast.Subscript)
            and is_sys_modules(node.value)
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            accepted_modules_subscripts.add(id(node))

    def is_sys_modules_use(expression: ast.AST) -> bool:
        """True when `expression` uses `sys.modules` beyond a literal-key read."""
        if not is_sys_modules(expression):
            return False
        holder = parent_of.get(id(expression))
        return not (
            isinstance(holder, ast.Subscript)
            and holder.value is expression
            and id(holder) in accepted_modules_subscripts
        )

    def is_builtin_base(expression: ast.AST) -> bool:
        """True when a bare name still names the builtin it is spelled after."""
        return (
            isinstance(expression, ast.Name)
            and expression.id not in bound_names
            and hasattr(builtins, expression.id)
        )

    def literal_name(target: ast.AST) -> str | None:
        """The one literal builtin name an exempt store target rewrites."""
        if isinstance(target, ast.Attribute):
            root = target.value
            if isinstance(root, ast.Name) and root.id in namespace_names:
                return target.attr
            return None
        if not isinstance(target, ast.Subscript):
            return None
        key = target.slice
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
            return None
        root = target.value
        if isinstance(root, ast.Name) and root.id in namespace_names:
            return key.value
        if (
            isinstance(root, ast.Attribute)
            and root.attr == "__dict__"
            and isinstance(root.value, ast.Name)
            and root.value.id in namespace_names
        ):
            return key.value
        return None

    exempt: set[int] = set(import_aliases)
    names: set[str] = set()
    # A bound alias such as `b` in `import builtins as b` is a mention by its
    # binding, so the names that count for a name, parameter, handler, capture
    # or declaration position are the namespace names plus the bare spellings.
    mention_names = namespace_names | _NAMESPACE_SPELLINGS
    identifier_names = mention_names | _NAMESPACE_OWNER_ATTRIBUTES
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            name = literal_name(target)
            if name is None:
                continue
            if name in _NAMESPACE_SPELLINGS:
                # The literal attribute or key is itself a spelling, so this
                # target is not the plain exemption: it is a mention and marks
                # the whole namespace unknown.
                continue
            names.add(name)
            exempt.update(id(child) for child in ast.walk(target))

    def is_mention(node: ast.AST) -> bool:
        """True when this node is a mention of the builtins namespace."""
        if id(node) in exempt:
            return False
        if is_sys_modules_use(node):
            return True
        if isinstance(node, ast.Name):
            return node.id in mention_names
        if isinstance(node, ast.Constant):
            return isinstance(node.value, str) and _namespace_string_mention(
                node.value
            )
        if isinstance(node, ast.Attribute):
            if node.attr in _NAMESPACE_ATTRIBUTE_SPELLINGS:
                return True
            return node.attr in _NAMESPACE_OWNER_ATTRIBUTES and is_builtin_base(
                node.value
            )
        if isinstance(node, ast.alias):
            return node.name in _NAMESPACE_SPELLINGS or (
                node.asname is not None and node.asname in _NAMESPACE_SPELLINGS
            )
        if isinstance(node, ast.keyword):
            return (
                node.arg is not None
                and node.arg in _NAMESPACE_IDENTIFIER_SPELLINGS
            )
        if isinstance(node, ast.arg):
            return node.arg in identifier_names
        if isinstance(node, ast.ExceptHandler):
            return node.name in identifier_names
        if isinstance(node, (ast.MatchAs, ast.MatchStar)):
            return node.name in identifier_names
        if isinstance(node, ast.MatchMapping):
            return node.rest in identifier_names
        if isinstance(node, ast.MatchClass):
            return any(_namespace_string_mention(name) for name in node.kwd_attrs)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return node.name in _NAMESPACE_IDENTIFIER_SPELLINGS
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            return any(name in identifier_names for name in node.names)
        # Any other identifier field the AST exposes as a plain string name,
        # such as a `TypeVar`, `ParamSpec` or `TypeVarTuple` name.
        name = getattr(node, "name", None)
        return isinstance(name, str) and name in _NAMESPACE_IDENTIFIER_SPELLINGS

    whole_namespace = any(is_mention(node) for node in ast.walk(tree))
    return _BuiltinsStores(names, whole_namespace)


def _catcher_aliases(
    tree: ast.AST,
    function: ast.FunctionDef | ast.AsyncFunctionDef | None = None,
) -> _CatcherAliases:
    """Names bound to an exception class a context argument may catch.

    A context argument is a value, not a handler type, so an unknown name stays
    a non-catcher. An alias bound to `AssertionError`, `Exception` or
    `BaseException` is a catcher, whether it is a module or function
    assignment, a `builtins.` spelling such as `ERR = builtins.AssertionError`,
    or a `from builtins import AssertionError as ERR` import. An alias bound to
    a known non-catcher such as `ValueError` stays a non-catcher. Each binding
    records its line, and a use resolves the binding in effect at the
    `suppress` or `raises` call, so a rebind after the use does not change the
    classification. A function-local binding hides the module's binding for the
    whole function, so a use before the first local binding is unknown. An
    assignment whose value cannot be classified is recorded as unknown when it
    rebinds a name, so the earlier classification does not survive. Every name
    a tuple, list or starred target binds is recorded, and a single tuple or
    list target whose value is a literal tuple or list of the same length is
    classified element-wise. An assignment or target binding inside a
    conditional, loop, `with`, `try`, `except ... as` or match capture is
    recorded as unknown at its line, because the branch may not run. A
    conditional import is recorded that way too, so
    `if FLAG: from builtins import AssertionError as ERR` hides an earlier
    `ERR` binding. A walrus binding in this scope is recorded as unknown too,
    including inside a comprehension. A non-builtins import that rebinds a name
    already carrying a classification is unknown too.

    The suppressor events are built from the binding state at each line, not
    from spelling: a bare-name right-hand side resolves through the last
    binding before it, an attribute right-hand side needs its base to resolve
    to `contextlib` or `pytest` at that line, and a conditional needs both
    branches known. A guarded suppressor binding is recorded as unknown before
    a later alias is read, and a star import records every name bound so far
    as unknown. A foreign `from helpers import suppress` is unknown because its
    module is not a suppressor module. A star import does not invalidate a
    later explicit binding.

    The builtins namespace is read by mention, not by expression resolution.
    A mention is any occurrence of a namespace spelling (`builtins`,
    `__builtins__` or `f_builtins`) in an identifier field, a string constant
    whose identifier tokens include one of those spellings or an owner spelling
    (`__self__` or `__module__`), a `__self__` or `__module__` attribute whose
    base is a bare unshadowed builtin name, or any `sys.modules` use other than
    a literal-key subscript. So a name, an attribute, a keyword, a definition or
    parameter name, an `import builtins as b` alias, a `from builtins import
    __dict__ as d` alias, `globals()["__builtins__"]`,
    `sys._getframe().f_builtins`, `"builtins.open"`, `"__self__"`,
    `"__module__"`, `print.__self__`, `print.__module__`,
    `getattr(x, "__self__")`, `sys.modules.get(print.__module__)` and
    `dict.get(sys.modules, name)` all count. A `from builtins import ValueError
    as VE` alias does not: only the namespace object import names the
    namespace, so `suppress(VE)` stays accepted. The single exemption is a
    direct `Assign` or `AnnAssign` target shaped `<namespace>.<attr>`,
    `<namespace>.__dict__["<key>"]` or `<namespace>["<key>"]` with a literal
    attribute or key and no other spelling in that target, which marks that one
    name unknown, so
    `builtins.print = printing` leaves an `open` control accepted while
    `builtins.open = contextlib.suppress` refuses it. Every other mention marks
    the whole namespace unknown, so a bare builtin name stops being trusted
    everywhere this guard trusts one: as a bare call target used as a control
    (`with open(...)`), as a `suppress` or `raises` argument
    (`suppress(ValueError)`), as a handled exception name (`except
    ValueError:`) and as the value of a catcher alias (`ERR = ValueError`).
    The walk covers every scope and is order independent, so a mention anywhere
    refuses a control anywhere in that module.

    The reflection boundary is explicit, not a completeness claim: `exec`, a
    computed string that names the module (`"".join(["built", "ins"])`), a
    module attribute alias that spells none of the names (`enum.bltns`), a
    store made by a call this scan cannot follow (a helper in another module),
    and a namespace rebound through a star import all stay unread. A local name
    that merely shares the spelling `builtins` is read as the namespace, a
    plain read or call such as `builtins.print("x")` marks the whole namespace,
    and a `print.__self__` or `print.__module__` attribute and any `sys.modules`
    use beyond a literal-key subscript do too, which can each cause a false
    refusal. The accepted rewrite is to avoid naming the namespace.

    The fail-closed costs and accepted residuals are named one per shape. A
    context factory called through an attribute, `with
    mock.patch.object(target, "field"):`, is read as a possible suppressor and
    refused even around a real rows pin; recognizing the patch factories is not
    attempted, so the shape costs a rewrite. The accepted form is the patch
    around the call with the rows assert outside; a patch used as a test
    decorator is refused because the decorator cannot be read statically. A
    call whose target is unresolved,
    `with manager(target):`, is refused for the same reason, because the
    argument does not prove a non-catching exit, and opening the manager
    outside the rows assert is the rewrite. A one-line alias from an attribute,
    `ERR = other.ERR`, is unknown, so `suppress(ERR)` is refused because the
    value may be a catcher; a direct class name is the accepted form. A
    branch-local rebind, `if FLAG: ERR = AssertionError`, is recorded unknown,
    so `suppress(ERR)` is refused even when the branch cannot run; an
    unconditional binding is the accepted form. A non-builtins import,
    `from errs import ERR`, leaves the name unresolved, so `suppress(ERR)` is
    refused even when the imported value is a non-catcher; a builtins import or
    a direct class name is the accepted form. A conditional import,
    `if FLAG: from builtins import AssertionError as ERR`, is recorded unknown,
    so the same refusal applies with no earlier binding. A helper call that
    receives the scenario, `head = build_decoy(scenario)`, is accepted
    provenance, which trusts a helper that forwards the scenario and also a
    helper that receives it and returns a decoy, the accepted residual. A call
    with no scenario argument, `other = build_decoy()`, cannot own the rows
    pin, so the calls tie may select that decoy while the rows gate refuses it.

    A function-local `quiet = suppress`, where `suppress` is a module-imported
    bare name, is refused because a function-local alias right-hand side is
    resolved only against function-local bindings. A module-level
    `quiet = suppress` stays accepted. The accepted local forms are the module
    attribute `contextlib.suppress` and a module alias such as
    `c = contextlib` used directly.
    """
    statements = tree.body if isinstance(tree, ast.Module) else []
    module_scope_nodes = _own_scope_nodes(tree) if statements else []
    builtins_stores = _builtins_namespace_mentions(tree)
    module_suppressors = _suppressor_alias_names(
        _suppressor_alias_nodes([tree])
    )
    module_unknown = _unknown_suppressor_names([tree])
    module_shadowed, star_line = (
        _module_scope_names(tree)
        if isinstance(tree, ast.Module)
        else (frozenset(), None)
    )
    star_import = star_line is not None
    module_bindings: dict[str, list[tuple[int, bool | None]]] = {}
    builtins_names: set[str] = {"builtins"}

    def literal_module_known(name: str, line: int) -> bool:
        if star_line is not None and star_line < line:
            return False
        return name in SUPPRESSOR_MODULES

    module_module_events = _suppressor_module_binding_events(
        [tree], statements, literal_module_known
    )
    module_suppressor_events = _suppressor_binding_events(
        [tree],
        statements,
        lambda name, line: _module_name_is_known(
            name, line, module_module_events, star_line, False
        ),
    )
    module_scope = _CatcherAliases(
        module_bindings,
        module_suppressors=module_suppressors,
        module_unknown=module_unknown,
        module_shadowed=module_shadowed,
        star_import=star_import,
        star_line=star_line,
        module_suppressor_events=module_suppressor_events,
        module_module_events=module_module_events,
        builtins_stores=builtins_stores,
    )
    for statement in sorted(
        statements, key=lambda node: (node.lineno, node.col_offset)
    ):
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            _record_catcher_import(
                statement,
                module_bindings,
                builtins_names,
                statement.lineno or 0,
                builtins_stores,
            )
        elif isinstance(statement, (ast.Assign, ast.AnnAssign)):
            _record_catcher_assignment(
                statement, module_bindings, builtins_names, module_scope
            )
    _record_namedexpr_bindings([tree], module_bindings)
    _record_guarded_bindings(statements, module_bindings)
    _sort_bindings(module_bindings)
    if function is None:
        return module_scope
    local_bindings: dict[str, list[tuple[int, bool | None]]] = {}
    local_builtins = set(builtins_names)
    local_names = _local_catcher_names(function)
    local_nodes = sorted(
        (
            node
            for node in _own_scope_nodes(function)
            if isinstance(
                node,
                (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign, ast.NamedExpr),
            )
        ),
        key=lambda node: (node.lineno, node.col_offset),
    )
    local_suppressors = _suppressor_alias_names(
        _suppressor_alias_nodes(function.body)
    )
    local_unknown = _unknown_suppressor_names(function.body)
    local_shadowed = _own_bound_names(function)

    def local_external_module(name: str, line: int) -> bool:
        if name in local_names or name in local_shadowed:
            return False
        return _module_name_is_known(
            name, line, module_module_events, star_line, True
        )

    local_module_events = _suppressor_module_binding_events(
        function.body,
        function.body,
        local_external_module,
    )

    def local_module_known(name: str, line: int) -> bool:
        current = _alias_at(local_module_events.get(name, []), line)
        if current is not None:
            return current
        if name in local_names or name in local_shadowed:
            return False
        return _module_name_is_known(
            name, line, module_module_events, star_line, True
        )

    local_suppressor_events = _suppressor_binding_events(
        function.body, function.body, local_module_known
    )
    local_scope = _CatcherAliases(
        module_bindings,
        local_bindings,
        local_names,
        module_suppressors,
        local_suppressors,
        module_unknown,
        local_unknown,
        module_shadowed,
        local_shadowed,
        star_import,
        star_line=star_line,
        module_suppressor_events=module_suppressor_events,
        module_module_events=module_module_events,
        local_suppressor_events=local_suppressor_events,
        local_module_events=local_module_events,
        builtins_stores=builtins_stores,
    )
    for node in local_nodes:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            _record_catcher_import(
                node,
                local_bindings,
                local_builtins,
                node.lineno or 0,
                builtins_stores,
            )
        else:
            _record_catcher_assignment(
                node, local_bindings, local_builtins, local_scope
            )
    _record_namedexpr_bindings(function.body, local_bindings)
    _record_guarded_bindings(function.body, local_bindings)
    _sort_bindings(local_bindings)
    return local_scope


def _suppressor_call(
    node: ast.Call, aliases: _CatcherAliases | None = None
) -> bool:
    """True when the call target is a suppress or raises call, direct or renamed.

    A bare name this guard cannot resolve is a possible exception alias only in
    a call that is meant to suppress or expect an exception. A `from contextlib
    import suppress as quiet` or `from pytest import raises as expect` import,
    and an assignment such as `quiet = contextlib.suppress`, bind an alias whose
    call is the same suppressor. That keeps `open(__file__)` and
    `mock.patch("f")` as controls while failing closed for `quiet(ERR)` when
    `ERR` is bound elsewhere.
    """
    if aliases is not None:
        return aliases.suppresses(node.func)
    if isinstance(node.func, ast.Attribute):
        return node.func.attr in {"suppress", "raises"}
    return isinstance(node.func, ast.Name) and node.func.id in {"suppress", "raises"}


def _known_suppressor_call(
    node: ast.AST, aliases: _CatcherAliases | None = None
) -> bool:
    """True when the call target is a known `suppress` or `raises` call target.

    A bare name is known only when it is bound to a suppressor by an import or
    assignment in effect at the call, and an assignment right-hand side is
    resolved through the binding state at its line rather than by spelling, so
    a parameter, a def, a rebound factory, an alias of `holder.suppress`, a
    guarded import and a name reached only through a star import are not known.
    An attribute is known only when its base resolves to `contextlib` or
    `pytest`, or to an alias of one of them, and its name is `suppress` or
    `raises`. Another base, such as `holder.suppress`, is not known: the
    spelling alone does not prove the call cannot swallow. A runtime rebind of
    the module name through `global` in a called helper, a `globals()` item
    store or a `setattr` on the module is not read, so the static import
    binding remains in effect here; avoiding the rebind of the module name or
    binding a statically bound module alias such as `c = contextlib` is the
    accepted rewrite. Unknown targets fail closed.
    """
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    line = node.lineno or 0
    if isinstance(func, ast.Attribute):
        if func.attr not in SUPPRESSOR_ATTRIBUTES:
            return False
        if not isinstance(func.value, ast.Name):
            return False
        if aliases is None:
            return func.value.id in SUPPRESSOR_MODULES
        return aliases.known_suppressor_module(func.value.id, line)
    if isinstance(func, ast.Name):
        if aliases is None:
            return False
        return aliases.known_suppressor(func.id, line)
    return False


def _context_catches_assertion_error(
    node: ast.AST | None,
    aliases: _CatcherAliases | None = None,
    unknown_is_catcher: bool = False,
    use_line: int | None = None,
) -> bool:
    """True when a context-manager argument may be a catching exception type.

    A context argument is a value, not a handler type, so an unknown name is not
    assumed to be an exception outside a `suppress` or `raises` call:
    `open(path)` and `mock.patch("f")` must not look like suppressors. `AssertionError`, `Exception` and `BaseException` (and
    their `builtins.` spellings) do. A name bound to one of those classes by a
    module or function alias, including a `from builtins import ... as ...`
    import, is a catcher too, while an alias of `ValueError` stays a
    non-catcher unless a mention of the `builtins` namespace may have
    rewritten that name, which makes it unknown and so a catcher. An alias is
    resolved at the `suppress` or `raises` call's line,
    so a rebind after the call does not change the answer; a rebind to an
    unclassifiable value is unknown. An unresolved name passed to a `suppress`
    or `raises` call is also assumed to catch it, because it may be an alias
    bound outside this guard's view. A starred argument such as
    `suppress(*ERRORS)` is assumed to catch it because the sequence's elements
    cannot be read statically. A subscript such as `suppress(ERRORS[0])`, a
    call, a conditional and every other computed expression are assumed to
    catch it too: the value may be a catching class. A literal value cannot be
    one, so a string or number argument stays a non-catcher and
    `mock.patch("f")` remains a control. An attribute is classified by its name
    alone, the same rule the handler classifier uses: an attribute whose name
    is not a known non-catcher is a possible catcher, so `errors.ASSERTION`
    catches and `errors.ValueError` does not. Each fail-closed choice costs
    only a false rejection when the computed value is a non-catcher.
    """
    if node is None:
        return True
    if isinstance(node, ast.Tuple):
        return any(
            _context_catches_assertion_error(
                element, aliases, unknown_is_catcher, use_line
            )
            for element in node.elts
        )
    if isinstance(node, ast.Starred):
        return True
    if isinstance(node, ast.Name):
        if aliases is not None and aliases.bound(node.id):
            line = node.lineno if use_line is None else use_line
            value = aliases.resolve(node.id, line)
            if value is not None:
                return value
            return unknown_is_catcher
        if aliases is not None and aliases.builtin_invalidated(node.id):
            return True
        if node.id in ASSERTION_ERROR_NAMES:
            return True
        if node.id in NON_ASSERTION_EXCEPTIONS:
            return False
        return unknown_is_catcher
    if isinstance(node, ast.Attribute):
        if aliases is not None and aliases.builtin_invalidated(node.attr):
            return True
        return node.attr not in NON_ASSERTION_EXCEPTIONS
    if isinstance(node, (ast.Constant, ast.JoinedStr)):
        return False
    return True


def _suppresses_assertion_error(
    node: ast.AST, aliases: _CatcherAliases | None = None
) -> bool:
    """True for a context call whose argument can swallow an assert failure.

    This reads `contextlib.suppress`, a renamed suppress import and
    `pytest.raises` alike, including the `expected_exception=` keyword. Any
    context manager given `AssertionError`, `Exception` or `BaseException`
    catches the failure; a non-catcher such as `ValueError`, a string or an
    object does not. A module or function alias of a catcher is read at the
    call's line through `_context_catches_assertion_error`, so a rebind after
    the call does not change the answer, and an unresolved or unknown alias of
    a suppress or raises call fails closed.
    """
    if not isinstance(node, ast.Call):
        return False
    values = list(node.args) + [keyword.value for keyword in node.keywords]
    unknown_is_catcher = _suppressor_call(node, aliases)
    use_line = node.lineno or 0
    return any(
        _context_catches_assertion_error(
            value, aliases, unknown_is_catcher, use_line
        )
        for value in values
    )


def _sync_context_may_swallow(
    node: ast.AST, aliases: _CatcherAliases | None = None
) -> bool:
    """True for a sync `with` item whose manager may swallow an assert failure.

    A sync context is safe only in two cases: a call to an unshadowed builtin
    `open`, or a known `suppress` or `raises` call whose arguments are known
    non-catchers. A mention of the `builtins` namespace that may have rewritten
    the call target, or that marks the whole namespace unknown, leaves `open`
    no longer a known control, so the context is refused. The single exempt
    store, `builtins.print = ...`, leaves `with open(path):` accepted. A known
    call is a bare name bound to one of those suppressors
    in effect at the call, or `contextlib`/`pytest` (or a tracked import alias)
    with the attribute spelled `suppress` or `raises`. Another base such as
    `holder.suppress`, a rebound bare name, an alias of either, a name reached
    only through a foreign import, a guarded import or a star import fail
    closed, because the spelling does not prove the exit cannot swallow.

    Every other item is a possible catcher: a bare name, a zero-argument call,
    an attribute, a subscript, a conditional, a call to a possible suppressor
    whose argument does not decide the exit behavior, and any other
    expression. That refuses a benign `with tempfile.TemporaryDirectory():`,
    `with warnings.catch_warnings():`, `with nullcontext():`, `with obj.lock:`
    and `with mock.patch("f"):` around a real rows assert; the accepted rewrite
    is to open the manager outside the rows assert.
    """
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name) and func.id == "open":
            return aliases is None or aliases.suppresses(func)
        if not node.args and not node.keywords:
            return True
        if _known_suppressor_call(node, aliases):
            return _suppresses_assertion_error(node, aliases)
    return True


def _invalidated_builtin_context(
    node: ast.AST, aliases: _CatcherAliases | None
) -> bool:
    """True when a `with` item is a bare, unshadowed builtin `open` call.

    `open(...)` is a control only while `open` is the known builtin, so a
    mention of the `builtins` namespace that may have rewritten it leaves the
    context unproven: the runtime manager may not be the builtin at all. The
    refusal for that case states that the context cannot be proven not to
    catch, not that it catches. Only `open` earns that sentence. A local `def
    open`, an imported name and any other call target keeps the ordinary
    classification, because a manager spelled `open` is not the builtin, and a
    non-`open` call such as `int(1)` is not a builtin manager at all. A call
    target that resolves to a known suppressor is exempt too: `from contextlib
    import suppress as open` binds `open` to a suppressor by name, so the
    context catches exactly as a `suppress` call does and the catching sentence
    is the exact one. A star import can rebind `open`, so it is not unshadowed
    either.
    """
    if aliases is None or not isinstance(node, ast.Call):
        return False
    if _known_suppressor_call(node, aliases):
        return False
    func = node.func
    return (
        isinstance(func, ast.Name)
        and func.id == "open"
        and aliases.builtin_invalidated(func.id)
        and not aliases.shadowed(func.id)
    )


def _swallowed_asserts(
    function: ast.AST,
    aliases: _CatcherAliases | None = None,
    unproven: set[int] | None = None,
) -> set[int]:
    """The ids of asserts whose failure a handler or `suppress` context catches.

    An assert in a `try` body with a handler that can catch `AssertionError`
    never fails the test, and neither does one inside a context manager given a
    catching type, including an alias of one. Neither is a pin. The `else` and
    `finally` blocks of a `try` are not covered, because their exceptions do
    not reach the handlers. A `TryStar` (`except*`) handler is a catcher too: a
    bare assert raises a plain `AssertionError`, and `except* AssertionError`
    catches it. An `async with` is a catcher whatever its context manager,
    because `__aexit__` can return true and this reader does not resolve the
    exit; that refuses a benign async context around a real pin, which is a
    named limit.

    A sync `with` is safe only in two cases: a call to an unshadowed builtin
    `open`, or a known `suppress` or `raises` call whose arguments are known
    non-catchers. A builtin name a namespace mention may have rewritten is no
    longer a known control, so `open` stops being one and the context is
    refused. The per-name rule holds only for the single exempt store, so
    `builtins.print = ...` leaves an `open` control accepted while every other
    mention marks the whole namespace. A bare name counts only when it is
    bound to a suppressor in effect at the call, and an attribute only when
    its base resolves to `contextlib` or `pytest` (or a tracked import alias);
    `holder.suppress`, a rebound bare `suppress` and an alias of either are
    refused. A star import after the last binding, a guarded import and a
    foreign import are unknown too. Every other item is a possible
    catcher: a bare name, a zero-argument call, an attribute, a subscript, a
    conditional, a call to a possible suppressor whose argument does not decide
    the exit behavior, and any other expression. That refuses a benign
    `with tempfile.TemporaryDirectory():`, `with warnings.catch_warnings():`,
    `with nullcontext():`, `with obj.lock:` and `with mock.patch("f"):` around
    a real rows assert; the accepted rewrite is to open the manager outside the
    rows assert. `with contextlib.suppress(ValueError):` and
    `with open(path):` stay pins.

    A handled exception name and a suppress or raises argument are read the
    same way: a mention that may have rewritten the builtin name makes it
    unknown, so `builtins.ValueError = AssertionError` refuses
    `suppress(ValueError)` and `except ValueError:`, while the single exempt
    store of another name leaves them accepted. When `unproven` is given, it
    receives the asserts refused only because a mention may have rewritten an
    unshadowed bare builtin `open` call, which is the case a caller reports as
    unproven rather than as catching. A context spelled `open` around a local
    binding, and every non-`open` context, keeps the ordinary classification.
    A known suppressor call is a definite
    catcher even when its spelling is a builtin name a mention may have
    rewritten, so `from contextlib import suppress as open` still catches. An
    assert a definite catcher also swallows is removed from `unproven`, because
    the catching sentence is the stronger and exact one; the caller then
    decides per assert, so one owner can report both facts.

    A runtime rebind of the module name through `global` in a called helper, a
    `globals()` item store or a `setattr` on the module is not read, so the
    static import binding remains in effect for this guard and the `with` stays
    a pin; avoiding the rebind of the module name or binding a statically bound
    module alias such as `c = contextlib` is the accepted rewrite.
    """
    swallowed: set[int] = set()
    definite: set[int] = set()
    stores = aliases.builtins_stores if aliases is not None else None
    try_types: tuple[type[ast.AST], ...] = (ast.Try,)
    if hasattr(ast, "TryStar"):
        try_types = (ast.Try, ast.TryStar)
    for node in ast.walk(function):
        if isinstance(node, try_types):
            if not any(
                _catches_assertion_error(handler.type, stores)
                for handler in node.handlers
            ):
                continue
            handler_asserts = {
                id(inner)
                for statement in node.body
                for inner in ast.walk(statement)
                if isinstance(inner, ast.Assert)
            }
            definite.update(handler_asserts)
            swallowed.update(handler_asserts)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            unproven_context = False
            if isinstance(node, ast.With):
                items = list(node.items)
                may_swallow = [
                    _sync_context_may_swallow(item.context_expr, aliases)
                    for item in items
                ]
                if not any(may_swallow):
                    continue
                unproven_context = all(
                    _invalidated_builtin_context(item.context_expr, aliases)
                    for item, swallows in zip(items, may_swallow)
                    if swallows
                )
            inner_asserts = {
                id(inner)
                for statement in node.body
                for inner in ast.walk(statement)
                if isinstance(inner, ast.Assert)
            }
            if unproven_context:
                if unproven is not None:
                    unproven.update(inner_asserts)
            else:
                definite.update(inner_asserts)
            swallowed.update(inner_asserts)
    if unproven is not None:
        # A definite catcher elsewhere in the module wins: when a try handler
        # or a known suppressor also swallows the assert, the report says the
        # context catches, which is the stronger and exact claim. The unproven
        # sentence is kept only for an assert refused solely because the module
        # mentions the builtins namespace, so the builtin manager cannot be
        # shown to be the builtin.
        unproven.difference_update(definite)
    return swallowed


def _direct_scenarios_table(cases: ast.AST | None) -> bool:
    """True when `cases` is `SCENARIOS`, `list(SCENARIOS)` or `tuple(SCENARIOS)`.

    `list` and `tuple` return the same rows as the table, so both bind the
    owner. Another call, such as `enumerate(SCENARIOS)`, does not.
    """
    if isinstance(cases, ast.Name) and cases.id == "SCENARIOS":
        return True
    return (
        isinstance(cases, ast.Call)
        and isinstance(cases.func, ast.Name)
        and cases.func.id in ("list", "tuple")
        and len(cases.args) == 1
        and not cases.keywords
        and isinstance(cases.args[0], ast.Name)
        and cases.args[0].id == "SCENARIOS"
    )


def _decorator_over_scenarios(decorator: ast.Call) -> bool:
    """True when this parametrize decorator's table is `SCENARIOS`."""
    return _direct_scenarios_table(_direct_parametrize_cases(decorator))


def _scenario_argument_names(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> frozenset[str]:
    """The parameters bound to the `SCENARIOS` table, when that is the table.

    A string or list argnames table is split into its names, so a renamed
    parameter and a multi-name table are both read. A function whose table is
    not `SCENARIOS` returns nothing, and then no presence guard is accepted.
    """
    if not _parametrized_over_scenarios(function):
        return frozenset()
    names: set[str] = set()
    for decorator in _parametrize_calls(function):
        if not _decorator_over_scenarios(decorator):
            continue
        argnames = decorator.args[0] if decorator.args else None
        if argnames is None:
            argnames = next(
                (
                    keyword.value
                    for keyword in decorator.keywords
                    if keyword.arg == "argnames"
                ),
                None,
            )
        if isinstance(argnames, ast.Constant) and isinstance(argnames.value, str):
            entries = [argnames.value]
        elif isinstance(argnames, (ast.List, ast.Tuple)):
            entries = [
                element.value
                for element in argnames.elts
                if isinstance(element, ast.Constant) and isinstance(element.value, str)
            ]
        else:
            entries = []
        for entry in entries:
            names.update(part.strip() for part in entry.split(",") if part.strip())
    return frozenset(names)


def _scenario_rebound_before(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    name: str,
    line: int,
) -> bool:
    """True when the owner's own scope rebinds a `SCENARIOS` parameter first.

    pytest binds the parameter once per row. An assignment in the owner's body
    replaces that row, so a later guard or calls tie reads the replacement and
    no longer pins the control row. A store in a nested def, class, lambda or
    comprehension is a different scope and is skipped. A store in a dead branch
    still fails closed because reading every branch costs only a false
    rejection. `del`, an `except ... as` name and a `match` capture also remove
    or replace the parameter, so each is read too.
    """
    for node in _own_scope_nodes(function):
        if getattr(node, "lineno", line) > line:
            continue
        if (
            isinstance(node, ast.Name)
            and node.id == name
            and isinstance(node.ctx, (ast.Store, ast.Del))
        ):
            return True
        if (
            isinstance(node, ast.NamedExpr)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
        ):
            return True
        if isinstance(node, ast.ExceptHandler) and node.name == name:
            return True
        if (
            isinstance(node, (ast.MatchAs, ast.MatchStar))
            and node.name == name
        ):
            return True
    return False


def _nested_scope_expressions(node: ast.AST) -> list[ast.AST]:
    """The expressions a nested def, class or lambda evaluates in this scope.

    Decorators, argument defaults, annotations and a return annotation, a
    class's bases and keywords, and a lambda's defaults all run where the scope
    is defined, not in its body.
    """
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        annotations = [
            argument.annotation
            for argument in (
                *node.args.posonlyargs,
                *node.args.args,
                *node.args.kwonlyargs,
                node.args.vararg,
                node.args.kwarg,
            )
            if argument is not None and argument.annotation is not None
        ]
        return [
            *node.decorator_list,
            *node.args.defaults,
            *(default for default in node.args.kw_defaults if default is not None),
            *annotations,
            *([node.returns] if node.returns is not None else []),
        ]
    if isinstance(node, ast.ClassDef):
        return [
            *node.decorator_list,
            *node.bases,
            *(keyword.value for keyword in node.keywords),
        ]
    if isinstance(node, ast.Lambda):
        return [
            *node.args.defaults,
            *(default for default in node.args.kw_defaults if default is not None),
        ]
    return []


def _own_scope_bindings(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[tuple[str, int, int]]:
    """Every name this function's own scope binds, with its position.

    A nested def or class binds its name here and its body is another scope, so
    the name is recorded and the body is not entered. The parts a nested def,
    class or lambda evaluates in this scope are visited: decorators, defaults,
    annotations, a class's bases and keywords. A comprehension target is local,
    but a walrus inside a comprehension binds here, so the comprehension is
    walked for named expressions only. An import binds its alias or the first
    component of the imported name. Stores, deletes, `except ... as`, match
    captures and a match mapping rest are read too.
    """
    found: list[tuple[str, int, int]] = []

    def visit(node: ast.AST, in_comprehension: bool) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.append((node.name, node.lineno, node.col_offset))
            for expression in _nested_scope_expressions(node):
                visit(expression, False)
            return
        if isinstance(node, ast.Lambda):
            for expression in _nested_scope_expressions(node):
                visit(expression, False)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            for child in ast.iter_child_nodes(node):
                visit(child, True)
            return
        if (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, (ast.Store, ast.Del))
            and not in_comprehension
        ):
            found.append((node.id, node.lineno, node.col_offset))
        elif (
            isinstance(node, ast.NamedExpr)
            and isinstance(node.target, ast.Name)
        ):
            found.append(
                (node.target.id, node.target.lineno, node.target.col_offset)
            )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                found.append((bound, node.lineno, node.col_offset))
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                found.append(
                    (alias.asname or alias.name, node.lineno, node.col_offset)
                )
        elif isinstance(node, ast.ExceptHandler) and node.name:
            found.append((node.name, node.lineno, node.col_offset))
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            found.append((node.name, node.lineno, node.col_offset))
        elif isinstance(node, ast.MatchMapping) and node.rest:
            found.append((node.rest, node.lineno, node.col_offset))
        for child in ast.iter_child_nodes(node):
            visit(child, in_comprehension)

    for statement in function.body:
        visit(statement, False)
    return found


def _parameter_names(function: ast.AST) -> frozenset[str]:
    """Every parameter name the test function binds, in any argument form."""
    arguments = function.args
    names = {
        argument.arg
        for argument in (
            *arguments.posonlyargs,
            *arguments.args,
            *arguments.kwonlyargs,
        )
    }
    if arguments.vararg is not None:
        names.add(arguments.vararg.arg)
    if arguments.kwarg is not None:
        names.add(arguments.kwarg.arg)
    return frozenset(names)


def _own_binding_values(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> dict[tuple[str, int, int], ast.AST | None]:
    """The value node each plain store target binds, keyed by its position.

    Only an assignment or walrus target carries a readable value. A tuple, list
    or starred target names each element, so an unpack such as
    `head, _dir = head_for(scenario)` maps `head` to the whole call. Any other
    binding form has no entry, and a missing entry is read as unknown.
    """
    values: dict[tuple[str, int, int], ast.AST | None] = {}

    def record(target: ast.AST, value: ast.AST | None) -> None:
        if isinstance(target, ast.Name):
            values[(target.id, target.lineno, target.col_offset)] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                record(element, value)
        elif isinstance(target, ast.Starred):
            record(target.value, value)

    for node in _own_scope_nodes(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                record(target, node.value)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            record(node.target, node.value)
        elif isinstance(node, ast.NamedExpr):
            record(node.target, node.value)
    return values


def _call_receives_scenario(value: ast.AST, scenario_names: frozenset[str]) -> bool:
    """True when a call passes a `SCENARIOS` parameter as an argument."""
    if not isinstance(value, ast.Call):
        return False
    return any(
        isinstance(argument, ast.Name) and argument.id in scenario_names
        for argument in (
            *value.args,
            *(keyword.value for keyword in value.keywords),
        )
    )


def _receiver_derived_from_scenario(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    name: str,
    position: tuple[int, int],
    scenario_names: frozenset[str],
) -> bool:
    """True when the counts receiver is the scenario row or built from it.

    A receiver the test never binds before the calls assert is the test's own
    parameter, which is the row pytest fed it. A local receiver qualifies only
    when its last binding before the calls assert is an assignment whose value
    is a call that receives a `SCENARIOS` parameter, including a tuple unpack
    such as `head, _dir = head_for(scenario)`. A call that receives the
    scenario is trusted provenance, so a helper that forwards the scenario is
    accepted even though its body is not read, and that also accepts a helper
    that receives the scenario and returns a decoy, the accepted residual. A
    binding from a call with no scenario argument, from an import, a loop or
    any other form is refused, so `other = build_decoy()` cannot own the rows
    pin; the calls tie may still select that decoy while the rows gate refuses
    it. A receiver reached through another attribute is still not read, which
    is a named limit.
    """
    positions = [
        (bound_line, bound_column)
        for bound, bound_line, bound_column in _own_scope_bindings(function)
        if bound == name and (bound_line, bound_column) < position
    ]
    if not positions:
        return name in _parameter_names(function)
    last = max(positions)
    value = _own_binding_values(function).get((name, last[0], last[1]))
    return value is not None and _call_receives_scenario(value, scenario_names)


def _rebound_between(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    name: str,
    start: tuple[int, int],
    end: tuple[int, int],
) -> bool:
    """True when the owner's own scope rebinds `name` between two positions.

    The two positions are the calls assert and the rows assert and may be
    given in either order. A rebind on either assert's own line does not count,
    so `head = decoy(); assert head.counts[...]` before an assert is caught
    while that assert's own read is not. A store in a nested def, class,
    lambda or comprehension is a different scope and is skipped.
    """
    low, high = sorted((start, end))
    return any(
        bound == name and low < (line, column) < high
        for bound, line, column in _own_scope_bindings(function)
    )


def _control_row_presence_guard(
    test: ast.expr, scenario_names: frozenset[str], fields: frozenset[str]
) -> bool:
    """True for the owner's `if scenario.<field> is not None:` presence guard.

    The four-object control row sets the field to a literal, so the guarded
    assert runs for the row this guard requires even though the condition
    cannot be folded statically. The receiver must be the parameter the
    `SCENARIOS` table binds, and the field must be one the control row sets;
    any other name, attribute or comparison is not this guard.
    """
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not isinstance(test.ops[0], ast.IsNot) or len(test.comparators) != 1:
        return False
    left = test.left
    other = test.comparators[0]
    return (
        isinstance(left, ast.Attribute)
        and isinstance(left.value, ast.Name)
        and left.value.id in scenario_names
        and left.attr in fields
        and isinstance(other, ast.Constant)
        and other.value is None
    )


def _may_return(block: list[ast.stmt]) -> bool:
    """True when this block may execute a `return` in its own scope.

    A `return` is never catchable, so it leaves a `try` body, a `with` body and
    a static branch however they are nested. A skip or exit call raises, so a
    handler may catch it; only a direct exit call is treated as ending a branch.
    Nested defs, classes, lambdas and comprehensions are other scopes and are
    skipped.
    """
    stack = list(block)
    while stack:
        node = stack.pop()
        if isinstance(node, NESTED_SCOPES):
            continue
        if isinstance(node, ast.Return):
            return True
        stack.extend(ast.iter_child_nodes(node))
    return False


def _may_direct_exit(block: list[ast.stmt]) -> bool:
    """True when a direct skip or exit call in this block may end the test.

    An `if`, a loop, a `match` or a `with` is searched inside, because a skip
    there still ends the test. A `try` body, its handlers and its `else` are not
    searched: a handler may catch a skip raised in the body, and a sibling
    handler or the `else` runs on a path the reader cannot prove, so those forms
    are named limits rather than read here. A `try` `finally` is searched,
    because it runs on every path and no handler of that `try` can catch it. A
    `return` is handled by `_may_return`, and `break` or `continue` only leave a
    loop.
    """
    try_nodes: tuple[type[ast.AST], ...] = (ast.Try,)
    if hasattr(ast, "TryStar"):
        try_nodes = (ast.Try, ast.TryStar)
    stack = list(block)
    while stack:
        node = stack.pop()
        if isinstance(node, NESTED_SCOPES):
            continue
        if isinstance(node, try_nodes):
            # A `finally` runs on every path, so a direct exit there ends the
            # test even when the try is nested in a loop or a static branch.
            stack.extend(node.finalbody)
            continue
        if isinstance(node, (ast.Break, ast.Continue)):
            continue
        if isinstance(node, ast.Match):
            # `ast.iter_child_nodes` yields the `match_case` wrappers, which are
            # not statements, so extend each case body directly.
            stack.extend(
                statement for case in node.cases for statement in case.body
            )
            continue
        if isinstance(
            node,
            (
                ast.If,
                ast.While,
                ast.For,
                ast.AsyncFor,
                ast.With,
                ast.AsyncWith,
            ),
        ):
            stack.extend(ast.iter_child_nodes(node))
            continue
        if _block_exits([node]):
            return True
    return False


def _may_exit(block: list[ast.stmt]) -> bool:
    """True when this block may end the test with a return, raise or exit call."""
    return _may_return(block) or _may_direct_exit(block)


def _block_may_continue(block: list[ast.stmt]) -> bool:
    """True when a `continue` in this block belongs to the enclosing loop.

    A `continue` inside a nested loop belongs to that loop and is skipped,
    except in its `else`, which belongs to the enclosing loop. Nested defs,
    classes, lambdas and comprehensions are other scopes.
    """
    stack = list(block)
    while stack:
        node = stack.pop()
        if isinstance(node, NESTED_SCOPES):
            continue
        if isinstance(node, (ast.While, ast.For, ast.AsyncFor)):
            stack.extend(node.orelse)
            continue
        if isinstance(node, ast.Continue):
            return True
        stack.extend(ast.iter_child_nodes(node))
    return False


def _block_always_breaks(block: list[ast.stmt]) -> bool:
    """True when every path through this loop body reaches a `break`.

    Only a trailing `break`, a trailing `if` folded to a branch that always
    breaks, or a chain of the same proves it. A dynamic branch may finish
    without breaking, and a nested loop owns its own break, so neither counts.
    The caller also requires the body to definitely run (`while True` or a
    statically non-empty `for`): a loop that can be skipped entirely still runs
    its `else`.
    """
    if not block:
        return False
    # A continue reaches the next iteration before the trailing break, so the
    # loop body can finish without breaking.
    if _block_may_continue(block):
        return False
    last = block[-1]
    if isinstance(last, ast.Break):
        return True
    if isinstance(last, ast.If):
        truth = _branch_truth(last.test)
        if truth is True:
            return _block_always_breaks(last.body)
        if truth is False:
            return _block_always_breaks(last.orelse)
    return False


def _dynamic_guarded_asserts(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    accepted_fields: frozenset[str],
) -> list[ast.Assert]:
    """Asserts on a path the reader cannot prove runs.

    Both branches of a dynamic `if` are still walked by `_walk_own`, so an assert
    there may not run but would otherwise count as a pin. The one accepted shape
    is the owner's control-row presence guard: `if scenario.<field> is not
    None:` for a field the four-object control row sets, because that row makes
    the body run. The guard is not accepted after the owner rebinds the scenario
    parameter, because the guard then reads another row. The guard's `else` is
    not accepted either, because it runs only when the row leaves the field
    unset. A `return` in the guard body or its `else` ends the test for that row,
    so a later assert is guarded too.

    The same rule covers the other dynamic control flow: a `while` or `for` body
    that may run zero times, an `except` body that runs only on an exception, and
    a `match` arm that may not match. An assert after a dynamic `if` whose body
    or `else` exits may never run, so it is guarded too. A `return` carries out
    of a `with`, a `try`, a loop and a static `if`, because no handler can catch
    it, and a `break` does not stop it. A direct skip or exit call carries out
    of a loop, a `with` body and a static branch. A loop `else` runs when the
    loop finishes without a break, so a return there carries unless every path
    through the body breaks. A skip or exit call in a `try`
    body, in a handler or in a `try` `else` is a named limit: a handler may
    catch the body's exception, and a sibling handler or the `else` runs on a
    path the reader cannot prove. A direct exit in a `finally` carries, because
    it runs on every path and this `try`'s handlers cannot catch it. A statically true or false branch and a
    literal non-empty loop are folded as `_walk_own` folds them, and nested
    scopes are skipped.
    """
    scenario_names = _scenario_argument_names(function)
    guarded: list[ast.Assert] = []

    def visit(nodes: list[ast.AST], active: bool) -> bool:
        may_exit = False
        for node in nodes:
            current = active or may_exit
            if isinstance(node, ast.Assert):
                if current:
                    guarded.append(node)
                continue
            if isinstance(node, NESTED_SCOPES):
                continue
            if isinstance(node, ast.If):
                truth = _branch_truth(node.test)
                if truth is False:
                    visit(node.orelse, current)
                    may_exit = may_exit or _block_exits(node.orelse) or _may_exit(
                        node.orelse
                    )
                    continue
                if truth is True:
                    visit(node.body, current)
                    may_exit = may_exit or _block_exits(node.body) or _may_exit(
                        node.body
                    )
                    continue
                guard = node.test
                if (
                    _control_row_presence_guard(guard, scenario_names, accepted_fields)
                    and isinstance(guard, ast.Compare)
                    and isinstance(guard.left, ast.Attribute)
                    and isinstance(guard.left.value, ast.Name)
                    and not _scenario_rebound_before(
                        function, guard.left.value.id, guard.lineno or 0
                    )
                ):
                    visit(node.body, current)
                    visit(node.orelse, True)
                    may_exit = (
                        may_exit
                        or _block_exits(node.body)
                        or _block_exits(node.orelse)
                        or _may_exit(node.body)
                        or _may_exit(node.orelse)
                    )
                    continue
                visit(node.body, True)
                visit(node.orelse, True)
                may_exit = (
                    may_exit
                    or _block_exits(node.body)
                    or _block_exits(node.orelse)
                    or _may_exit(node.body)
                    or _may_exit(node.orelse)
                )
                continue
            if isinstance(node, ast.While):
                truth = _branch_truth(node.test)
                if truth is False:
                    visit(node.orelse, current)
                    may_exit = may_exit or _may_exit(node.orelse)
                    continue
                visit(node.body, current if truth is True else True)
                visit(node.orelse, True)
                # A break stops only a definite exit from carrying; it does not
                # stop a return or an exit call. The `else` runs only when no
                # break happens, so its exits carry only without a break.
                if truth is True and not _loop_has_break(node):
                    may_exit = may_exit or _block_exits(node.body)
                may_exit = may_exit or _may_exit(node.body)
                # The `else` never runs only when the body definitely runs and
                # every path breaks; a `while FLAG` may be skipped entirely.
                if not (truth is True and _block_always_breaks(node.body)):
                    may_exit = may_exit or _may_exit(node.orelse)
                continue
            if isinstance(node, (ast.For, ast.AsyncFor)):
                if _iter_never_runs(node.iter):
                    visit(node.orelse, current)
                    may_exit = may_exit or _may_exit(node.orelse)
                    continue
                visit(
                    node.body,
                    current if _statically_nonempty(node.iter) else True,
                )
                visit(node.orelse, True)
                if _statically_nonempty(node.iter) and not _loop_has_break(node):
                    may_exit = may_exit or _block_exits(node.body)
                may_exit = may_exit or _may_exit(node.body)
                if not (
                    _statically_nonempty(node.iter)
                    and _block_always_breaks(node.body)
                ):
                    may_exit = may_exit or _may_exit(node.orelse)
                continue
            try_types: tuple[type[ast.AST], ...] = (ast.Try,)
            if hasattr(ast, "TryStar"):
                try_types = (ast.Try, ast.TryStar)
            if isinstance(node, try_types):
                visit(node.body, current)
                for handler in node.handlers:
                    visit(handler.body, True)
                visit(node.orelse, True)
                visit(node.finalbody, current)
                may_exit = may_exit or _may_return(node.body)
                may_exit = may_exit or any(
                    _may_return(handler.body) for handler in node.handlers
                )
                may_exit = may_exit or _may_return(node.orelse)
                may_exit = may_exit or _may_exit(node.finalbody)
                continue
            if isinstance(node, ast.Match):
                for case in node.cases:
                    visit(case.body, True)
                    may_exit = may_exit or _may_exit(case.body)
                continue
            if isinstance(node, (ast.With, ast.AsyncWith)):
                # Visit before combining, so an assert inside the body is still
                # recorded once an earlier statement already set may_exit.
                body_exit = visit(node.body, current)
                may_exit = (
                    may_exit
                    or body_exit
                    or _block_exits(node.body)
                    or _may_exit(node.body)
                )
                continue
            for block in _child_blocks(node):
                block_exit = visit(block, current)
                may_exit = may_exit or block_exit
        return may_exit

    visit(function.body, False)
    return guarded


def _own_body_asserts(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    aliases: frozenset[str] = frozenset(),
    dynamic_guard_fields: frozenset[str] | None = None,
    catcher_aliases: _CatcherAliases | None = None,
) -> list[ast.Assert]:
    """Asserts on the function's own reachable path, not a nested scope.

    This prunes nested scopes (`def`, `async def`, `class` and `lambda`), the
    `if` branch whose test is statically false, and the `else` of an `if` whose
    test is statically true. A block ends at an unconditional `return`, `raise`,
    bare `pytest.skip`/`pytest.fail`/`pytest.xfail`/`pytest.exit`/`sys.exit`/
    `quit`, or a statically true `if` whose
    body exits, so an assert after it is not on this path, and the body of
    `while False` or a statically empty `for` is not walked either.

    An assert whose failure is caught by a handler that can catch
    `AssertionError` or by a `contextlib.suppress(...)` for a catching type,
    including an alias of one, is not a pin, because its failure never fails
    the test. When `dynamic_guard_fields` is given, an assert under a dynamic
    `if` is not a pin either, because the branch may not run, unless the guard
    is the control row's own presence check for one of those fields: the
    four-object control row sets such a field, so the guarded assert does run
    for that row. The scale side passes an empty set here, so the dynamic
    filter runs with no accepted presence guard and a total under a dynamic
    `if` or in a may-not-run loop body is not a pin.
    """
    swallowed = _swallowed_asserts(function, catcher_aliases)
    guarded: set[int] = set()
    if dynamic_guard_fields is not None:
        guarded = {
            id(node)
            for node in _dynamic_guarded_asserts(function, dynamic_guard_fields)
        }
    return [
        node
        for node in _walk_own(function.body, aliases=aliases)
        if isinstance(node, ast.Assert)
        and id(node) not in swallowed
        and id(node) not in guarded
    ]


def _keys_in_assert(node: ast.Assert) -> set[str]:
    """Every string key read in one assert, so a pin is a comparison, not a comment."""
    keys: set[str] = set()
    for child in ast.walk(node.test):
        key = _pin_key(child)
        if key is not None:
            keys.add(key)
    return keys


def _pins_projection_rows(
    assert_node: ast.Assert,
    bound_names: frozenset[str] = frozenset(),
    receiver: str | None = None,
) -> bool:
    """True when the assert's whole test compares `projection_rows` for equality.

    The read must be one side of an `==` at the top level of the assert test,
    and the other side must be a literal non-bool int or the
    `head_projection_rows` attribute. A bare
    `assert counts["projection_rows"]` passes for any non-zero count, a
    `BoolOp` wrapper such as `... == 8 or True` can never fail, a comparison of
    another key pins the wrong counter, and `!=`, `in` or a chained comparison
    does not tie the count to one expected value. The read must be a subscript
    or `.get` on `name.counts`, where `name` is bound in the owning test and is
    the same receiver the calls tie reads, so a dict literal tautology, a read
    from an unbound name, a module-level object and a different local object do
    not count. The reader proves the same name and no rebind between the two
    asserts, not that the name is the scenario head at runtime.

    The attribute form `head.counts.projection_rows` is a deliberate
    fail-closed refusal. The shape is unambiguous to a reader, but this guard
    does not resolve attribute values, so refusing it is safe and costs only a
    rewrite to the subscript form `head.counts["projection_rows"]`.
    """
    compare = assert_node.test
    if not isinstance(compare, ast.Compare):
        return False
    if len(compare.ops) != 1 or not isinstance(compare.ops[0], ast.Eq):
        return False
    if receiver is None:
        return False
    for read, expected in (
        (compare.left, compare.comparators[0]),
        (compare.comparators[0], compare.left),
    ):
        if _counts_read_key(read, bound_names) != "projection_rows":
            continue
        if _counts_read_receiver(read, bound_names) != receiver:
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


def _call_chain(node: ast.AST) -> str:
    """The dotted name of a call target, such as `sys.modules.update`."""
    parts: list[str] = []
    current: ast.AST = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    return ".".join(reversed(parts))


def _rebinding_problem(tree: ast.AST, name: str) -> ast.stmt | None:
    """A module-level statement after the test definition that rebinds its name."""
    definitions = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == name
    ]
    if not definitions:
        return None
    start_line = definitions[-1].end_lineno or definitions[-1].lineno

    def mentions(statement: ast.stmt) -> bool:
        stack: list[ast.AST] = [statement]
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name == name:
                    return True
                # A later function may be called at import, so a body that names
                # the test or reaches the module namespace fails closed.
                if any(
                    (isinstance(inner, ast.Name) and inner.id == name)
                    or (
                        isinstance(inner, ast.Constant)
                        and isinstance(inner.value, str)
                        and inner.value == name
                    )
                    or (isinstance(inner, ast.Attribute) and inner.attr == "modules")
                    or (
                        isinstance(inner, ast.Call)
                        and _call_chain(inner.func)
                        in (
                            "globals",
                            "locals",
                            "vars",
                            "sys.modules",
                            "sys.modules.update",
                            "exec",
                            "eval",
                        )
                    )
                    or (isinstance(inner, ast.Global) and name in inner.names)
                    for inner in ast.walk(node)
                ):
                    return True
                stack.extend(node.decorator_list)
                stack.extend(node.args.defaults)
                stack.extend(
                    default
                    for default in node.args.kw_defaults
                    if default is not None
                )
                continue
            if isinstance(node, ast.ClassDef):
                if node.name == name:
                    return True
                # A class body runs at import, as do its decorators, bases and
                # keywords.
                stack.extend(node.decorator_list)
                stack.extend(node.bases)
                stack.extend(keyword.value for keyword in node.keywords)
                stack.extend(node.body)
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if any(
                    (alias.asname or alias.name.split(".")[0]) == name
                    or alias.name == "*"
                    for alias in node.names
                ):
                    return True
                if isinstance(node, ast.ImportFrom) and node.module == "sys":
                    if any(alias.name == "modules" for alias in node.names):
                        return True
            if isinstance(node, ast.Name) and node.id in (name, "modules"):
                return True
            if isinstance(node, ast.Attribute) and node.attr in (name, "modules"):
                return True
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value == name
            ):
                return True
            if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name == name:
                return True
            if isinstance(node, ast.ExceptHandler) and node.name == name:
                return True
            if isinstance(node, ast.Call) and any(
                keyword.arg == name for keyword in node.keywords
            ):
                return True
            if isinstance(node, ast.Call) and _call_chain(node.func) in (
                "globals",
                "locals",
                "vars",
                "sys.modules",
                "sys.modules.update",
                "exec",
                "eval",
            ):
                return True
            stack.extend(ast.iter_child_nodes(node))
        return False

    for statement in tree.body:
        if statement.lineno <= start_line:
            continue
        if mentions(statement):
            return statement
    return None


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
XFAIL_MARK = "xfail"
OWNER_MARKS = SKIP_MARKS | {XFAIL_MARK}


def _mark_name(node: ast.AST) -> str | None:
    """The owner-hiding mark written in a decorator, pytestmark or marks value.

    The result is the name as written, so `@skip` reports `skip` and
    `@pytest.mark.skip` reports `pytest.mark.skip`, rather than forcing one
    spelling on both.
    """
    target = node.func if isinstance(node, ast.Call) else node
    while isinstance(target, ast.Attribute) and target.attr == "with_args":
        inner = target.value
        target = inner.func if isinstance(inner, ast.Call) else inner
    if isinstance(target, ast.Attribute) and target.attr in OWNER_MARKS:
        return ast.unparse(target)
    if isinstance(target, ast.Name) and target.id in OWNER_MARKS:
        return target.id
    return None


def _contains_name(node: ast.AST, name: str) -> bool:
    """True when a statement binds or reads `name` outside a nested scope."""
    if isinstance(
        node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
    ):
        return False
    stack = [node]
    while stack:
        current = stack.pop()
        if current is not node and isinstance(
            current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
        ):
            continue
        if isinstance(current, ast.Name) and current.id == name:
            return True
        stack.extend(ast.iter_child_nodes(current))
    return False


def _module_name_value(
    tree: ast.AST, name: str, before: int | None = None
) -> ast.expr | str | None:
    """The plain top-level assignment to `name` above `before`, or "unreadable"."""
    if not isinstance(tree, ast.Module):
        return "unreadable"
    value: ast.expr | None = None
    unreadable = False
    for statement in tree.body:
        if before is not None and statement.lineno >= before:
            continue
        if isinstance(statement, ast.Assign):
            for target in statement.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    value = statement.value
                    unreadable = False
                elif _contains_name(target, name):
                    unreadable = True
        elif isinstance(statement, ast.AnnAssign):
            if isinstance(statement.target, ast.Name) and statement.target.id == name:
                if statement.value is not None:
                    value = statement.value
                    unreadable = False
            elif _contains_name(statement.target, name):
                unreadable = True
        elif isinstance(statement, (ast.Import, ast.ImportFrom)):
            if any(
                (alias.asname or alias.name.split(".")[0]) == name
                for alias in statement.names
            ):
                unreadable = True
        elif _contains_name(statement, name):
            unreadable = True
    if unreadable:
        return "unreadable"
    return value


def _has_with_args(node: ast.AST) -> bool:
    """True when a mark expression is chained through `.with_args`."""
    target = node.func if isinstance(node, ast.Call) else node
    while isinstance(target, ast.Attribute):
        if target.attr == "with_args":
            return True
        target = target.value
    return False


def _decorator_mark(
    decorator: ast.AST, tree: ast.AST
) -> tuple[str | None, str | None]:
    """The hiding mark a decorator applies, its kind, or an unreadable flag."""
    if (
        isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Name)
        and decorator.func.id == "getattr"
        and len(decorator.args) >= 2
        and isinstance(decorator.args[1], ast.Constant)
        and isinstance(decorator.args[1].value, str)
        and decorator.args[1].value in OWNER_MARKS
    ):
        name = decorator.args[1].value
        if name in ("skip", "xfail"):
            return (f"pytest.mark.{name}", name)
        if _has_with_args(decorator):
            return (f"pytest.mark.{name}", "unreadable")
        return (f"pytest.mark.{name}", "skip")
    is_call = isinstance(decorator, ast.Call)
    target = decorator.func if is_call else decorator
    alias_call = is_call and isinstance(target, ast.Name)
    extra_call = is_call and isinstance(target, ast.Call)
    chained = _has_with_args(decorator)
    while isinstance(target, ast.Attribute) and target.attr == "with_args":
        inner = target.value
        target = inner.func if isinstance(inner, ast.Call) else inner
    if (
        isinstance(target, ast.Call)
        and isinstance(target.func, ast.Name)
        and target.func.id == "getattr"
        and len(target.args) >= 2
        and isinstance(target.args[1], ast.Constant)
        and isinstance(target.args[1].value, str)
        and target.args[1].value in OWNER_MARKS
    ):
        name = target.args[1].value
        if name in ("skip", "xfail"):
            return (f"pytest.mark.{name}", name)
        if _has_with_args(decorator):
            return (f"pytest.mark.{name}", "unreadable")
        node = decorator if isinstance(decorator, ast.Call) else target
        return _mark_kind(node, f"pytest.mark.{name}")
    mark = _mark_name(target)
    if mark is not None:
        if mark.split(".")[-1] == "skipif":
            if chained or extra_call:
                return (mark, "unreadable")
            node = decorator if is_call else target
            return _mark_kind(node, mark)
        return _mark_kind(target, mark)
    if isinstance(target, ast.Name):
        if target.id == "parametrize":
            bound = _module_name_value(tree, target.id, decorator.lineno)
            if bound is None:
                # A bare imported `parametrize` is the pytest decorator.
                return (None, None)
            if bound == "unreadable":
                return (None, "unreadable")
            resolved = _mark_name(bound)
            if resolved is not None:
                if resolved.split(".")[-1] == "skipif" and (
                    alias_call or _has_with_args(bound)
                ):
                    return (resolved, "unreadable")
                return _mark_kind(bound, resolved)
            if isinstance(bound, ast.Attribute) and bound.attr == "parametrize":
                return (None, None)
            return (None, "unreadable")
        value = _module_name_value(tree, target.id, decorator.lineno)
        if value is None or value == "unreadable":
            return (None, "unreadable")
        mark = _mark_name(value)
        if mark is not None:
            if mark.split(".")[-1] == "skipif" and (
                alias_call or chained or _has_with_args(value)
            ):
                return (mark, "unreadable")
            return _mark_kind(value, mark)
        if _mark_entry_is_pytest_mark(value):
            return (None, None)
        return (None, "unreadable")
    if _mark_entry_is_pytest_mark(target):
        return (None, None)
    return (None, "unreadable")


def _mark_kind(node: ast.AST, mark: str) -> tuple[str | None, str | None]:
    """The hiding kind a resolved mark applies, if any.

    A `skipif` is read from its call, so `condition=` and positional conditions
    are folded with `_constant_truth`. Any statically true condition skips. A
    statically false condition proves the test runs, so it is not a hiding
    kind. A dynamic condition may not run, so it returns `skipif-unknown` and
    the caller reports a conditional mark rather than an unconditional one.
    """
    kind = mark.split(".")[-1]
    if kind in ("skip", "xfail"):
        return (mark, kind)
    if kind == "skipif":
        if isinstance(node, ast.Call) and any(
            keyword.arg is None for keyword in node.keywords
        ) or any(
            isinstance(argument, ast.Starred)
            for argument in (node.args if isinstance(node, ast.Call) else [])
        ):
            return (mark, "unreadable")
        conditions = list(node.args) if isinstance(node, ast.Call) else []
        if isinstance(node, ast.Call):
            conditions.extend(
                keyword.value
                for keyword in node.keywords
                if keyword.arg == "condition"
            )
        if not conditions:
            return (mark, "skip")
        truths = [_constant_truth(condition) for condition in conditions]
        if any(truth is True for truth in truths):
            return (mark, "skip")
        if all(truth is False for truth in truths):
            return (mark, None)
        return (mark, "skipif-unknown")
    return (None, None)


def _skip_mark(
    function: ast.FunctionDef | ast.AsyncFunctionDef, tree: ast.AST
) -> tuple[str | None, str | None]:
    """The hiding mark on a test, when the test cannot own the row.

    `@pytest.mark.skip` and a bare `@skip` always withhold the body. A `skipif`
    withholds it when a condition is statically true, and is reported as
    `skipif-unknown` when a condition cannot be folded, so the caller says the
    test is conditionally marked and may not run. A statically false condition
    proves the body runs and is not returned. An `xfail` hides a regression as
    an expected failure. A bare decorator name is looked up in the module's
    plain assignments, so an alias such as the live `full_set` is read as the
    mark it builds; an alias that cannot be resolved is reported as unreadable.
    A mark passed through `parametrize(..., marks=...)` is read conservatively
    even though current pytest rejects that keyword at collection. The returned
    text is the mark as written, so `@skip` is not reported as
    `pytest.mark.skip`.

    A conftest.py skip, a fixture skip and `pytest.importorskip(...)` are not
    read, so a test that skips through one of them is still accepted. That is a
    named limit, not a modelled behavior.
    """
    unknown: tuple[str | None, str | None] = (None, None)
    for decorator in function.decorator_list:
        mark, kind = _decorator_mark(decorator, tree)
        if kind in ("skip", "xfail", "unreadable"):
            return (mark, kind)
        if kind == "skipif-unknown":
            unknown = (mark, kind)
    for call in _parametrize_calls(function):
        for keyword in call.keywords:
            if keyword.arg != "marks":
                continue
            values = (
                keyword.value.elts
                if isinstance(keyword.value, (ast.List, ast.Tuple))
                else [keyword.value]
            )
            for value in values:
                mark = _mark_name(value)
                if mark is not None:
                    found = _mark_kind(value, mark)
                    if found[1] in ("skip", "xfail", "unreadable"):
                        return found
                    unknown = found
    return unknown


def _mark_entry_is_pytest_mark(entry: ast.AST) -> bool:
    """True for an unrelated `pytest.mark.x` or `mark.x` entry, not an alias."""
    target = entry.func if isinstance(entry, ast.Call) else entry
    if not isinstance(target, ast.Attribute):
        return False
    parts: list[str] = []
    node: ast.AST = target
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return False
    parts.append(node.id)
    parts.reverse()
    if parts[:2] == ["pytest", "mark"]:
        return len(parts) == 3
    if parts[:1] == ["mark"]:
        return len(parts) == 2
    return False


def _is_namespace_object(node: ast.AST) -> bool:
    """True when an expression is a module namespace or its dict."""
    if isinstance(node, ast.Call):
        chain = _call_chain(node.func)
        return chain in (
            "globals",
            "vars",
            "locals",
            "builtins.globals",
            "builtins.vars",
            "builtins.locals",
        ) or chain.endswith((".f_globals", ".__globals__"))
    if isinstance(node, ast.Attribute):
        return node.attr in ("modules", "__dict__", "f_globals", "__globals__")
    return False


def _own_scope_nodes(function: ast.AST) -> list[ast.AST]:
    """The nodes evaluated in the function's own scope, not a nested scope."""
    block = function.body if isinstance(function.body, list) else [function.body]
    nodes: list[ast.AST] = []
    stack = list(block)
    while stack:
        node = stack.pop()
        if isinstance(
            node,
            (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
                ast.Lambda,
                ast.ListComp,
                ast.SetComp,
                ast.DictComp,
                ast.GeneratorExp,
            ),
        ):
            continue
        nodes.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return nodes


def _nested_scope_mentions(function: ast.AST, name: str) -> bool:
    """True when a nested def, class, lambda or comprehension mentions the name."""
    for node in ast.walk(function):
        if node is function:
            continue
        if isinstance(
            node,
            (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
                ast.Lambda,
                ast.ListComp,
                ast.SetComp,
                ast.DictComp,
                ast.GeneratorExp,
            ),
        ) and _expression_touches_name(node, name):
            return True
    return False


def _nested_global_mentions(function: ast.AST, name: str) -> bool:
    """True when a nested function or class declares `global <name>`."""
    for node in ast.walk(function):
        if node is function:
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if any(
                isinstance(inner, ast.Global) and name in inner.names
                for inner in ast.walk(node)
            ):
                return True
    return False


def _function_touches_module_name(function: ast.AST, name: str) -> bool:
    """True when a module-level function can read or write a module global.

    A local binding in the function's own scope shadows the module name, so it
    is not a module write. A store in a nested def, class or comprehension does
    not shadow the function's own read, so that read still reaches the module.
    """
    nodes = _own_scope_nodes(function)
    if any(
        isinstance(node, ast.Global) and name in node.names for node in nodes
    ):
        return True
    for node in nodes:
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            if _is_namespace_object(node.value):
                key = _static_string_key(node.slice)
                if key == name or key is None:
                    return True
        if (
            isinstance(node, ast.Attribute)
            and node.attr == name
            and isinstance(node.ctx, ast.Store)
            and _is_namespace_object(node.value)
        ):
            return True
    if _nested_global_mentions(function, name):
        return True
    assigned = any(
        isinstance(node, ast.Name)
        and node.id == name
        and isinstance(node.ctx, ast.Store)
        for node in nodes
    )
    if assigned:
        return False
    return any(
        isinstance(node, ast.Name) and node.id == name for node in nodes
    ) or _nested_scope_mentions(function, name)


def _expression_touches_name(node: ast.AST, name: str) -> bool:
    """True when an expression mentions the name, as a read or a string key."""
    return any(
        (isinstance(inner, ast.Name) and inner.id == name)
        or (isinstance(inner, ast.Constant) and inner.value == name)
        for inner in ast.walk(node)
    )


def _argument_nodes(arguments: ast.arguments) -> list[ast.AST]:
    values: list[ast.AST] = [*arguments.defaults]
    values.extend(
        default for default in arguments.kw_defaults if default is not None
    )
    for argument in (
        *arguments.posonlyargs,
        *arguments.args,
        *arguments.kwonlyargs,
        arguments.vararg,
        arguments.kwarg,
    ):
        if argument is not None and argument.annotation is not None:
            values.append(argument.annotation)
    return values


def _function_header_touches_name(function: ast.AST, name: str) -> bool:
    """True when a function's decorators, defaults or annotations mention the name."""
    nodes: list[ast.AST] = []
    nodes.extend(getattr(function, "decorator_list", ()))
    nodes.extend(_argument_nodes(function.args))
    returns = getattr(function, "returns", None)
    if returns is not None:
        nodes.append(returns)
    return any(_expression_touches_name(node, name) for node in nodes)


def _class_touches_module_name(node: ast.ClassDef, name: str) -> bool:
    """True when a class statement or its executed body can reach the module name."""
    for expression in (
        *node.decorator_list,
        *node.bases,
        *(keyword.value for keyword in node.keywords),
    ):
        if _expression_touches_name(expression, name):
            return True
    return _block_touches_module_name(node.body, name)


def _plain_local_binding(statement: ast.stmt, name: str) -> ast.expr | None:
    """The value of a plain class-local binding of the name, or None."""
    if isinstance(statement, ast.Assign):
        if any(
            isinstance(target, ast.Name) and target.id == name
            for target in statement.targets
        ):
            return statement.value
    if (
        isinstance(statement, ast.AnnAssign)
        and isinstance(statement.target, ast.Name)
        and statement.target.id == name
    ):
        return statement.value
    return None


def _namespace_read_touches_name(node: ast.AST, name: str) -> bool:
    """True when a statement reads the name out of the module namespace."""
    for inner in ast.walk(node):
        if (
            isinstance(inner, ast.Subscript)
            and isinstance(inner.ctx, ast.Load)
            and _is_namespace_object(inner.value)
        ):
            if _static_string_key(inner.slice) == name:
                return True
        if (
            isinstance(inner, ast.Call)
            and isinstance(inner.func, ast.Attribute)
            and inner.func.attr in ("get", "__getitem__")
            and _is_namespace_object(inner.func.value)
            and any(
                isinstance(argument, ast.Constant) and argument.value == name
                for argument in inner.args
            )
        ):
            return True
    return False


def _nested_scope_touches_name(node: ast.AST, name: str) -> bool:
    """True when a lambda or a comprehension in the statement reads the name.

    A class body's local name is not visible in a nested scope, so these read
    the module global even after a class-local binding.
    """
    for inner in ast.walk(node):
        if isinstance(
            inner,
            (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp),
        ) and _expression_touches_name(inner, name):
            return True
    return False


def _namespace_store_touches_name(node: ast.AST, name: str) -> bool:
    """True when a statement stores the name on the module namespace."""
    for inner in ast.walk(node):
        if isinstance(inner, ast.Subscript) and isinstance(inner.ctx, ast.Store):
            if _is_namespace_object(inner.value):
                key = _static_string_key(inner.slice)
                if key == name or key is None:
                    return True
        if (
            isinstance(inner, ast.Attribute)
            and inner.attr == name
            and isinstance(inner.ctx, ast.Store)
        ):
            return True
    return False


def _deletes_name(statement: ast.stmt, name: str) -> bool:
    if not isinstance(statement, ast.Delete):
        return False
    return any(name in _target_names(target) for target in statement.targets)


def _block_touches_module_name(block: list[ast.stmt], name: str) -> bool:
    """True when a class-body block can read or write the module name.

    A class-local binding is visible only to later plain statements in the same
    body. Comprehensions, lambdas, methods and nested classes skip the class
    scope, so they still read the module, and a `del` removes the local name.
    """
    local = False
    for statement in block:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _function_header_touches_name(statement, name) or (
                _function_touches_module_name(statement, name)
            ):
                return True
            continue
        if isinstance(statement, ast.ClassDef):
            if _class_touches_module_name(statement, name):
                return True
            continue
        if _nested_scope_touches_name(statement, name):
            return True
        if _namespace_read_touches_name(statement, name):
            return True
        if _namespace_store_touches_name(statement, name):
            return True
        if _deletes_name(statement, name):
            if not local:
                return True
            local = False
            continue
        if local and isinstance(
            statement,
            (
                ast.If,
                ast.Try,
                *(() if not hasattr(ast, "TryStar") else (ast.TryStar,)),
                ast.With,
                ast.AsyncWith,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.Match,
            ),
        ) and _expression_touches_name(statement, name):
            # A nested def, class or `del` inside a compound statement still
            # reaches the module; reject it rather than model the reachability.
            return True
        value = _plain_local_binding(statement, name)
        if value is not None:
            if not local and _expression_touches_name(value, name):
                return True
            local = True
            continue
        if (
            isinstance(statement, ast.AugAssign)
            and isinstance(statement.target, ast.Name)
            and statement.target.id == name
        ):
            if not local:
                return True
            continue
        if any(
            isinstance(inner, ast.Global) and name in inner.names
            for inner in ast.walk(statement)
        ):
            return True
        if _expression_touches_name(statement, name) and not local:
            return True
    return False


def _contains_pytestmark_store(
    node: ast.AST, test_names: frozenset[str] = frozenset()
) -> bool:
    """True when a module-level statement binds `pytestmark` in a non-plain way."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return _function_header_touches_name(node, "pytestmark") or (
            _function_touches_module_name(node, "pytestmark")
        )
    if isinstance(node, ast.ClassDef):
        return _class_touches_module_name(node, "pytestmark")
    if isinstance(node, ast.Lambda):
        return _function_header_touches_name(node, "pytestmark") or (
            _function_touches_module_name(node, "pytestmark")
        )
    stack = [node]
    while stack:
        current = stack.pop()
        if current is not node and isinstance(current, ast.Lambda):
            if _function_touches_module_name(current, "pytestmark"):
                return True
            continue
        if current is not node and isinstance(
            current, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            if _function_touches_module_name(current, "pytestmark"):
                return True
            continue
        if current is not node and isinstance(current, ast.ClassDef):
            if _class_touches_module_name(current, "pytestmark"):
                return True
            continue
        if (
            isinstance(current, ast.Name)
            and current.id == "pytestmark"
            and isinstance(current.ctx, ast.Store)
        ):
            return True
        if (
            isinstance(current, ast.NamedExpr)
            and isinstance(current.target, ast.Name)
            and current.target.id == "pytestmark"
        ):
            return True
        if isinstance(current, ast.Subscript) and isinstance(current.ctx, ast.Store):
            key = _static_string_key(current.slice)
            if key is not None:
                if key == "pytestmark":
                    return True
            elif not isinstance(current.slice, ast.Constant):
                return True
        if (
            isinstance(current, ast.Attribute)
            and current.attr == "pytestmark"
            and isinstance(current.ctx, ast.Store)
        ):
            if not (
                isinstance(current.value, ast.Name)
                and current.value.id in test_names
            ):
                return True
        if (
            isinstance(current, (ast.MatchAs, ast.MatchStar))
            and current.name == "pytestmark"
        ):
            return True
        stack.extend(ast.iter_child_nodes(current))
    return False


def _contains_pytestmark_load(
    node: ast.AST, test_names: frozenset[str] = frozenset()
) -> bool:
    """True when a module-level statement reads `pytestmark` outside a scope."""
    if _namespace_read_touches_name(node, "pytestmark"):
        return True
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return _function_header_touches_name(node, "pytestmark") or (
            _function_touches_module_name(node, "pytestmark")
        )
    if isinstance(node, ast.ClassDef):
        return _class_touches_module_name(node, "pytestmark")
    if isinstance(node, ast.Lambda):
        return _function_header_touches_name(node, "pytestmark") or (
            _function_touches_module_name(node, "pytestmark")
        )
    stack = [node]
    while stack:
        current = stack.pop()
        if current is not node and isinstance(current, ast.Lambda):
            if _function_touches_module_name(current, "pytestmark"):
                return True
            continue
        if current is not node and isinstance(
            current, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            if _function_touches_module_name(current, "pytestmark"):
                return True
            continue
        if current is not node and isinstance(current, ast.ClassDef):
            if _class_touches_module_name(current, "pytestmark"):
                return True
            continue
        if (
            isinstance(current, ast.Name)
            and current.id == "pytestmark"
            and isinstance(current.ctx, ast.Load)
        ):
            return True
        if (
            isinstance(current, ast.Attribute)
            and current.attr == "pytestmark"
            and isinstance(current.ctx, ast.Load)
        ):
            if not (
                isinstance(current.value, ast.Name)
                and current.value.id in test_names
            ):
                return True
        stack.extend(ast.iter_child_nodes(current))
    return False


def _literal_pytestmark_injection(tree: ast.AST) -> bool:
    """True when a literal call injects a module `pytestmark`."""
    for statement in tree.body:
        if _namespace_read_touches_name(statement, "pytestmark"):
            return True
        for node in ast.walk(statement):
            if not isinstance(node, ast.Call):
                continue
            if (
                isinstance(node.func, ast.Name)
                and node.func.id in ("setattr", "getattr")
                and len(node.args) >= 2
                and _static_string_key(node.args[1]) == "pytestmark"
            ):
                return True
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in ("__setattr__", "__delattr__")
                and len(node.args) >= 2
                and _static_string_key(node.args[1]) == "pytestmark"
            ):
                return True
            if isinstance(node.func, ast.Attribute) and node.func.attr in (
                "update",
                "setdefault",
                "__setitem__",
            ):
                if any(keyword.arg == "pytestmark" for keyword in node.keywords):
                    return True
                for keyword in node.keywords:
                    if keyword.arg is None and isinstance(keyword.value, ast.Dict):
                        if any(
                            _static_string_key(key) == "pytestmark"
                            for key in keyword.value.keys
                        ):
                            return True
                for argument in node.args:
                    if isinstance(argument, ast.Dict) and any(
                        _static_string_key(key) == "pytestmark"
                        for key in argument.keys
                    ):
                        return True
                    if _static_string_key(argument) == "pytestmark":
                        return True
            if isinstance(node.func, ast.Name) and node.func.id in ("exec", "eval"):
                for argument in node.args:
                    if (
                        isinstance(argument, ast.Constant)
                        and isinstance(argument.value, str)
                        and "pytestmark" in argument.value
                    ):
                        return True
    return False


def _module_pytestmark_mark(tree: ast.AST) -> tuple[str, str] | None:
    """The owner-hiding mark a module-level `pytestmark` applies, if any.

    The last plain assignment to `pytestmark` wins, as it does at runtime. A
    direct mark, a list or a tuple is read. A `skip` skips the module and an
    `xfail` makes a failing pin an expected failure, so neither can prove
    ownership. A `skipif` hides the tests only when its condition is statically
    true; a statically false one is ignored. A binding that is not a plain
    top-level assignment (an `if` or `try` body, tuple unpacking, an import, a
    walrus, a `for` target, a subscript or an augmented assignment) is reported
    as unreadable, as is an entry that is not a `pytest.mark.x` mark or cannot
    be read statically, so the guard fails closed instead of assuming the
    module runs.
    """
    if not isinstance(tree, ast.Module):
        return None
    if _literal_pytestmark_injection(tree):
        return ("pytestmark", "unreadable")
    test_names = frozenset(test.name for test in _module_level_tests(tree))
    value: ast.expr | None = None
    unreadable = False
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            for target in statement.targets:
                if isinstance(target, ast.Name) and target.id == "pytestmark":
                    value = statement.value
                    unreadable = False
                elif _contains_pytestmark_store(target, test_names):
                    unreadable = True
            if _contains_pytestmark_store(statement.value, test_names):
                unreadable = True
            continue
        if isinstance(statement, ast.AnnAssign):
            if (
                isinstance(statement.target, ast.Name)
                and statement.target.id == "pytestmark"
            ):
                if statement.value is not None:
                    value = statement.value
                    unreadable = False
            elif _contains_pytestmark_store(statement.target, test_names):
                unreadable = True
            if statement.value is not None and _contains_pytestmark_store(
                statement.value, test_names
            ):
                unreadable = True
            continue
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            if any(
                (alias.asname or alias.name.split(".")[0]) == "pytestmark"
                for alias in statement.names
            ):
                unreadable = True
            continue
        if _contains_pytestmark_store(statement, test_names):
            unreadable = True
    if _block_exits(tree.body):
        return ("pytest.skip", "skip")
    if any(
        _contains_pytestmark_load(statement, test_names)
        for statement in tree.body
    ):
        # A later `.append`, `.extend`, item assignment or read can change or
        # use the binding, so the final value is not knowable statically.
        unreadable = True
    if unreadable:
        return ("pytestmark", "unreadable")
    if value is None:
        return None
    entries = value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]
    for entry in entries:
        mark = _mark_name(entry)
        if mark is None:
            if isinstance(entry, ast.Constant):
                continue
            if _mark_entry_is_pytest_mark(entry):
                continue
            return ("pytestmark", "unreadable")
        kind = mark.split(".")[-1]
        if kind in ("skip", "xfail"):
            return (mark, kind)
        if kind == "skipif":
            if _has_with_args(entry):
                return (mark, "unreadable")
            if isinstance(entry, ast.Call) and (
                any(keyword.arg is None for keyword in entry.keywords)
                or any(isinstance(argument, ast.Starred) for argument in entry.args)
            ):
                return (mark, "unreadable")
            conditions = list(entry.args) if isinstance(entry, ast.Call) else []
            if isinstance(entry, ast.Call):
                conditions.extend(
                    keyword.value
                    for keyword in entry.keywords
                    if keyword.arg == "condition"
                )
            # A skipif with no condition is unconditional, and several
            # conditions skip when any is true.
            if not conditions:
                return (mark, "skip")
            if any(_branch_truth(condition) is True for condition in conditions):
                return (mark, "skip")
            # A false or unknown condition may still run, as the live Linux-only
            # scale module does, so it does not hide the owner.
            continue
    return None


def _static_string_key(node: ast.AST) -> str | None:
    """The literal string a subscript key evaluates to, or None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _static_string_key(node.left)
        right = _static_string_key(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _binds_target(
    target: ast.AST, name: str, test_names: frozenset[str] = frozenset()
) -> bool:
    """True when an assignment target binds `name` on the module namespace.

    Any attribute store of the flag is treated as a module write, whatever
    object it names, so an expression-built module handle cannot hide it. A
    store on a test function is left to the rebinding scan, which reports it.
    """
    if isinstance(target, ast.Name):
        return target.id == name
    if isinstance(target, (ast.Tuple, ast.List)):
        return any(
            _binds_target(element, name, test_names) for element in target.elts
        )
    if isinstance(target, ast.Starred):
        return _binds_target(target.value, name, test_names)
    if isinstance(target, ast.Attribute):
        if target.attr != name:
            return False
        if isinstance(target.value, ast.Name) and target.value.id in test_names:
            return False
        return True
    if isinstance(target, ast.Subscript):
        key = _static_string_key(target.slice)
        if key is not None:
            return key == name
        if isinstance(target.slice, ast.Constant):
            return False
        return _is_namespace_object(target.value)
    return False


def _dynamic_namespace_write(
    node: ast.Call, name: str, test_names: frozenset[str] = frozenset()
) -> bool:
    """True when a call can write `name` into the module namespace."""
    chain = _call_chain(node.func)
    if isinstance(node.func, ast.Attribute) and node.func.attr in (
        "update",
        "setdefault",
        "__setitem__",
    ):
        if any(keyword.arg == name for keyword in node.keywords):
            return True
        for argument in node.args:
            if isinstance(argument, ast.Dict) and any(
                _static_string_key(key) == name for key in argument.keys
            ):
                return True
            if _static_string_key(argument) == name:
                return True
    if (
        chain in ("setattr", "delattr")
        or (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in ("__setattr__", "__delattr__")
        )
    ) and len(node.args) >= 2:
        if _static_string_key(node.args[1]) != name:
            return False
        if isinstance(node.args[0], ast.Name) and node.args[0].id in test_names:
            return False
        return True
    if chain in ("exec", "eval"):
        for argument in node.args:
            if not (
                isinstance(argument, ast.Constant)
                and isinstance(argument.value, str)
            ):
                return True
            if name in argument.value:
                return True
        return False
    return any(keyword.arg == name for keyword in node.keywords)


def _base_exception_rebound(tree: ast.AST) -> bool:
    """True when a module-level statement rebinds the BaseException name."""
    if not isinstance(tree, ast.Module):
        return False
    for statement in tree.body:
        for node in ast.walk(statement):
            if (
                isinstance(node, ast.Name)
                and node.id == "BaseException"
                and isinstance(node.ctx, ast.Store)
            ):
                return True
            if isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ) and node.name == "BaseException":
                return True
            if isinstance(node, (ast.Import, ast.ImportFrom)) and any(
                (alias.asname or alias.name.split(".")[0]) == "BaseException"
                for alias in node.names
            ):
                return True
    return False


def _module_name_other_binding(
    tree: ast.Module, name: str, plain_targets: set[int]
) -> bool:
    """True when a module-level statement binds `name` in a form this reads.

    A plain top-level assignment is read by the caller. An import, a nested
    block, a tuple or subscript target, a walrus, `del`, a class or function
    body that reaches the namespace, or a dynamic write (`globals`, `locals`,
    `vars`, `sys.modules`, `.update`, `setattr`, `exec`, `eval`) can set the
    name in a way this guard cannot follow, so it fails closed.
    """

    test_names = frozenset(test.name for test in _module_level_tests(tree))

    def binds(statement: ast.stmt) -> bool:
        stack: list[ast.AST] = [statement]
        while stack:
            node = stack.pop()
            if isinstance(node, ast.Lambda):
                if _function_touches_module_name(node, name) or any(
                    isinstance(inner, ast.Call)
                    and _dynamic_namespace_write(inner, name, test_names)
                    for inner in ast.walk(node)
                ):
                    return True
                continue
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name == name:
                    return True
                if _function_touches_module_name(node, name) or any(
                    isinstance(inner, ast.Call)
                    and _dynamic_namespace_write(inner, name, test_names)
                    for inner in ast.walk(node)
                ):
                    return True
                stack.extend(node.decorator_list)
                stack.extend(node.args.defaults)
                stack.extend(
                    default
                    for default in node.args.kw_defaults
                    if default is not None
                )
                continue
            if isinstance(node, ast.ClassDef):
                if node.name == name:
                    return True
                stack.extend(node.decorator_list)
                stack.extend(node.bases)
                stack.extend(keyword.value for keyword in node.keywords)
                stack.extend(node.body)
                continue
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if id(target) not in plain_targets and _binds_target(
                        target, name, test_names
                    ):
                        return True
                stack.append(node.value)
                continue
            if isinstance(node, ast.AnnAssign):
                if id(node.target) not in plain_targets and _binds_target(
                    node.target, name, test_names
                ):
                    return True
                if node.value is not None:
                    stack.append(node.value)
                continue
            if isinstance(node, ast.AugAssign):
                if _binds_target(node.target, name, test_names):
                    return True
                stack.append(node.value)
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if any(
                    (alias.asname or alias.name.split(".")[0]) == name
                    for alias in node.names
                ):
                    return True
                continue
            if isinstance(node, ast.Call) and _dynamic_namespace_write(
                node, name, test_names
            ):
                return True
            if isinstance(node, ast.NamedExpr) and _binds_target(
                node.target, name, test_names
            ):
                return True
            if isinstance(node, ast.Delete) and any(
                _binds_target(target, name, test_names)
                for target in node.targets
            ):
                return True
            if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name == name:
                return True
            if isinstance(node, ast.ExceptHandler) and node.name == name:
                return True
            if isinstance(node, ast.Subscript) and isinstance(
                node.slice, ast.Constant
            ):
                if node.slice.value == name and isinstance(node.ctx, ast.Store):
                    return True
            stack.extend(ast.iter_child_nodes(node))
        return False

    return any(binds(statement) for statement in tree.body)


def _assertion_names_rebound(tree: ast.AST) -> bool:
    """True when a module-level statement rebinds a trusted exception name."""
    if not isinstance(tree, ast.Module):
        return False
    # BaseException has its own catcher check and message.
    names = (ASSERTION_ERROR_NAMES | NON_ASSERTION_EXCEPTIONS) - {"BaseException"}
    for statement in tree.body:
        for node in ast.walk(statement):
            if (
                isinstance(node, ast.Name)
                and node.id in names
                and isinstance(node.ctx, ast.Store)
            ):
                return True
            if isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ) and node.name in names:
                return True
            if isinstance(node, (ast.Import, ast.ImportFrom)) and any(
                (alias.asname or alias.name.split(".")[0]) in names
                for alias in node.names
            ):
                return True
    return False


def _module_disabled_problem(path: str, tree: ast.AST) -> str | None:
    """A module-level `__test__` binding that stops pytest collecting the module.

    Pytest skips a module when `__test__` is any falsy value, so a literal `0`,
    `None`, `""`, `()` or `not True` disables it just as `False` does. A binding
    that is not a plain top-level assignment, or a value that cannot be read
    statically, fails closed: collection may be off and no pin can be verified.
    """
    if not isinstance(tree, ast.Module):
        return None
    plain_targets: set[int] = set()
    values: list[ast.expr] = []
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            for target in statement.targets:
                if isinstance(target, ast.Name) and target.id == "__test__":
                    plain_targets.add(id(target))
                    values.append(statement.value)
        elif (
            isinstance(statement, ast.AnnAssign)
            and isinstance(statement.target, ast.Name)
            and statement.target.id == "__test__"
            and statement.value is not None
        ):
            plain_targets.add(id(statement.target))
            values.append(statement.value)
    if values and _constant_truth(values[-1]) is False:
        return (
            f"{path}: the module sets __test__ to a false value, so pytest "
            f"collects nothing and no pins can be verified"
        )
    if _module_name_other_binding(tree, "__test__", plain_targets) or (
        values and _constant_truth(values[-1]) is None
    ):
        return (
            f"{path}: the module-level __test__ flag cannot be read statically, "
            f"so pytest may collect nothing and no pins can be verified"
        )
    return None


def _module_mark_problem(
    path: str, tree: ast.AST, *, owner_module: bool = True
) -> str | None:
    """The pin problem a module-level hiding mark creates, if any.

    The decomposition module owns `projection_rows`, while the scale module
    owns the read-total pins, so a skip or xfail names the consequence for the
    module it hides. An unreadable mark keeps one message for both modules.
    """
    mark = _module_pytestmark_mark(tree)
    if mark is None:
        return None
    name, kind = mark
    if kind == "unreadable":
        if not owner_module:
            return (
                f"{path}: the module-level pytestmark cannot be read statically, so "
                f"the scale read-total pins cannot be verified"
            )
        return (
            f"{path}: the module-level pytestmark cannot be read statically, so "
            f"no collected test can be shown to own projection_rows"
        )
    if kind == "xfail":
        if owner_module:
            return (
                f"{path}: the module is marked expected to fail by a module-level "
                f"{name}, so an expected failure hides a regression and no collected "
                f"test can own projection_rows"
            )
        return (
            f"{path}: the module is marked expected to fail by a module-level "
            f"{name}, so an expected failure hides a regression and the scale "
            f"read-total pins cannot be verified"
        )
    if not owner_module:
        return (
            f"{path}: the module is skipped by a module-level {name}, so the scale "
            f"read-total pins cannot be verified"
        )
    return (
        f"{path}: the module is skipped by a module-level {name}, so no collected "
        f"test can own projection_rows"
    )


def _pins_projection_calls(
    assert_node: ast.Assert,
    allow_literal: bool,
    bound_names: frozenset[str] = frozenset(),
) -> bool:
    """True when the assert's whole test ties `projection_calls` for equality.

    The row-side pin already requires a top-level `==`; the calls side is the
    same tie, and the expected value is the `head_projections` attribute, or a
    literal non-bool int only when the test is parametrized over `SCENARIOS`.
    The literal is allowed only there, so an unrelated failure fixture that
    counts its own projections cannot become an owner. A bare read, `!=`, a
    boolean wrapper or a comparison to another field does not own the scenario
    row, even though it mentions `projection_calls`. The counts receiver must
    be a name the owning test binds, so an unbound or module-level receiver is
    not this tie.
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
        if _counts_read_key(read, bound_names) != "projection_calls":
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


def _projection_calls_receiver(
    assert_node: ast.Assert, bound_names: frozenset[str] = frozenset()
) -> str | None:
    """The scenario name whose `head_projections` the calls assert reads.

    The receiver is only returned for the attribute form, because a literal
    expected value cannot name a parameter to rebind. A calls assert on another
    attribute is not this tie and does not own the row. The counts receiver must
    be a name the owning test binds, so an unbound receiver is not this tie.
    """
    compare = assert_node.test
    if not isinstance(compare, ast.Compare) or len(compare.ops) != 1:
        return None
    for read, expected in (
        (compare.left, compare.comparators[0]),
        (compare.comparators[0], compare.left),
    ):
        if _counts_read_key(read, bound_names) != "projection_calls":
            continue
        if (
            isinstance(expected, ast.Attribute)
            and expected.attr == "head_projections"
            and isinstance(expected.value, ast.Name)
        ):
            return expected.value.id
    return None


def _counts_pin_receiver(
    assert_node: ast.Assert,
    key: str,
    bound_names: frozenset[str] = frozenset(),
) -> str | None:
    """The counts receiver of the side that reads `key`, if either side does."""
    compare = assert_node.test
    if not isinstance(compare, ast.Compare) or len(compare.ops) != 1:
        return None
    for read in (compare.left, compare.comparators[0]):
        if _counts_read_key(read, bound_names) == key:
            return _counts_read_receiver(read, bound_names)
    return None


def _owner_calls_pin(
    tree: ast.AST, node: ast.FunctionDef | ast.AsyncFunctionDef
) -> tuple[ast.Assert, str] | None:
    """The calls assert that owns the scenario row and its counts receiver.

    The assert is the first own-scope tie on `projection_calls` that is not
    disqualified by a rebind of the scenario parameter before it. The receiver
    is the name the tie reads `counts` through, which the rows pin must match.
    """
    aliases = _exit_aliases(tree.body) if isinstance(tree, ast.Module) else frozenset()
    guard_fields = _control_row_fields(tree)
    over_scenarios = _parametrized_over_scenarios(node)
    scenario_names = _scenario_argument_names(node)
    bound_names = _own_bound_names(node)
    catcher_aliases = _catcher_aliases(tree, node)
    for assert_node in _own_body_asserts(
        node, aliases, guard_fields, catcher_aliases
    ):
        if not _pins_projection_calls(assert_node, over_scenarios, bound_names):
            continue
        scenario_receiver = _projection_calls_receiver(assert_node, bound_names)
        if (
            scenario_receiver is not None
            and scenario_receiver in scenario_names
            and _scenario_rebound_before(
                node, scenario_receiver, assert_node.lineno or 0
            )
        ):
            continue
        receiver = _counts_pin_receiver(
            assert_node, "projection_calls", bound_names
        )
        if receiver is None:
            continue
        return assert_node, receiver
    return None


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
    a keyword `argnames` table and an `async def` visible. An owner that rebinds
    the scenario parameter before the calls assert reads another row, so that
    assert is not a tie and the test does not own the row. Other tests that pin
    projection counts on their own failure fixtures do not own the scenario row,
    so they are not owners.
    """
    return [
        node
        for node in _module_level_tests(tree)
        if _owner_calls_pin(tree, node) is not None
    ]


def _constant_text(node: ast.AST) -> str | None:
    """The string a literal or a placeholder-free f-string evaluates to."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr) and all(
        isinstance(value, ast.Constant) for value in node.values
    ):
        return "".join(str(value.value) for value in node.values)
    return None


def _scenario_calls(tree: ast.AST, name: str) -> list[ast.Call]:
    """Every `Scenario("<name>", ...)` call in the module."""
    calls: list[ast.Call] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not (isinstance(node.func, ast.Name) and node.func.id == "Scenario"):
            continue
        if not node.args:
            continue
        first = node.args[0]
        text = _constant_text(first)
        if text == name:
            calls.append(node)
    return calls


def _control_row_fields(tree: ast.AST) -> frozenset[str]:
    """The keyword fields the four-object control row sets.

    The owner's `if scenario.<field> is not None:` guard on one of these fields
    runs its body for the control row, so the guarded assert still executes
    there. A module with no single readable control row returns nothing, and
    then no presence guard is accepted.
    """
    controls = _scenario_calls(tree, "report-baseline-edge-four-object")
    if len(controls) != 1:
        return frozenset()
    return frozenset(
        keyword.arg
        for keyword in controls[0].keywords
        if keyword.arg is not None
        and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is not None
    )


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
    attribute. That read must be a subscript or `.get` on `head.counts`, where
    `head` is bound in the owning test's own scope. The owner's rows assert must
    execute: one behind a condition the reader cannot fold is refused, except
    for the control row's own `scenario.<field> is not None` presence guard on
    a field that row sets. An assert whose failure a handler or `suppress`
    context can catch is not a pin, including when the context argument is an
    alias of `AssertionError`, so a swallowed total, split literal or digest is
    not read. A scale total under a dynamic `if` or in a may-not-run loop body
    is not a pin either, because the scale reader accepts no presence guard.
    """
    problems: list[str] = []
    scale_tree = ast.parse(scale_source, filename=scale_path)
    if _assertion_names_rebound(scale_tree):
        return [
            f"{scale_path}: an exception name used by the handler analysis is "
            f"rebound, so a swallowing handler cannot be ruled out"
        ]
    if _base_exception_rebound(scale_tree):
        return [
            f"{scale_path}: BaseException is rebound, so an except BaseException "
            f"cannot be trusted to catch a skip"
        ]
    scale_aliases = _exit_aliases(scale_tree.body)
    scale_disabled = _module_disabled_problem(scale_path, scale_tree)
    if scale_disabled is not None:
        return [scale_disabled]
    scale_mark_problem = _module_mark_problem(
        scale_path, scale_tree, owner_module=False
    )
    if scale_mark_problem is not None:
        return [scale_mark_problem]
    function = _function_named(scale_tree, BASELINE_ROWS)
    if function is None:
        return [f"{scale_path}: no {BASELINE_ROWS} to guard"]
    if isinstance(function, ast.AsyncFunctionDef):
        return [
            f"{scale_path}: {BASELINE_ROWS} is async, so pytest cannot run it "
            f"without an async plugin and its pins cannot be verified"
        ]
    scale_mark, scale_kind = _skip_mark(function, scale_tree)
    scale_catcher_aliases = _catcher_aliases(scale_tree, function)
    if scale_kind == "unreadable":
        return [
            f"{scale_path}: {BASELINE_ROWS} has a mark that cannot be read "
            f"statically, so its pins cannot be verified"
        ]
    if scale_kind in ("skip", "xfail"):
        if scale_kind == "xfail":
            consequence = (
                "an expected failure hides a regression and cannot pin the read total"
            )
        else:
            consequence = "it may never run and cannot pin the read total"
        return [
            f"{scale_path}: {BASELINE_ROWS} is marked with {scale_mark}, so "
            f"{consequence}"
        ]

    scale_rebind = _rebinding_problem(scale_tree, BASELINE_ROWS)
    if scale_rebind is not None:
        return [
            f"{scale_path}: {BASELINE_ROWS} is rebound, deleted or marked after its "
            f"definition, so its pins cannot be verified"
        ]

    parametrize_calls = _parametrize_calls(function)
    if len(parametrize_calls) > 1:
        problems.append(
            f"{scale_path}: {BASELINE_ROWS} has {len(parametrize_calls)} "
            f"parametrize decorators; only the first table is read, so a stacked "
            f"table is never checked"
        )

    table = _parametrize_table(function, scale_path, scale_tree)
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
            tables_keys = _asserted_keys(
                function, scale_aliases, scale_catcher_aliases
            )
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

    keys = _asserted_keys(function, scale_aliases, scale_catcher_aliases)
    values = _asserted_int_values(
        function, scale_aliases, scale_catcher_aliases
    )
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
    if _assertion_names_rebound(decomposition_tree):
        problems.append(
            f"{decomposition_path}: an exception name used by the handler analysis "
            f"is rebound, so a swallowing handler cannot be ruled out"
        )
        return problems
    if _base_exception_rebound(decomposition_tree):
        problems.append(
            f"{decomposition_path}: BaseException is rebound, so an except "
            f"BaseException cannot be trusted to catch a skip"
        )
        return problems
    decomposition_aliases = _exit_aliases(decomposition_tree.body)
    decomposition_guard_fields = _control_row_fields(decomposition_tree)
    decomposition_disabled = _module_disabled_problem(
        decomposition_path, decomposition_tree
    )
    if decomposition_disabled is not None:
        problems.append(decomposition_disabled)
        return problems
    module_mark_problem = _module_mark_problem(decomposition_path, decomposition_tree)
    if module_mark_problem is not None:
        problems.append(module_mark_problem)
        return problems
    owners = _projection_owners(decomposition_tree)
    if not owners:
        problems.append(
            f"{decomposition_path}: no collected test asserts the scenario "
            f"projection_calls against head_projections, so no test owns "
            f"projection_rows"
        )
    for owner in owners:
        if _rebinding_problem(decomposition_tree, owner.name) is not None:
            problems.append(
                f"{decomposition_path}: {owner.name} is rebound, deleted or marked "
                f"after its definition, so its pins cannot be verified"
            )
            continue
        skip_mark, skip_kind = _skip_mark(owner, decomposition_tree)
        if skip_kind == "unreadable":
            problems.append(
                f"{decomposition_path}: {owner.name} has a mark that cannot be read "
                f"statically, so it may not run and cannot own projection_rows"
            )
            continue
        if skip_kind is not None:
            if skip_kind == "xfail":
                consequence = (
                    "an expected failure hides a regression and cannot own "
                    "projection_rows"
                )
            elif skip_kind == "skipif-unknown":
                consequence = (
                    "the condition cannot be read statically; the test is "
                    "conditionally marked and may not run, and cannot own "
                    "projection_rows"
                )
            else:
                consequence = "it may never run and cannot own projection_rows"
            problems.append(
                f"{decomposition_path}: {owner.name} is marked with "
                f"{skip_mark}, so {consequence}"
            )
            continue
        owner_bound_names = _own_bound_names(owner)
        owner_catcher_aliases = _catcher_aliases(decomposition_tree, owner)
        owner_calls = _owner_calls_pin(decomposition_tree, owner)
        if owner_calls is None:
            rows_receiver: str | None = None
            calls_position = (0, 0)
            receiver_ok = False
        else:
            calls_assert, rows_receiver = owner_calls
            calls_position = (
                calls_assert.lineno or 0,
                calls_assert.col_offset,
            )
            receiver_ok = _receiver_derived_from_scenario(
                owner,
                rows_receiver,
                calls_position,
                _scenario_argument_names(owner),
            )

        def rows_pin(node: ast.Assert) -> bool:
            """True when the rows assert reads the calls receiver and is not rebound."""
            if not receiver_ok:
                return False
            if not _pins_projection_rows(
                node, owner_bound_names, rows_receiver
            ):
                return False
            rows_position = (node.lineno or 0, node.col_offset)
            return not _rebound_between(
                owner, rows_receiver, calls_position, rows_position
            )

        unproven_rows: set[int] = set()
        swallowed_ids = _swallowed_asserts(
            owner, owner_catcher_aliases, unproven_rows
        )
        swallowed_rows = [
            node
            for node in ast.walk(owner)
            if isinstance(node, ast.Assert)
            and id(node) in swallowed_ids
            and rows_pin(node)
        ]
        # Only an assert still on the reachable path can be a guarded pin. An
        # assert after a definite exit is dead, not dynamic, and gets the
        # "pins projection_calls but not projection_rows" message instead.
        reachable_rows = {
            id(node)
            for node in _walk_own(owner.body, aliases=decomposition_aliases)
            if isinstance(node, ast.Assert)
        }
        dynamic_rows = [
            node
            for node in _dynamic_guarded_asserts(owner, decomposition_guard_fields)
            if id(node) in reachable_rows
            and rows_pin(node)
        ]
        # The two sentences are decided per assert, not per owner. A definite
        # catcher keeps the catching sentence even when another assert in the
        # same owner is only unproven, and the catching fact is reported first
        # because it is the exact one.
        definite_rows = [
            node for node in swallowed_rows if id(node) not in unproven_rows
        ]
        unproven_rows_present = [
            node for node in swallowed_rows if id(node) in unproven_rows
        ]
        if definite_rows:
            problems.append(
                f"{decomposition_path}: {owner.name}'s projection_rows assert is "
                f"inside a handler or suppress context that catches its failure, so "
                f"it cannot pin the row"
            )
        if unproven_rows_present:
            problems.append(
                f"{decomposition_path}: {owner.name}'s projection_rows assert is "
                f"inside a context whose builtin manager cannot be shown to be "
                f"the builtin, because the module mentions the builtins "
                f"namespace, so it cannot be proven not to catch the failure and "
                f"cannot pin the row"
            )
        elif not swallowed_rows and dynamic_rows:
            problems.append(
                f"{decomposition_path}: {owner.name}'s projection_rows assert is "
                f"behind a condition that cannot be read statically, so it may not "
                f"run and cannot pin the row"
            )
        elif not swallowed_rows and not any(
            rows_pin(node)
            for node in _own_body_asserts(
                owner,
                decomposition_aliases,
                decomposition_guard_fields,
                owner_catcher_aliases,
            )
        ):
            problems.append(
                f"{decomposition_path}: {owner.name} pins projection_calls but not "
                f"projection_rows; a second test cannot lend its key"
            )
        if not _parametrized_over_scenarios(owner):
            reason = _scenarios_table_reason(owner)
            if reason is not None:
                problems.append(
                    f"{decomposition_path}: {owner.name} asserts the scenario "
                    f"projection_calls but its parametrize table {reason}"
                )
            else:
                problems.append(
                    f"{decomposition_path}: {owner.name} asserts the scenario "
                    f"projection_calls but its parametrize table does not reference "
                    f"SCENARIOS, so the control row never runs in the owner"
                )

    controls = _scenario_calls(decomposition_tree, "report-baseline-edge-four-object")
    if len(controls) > 1:
        problems.append(
            f"{decomposition_path}: more than one report-baseline-edge-four-object "
            f"scenario, so the guard cannot tell which row runs"
        )
    control = controls[0] if controls else None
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
        control_mark = _control_row_mark(decomposition_tree)
        if control_mark == UNREADABLE_ROW_MARK:
            problems.append(
                f"{decomposition_path}: a control-row param mark cannot be read "
                f"statically, so the row pin cannot be verified"
            )
        elif control_mark is not None:
            problems.append(
                f"{decomposition_path}: the four-object control row is marked with "
                f"{control_mark}, so its row pin never runs"
            )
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
    rather than ignored. An assert whose failure a handler or `suppress` context
    catches never fails the test, so the scale reader must not count it either:
    a swallowed total, split literal or digest is not a pin, while a handler
    that cannot catch `AssertionError` leaves the assert live.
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

    # A compound comparison is a deliberate fail-closed refusal.
    compound = pin_problems(
        COMPOUND_SCALE_PIN_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert compound == [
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
        "but its parametrize table uses the OTHER_SCENARIOS table, not SCENARIOS, "
        "so the control row never runs in the owner"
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
        OWNER_ATTRIBUTE_READ_ROWS_SOURCE,
    ):
        weak_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert weak_rows == [owner_rows_message]

    # A counts read owns nothing when its receiver is a name the owning test
    # never bound, nor when it is a different local object from the one the
    # calls tie reads, nor when that name is rebound between the two asserts.
    for source in (
        OWNER_OTHER_COUNTS_ROWS_SOURCE,
        OWNER_MODULE_COUNTS_ROWS_SOURCE,
        OWNER_ROWS_OTHER_RECEIVER_SOURCE,
        OWNER_ROWS_HEAD_REBOUND_SOURCE,
        OWNER_ROWS_BEFORE_CALLS_REBIND_SOURCE,
        OWNER_DECOY_RECEIVER_ROWS_SOURCE,
        OWNER_DECOY_HEAD_BEFORE_TIE_ROWS_SOURCE,
        OWNER_DECOY_SAME_LINE_REBIND_SOURCE,
        OWNER_ROWS_IMPORT_REBIND_SOURCE,
        OWNER_ROWS_FROM_IMPORT_REBIND_SOURCE,
        OWNER_ROWS_DEF_REBIND_SOURCE,
        OWNER_ROWS_CLASS_REBIND_SOURCE,
        OWNER_ROWS_MATCH_MAPPING_REBIND_SOURCE,
        OWNER_ROWS_COMP_WALRUS_REBIND_SOURCE,
        OWNER_ROWS_DEF_DEFAULT_REBIND_SOURCE,
        OWNER_ROWS_DECORATOR_REBIND_SOURCE,
        OWNER_ROWS_CLASS_BASE_REBIND_SOURCE,
        OWNER_ROWS_LAMBDA_DEFAULT_REBIND_SOURCE,
    ):
        foreign_counts = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert foreign_counts == [owner_rows_message]

    # A helper that takes no scenario argument is not provenance. The calls tie
    # still selects the decoy receiver, and the rows gate refuses it.
    decoy_no_argument = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_DECOY_NO_ARGUMENT_TIE_SOURCE,
        "decomposition_fixture.py",
    )
    assert decoy_no_argument == [owner_rows_message]

    # A parameter and the `.get` spelling on it are the same bound read.
    for source in (
        VALID_DECOMPOSITION_SOURCE,
        OWNER_GET_ROWS_SOURCE,
    ):
        bound_counts = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert bound_counts == []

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
    # forms: an equality at the top level of the owner's own assert. A local
    # helper that receives the scenario is trusted provenance, so a forwarded
    # scenario stays accepted even though `head` is not a parameter.
    for source in (
        OWNER_SCENARIO_FIELD_ROWS_SOURCE,
        VALID_DECOMPOSITION_SOURCE,
        OWNER_DECOY_SCENARIO_PROVENANCE_SOURCE,
    ):
        strong_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert strong_rows == []

    # A skipped test may never run, so it cannot own the scenario row. The guard
    # names the marker instead of accepting the pin.
    skipped_owner = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_SKIP_SOURCE,
        "decomposition_fixture.py",
    )
    assert skipped_owner == [
        "decomposition_fixture.py: test_rows is marked with pytest.mark.skip, so "
        "it may never run and cannot own projection_rows"
    ]

    # A dynamic skipif may not run, but it is not an unconditional skip, so the
    # report says the test is conditionally marked.
    conditional_owner_message = (
        "decomposition_fixture.py: test_rows is marked with pytest.mark.skipif, so "
        "the condition cannot be read statically; the test is conditionally marked "
        "and may not run, and cannot own projection_rows"
    )
    for source in (OWNER_SKIPIF_SOURCE, OWNER_SKIPIF_DYNAMIC_KEYWORD_SOURCE):
        conditional_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert conditional_owner == [conditional_owner_message]

    # A statically false skipif proves the test runs, so the owner is accepted.
    for source in (OWNER_SKIPIF_FALSE_SOURCE, OWNER_SKIPIF_FALSE_KEYWORD_SOURCE):
        false_skipif_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert false_skipif_owner == []

    skipif_true_owner = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_SKIPIF_TRUE_SOURCE,
        "decomposition_fixture.py",
    )
    assert skipif_true_owner == [
        "decomposition_fixture.py: test_rows is marked with pytest.mark.skipif, so "
        "it may never run and cannot own projection_rows"
    ]

    rebound_exception = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_VALUE_ERROR_REBOUND_SOURCE,
        "decomposition_fixture.py",
    )
    assert rebound_exception == [
        "decomposition_fixture.py: an exception name used by the handler analysis "
        "is rebound, so a swallowing handler cannot be ruled out"
    ]

    # A bare `@skip` is the same skip, and the report repeats the decorator as
    # written instead of inventing a `pytest.mark.` prefix.
    bare_skip_owner = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_BARE_SKIP_SOURCE,
        "decomposition_fixture.py",
    )
    assert bare_skip_owner == [
        "decomposition_fixture.py: test_rows is marked with skip, so it may "
        "never run and cannot own projection_rows"
    ]

    # An xfail is not an owner in either form: run=False never runs the body,
    # and the plain form turns a failing pin into an expected failure.
    for source in (OWNER_XFAIL_SOURCE, OWNER_XFAIL_RUN_FALSE_SOURCE):
        xfail_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert xfail_owner == [
            "decomposition_fixture.py: test_rows is marked with "
            "pytest.mark.xfail, so an expected failure hides a regression and "
            "cannot own projection_rows"
        ]

    owner_param_alias = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_PARAMETRIZE_ALIAS_SOURCE,
        "decomposition_fixture.py",
    )
    assert owner_param_alias == [
        "decomposition_fixture.py: test_rows is marked with pytest.mark.skip, so "
        "it may never run and cannot own projection_rows"
    ]
    scale_param_alias = pin_problems(
        SCALE_PARAMETRIZE_ALIAS_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert scale_param_alias == [
        "scale_fixture.py: test_full_set_baseline_250_rows is marked with "
        "pytest.mark.skip, so it may never run and cannot pin the read total"
    ]
    getattr_xfail = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_GETATTR_XFAIL_SOURCE,
        "decomposition_fixture.py",
    )
    assert getattr_xfail == [
        "decomposition_fixture.py: test_rows is marked with pytest.mark.xfail, so "
        "an expected failure hides a regression and cannot own projection_rows"
    ]

    # `parametrize(marks=...)` is rejected by current pytest at collection; the
    # guard reads it conservatively anyway, so the owner is never accepted
    # through a mark it cannot see.
    parametrize_skip_owner = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_PARAMETRIZE_SKIP_SOURCE,
        "decomposition_fixture.py",
    )
    assert parametrize_skip_owner == [
        "decomposition_fixture.py: test_rows is marked with "
        "pytest.mark.skip, so it may never run and cannot own projection_rows"
    ]

    # A module-level `pytestmark` skip applies to every test, so no collected
    # test can own the row. The report names the skipped module rather than a
    # missing assert in one function.
    for source in (OWNER_MODULE_SKIP_SOURCE, OWNER_MODULE_SKIP_LIST_SOURCE):
        module_skip_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert module_skip_owner == [
            "decomposition_fixture.py: the module is skipped by a module-level "
            "pytest.mark.skip, so no collected test can own projection_rows"
        ]

    for source in (
        OWNER_MODULE_CLASS_SKIP_SOURCE,
        OWNER_MODULE_DEFAULT_SKIP_SOURCE,
        OWNER_MODULE_DEL_TARGET_SKIP_SOURCE,
    ):
        module_exit_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert module_exit_owner == [
            "decomposition_fixture.py: the module is skipped by a module-level "
            "pytest.skip, so no collected test can own projection_rows"
        ]
    disabled_scale = pin_problems(
        SCALE_MODULE_TEST_FALSE_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert disabled_scale == [
        "scale_fixture.py: the module sets __test__ to a false value, so pytest "
        "collects nothing and no pins can be verified"
    ]
    for source in (
        SCALE_CLASS_SLICE_THEN_LOCAL_SOURCE,
        SCALE_LAMBDA_APPEND_SOURCE,
        SCALE_CLASS_LOCAL_LISTCOMP_SOURCE,
        SCALE_CLASS_LOCAL_IF_DEF_SOURCE,
        SCALE_HELPER_COMP_STORE_SOURCE,
        SCALE_PYTESTMARK_GLOBALS_ITEM_APPEND_SOURCE,
        SCALE_MODULE_IF_CLASS_APPEND_SOURCE,
        SCALE_HELPER_LOCAL_NESTED_GLOBAL_SOURCE,
        SCALE_PYTESTMARK_WALRUS_ASSIGN_SOURCE,
        SCALE_PYTESTMARK_SETATTR_CONCAT_SOURCE,
    ):
        scale_mark_mutation = pin_problems(
            source,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert scale_mark_mutation == [
            "scale_fixture.py: the module-level pytestmark cannot be read "
            "statically, so the scale read-total pins cannot be verified"
        ]
    scale_class_append = pin_problems(
        SCALE_CLASS_APPEND_PYTESTMARK_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert scale_class_append == [
        "scale_fixture.py: the module-level pytestmark cannot be read statically, "
        "so the scale read-total pins cannot be verified"
    ]
    scale_helper_globals = pin_problems(
        SCALE_HELPER_GLOBALS_TEST_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert scale_helper_globals == [
        "scale_fixture.py: the module-level __test__ flag cannot be read "
        "statically, so pytest may collect nothing and no pins can be verified"
    ]
    # A return after a breaking loop may end the test before the digest assert,
    # so the scale total is refused, matching the owner reader. A continue in a
    # handler leaves the break reachable, so that shape stays accepted.
    scale_break_reject = pin_problems(
        SCALE_TRY_RETURN_BREAK_REJECTS_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert scale_break_reject == [
        "scale_fixture.py: variants ['identical', 're-pathed'] all pin "
        "output_bytes=161424 and no digest column is asserted, so the digests "
        "are never compared"
    ]
    scale_continue_accept = pin_problems(
        SCALE_TRY_CONTINUE_ACCEPT_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert scale_continue_accept == []
    scale_setdefault = pin_problems(
        SCALE_PYTESTMARK_SETDEFAULT_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert scale_setdefault == [
        "scale_fixture.py: the module-level pytestmark cannot be read statically, "
        "so the scale read-total pins cannot be verified"
    ]
    disabled_scale_import = pin_problems(
        SCALE_IMPORTLIB_AS_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert disabled_scale_import == [
        "scale_fixture.py: the module-level __test__ flag cannot be read "
        "statically, so pytest may collect nothing and no pins can be verified"
    ]
    disabled_scale_handle = pin_problems(
        SCALE_MODULE_HANDLE_ATTR_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert disabled_scale_handle == [
        "scale_fixture.py: the module-level __test__ flag cannot be read "
        "statically, so pytest may collect nothing and no pins can be verified"
    ]
    disabled_scale_zero = pin_problems(
        SCALE_MODULE_TEST_ZERO_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert disabled_scale_zero == [
        "scale_fixture.py: the module sets __test__ to a false value, so pytest "
        "collects nothing and no pins can be verified"
    ]
    duplicate_control = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_CONTROL_DUPLICATE_SOURCE,
        "decomposition_fixture.py",
    )
    assert duplicate_control == [
        "decomposition_fixture.py: more than one "
        "report-baseline-edge-four-object scenario, so the guard cannot tell "
        "which row runs"
    ]
    for source in (
        OWNER_SETATTR_PYTESTMARK_SOURCE,
        OWNER_UPDATE_PYTESTMARK_SOURCE,
        OWNER_EXEC_PYTESTMARK_SOURCE,
        OWNER_MODULE_HANDLE_PYTESTMARK_SOURCE,
        OWNER_IMPORTLIB_ALIAS_HANDLE_SOURCE,
        OWNER_IF_HANDLE_PYTESTMARK_SOURCE,
        OWNER_HELPER_GLOBAL_PYTESTMARK_SOURCE,
        OWNER_PYTESTMARK_SETDEFAULT_SOURCE,
        OWNER_PYTESTMARK_SETITEM_SOURCE,
        OWNER_PYTESTMARK_UPDATE_SPLAT_SOURCE,
        OWNER_PYTESTMARK_HANDLE_SETDEFAULT_SOURCE,
        OWNER_PYTESTMARK_GETATTR_APPEND_SOURCE,
        OWNER_HELPER_GLOBAL_PYTESTMARK_ASSIGN_SOURCE,
        OWNER_CLASS_GLOBAL_PYTESTMARK_SOURCE,
        OWNER_CLASS_APPEND_PYTESTMARK_SOURCE,
        OWNER_CLASS_EXTEND_PYTESTMARK_SOURCE,
        OWNER_CLASS_SUBSCRIPT_PYTESTMARK_SOURCE,
        OWNER_CLASS_SLICE_PYTESTMARK_SOURCE,
        OWNER_HELPER_GLOBALS_PYTESTMARK_SOURCE,
        OWNER_PYTESTMARK_GLOBALS_ITEM_APPEND_SOURCE,
        OWNER_PYTESTMARK_GLOBALS_GET_APPEND_SOURCE,
        OWNER_PYTESTMARK_GLOBALS_CONCAT_APPEND_SOURCE,
        OWNER_PYTESTMARK_VARS_ITEM_APPEND_SOURCE,
        OWNER_CLASS_LOCAL_GLOBALS_ITEM_APPEND_SOURCE,
        OWNER_MODULE_IF_CLASS_APPEND_SOURCE,
        OWNER_MODULE_IF_HELPER_APPEND_SOURCE,
        OWNER_MODULE_TRY_HELPER_APPEND_SOURCE,
        OWNER_HELPER_LOCAL_NESTED_GLOBAL_SOURCE,
        OWNER_PYTESTMARK_WALRUS_ASSIGN_SOURCE,
        OWNER_PYTESTMARK_WALRUS_COMP_SOURCE,
        OWNER_PYTESTMARK_WALRUS_DEFAULT_SOURCE,
        OWNER_PYTESTMARK_WALRUS_DECORATOR_SOURCE,
        OWNER_PYTESTMARK_DEFAULT_APPEND_SOURCE,
        OWNER_PYTESTMARK_DECORATOR_APPEND_SOURCE,
        OWNER_PYTESTMARK_MATCH_CAPTURE_SOURCE,
        OWNER_PYTESTMARK_MATCH_STAR_SOURCE,
        OWNER_PYTESTMARK_SETATTR_CONCAT_SOURCE,
        OWNER_PYTESTMARK_TYPE_SETATTR_SOURCE,
        OWNER_CLASS_SLICE_THEN_LOCAL_SOURCE,
        OWNER_CLASS_APPEND_THEN_LOCAL_SOURCE,
        OWNER_CLASS_AUGASSIGN_SOURCE,
        OWNER_CLASS_SELF_THEN_APPEND_SOURCE,
        OWNER_CLASS_BASE_EXPR_SOURCE,
        OWNER_CLASS_DECORATOR_EXPR_SOURCE,
        OWNER_CLASS_NESTED_APPEND_SOURCE,
        OWNER_METHOD_DEFAULT_APPEND_SOURCE,
        OWNER_LAMBDA_APPEND_SOURCE,
        OWNER_CLASS_METHOD_CALLED_APPEND_SOURCE,
        OWNER_CLASS_LOCAL_LISTCOMP_SOURCE,
        OWNER_CLASS_LOCAL_GENEXP_SOURCE,
        OWNER_CLASS_LOCAL_LAMBDA_SOURCE,
        OWNER_CLASS_LOCAL_METHOD_SOURCE,
        OWNER_CLASS_LOCAL_NESTED_CLASS_SOURCE,
        OWNER_CLASS_LOCAL_DEL_APPEND_SOURCE,
        OWNER_CLASS_LOCAL_IF_DEF_SOURCE,
        OWNER_CLASS_LOCAL_TRY_DEF_SOURCE,
        OWNER_CLASS_LOCAL_IF_CLASS_SOURCE,
        OWNER_CLASS_LOCAL_IF_DEL_SOURCE,
        OWNER_CLASS_DEL_TUPLE_SOURCE,
        OWNER_CLASS_DEL_LIST_SOURCE,
        OWNER_HELPER_COMP_STORE_SOURCE,
        OWNER_HELPER_NESTED_DEF_STORE_SOURCE,
        OWNER_HELPER_NESTED_CLASS_STORE_SOURCE,
    ):
        injected_mark = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert injected_mark == [
            "decomposition_fixture.py: the module-level pytestmark cannot be read "
            "statically, so no collected test can be shown to own projection_rows"
        ]
    control_row_mark = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_CONTROL_ROW_SKIP_SOURCE,
        "decomposition_fixture.py",
    )
    assert control_row_mark == [
        "decomposition_fixture.py: the four-object control row is marked with "
        "pytest.mark.skip, so its row pin never runs"
    ]

    nested_scale = pin_problems(
        SCALE_NESTED_DEF_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert nested_scale == [
        "scale_fixture.py: no test_full_set_baseline_250_rows to guard"
    ]
    nested_rebind = pin_problems(
        SCALE_NESTED_DEF_REBIND_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert nested_rebind == [
        "scale_fixture.py: test_full_set_baseline_250_rows is rebound, deleted "
        "or marked after its definition, so its pins cannot be verified"
    ]
    async_scale = pin_problems(
        SCALE_ASYNC_DEF_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert async_scale == [
        "scale_fixture.py: test_full_set_baseline_250_rows is async, so pytest "
        "cannot run it without an async plugin and its pins cannot be verified"
    ]
    for source in (
        SCALE_REBOUND_SKIP_SOURCE,
        SCALE_FOR_TARGET_SOURCE,
        SCALE_GLOBAL_DEL_SOURCE,
        SCALE_SYSMODULES_ATTR_SOURCE,
        SCALE_NAMESPACE_HANDLE_SOURCE,
    ):
        rebound_scale = pin_problems(
            source,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert rebound_scale == [
            "scale_fixture.py: test_full_set_baseline_250_rows is rebound, deleted "
            "or marked after its definition, so its pins cannot be verified"
        ]
    disabled_owner = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_MODULE_TEST_FALSE_SOURCE,
        "decomposition_fixture.py",
    )
    assert disabled_owner == [
        "decomposition_fixture.py: the module sets __test__ to a false value, "
        "so pytest collects nothing and no pins can be verified"
    ]
    for source in OWNER_MODULE_TEST_FALSY_SOURCES:
        falsy_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert falsy_owner == [
            "decomposition_fixture.py: the module sets __test__ to a false value, "
            "so pytest collects nothing and no pins can be verified"
        ]
    for source in (
        OWNER_MODULE_TEST_TUPLE_SOURCE,
        OWNER_MODULE_TEST_WALRUS_SOURCE,
        OWNER_MODULE_TEST_IF_SOURCE,
        OWNER_MODULE_TEST_GLOBALS_SOURCE,
        OWNER_MODULE_TEST_UPDATE_SOURCE,
        OWNER_MODULE_TEST_SETATTR_SOURCE,
        OWNER_MODULE_TEST_EXEC_SOURCE,
        OWNER_MODULE_TEST_IMPORT_SOURCE,
        OWNER_MODULE_HANDLE_ATTR_SOURCE,
        OWNER_MODULE_IMPORTLIB_ATTR_SOURCE,
        OWNER_MODULE_SYSMODULES_ALIAS_ATTR_SOURCE,
        OWNER_IMPORTLIB_FROM_SOURCE,
        OWNER_IMPORTLIB_AS_SOURCE,
        OWNER_IF_HANDLE_ATTR_SOURCE,
        OWNER_TRY_HANDLE_ATTR_SOURCE,
        OWNER_FOR_HANDLE_ATTR_SOURCE,
        OWNER_WITH_HANDLE_ATTR_SOURCE,
        OWNER_TUPLE_HANDLE_ATTR_SOURCE,
        OWNER_CLASS_GLOBAL_TEST_SOURCE,
        OWNER_HELPER_GLOBALS_TEST_SOURCE,
        OWNER_HELPER_LOCAL_NESTED_GLOBAL_TEST_SOURCE,
        OWNER_TEST_SETATTR_CONCAT_SOURCE,
        OWNER_MODULES_GET_ATTR_SOURCE,
        OWNER_IF_HANDLE_SETATTR_SOURCE,
        OWNER_MATCH_HANDLE_ATTR_SOURCE,
        OWNER_HELPER_HANDLE_ATTR_SOURCE,
        OWNER_GETATTR_MODULES_ATTR_SOURCE,
        OWNER_GETATTR_GET_ATTR_SOURCE,
        OWNER_IFEXP_HANDLE_ATTR_SOURCE,
        OWNER_OR_HANDLE_ATTR_SOURCE,
        OWNER_LIST_HANDLE_ATTR_SOURCE,
        OWNER_NEXT_ITER_HANDLE_ATTR_SOURCE,
    ):
        unreadable_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert unreadable_owner == [
            "decomposition_fixture.py: the module-level __test__ flag cannot be "
            "read statically, so pytest may collect nothing and no pins can be "
            "verified"
        ]
    helper_global_test = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_HELPER_GLOBAL_TEST_SOURCE,
        "decomposition_fixture.py",
    )
    assert helper_global_test == [
        "decomposition_fixture.py: the module-level __test__ flag cannot be read "
        "statically, so pytest may collect nothing and no pins can be verified"
    ]
    shadowed_base = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_SHADOWED_BASE_EXCEPTION_SOURCE,
        "decomposition_fixture.py",
    )
    assert shadowed_base == [
        "decomposition_fixture.py: BaseException is rebound, so an except "
        "BaseException cannot be trusted to catch a skip"
    ]
    local_pytestmark = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_LOCAL_PYTESTMARK_CONTROL_SOURCE,
        "decomposition_fixture.py",
    )
    assert local_pytestmark == []
    scale_helper_global = pin_problems(
        SCALE_HELPER_GLOBAL_TEST_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert scale_helper_global == [
        "scale_fixture.py: the module-level __test__ flag cannot be read "
        "statically, so pytest may collect nothing and no pins can be verified"
    ]
    truthy_owner = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_MODULE_TEST_TRUE_SOURCE,
        "decomposition_fixture.py",
    )
    assert truthy_owner == []
    for source in (
        OWNER_REBOUND_SKIP_SOURCE,
        OWNER_DELETED_SOURCE,
        OWNER_DISABLED_TEST_SOURCE,
        OWNER_PYTESTMARK_ATTR_SOURCE,
        OWNER_APPEND_PYTESTMARK_SOURCE,
        OWNER_SETATTR_TEST_SOURCE,
        OWNER_FOR_TARGET_SOURCE,
        OWNER_WALRUS_REBIND_SOURCE,
        OWNER_CLASS_BODY_REBIND_SOURCE,
        OWNER_GLOBAL_DEL_SOURCE,
        OWNER_DEFAULT_REBIND_SOURCE,
        OWNER_GLOBALS_ACCESS_SOURCE,
        OWNER_SYSMODULES_ATTR_SOURCE,
        OWNER_IMPORT_ALIAS_REBIND_SOURCE,
        OWNER_STAR_IMPORT_SOURCE,
        OWNER_FUNC_GLOBALS_SOURCE,
        OWNER_CLASS_NAME_REBIND_SOURCE,
        OWNER_LOCALS_ACCESS_SOURCE,
        OWNER_SYS_MODULES_IMPORT_SOURCE,
        OWNER_WITH_TARGET_REBIND_SOURCE,
        OWNER_MATCH_TARGET_REBIND_SOURCE,
        OWNER_EXEC_REBIND_SOURCE,
        OWNER_NESTED_DEF_REBIND_SOURCE,
        OWNER_CLASS_DECORATOR_REBIND_SOURCE,
        OWNER_NAMESPACE_HANDLE_SOURCE,
        OWNER_MODULE_HANDLE_SOURCE,
        OWNER_IMPORTLIB_HANDLE_SOURCE,
    ):
        rebound_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert rebound_owner == [
            "decomposition_fixture.py: test_rows is rebound, deleted or marked "
            "after its definition, so its pins cannot be verified"
        ]

    # A module mark on the scale fixture hides the read-total pins.
    skipped_scale = pin_problems(
        SKIPPED_SCALE_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert skipped_scale == [
        "scale_fixture.py: the module is skipped by a module-level "
        "pytest.mark.skip, so the scale read-total pins cannot be verified"
    ]
    xfailed_scale_module = pin_problems(
        XFAILED_SCALE_MODULE_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert xfailed_scale_module == [
        "scale_fixture.py: the module is marked expected to fail by a module-level "
        "pytest.mark.xfail, so an expected failure hides a regression and the "
        "scale read-total pins cannot be verified"
    ]

    # A decorator mark on the scale function disables its pins just as a
    # module mark does.
    skipped_scale_function = pin_problems(
        SKIPPED_SCALE_FUNCTION_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert skipped_scale_function == [
        "scale_fixture.py: test_full_set_baseline_250_rows is marked with "
        "pytest.mark.skip, so it may never run and cannot pin the read total"
    ]
    for source, mark in (
        (SCALE_ROW_ALIAS_SKIP_SOURCE, "pytest.mark.skip"),
        (SCALE_ROW_GETATTR_SKIP_SOURCE, "pytest.mark.skip"),
    ):
        alias_row = pin_problems(
            source,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert alias_row == [
            f"scale_fixture.py: the 'identical' row in "
            f"test_full_set_baseline_250_rows is marked with {mark}, so its pin "
            f"never runs"
        ]
    star_row = pin_problems(
        SCALE_ROW_STAR_MARKS_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert star_row == [
        "scale_fixture.py: the 'identical' row in test_full_set_baseline_250_rows "
        "has a mark that cannot be read statically, so its pin cannot be verified"
    ]
    list_row = pin_problems(
        SCALE_ROW_LIST_SKIP_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert list_row == [
        "scale_fixture.py: the 'identical' row in test_full_set_baseline_250_rows "
        "has a mark that cannot be read statically, so its pin cannot be verified"
    ]
    for source in (
        SCALE_CLASS_BODY_SKIP_SOURCE,
        SCALE_DEF_DEFAULT_SKIP_SOURCE,
        SCALE_TRY_BASE_RETURN_SKIP_SOURCE,
        SCALE_TRY_ELSE_SKIP_SOURCE,
        SCALE_FOR_ELSE_SKIP_SOURCE,
        SCALE_FOR_DEAD_BREAK_RETURN_SOURCE,
        SCALE_WHILE_DEAD_BREAK_SKIP_SOURCE,
        SCALE_TRY_SKIP_EXCEPT_FAILED_SOURCE,
        SCALE_FOR_ASSIGN_EXIT_BREAK_SOURCE,
        SCALE_WHILE_ASSIGN_EXIT_BREAK_SOURCE,
        SCALE_FOR_TRY_SKIP_EXCEPT_VALUE_BREAK_SOURCE,
        SCALE_TRY_LITERAL_EMPTY_BREAK_ELSE_RETURN_SOURCE,
        SCALE_MATCH_FALSE_GUARD_BREAK_SOURCE,
        SCALE_TRY_RETURN_BREAK_SOURCE,
    ):
        scale_exit = pin_problems(
            source,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert scale_exit == [
            "scale_fixture.py: variants ['identical', 're-pathed'] all pin "
            "output_bytes=161424 and no digest column is asserted, so the digests "
            "are never compared"
        ]
    control_star = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_CONTROL_STAR_MARKS_SOURCE,
        "decomposition_fixture.py",
    )
    assert control_star == [
        "decomposition_fixture.py: a control-row param mark cannot be read "
        "statically, so the row pin cannot be verified"
    ]
    control_alias = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_CONTROL_ALIAS_SOURCE,
        "decomposition_fixture.py",
    )
    assert control_alias == [
        "decomposition_fixture.py: a control-row param mark cannot be read "
        "statically, so the row pin cannot be verified"
    ]
    for source in (SCALE_ROW_SKIP_SOURCE, SCALE_ROW_XFAIL_SOURCE, SCALE_ROW_SKIPIF_SOURCE):
        row_marked = pin_problems(
            source,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert row_marked == [
            "scale_fixture.py: the 'identical' row in test_full_set_baseline_250_rows "
            "is marked with "
            + (
                "pytest.mark.skip"
                if source is SCALE_ROW_SKIP_SOURCE
                else "pytest.mark.xfail"
                if source is SCALE_ROW_XFAIL_SOURCE
                else "pytest.mark.skipif"
            )
            + ", so its pin never runs"
        ]
    xfailed_scale_function = pin_problems(
        XFAILED_SCALE_FUNCTION_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert xfailed_scale_function == [
        "scale_fixture.py: test_full_set_baseline_250_rows is marked with "
        "pytest.mark.xfail, so an expected failure hides a regression and cannot "
        "pin the read total"
    ]
    for source, mark, consequence in (
        (
            SCALE_ALIAS_SKIP_SOURCE,
            "pytest.mark.skip",
            "it may never run and cannot pin the read total",
        ),
        (
            SCALE_ALIAS_XFAIL_SOURCE,
            "pytest.mark.xfail",
            "an expected failure hides a regression and cannot pin the read total",
        ),
        (
            SCALE_ALIAS_SKIPIF_TRUE_SOURCE,
            "pytest.mark.skipif",
            "it may never run and cannot pin the read total",
        ),
    ):
        alias_scale_function = pin_problems(
            source,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert alias_scale_function == [
            f"scale_fixture.py: test_full_set_baseline_250_rows is marked with "
            f"{mark}, so {consequence}"
        ]
    below_xfail = pin_problems(
        SCALE_BELOW_XFAIL_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert below_xfail == [
        "scale_fixture.py: test_full_set_baseline_250_rows is marked with "
        "pytest.mark.xfail, so an expected failure hides a regression and "
        "cannot pin the read total"
    ]
    for source in (
        SCALE_GETATTR_WITH_ARGS_SKIPIF_SOURCE,
        SCALE_DIRECT_WITH_ARGS_SKIPIF_SOURCE,
        SCALE_ALIAS_CALL_SOURCE,
        SCALE_ALIAS_WITH_ARGS_DECORATOR_SOURCE,
        SCALE_SKIPIF_CALL_CHAIN_SOURCE,
        SCALE_PARAMETRIZE_WITH_ARGS_ALIAS_SOURCE,
    ):
        chained_direct = pin_problems(
            source,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert chained_direct == [
            "scale_fixture.py: test_full_set_baseline_250_rows has a mark that "
            "cannot be read statically, so its pins cannot be verified"
        ]
    owner_chained = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_DIRECT_WITH_ARGS_SKIPIF_SOURCE,
        "decomposition_fixture.py",
    )
    assert owner_chained == [
        "decomposition_fixture.py: test_rows has a mark that cannot be read "
        "statically, so it may not run and cannot own projection_rows"
    ]
    chained_alias = pin_problems(
        SCALE_ALIAS_WITH_ARGS_SKIPIF_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert chained_alias == [
        "scale_fixture.py: test_full_set_baseline_250_rows has a mark that cannot "
        "be read statically, so its pins cannot be verified"
    ]
    splat_alias = pin_problems(
        SCALE_ALIAS_SKIPIF_SPLAT_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert splat_alias == [
        "scale_fixture.py: test_full_set_baseline_250_rows has a mark that cannot "
        "be read statically, so its pins cannot be verified"
    ]
    reassigned_alias = pin_problems(
        SCALE_ALIAS_REASSIGNED_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert reassigned_alias == [
        "scale_fixture.py: test_full_set_baseline_250_rows is marked with "
        "pytest.mark.skip, so it may never run and cannot pin the read total"
    ]
    for source in (OWNER_HELPERS_ATTR_SOURCE, OWNER_HELPERS_CALL_SOURCE):
        helpers_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert helpers_owner == [
            "decomposition_fixture.py: test_rows has a mark that cannot be read "
            "statically, so it may not run and cannot own projection_rows"
        ]
    alias_owner = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_ALIAS_SKIP_SOURCE,
        "decomposition_fixture.py",
    )
    assert alias_owner == [
        "decomposition_fixture.py: test_rows is marked with pytest.mark.skip, so "
        "it may never run and cannot own projection_rows"
    ]

    # A module xfail marks every test as expected to fail, so a failing rows
    # pin would not fail the suite.
    for source in (OWNER_MODULE_XFAIL_SOURCE, OWNER_MODULE_XFAIL_LIST_SOURCE):
        module_xfail_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert module_xfail_owner == [
            "decomposition_fixture.py: the module is marked expected to fail by a "
            "module-level pytest.mark.xfail, so an expected failure hides a "
            "regression and no collected test can own projection_rows"
        ]

    # A module skipif hides the tests only when its condition is true.
    module_skipif_true = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_MODULE_SKIPIF_TRUE_SOURCE,
        "decomposition_fixture.py",
    )
    assert module_skipif_true == [
        "decomposition_fixture.py: the module is skipped by a module-level "
        "pytest.mark.skipif, so no collected test can own projection_rows"
    ]
    module_skipif_false = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_MODULE_SKIPIF_FALSE_SOURCE,
        "decomposition_fixture.py",
    )
    assert module_skipif_false == []
    reassigned_module = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_MODULE_SKIP_THEN_SCALE_SOURCE,
        "decomposition_fixture.py",
    )
    assert reassigned_module == []
    annotation_reset = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_MODULE_ANNOTATION_RESET_SOURCE,
        "decomposition_fixture.py",
    )
    assert annotation_reset == [
        "decomposition_fixture.py: the module is skipped by a module-level "
        "pytest.mark.skip, so no collected test can own projection_rows"
    ]
    dynamic_skipif = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_MODULE_DYNAMIC_SKIPIF_SOURCE,
        "decomposition_fixture.py",
    )
    assert dynamic_skipif == []
    for source in (
        OWNER_MODULE_SKIPIF_NO_CONDITION_SOURCE,
        OWNER_MODULE_SKIPIF_KEYWORD_TRUE_SOURCE,
        OWNER_MODULE_SKIPIF_MULTI_SOURCE,
    ):
        unconditional_skipif = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert unconditional_skipif == [
            "decomposition_fixture.py: the module is skipped by a module-level "
            "pytest.mark.skipif, so no collected test can own projection_rows"
        ]
    for source in (
        OWNER_MARK_WITH_ARGS_SOURCE,
        OWNER_MODULE_SKIP_CALL_SOURCE,
        OWNER_MODULE_SKIP_IF_SOURCE,
        OWNER_MODULE_SKIP_TRY_SOURCE,
    ):
        named_mark = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        mark = "pytest.mark.skip" if source == OWNER_MARK_WITH_ARGS_SOURCE else "pytest.skip"
        assert named_mark == [
            f"decomposition_fixture.py: the module is skipped by a module-level "
            f"{mark}, so no collected test can own projection_rows"
        ]
    xfail_with_args = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_XFAIL_WITH_ARGS_SOURCE,
        "decomposition_fixture.py",
    )
    assert xfail_with_args == [
        "decomposition_fixture.py: test_rows is marked with pytest.mark.xfail, so "
        "an expected failure hides a regression and cannot own projection_rows"
    ]
    local_mark = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_MODULE_LOCAL_MARK_SOURCE,
        "decomposition_fixture.py",
    )
    assert local_mark == []
    for source in (
        OWNER_MODULE_SKIPIF_STAR_SOURCE,
        OWNER_MODULE_SKIPIF_SPLAT_SOURCE,
        OWNER_MODULE_SKIPIF_WITH_ARGS_SOURCE,
    ):
        unreadable_skipif = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert unreadable_skipif == [
            "decomposition_fixture.py: the module-level pytestmark cannot be read "
            "statically, so no collected test can be shown to own projection_rows"
        ]
    for source in (OWNER_MODULE_APPEND_SOURCE, OWNER_MODULE_EXTEND_SOURCE):
        mutated_module = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert mutated_module == [
            "decomposition_fixture.py: the module-level pytestmark cannot be read "
            "statically, so no collected test can be shown to own projection_rows"
        ]

    # A module mark that cannot be read statically might hide every test, so
    # the guard reports it instead of assuming the module runs.
    for source in (
        OWNER_MODULE_ALIAS_SOURCE,
        OWNER_MODULE_CALL_SOURCE,
        OWNER_MODULE_ATTR_ALIAS_SOURCE,
        OWNER_MODULE_ATTR_CALL_SOURCE,
        OWNER_MODULE_IF_SOURCE,
        OWNER_MODULE_IMPORT_SOURCE,
        OWNER_MODULE_TUPLE_SOURCE,
    ):
        unreadable_module = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert unreadable_module == [
            "decomposition_fixture.py: the module-level pytestmark cannot be read "
            "statically, so no collected test can be shown to own projection_rows"
        ]

    # A bare skip, fail, `sys.exit` or `quit` before the rows assert always ends
    # the test; the assert after it is not on the reachable path.
    for source in (
        OWNER_IN_BODY_SKIP_SOURCE,
        OWNER_IN_BODY_FAIL_SOURCE,
        OWNER_IN_BODY_EXIT_SOURCE,
        OWNER_IN_BODY_QUIT_SOURCE,
        OWNER_IN_BODY_XFAIL_SOURCE,
        OWNER_IN_BODY_PYTEST_EXIT_SOURCE,
        OWNER_TRY_RETURN_SOURCE,
        OWNER_TRY_SKIP_SOURCE,
        OWNER_WITH_RETURN_SOURCE,
        OWNER_WHILE_TRUE_RETURN_SOURCE,
        OWNER_IF_COMPARE_SOURCE,
        OWNER_IF_BOOLOP_SOURCE,
        OWNER_IF_ARITH_SOURCE,
        OWNER_ALIAS_EXIT_SOURCE,
        OWNER_TRY_RETURN_BASE_SOURCE,
        OWNER_ALIAS_LOCAL_SOURCE,
        OWNER_ALIAS_IMPORT_SOURCE,
        OWNER_GETATTR_EXIT_SOURCE,
        OWNER_FOR_ONE_RETURN_SOURCE,
        OWNER_FOR_RANGE_ONE_RETURN_SOURCE,
        OWNER_FOR_RANGE_TWO_RETURN_SOURCE,
        OWNER_FOR_RANGE_STEP_RETURN_SOURCE,
        OWNER_FOR_RANGE_NEGATIVE_RETURN_SOURCE,
        OWNER_FOR_RANGE_TRUE_RETURN_SOURCE,
        OWNER_TWO_LEVEL_EXIT_SOURCE,
        OWNER_MODULE_ALIAS_LOCAL_SOURCE,
        OWNER_MODULE_ALIAS_IMPORT_SOURCE,
        OWNER_ASSIGN_SKIP_SOURCE,
        OWNER_ASSERT_SKIP_SOURCE,
        OWNER_TERNARY_SKIP_SOURCE,
        OWNER_ANN_ALIAS_EXIT_SOURCE,
        OWNER_ALIAS_CHAIN_EXIT_SOURCE,
        OWNER_IF_ALIAS_EXIT_SOURCE,
        OWNER_TRY_ALIAS_EXIT_SOURCE,
        OWNER_CHAINED_ALIAS_EXIT_SOURCE,
        OWNER_TUPLE_ALIAS_EXIT_SOURCE,
        OWNER_WALRUS_ALIAS_EXIT_SOURCE,
        OWNER_IF_TRUE_ALIAS_EXIT_SOURCE,
        OWNER_BREAK_ROWS_SOURCE,
        OWNER_CONTINUE_ROWS_SOURCE,
        OWNER_WHILE_BREAK_ROWS_SOURCE,
        OWNER_CLASS_BODY_SKIP_SOURCE,
        OWNER_CLASS_BASE_SKIP_SOURCE,
        OWNER_DEF_DEFAULT_SKIP_SOURCE,
        OWNER_DEF_DECORATOR_SKIP_SOURCE,
        OWNER_SUBSCRIPT_ASSIGN_SKIP_SOURCE,
        OWNER_SUBSCRIPT_AUGASSIGN_SKIP_SOURCE,
        OWNER_WITH_TARGET_SKIP_SOURCE,
        OWNER_DEL_TARGET_SKIP_SOURCE,
        OWNER_MATCH_GUARD_SKIP_SOURCE,
        OWNER_TRY_BASE_RETURN_SKIP_SOURCE,
        OWNER_TRY_BARE_RETURN_SKIP_SOURCE,
        OWNER_TRY_BASE_SKIP_SKIP_SOURCE,
        OWNER_TRY_MIXED_RETURN_SKIP_SOURCE,
        OWNER_TRY_ZERO_DIVISION_SKIP_SOURCE,
        OWNER_TRY_KEYBOARD_INTERRUPT_SKIP_SOURCE,
        OWNER_TRY_SYSTEM_EXIT_SKIP_SOURCE,
        OWNER_TRY_ATTRIBUTE_EXCEPTION_SKIP_SOURCE,
        OWNER_TRY_TUPLE_NONCATCH_SKIP_SOURCE,
        OWNER_TRY_ELSE_SKIP_SOURCE,
        OWNER_TRY_ELSE_RETURN_SOURCE,
        OWNER_TRY_ELSE_LITERAL_SKIP_SOURCE,
        OWNER_TRY_FILE_NOT_FOUND_SKIP_SOURCE,
        OWNER_TRY_STOP_ITERATION_SKIP_SOURCE,
        OWNER_FOR_ELSE_SKIP_SOURCE,
        OWNER_WHILE_ELSE_SKIP_SOURCE,
        OWNER_FOR_ELSE_RETURN_SOURCE,
        OWNER_FOR_DEAD_BREAK_RETURN_SOURCE,
        OWNER_FOR_DEAD_BREAK_SKIP_SOURCE,
        OWNER_WHILE_DEAD_BREAK_RETURN_SOURCE,
        OWNER_FOR_DEAD_BREAK_ELSE_SKIP_SOURCE,
        OWNER_TRY_SKIP_EXCEPT_FAILED_SOURCE,
        OWNER_TRY_SKIP_EXCEPT_EXIT_SOURCE,
        OWNER_TRY_FAIL_EXCEPT_SKIPPED_SOURCE,
        OWNER_TRY_SYS_EXIT_EXCEPT_OUTCOME_SOURCE,
        OWNER_FOR_ASSIGN_EXIT_BREAK_SOURCE,
        OWNER_FOR_ASSERT_EXIT_BREAK_SOURCE,
        OWNER_FOR_ALIAS_EXIT_BREAK_SOURCE,
        OWNER_FOR_IF_RETURN_BREAK_SOURCE,
        OWNER_FOR_IF_SKIP_BREAK_SOURCE,
        OWNER_FOR_WITH_RETURN_BREAK_SOURCE,
        OWNER_FOR_TRY_SKIP_BREAK_SOURCE,
        OWNER_WHILE_ASSIGN_EXIT_BREAK_SOURCE,
        OWNER_FOR_TRY_RETURN_EXCEPT_BASE_BREAK_SOURCE,
        OWNER_FOR_TRY_SKIP_EXCEPT_VALUE_BREAK_SOURCE,
        OWNER_FOR_TRY_RETURN_EXCEPT_EXC_PASS_ELSE_BREAK_SOURCE,
        OWNER_TRY_SKIP_EXCEPT_HELPERS_BASE_SOURCE,
        OWNER_TRY_ELSE_DIV_SKIP_SOURCE,
        OWNER_TRY_LITERAL_EMPTY_BREAK_ELSE_RETURN_SOURCE,
        OWNER_TRY_PASS_VALUE_BREAK_ELSE_SKIP_SOURCE,
        OWNER_WHILE_TRY_PASS_BASE_BREAK_SOURCE,
        OWNER_FOR_TRY_LITERAL_VALUE_BREAK_SOURCE,
        OWNER_MATCH_FALSE_GUARD_BREAK_SOURCE,
        OWNER_TRY_RETURN_BREAK_SOURCE,
    ):
        in_body_exit_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert in_body_exit_owner == [owner_rows_message]

    # A rows assert whose failure a handler or suppress context catches never
    # fails the test, so it is not a pin. A non-catching handler leaves it
    # live.
    swallowed_rows_message = (
        "decomposition_fixture.py: test_rows's projection_rows assert is inside a "
        "handler or suppress context that catches its failure, so it cannot pin "
        "the row"
    )
    for source in (
        OWNER_TRY_ASSERTION_ERROR_ROWS_SOURCE,
        OWNER_TRY_EXCEPTION_ROWS_SOURCE,
        OWNER_TRY_BARE_ROWS_SOURCE,
        OWNER_TRY_TUPLE_ASSERTION_ROWS_SOURCE,
        OWNER_SUPPRESS_ROWS_SOURCE,
        OWNER_SUPPRESS_EXCEPTION_ROWS_SOURCE,
        OWNER_TRY_ALIAS_ASSERTION_ROWS_SOURCE,
        OWNER_SUPPRESS_ALIAS_ROWS_SOURCE,
        OWNER_SUPPRESS_RENAMED_SOURCE,
        OWNER_PYTEST_RAISES_ROWS_SOURCE,
        OWNER_PYTEST_RAISES_KEYWORD_ROWS_SOURCE,
        OWNER_TRY_SUBSCRIPT_ERRORS_ROWS_SOURCE,
        OWNER_SUPPRESS_STARRED_ROWS_SOURCE,
        OWNER_TRY_CALL_ERRORS_ROWS_SOURCE,
        OWNER_TRY_GETATTR_ERRORS_ROWS_SOURCE,
        OWNER_TRY_IFEXP_ERRORS_ROWS_SOURCE,
        OWNER_SUPPRESS_SUBSCRIPT_ROWS_SOURCE,
        OWNER_MODULE_ALIAS_SUPPRESS_ROWS_SOURCE,
        OWNER_LOCAL_ALIAS_SUPPRESS_ROWS_SOURCE,
        OWNER_IMPORT_ALIAS_SUPPRESS_ROWS_SOURCE,
        OWNER_LOCAL_ALIAS_LATE_REBIND_ROWS_SOURCE,
        OWNER_UNKNOWN_REBIND_ROWS_SOURCE,
        OWNER_ATTRIBUTE_ALIAS_SUPPRESS_ROWS_SOURCE,
        OWNER_MODULE_ALIAS_LATE_CATCHER_ROWS_SOURCE,
        OWNER_LOCAL_ALIAS_SAME_LINE_REBIND_ROWS_SOURCE,
        OWNER_RENAMED_SUPPRESSOR_IMPORTED_CATCHER_SOURCE,
        OWNER_MODULE_CONDITIONAL_CATCHER_ROWS_SOURCE,
        OWNER_MODULE_CONDITIONAL_NON_CATCHER_ROWS_SOURCE,
        OWNER_TUPLE_TARGET_CATCHER_ROWS_SOURCE,
        OWNER_LIST_TARGET_CATCHER_ROWS_SOURCE,
        OWNER_STARRED_TARGET_CATCHER_ROWS_SOURCE,
        OWNER_MODULE_CONDITIONAL_IMPORT_ROWS_SOURCE,
        OWNER_MODULE_CONDITIONAL_IMPORT_UNBOUND_ROWS_SOURCE,
        OWNER_ASYNC_WITH_ROWS_SOURCE,
        OWNER_SYNC_QUIET_CALL_ROWS_SOURCE,
        OWNER_SYNC_QUIET_NAME_ROWS_SOURCE,
        OWNER_SYNC_MANAGER_CALL_ROWS_SOURCE,
        OWNER_SYNC_MANAGER_ARGUMENT_ROWS_SOURCE,
        OWNER_SYNC_ATTRIBUTE_ROWS_SOURCE,
        OWNER_SYNC_SUBSCRIPT_ROWS_SOURCE,
        OWNER_SYNC_CONDITIONAL_ROWS_SOURCE,
        OWNER_SYNC_KEYWORD_CALL_ROWS_SOURCE,
        OWNER_TRY_ATTRIBUTE_CATCHER_ROWS_SOURCE,
        OWNER_SUPPRESS_ATTRIBUTE_CATCHER_ROWS_SOURCE,
        OWNER_PATCH_OBJECT_CONTROL_SOURCE,
        OWNER_PATCH_CONTROL_SOURCE,
        OWNER_MODULE_FOR_TARGET_ROWS_SOURCE,
        OWNER_MODULE_WITH_TARGET_ROWS_SOURCE,
        OWNER_IMPORT_REBIND_ROWS_SOURCE,
        OWNER_NON_BUILTINS_IMPORT_ROWS_SOURCE,
        OWNER_MATCH_BODY_REBIND_ROWS_SOURCE,
        OWNER_MATCH_CAPTURE_ROWS_SOURCE,
        OWNER_MATCH_LIST_CAPTURE_ROWS_SOURCE,
        OWNER_MODULE_MATCH_CAPTURE_ROWS_SOURCE,
        OWNER_MATCH_MAPPING_CAPTURE_ROWS_SOURCE,
        OWNER_WALRUS_CATCHER_REBIND_ROWS_SOURCE,
        OWNER_COMPREHENSION_WALRUS_CATCHER_REBIND_ROWS_SOURCE,
        OWNER_DEF_DEFAULT_CATCHER_ROWS_SOURCE,
        OWNER_DECORATOR_CATCHER_ROWS_SOURCE,
        OWNER_CLASS_BASE_CATCHER_ROWS_SOURCE,
        OWNER_LAMBDA_DEFAULT_CATCHER_ROWS_SOURCE,
        OWNER_MODULE_DEF_DEFAULT_CATCHER_ROWS_SOURCE,
        OWNER_TUPLE_SUPPRESSOR_ALIAS_ROWS_SOURCE,
        OWNER_WALRUS_SUPPRESSOR_ALIAS_ROWS_SOURCE,
        OWNER_DEF_DEFAULT_WALRUS_SUPPRESSOR_ALIAS_ROWS_SOURCE,
        OWNER_COMP_WALRUS_SUPPRESSOR_ALIAS_ROWS_SOURCE,
        OWNER_MODULE_COMP_WALRUS_SUPPRESSOR_ALIAS_ROWS_SOURCE,
        OWNER_IFEXP_SUPPRESSOR_ALIAS_ROWS_SOURCE,
        OWNER_LIST_TUPLE_SUPPRESSOR_ALIAS_ROWS_SOURCE,
        OWNER_LIST_TARGET_SUPPRESSOR_ROWS_SOURCE,
        OWNER_NESTED_TARGET_SUPPRESSOR_ROWS_SOURCE,
        OWNER_STARRED_TARGET_SUPPRESSOR_ROWS_SOURCE,
        OWNER_FOR_TARGET_SUPPRESSOR_ROWS_SOURCE,
        OWNER_SUBSCRIPT_SUPPRESSOR_ROWS_SOURCE,
        OWNER_BOOLOP_SUPPRESSOR_ROWS_SOURCE,
        OWNER_WRAPPER_DEF_SUPPRESSOR_ROWS_SOURCE,
        OWNER_PARAMETER_SUPPRESSOR_ROWS_SOURCE,
        OWNER_PARAMETER_DEFAULT_SUPPRESSOR_ROWS_SOURCE,
        OWNER_STAR_IMPORT_SUPPRESSOR_ROWS_SOURCE,
        OWNER_MATCH_BIND_SUPPRESSOR_ROWS_SOURCE,
        OWNER_ATTRIBUTE_CALL_SUPPRESSOR_ROWS_SOURCE,
        OWNER_SUBSCRIPT_CALL_SUPPRESSOR_ROWS_SOURCE,
        OWNER_EXCEPT_TARGET_SUPPRESSOR_ROWS_SOURCE,
        OWNER_IMPORT_AS_SUPPRESSOR_ROWS_SOURCE,
        OWNER_AUGMENTED_SUPPRESSOR_ROWS_SOURCE,
        OWNER_BUILTIN_PARAMETER_SUPPRESSOR_ROWS_SOURCE,
        OWNER_BUILTIN_PARAMETER_DEFAULT_SUPPRESSOR_ROWS_SOURCE,
        OWNER_STAR_IMPORT_BUILTIN_SUPPRESSOR_ROWS_SOURCE,
        OWNER_MODULE_MATCH_BUILTIN_SUPPRESSOR_ROWS_SOURCE,
        OWNER_LOCAL_MATCH_BUILTIN_SUPPRESSOR_ROWS_SOURCE,
        OWNER_HOLDER_SUPPRESS_ROWS_SOURCE,
        OWNER_HOLDER_RAISES_ROWS_SOURCE,
        OWNER_REBOUND_SUPPRESS_FACTORY_ROWS_SOURCE,
        OWNER_ALIAS_SUPPRESS_CATCHER_ROWS_SOURCE,
        OWNER_ALIAS_HOLDER_SUPPRESS_ROWS_SOURCE,
        OWNER_LOCAL_ALIAS_HOLDER_SUPPRESS_ROWS_SOURCE,
        OWNER_ALIAS_HOLDER_RAISES_ROWS_SOURCE,
        OWNER_LOCAL_ALIAS_HOLDER_RAISES_ROWS_SOURCE,
        OWNER_ALIAS_FACTORY_CHAIN_ROWS_SOURCE,
        OWNER_LOCAL_ALIAS_FACTORY_CHAIN_ROWS_SOURCE,
        OWNER_ALIAS_CONTEXTLIB_REBIND_ROWS_SOURCE,
        OWNER_ALIAS_PYTEST_REBIND_ROWS_SOURCE,
        OWNER_GUARDED_SUPPRESS_ALIAS_ROWS_SOURCE,
        OWNER_STAR_AFTER_KNOWN_IMPORT_ROWS_SOURCE,
        OWNER_STAR_AFTER_KNOWN_MODULE_ALIAS_ROWS_SOURCE,
        OWNER_GUARDED_IMPORT_REBOUND_FACTORY_ROWS_SOURCE,
        OWNER_FOREIGN_IMPORT_SUPPRESS_ROWS_SOURCE,
        OWNER_BUILTINS_EXCEPTION_NAME_TRY_ROWS_SOURCE,
        OWNER_BUILTINS_EXCEPTION_NAME_SUPPRESS_ROWS_SOURCE,
        OWNER_BUILTINS_EXCEPTION_NAME_RAISES_ROWS_SOURCE,
        OWNER_BUILTINS_EXCEPTION_NAME_ALIAS_ROWS_SOURCE,
        OWNER_BUILTINS_CATCHER_WITH_ROWS_SOURCE,
        OWNER_BUILTINS_SUPPRESS_AS_OPEN_ROWS_SOURCE,
        OWNER_BUILTINS_SHADOWED_OPEN_ROWS_SOURCE,
        OWNER_BUILTINS_NON_OPEN_CONTEXT_ROWS_SOURCE,
    ):
        swallowed_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert swallowed_rows == [swallowed_rows_message]

    # A mention of the builtins namespace leaves the `open(path)` control
    # unproven: the manager cannot be shown to be the builtin, so the context
    # cannot be shown not to catch. The refusal says that, not that the context
    # catches, because the reader cannot know it does. Revision 4 reads
    # mentions, so a plain read, a call and an inert alias are refused the same
    # way as a store.
    builtins_rows_message = (
        "decomposition_fixture.py: test_rows's projection_rows assert is inside "
        "a context whose builtin manager cannot be shown to be the builtin, "
        "because the module mentions the builtins namespace, so it cannot be "
        "proven not to catch the failure and cannot pin the row"
    )
    for source in (
        OWNER_BUILTINS_ATTR_LITERAL_ROWS_SOURCE,
        OWNER_BUILTINS_ATTR_NAME_ROWS_SOURCE,
        OWNER_BUILTINS_ATTR_TUPLE_ROWS_SOURCE,
        OWNER_BUILTINS_ALIAS_ATTR_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_VARS_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_SETATTR_ROWS_SOURCE,
        OWNER_BUILTINS_SETATTR_ALIAS_ROWS_SOURCE,
        OWNER_BUILTINS_FROM_DICT_ROWS_SOURCE,
        OWNER_BUILTINS_LOCAL_STORE_ROWS_SOURCE,
        OWNER_BUILTINS_DUNDER_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_DUNDER_DICT_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_TUPLE_TARGET_ROWS_SOURCE,
        OWNER_BUILTINS_STARRED_TARGET_ROWS_SOURCE,
        OWNER_BUILTINS_FOR_TARGET_ROWS_SOURCE,
        OWNER_BUILTINS_WITH_TARGET_ROWS_SOURCE,
        OWNER_BUILTINS_SETATTR_STARRED_ROWS_SOURCE,
        OWNER_BUILTINS_SETATTR_ARG_STARRED_ROWS_SOURCE,
        OWNER_BUILTINS_MODULE_SETATTR_ROWS_SOURCE,
        OWNER_BUILTINS_DUNDER_SETATTR_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_SETITEM_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_SETITEM_NAME_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_DUNDER_SETITEM_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_DUNDER_UPDATE_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_UPDATE_ROWS_SOURCE,
        OWNER_BUILTINS_VARS_UPDATE_ROWS_SOURCE,
        OWNER_BUILTINS_MODULE_UPDATE_ROWS_SOURCE,
        OWNER_BUILTINS_DUNDER_UPDATE_ROWS_SOURCE,
        OWNER_BUILTINS_DUNDER_IOR_ROWS_SOURCE,
        OWNER_BUILTINS_ALIAS_ASSIGN_ATTR_ROWS_SOURCE,
        OWNER_BUILTINS_ALIAS_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_ALIAS_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_IMPORT_CALL_ROWS_SOURCE,
        OWNER_BUILTINS_NAME_REBIND_ROWS_SOURCE,
        OWNER_BUILTINS_DUNDER_REBIND_ROWS_SOURCE,
        OWNER_BUILTINS_MODULE_IOR_ROWS_SOURCE,
        OWNER_BUILTINS_ALIAS_IOR_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_ALIAS_IOR_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_IOR_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_DUNDER_IOR_ROWS_SOURCE,
        OWNER_BUILTINS_VARS_IMPORT_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_VARS_IMPORT_UPDATE_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_SETITEM_STARRED_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_UPDATE_STARRED_ROWS_SOURCE,
        OWNER_BUILTINS_MODULE_DICT_SETITEM_ROWS_SOURCE,
        OWNER_BUILTINS_OBJECT_SETATTR_ROWS_SOURCE,
        OWNER_BUILTINS_MODULE_VARS_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_MODULE_IMPORT_ROWS_SOURCE,
        OWNER_BUILTINS_IMPORT_KEYWORD_ROWS_SOURCE,
        OWNER_BUILTINS_TUPLE_ALIAS_ROWS_SOURCE,
        OWNER_BUILTINS_FOR_ALIAS_ROWS_SOURCE,
        OWNER_BUILTINS_WITH_ALIAS_ROWS_SOURCE,
        OWNER_BUILTINS_GETATTR_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_DUNDER_READ_ROWS_SOURCE,
        OWNER_BUILTINS_READ_ATTR_ROWS_SOURCE,
        OWNER_BUILTINS_READ_CALL_ROWS_SOURCE,
        OWNER_BUILTINS_FOR_TUPLE_ROWS_SOURCE,
        OWNER_BUILTINS_COMPREHENSION_ROWS_SOURCE,
        OWNER_BUILTINS_GENERATOR_ROWS_SOURCE,
        OWNER_BUILTINS_DEFAULT_PARAMETER_ROWS_SOURCE,
        OWNER_BUILTINS_PARAMETER_ROWS_SOURCE,
        OWNER_BUILTINS_EXCEPT_TARGET_ROWS_SOURCE,
        OWNER_BUILTINS_MATCH_CAPTURE_ROWS_SOURCE,
        OWNER_BUILTINS_MATCH_STAR_ROWS_SOURCE,
        OWNER_BUILTINS_MATCH_MAPPING_ROWS_SOURCE,
        OWNER_BUILTINS_WALRUS_ROWS_SOURCE,
        OWNER_BUILTINS_STARRED_VALUE_ROWS_SOURCE,
        OWNER_BUILTINS_COMPOUND_VALUE_ROWS_SOURCE,
        OWNER_BUILTINS_BOUND_MUTATOR_ROWS_SOURCE,
        OWNER_BUILTINS_IFEXP_ARGUMENT_ROWS_SOURCE,
        OWNER_BUILTINS_BOOLOP_ARGUMENT_ROWS_SOURCE,
        OWNER_BUILTINS_STARRED_BINOP_ROWS_SOURCE,
        OWNER_BUILTINS_STARRED_GENERATOR_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_UNPACK_ROWS_SOURCE,
        OWNER_BUILTINS_SYS_ALIAS_ROWS_SOURCE,
        OWNER_BUILTINS_FROM_SYS_MODULES_ROWS_SOURCE,
        OWNER_BUILTINS_SYS_MODULES_GET_ROWS_SOURCE,
        OWNER_BUILTINS_IMPORTLIB_ALIAS_ROWS_SOURCE,
        OWNER_BUILTINS_FROM_IMPORTLIB_ROWS_SOURCE,
        OWNER_BUILTINS_FROM_IMPORT_ALIAS_ROWS_SOURCE,
        OWNER_BUILTINS_STARRED_IMPORT_ROWS_SOURCE,
        OWNER_BUILTINS_IMPORT_AS_MODULE_ROWS_SOURCE,
        OWNER_BUILTINS_GLOBALS_DUNDER_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_VARS_DUNDER_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_MODULE_DICT_DUNDER_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_MODULE_ATTR_DUNDER_STORE_ROWS_SOURCE,
        OWNER_BUILTINS_LAMBDA_DUNDER_STORE_ROWS_SOURCE,
        OWNER_BUILTINS_FOREIGN_MODULE_ATTR_ROWS_SOURCE,
        OWNER_BUILTINS_FRAME_F_BUILTINS_ROWS_SOURCE,
        OWNER_BUILTINS_MATCH_CLASS_KWD_ROWS_SOURCE,
        OWNER_BUILTINS_IMPORT_FROM_CONTEXTLIB_DUNDER_ROWS_SOURCE,
        OWNER_BUILTINS_IMPORT_FROM_INSPECT_BUILTINS_ROWS_SOURCE,
        OWNER_BUILTINS_GLOBALS_UPDATE_KEYWORD_ROWS_SOURCE,
        OWNER_BUILTINS_DECORATED_DEF_ROWS_SOURCE,
        OWNER_BUILTINS_FRAME_GETATTR_F_BUILTINS_ROWS_SOURCE,
        OWNER_BUILTINS_ATTRGETTER_F_BUILTINS_ROWS_SOURCE,
        OWNER_BUILTINS_MONKEYPATCH_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_PATCH_VALUE_ERROR_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_PATCH_DICT_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_RESOLVE_NAME_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_ATTRGETTER_DOTTED_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_CONTEXTLIB_DUNDER_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_F_BACK_F_BUILTINS_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_SELF_ATTR_ROWS_SOURCE,
        OWNER_BUILTINS_SELF_DICT_ITEM_ROWS_SOURCE,
        OWNER_BUILTINS_SYS_MODULES_DYNAMIC_ROWS_SOURCE,
        OWNER_BUILTINS_SYS_MODULES_GET_DYNAMIC_ROWS_SOURCE,
        OWNER_BUILTINS_SYS_ALIAS_MODULES_DYNAMIC_ROWS_SOURCE,
        OWNER_BUILTINS_GETATTR_SELF_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_ATTRGETTER_SELF_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_MATCH_CLASS_SELF_KWD_ROWS_SOURCE,
        OWNER_BUILTINS_GETATTR_MODULE_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_ATTRGETTER_MODULE_STRING_ROWS_SOURCE,
        OWNER_BUILTINS_SYS_MODULES_GETITEM_METHOD_ROWS_SOURCE,
        OWNER_BUILTINS_SYS_MODULES_SETDEFAULT_ROWS_SOURCE,
        OWNER_BUILTINS_SYS_MODULES_POP_ROWS_SOURCE,
        OWNER_BUILTINS_SYS_MODULES_ITEMS_ROWS_SOURCE,
        OWNER_BUILTINS_DICT_GET_SYS_MODULES_ROWS_SOURCE,
        OWNER_BUILTINS_OPERATOR_GETITEM_SYS_MODULES_ROWS_SOURCE,
        OWNER_BUILTINS_FROM_SYS_MODULES_GETITEM_METHOD_ROWS_SOURCE,
        OWNER_BUILTINS_IMPORTLIB_MODULE_ATTR_ROWS_SOURCE,
        OWNER_BUILTINS_DUNDER_IMPORT_MODULE_ATTR_ROWS_SOURCE,
        OWNER_BUILTINS_MOCK_PATCH_FSTRING_MODULE_ROWS_SOURCE,
    ):
        builtins_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert builtins_rows == [builtins_rows_message]
    # Per-assert diagnostics: a definite catcher and an unproven manager in the
    # same owner are reported as two facts, catching first.
    definite_and_unproven = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_BUILTINS_DEFINITE_AND_UNPROVEN_ROWS_SOURCE,
        "decomposition_fixture.py",
    )
    assert definite_and_unproven == [
        swallowed_rows_message,
        builtins_rows_message,
    ]
    assert "cannot be shown to be the builtin" not in definite_and_unproven[0]
    if hasattr(ast, "TryStar"):
        except_star_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            OWNER_TRY_STAR_ASSERTION_ROWS_SOURCE,
            "decomposition_fixture.py",
        )
        assert except_star_rows == [swallowed_rows_message]
    for source in (
        OWNER_TRY_VALUE_ERROR_ROWS_CONTROL_SOURCE,
        OWNER_PYTEST_RAISES_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_VALUE_ERROR_ALIAS_SUPPRESS_ROWS_SOURCE,
        OWNER_VALUE_ERROR_ALIAS_LATE_REBIND_ROWS_SOURCE,
        OWNER_MODULE_ALIAS_LATE_REBIND_ROWS_SOURCE,
        OWNER_LOCAL_ALIAS_SAME_LINE_VALUE_CONTROL_SOURCE,
        OWNER_SUPPRESS_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_TUPLE_TARGET_VALUE_ERROR_CONTROL_ROWS_SOURCE,
        OWNER_TRY_ATTRIBUTE_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_SUPPRESS_ATTRIBUTE_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_OPEN_CONTROL_SOURCE,
        OWNER_OPEN_PATH_CONTROL_SOURCE,
        OWNER_BUILTINS_UNRELATED_STORE_CONTROL_SOURCE,
        OWNER_BUILTINS_IMPORT_ONLY_CONTROL_SOURCE,
        OWNER_BUILTINS_LIKE_STRING_CONTROL_SOURCE,
        OWNER_MODULE_DUNDER_CONTROL_SOURCE,
        OWNER_SYS_MODULES_STRING_KEY_CONTROL_SOURCE,
        OWNER_BUILTINS_FROM_VALUE_ERROR_ALIAS_CONTROL_SOURCE,
        OWNER_BUILTINS_FROM_OPEN_NAME_CONTROL_SOURCE,
        OWNER_FOREIGN_STARRED_SETATTR_CONTROL_SOURCE,
        OWNER_RELATIVE_BUILTINS_IMPORT_CONTROL_SOURCE,
        OWNER_CONTEXTLIB_ALIAS_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_PYTEST_ALIAS_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_BARE_SUPPRESS_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_BARE_RAISES_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_RENAMED_SUPPRESS_IMPORT_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_MODULE_ALIAS_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_LOCAL_MODULE_ALIAS_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_PYTEST_MODULE_ALIAS_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_ALIAS_OF_SUPPRESSOR_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_STAR_THEN_REIMPORT_VALUE_ERROR_CONTROL_SOURCE,
        OWNER_MARK_STATEMENT_ACCEPT_SOURCE,
        OWNER_CONTROL_ROW_PRESENCE_ROWS_SOURCE,
        OWNER_TUPLE_SCENARIOS_PRESENCE_ROWS_SOURCE,
        OWNER_RENAMED_PRESENCE_ROWS_SOURCE,
    ):
        live_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert live_rows == []

    # L8: a runtime rebind is not read, so the static import binding stays in
    # effect. `global suppress` in a called helper, a `globals()` item store
    # and a `setattr` on the module all leave the accepted static binding, and
    # a `with suppress(ValueError):` rows assert is counted as a pin even
    # though the runtime value swallows. These are recorded residuals, not
    # correct pins. Avoid rebinding the module name, or use a statically bound
    # module alias such as `c = contextlib`.
    for source in (
        OWNER_RUNTIME_GLOBAL_REBIND_ACCEPT_SOURCE,
        OWNER_RUNTIME_GLOBALS_STORE_ACCEPT_SOURCE,
        OWNER_RUNTIME_SETATTR_REBIND_ACCEPT_SOURCE,
    ):
        runtime_rebind_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert runtime_rebind_rows == []

    # The owner-side filter is the rule the scale side must match. A swallowed
    # scale assert cannot pin a total or a split: the key is not read, and the
    # literal is not read either, so the whole table is refused. A handler that
    # cannot catch an AssertionError leaves the pin live. The owner's swallowed
    # rows assert and the live decomposition controls are unchanged.
    swallowed_read_total_message = (
        "scale_fixture.py: test_full_set_baseline_250_rows does not assert "
        "read_member_manifest, so the read total is not pinned"
    )
    for source in (
        SWALLOWED_READ_TOTAL_SOURCE,
        SWALLOWED_READ_TOTAL_SUPPRESS_SOURCE,
        SCALE_BUILTINS_STORE_TOTAL_SOURCE,
        SCALE_MODULE_ALIAS_SUPPRESS_TOTAL_SOURCE,
        SCALE_MODULE_ALIAS_LATE_CATCHER_TOTAL_SOURCE,
        SCALE_RENAMED_SUPPRESSOR_IMPORTED_CATCHER_TOTAL_SOURCE,
        SCALE_PARAMETER_SUPPRESSOR_TOTAL_SOURCE,
        SCALE_STAR_IMPORT_BUILTIN_SUPPRESSOR_TOTAL_SOURCE,
    ):
        swallowed_read_total = pin_problems(
            source,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert swallowed_read_total == [swallowed_read_total_message]
    if hasattr(ast, "TryStar"):
        swallowed_star_total = pin_problems(
            SWALLOWED_READ_TOTAL_EXCEPT_STAR_SOURCE,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert swallowed_star_total == [swallowed_read_total_message]
    swallowed_parse_total = pin_problems(
        SWALLOWED_PARSE_TOTAL_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert swallowed_parse_total == [
        "scale_fixture.py: test_full_set_baseline_250_rows does not assert "
        "parse_manifest_source, so the parse total is not pinned"
    ]
    swallowed_literal = pin_problems(
        SWALLOWED_SPLIT_LITERAL_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert swallowed_literal == [
        "scale_fixture.py: test_full_set_baseline_250_rows reads "
        "read_member_manifest, target_reads and baseline_reads but does not "
        "compare each to one literal int, so the split cannot be summed"
    ]
    swallowed_digest = pin_problems(
        SWALLOWED_DIGEST_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert swallowed_digest == [
        "scale_fixture.py: variants ['identical', 're-pathed'] all pin "
        "output_bytes=161424 and no digest column is asserted, so the digests "
        "are never compared"
    ]
    live_value_error_total = pin_problems(
        SWALLOWED_READ_TOTAL_VALUE_ERROR_CONTROL_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert live_value_error_total == []
    live_value_error_alias_total = pin_problems(
        SCALE_VALUE_ERROR_ALIAS_SUPPRESS_TOTAL_SOURCE,
        "scale_fixture.py",
        VALID_DECOMPOSITION_SOURCE,
        "decomposition_fixture.py",
    )
    assert live_value_error_alias_total == []

    # A scale total under a dynamic `if` or in a may-not-run loop body is not a
    # pin, because the scale reader accepts no presence guard. A statically
    # folded branch and a plain total are still pins.
    for source in (
        SCALE_DYNAMIC_IF_TOTAL_SOURCE,
        SCALE_FOR_BODY_TOTAL_SOURCE,
    ):
        dynamic_total = pin_problems(
            source,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert dynamic_total == [swallowed_read_total_message]
    for source in (
        VALID_SCALE_SOURCE,
        SCALE_STATIC_BRANCH_TOTAL_SOURCE,
    ):
        static_total = pin_problems(
            source,
            "scale_fixture.py",
            VALID_DECOMPOSITION_SOURCE,
            "decomposition_fixture.py",
        )
        assert static_total == []
    assert pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_TRY_ASSERTION_ERROR_ROWS_SOURCE,
        "decomposition_fixture.py",
    ) == [swallowed_rows_message]
    for source in (
        VALID_DECOMPOSITION_SOURCE,
        OWNER_CONTROL_ROW_PRESENCE_ROWS_SOURCE,
    ):
        live_control_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert live_control_rows == []

    # A rows assert under any other dynamic `if` may not run, so it cannot pin
    # the row. Only the control row's own field-presence guard is accepted.
    dynamic_rows_message = (
        "decomposition_fixture.py: test_rows's projection_rows assert is behind a "
        "condition that cannot be read statically, so it may not run and cannot "
        "pin the row"
    )
    for source in (
        OWNER_DYNAMIC_CONDITIONAL_ROWS_SOURCE,
        OWNER_DYNAMIC_PLATFORM_ROWS_SOURCE,
        OWNER_PRESENCE_GUARD_ELSE_ROWS_SOURCE,
        OWNER_RESPONSE_PRESENCE_ROWS_SOURCE,
        OWNER_CONTROL_NONE_FIELD_ROWS_SOURCE,
        OWNER_CONTROL_NAME_FIELD_ROWS_SOURCE,
        OWNER_STACKED_SCENARIO_PARAM_SOURCE,
    ):
        dynamic_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert dynamic_rows == [dynamic_rows_message]

    # A calls or rows assert under a dynamic `if` is not an owner pin, so no
    # collected test ties the scenario row.
    dynamic_calls = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_DYNAMIC_CONDITIONAL_CALLS_SOURCE,
        "decomposition_fixture.py",
    )
    assert dynamic_calls == [
        "decomposition_fixture.py: no collected test asserts the scenario "
        "projection_calls against head_projections, so no test owns "
        "projection_rows"
    ]
    no_owner_message = (
        "decomposition_fixture.py: no collected test asserts the scenario "
        "projection_calls against head_projections, so no test owns "
        "projection_rows"
    )

    # Rebinding the SCENARIOS parameter replaces the row a later guard or calls
    # tie reads. A rebind before the calls assert leaves no owner; a rebind only
    # before the presence guard leaves the owner but refuses the guard. The
    # control assigns another name and stays accepted.
    for source in (
        OWNER_SCENARIO_REBIND_CALLS_SOURCE,
        OWNER_SCENARIO_REPLACE_CALLS_SOURCE,
        OWNER_TUPLE_SCENARIOS_REBIND_CALLS_SOURCE,
    ):
        rebound_calls = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert rebound_calls == [no_owner_message]
    for source in (
        OWNER_SCENARIO_REBIND_GUARD_ROWS_SOURCE,
        OWNER_SCENARIO_REPLACE_GUARD_ROWS_SOURCE,
    ):
        rebound_guard = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert rebound_guard == [dynamic_rows_message]
    no_rebind = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_SCENARIO_NO_REBIND_ROWS_SOURCE,
        "decomposition_fixture.py",
    )
    assert no_rebind == []

    # A rows assert inside a loop that may run zero times, a handler that runs
    # only on an exception, a match arm that may not match, after a dynamic `if`
    # that returns, after a return in a loop that also breaks, or after a direct
    # skip in a loop body may not run, so none of them pins the row.
    for source in (
        OWNER_WHILE_DYNAMIC_ROWS_SOURCE,
        OWNER_FOR_DYNAMIC_ROWS_SOURCE,
        OWNER_TRY_EXCEPT_DYNAMIC_ROWS_SOURCE,
        OWNER_MATCH_DYNAMIC_ROWS_SOURCE,
        OWNER_DYNAMIC_IF_RETURN_ROWS_SOURCE,
        OWNER_GUARD_BODY_RETURN_ROWS_SOURCE,
        OWNER_WITH_DYNAMIC_EXIT_ROWS_SOURCE,
        OWNER_TRY_FINALLY_EXIT_ROWS_SOURCE,
        OWNER_STATIC_TRUE_NESTED_EXIT_ROWS_SOURCE,
        OWNER_WHILE_DYNAMIC_EXIT_ROWS_SOURCE,
        OWNER_FOR_DYNAMIC_EXIT_ROWS_SOURCE,
        OWNER_TRY_HANDLER_EXIT_ROWS_SOURCE,
        OWNER_WHILE_BREAK_RETURN_ROWS_SOURCE,
        OWNER_FOR_ITEMS_BREAK_RETURN_ROWS_SOURCE,
        OWNER_FOR_LITERAL_BREAK_RETURN_ROWS_SOURCE,
        OWNER_FOR_DYNAMIC_SKIP_ROWS_SOURCE,
        OWNER_WHILE_DYNAMIC_SKIP_ROWS_SOURCE,
        OWNER_TRY_CALL_BREAK_ACCEPT_SOURCE,
        OWNER_WITH_AFTER_IF_RETURN_ROWS_SOURCE,
        OWNER_WITH_AFTER_WHILE_RETURN_ROWS_SOURCE,
        OWNER_WITH_AFTER_SKIP_ROWS_SOURCE,
        OWNER_WITH_AFTER_GUARD_RETURN_ROWS_SOURCE,
        OWNER_WHILE_ELSE_DYNAMIC_RETURN_SOURCE,
        OWNER_FOR_ELSE_DYNAMIC_RETURN_SOURCE,
        OWNER_FOR_ITEMS_BREAK_ELSE_RETURN_SOURCE,
        OWNER_WHILE_FLAG_BREAK_ELSE_RETURN_SOURCE,
        OWNER_FOR_ITEMS_STATIC_BREAK_ELSE_RETURN_SOURCE,
        OWNER_WITH_AFTER_FOR_BREAK_ELSE_RETURN_ROWS_SOURCE,
        OWNER_FOR_ITEMS_ELSE_SKIP_SOURCE,
        OWNER_FOR_LITERAL_COND_BREAK_ELSE_SKIP_SOURCE,
        OWNER_WHILE_COND_BREAK_ELSE_SKIP_SOURCE,
        OWNER_FOR_CONTINUE_BREAK_ELSE_RETURN_SOURCE,
        OWNER_FOR_CONTINUE_BREAK_ELSE_SKIP_SOURCE,
        OWNER_FOR_TRY_CONTINUE_BREAK_ELSE_RETURN_SOURCE,
        OWNER_TRY_FINALLY_DYNAMIC_SKIP_ROWS_SOURCE,
        OWNER_FOR_TRY_FINALLY_SKIP_ROWS_SOURCE,
        OWNER_STATIC_TRUE_TRY_FINALLY_SKIP_ROWS_SOURCE,
        OWNER_FOR_MATCH_SKIP_ROWS_SOURCE,
        OWNER_FOR_MATCH_TRY_FINALLY_SKIP_ROWS_SOURCE,
    ):
        control_flow_rows = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert control_flow_rows == [dynamic_rows_message]
    for source in (
        OWNER_WHILE_DYNAMIC_CALLS_SOURCE,
        OWNER_DYNAMIC_IF_RETURN_CALLS_SOURCE,
        OWNER_WITH_DYNAMIC_EXIT_CALLS_SOURCE,
        OWNER_WITH_AFTER_IF_RETURN_CALLS_SOURCE,
    ):
        control_flow_calls = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert control_flow_calls == [no_owner_message]

    # A break leaves its own loop but not the block after it, and a caught skip
    # falls through, so the rows assert still runs. A raising try body with a
    # non-catching handler can fall through too, so its else may not run. A
    # return in a loop with a break is no longer here: it now carries, so that
    # fixture moved to the dynamic group. A skip in a handler or a try `else`
    # stays accepted as a named limit.
    for source in (
        OWNER_FOR_BREAK_SOURCE,
        OWNER_FOR_BREAK_ELSE_SKIP_SOURCE,
        OWNER_TRY_BASE_PASS_SKIP_SOURCE,
        OWNER_TRY_RAISING_ELSE_CONTROL_SOURCE,
        OWNER_MATCH_TRUE_GUARD_BREAK_SOURCE,
        OWNER_TRY_BREAK_ACCEPT_SOURCE,
        OWNER_TRY_BREAK_FINALLY_ACCEPT_SOURCE,
        OWNER_CLASS_LOCAL_PYTESTMARK_CONTROL_SOURCE,
        OWNER_HELPER_LOCAL_SUBSCRIPT_CONTROL_SOURCE,
        OWNER_LAMBDA_UNUSED_CONTROL_SOURCE,
        OWNER_METHOD_LOCAL_CONTROL_SOURCE,
        OWNER_CLASS_LOCAL_ONLY_CONTROL_SOURCE,
        OWNER_CLASS_LOCAL_APPEND_CONTROL_SOURCE,
        OWNER_HELPER_LOCAL_CLOSURE_CONTROL_SOURCE,
        OWNER_FOR_RANGE_ZERO_RETURN_SOURCE,
        OWNER_MARK_VALUE_ACCEPT_SOURCE,
        OWNER_WITH_PASS_ROWS_SOURCE,
        OWNER_TRY_NESTED_SKIP_ROWS_SOURCE,
        OWNER_TRY_HANDLER_SKIP_ROWS_SOURCE,
        OWNER_TRY_ELSE_NESTED_SKIP_ROWS_SOURCE,
        OWNER_FOR_ALWAYS_BREAK_ELSE_RETURN_SOURCE,
    ):
        accepted_exit = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert accepted_exit == []

    # A statically true `if` whose body returns is an unconditional exit, so
    # the rows assert after it is dead even though the walker sees an `If`.
    for source in (OWNER_TRUE_IF_RETURN_SOURCE, OWNER_ONE_IF_RETURN_SOURCE):
        true_if_exit_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert true_if_exit_owner == [owner_rows_message]

    # A return or skip inside a non-static `if` may run, so the rows assert after
    # it may not run either. These two are the dynamic-early-exit form and are
    # refused like a dynamic branch.
    for source in (OWNER_CONDITIONAL_RETURN_SOURCE, OWNER_SKIP_IN_IF_SOURCE):
        conditional_exit_owner = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert conditional_exit_owner == [dynamic_rows_message]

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

    # A literal slice bound is named in the reason: the bound may include or
    # drop the control row, and an empty slice runs no row at all. Both stay
    # refused, and the two messages differ, so the bound cannot be changed
    # unnoticed.
    sliced = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_SLICED_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert sliced == [
        f"decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        f"but its parametrize table uses the slice SCENARIOS[:{36}], which may include "
        f"or drop the control row, so the control row may not run in the owner"
    ]

    # A bound at or above the control includes it, so its text must not claim
    # the control never runs. Both fixtures share the "may not run" ending.
    sliced_37 = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_SLICE_37_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert sliced_37 == [
        f"decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        f"but its parametrize table uses the slice SCENARIOS[:{37}], which may include "
        f"or drop the control row, so the control row may not run in the owner"
    ]
    assert "may not run in the owner" in sliced[0]
    assert "may not run in the owner" in sliced_37[0]
    assert sliced != sliced_37

    keyword_sliced = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_KEYWORD_SLICED_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert keyword_sliced == [
        f"decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        f"but its parametrize table uses the slice SCENARIOS[:{2}], which may include "
        f"or drop the control row, so the control row may not run in the owner"
    ]

    empty_slice = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_EMPTY_SLICE_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert empty_slice == [
        "decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        "but its parametrize table is an empty slice SCENARIOS[:0], so no row runs "
        "in the owner"
    ]
    assert sliced != empty_slice
    assert keyword_sliced != empty_slice

    # A nested slice references SCENARIOS, so the reason names the nesting
    # instead of claiming there is no reference.
    nested_slice = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_NESTED_SLICE_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert nested_slice == [
        "decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        "but its parametrize table uses a nested slice of SCENARIOS, so the control "
        "row may not run in the owner"
    ]

    # A full slice copies every row, so it is named as a full slice and not as
    # a computed bound. `[:]` and `[::]` share the same reason.
    for source in (
        OWNER_FULL_SLICE_SCENARIOS_SOURCE,
        OWNER_FULL_STEP_SLICE_SCENARIOS_SOURCE,
    ):
        full_slice = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert full_slice == [
            "decomposition_fixture.py: test_rows asserts the scenario "
            "projection_calls but its parametrize table uses a full slice of "
            "SCENARIOS, so the control row may not run in the owner"
        ]

    # A computed bound, a start, a step, an index and an attribute table are
    # each named, so a reader can tell the shape from a typo.
    computed_bound = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_COMPUTED_SLICE_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert computed_bound == [
        "decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        "but its parametrize table uses a computed slice bound, so the control row "
        "may not run in the owner"
    ]

    slice_start = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_START_SLICE_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert slice_start == [
        "decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        "but its parametrize table uses a slice with a start, so the control row "
        "may not run in the owner"
    ]

    slice_step = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_STEP_SLICE_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert slice_step == [
        "decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        "but its parametrize table uses a slice with a step, so the control row "
        "may not run in the owner"
    ]

    index_table = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_INDEX_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert index_table == [
        "decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        "but its parametrize table indexes SCENARIOS instead of using the table, "
        "so the control row may not run in the owner"
    ]

    attribute_table = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_ATTRIBUTE_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert attribute_table == [
        "decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        "but its parametrize table reads SCENARIOS through an attribute, so the "
        "control row may not run in the owner"
    ]

    # A literal list, tuple, string, dict or set is its own table, so removing
    # the literal branch or changing its reason fails this test.
    for source in (
        OWNER_LITERAL_LIST_TABLE_SOURCE,
        OWNER_LITERAL_TUPLE_TABLE_SOURCE,
        OWNER_LITERAL_STRING_TABLE_SOURCE,
        OWNER_LITERAL_DICT_TABLE_SOURCE,
        OWNER_LITERAL_SET_TABLE_SOURCE,
    ):
        literal_table = pin_problems(
            VALID_SCALE_SOURCE,
            "scale_fixture.py",
            source,
            "decomposition_fixture.py",
        )
        assert literal_table == [
            "decomposition_fixture.py: test_rows asserts the scenario "
            "projection_calls but its parametrize table is a literal table, not "
            "the scenario rows, so the control row may not run in the owner"
        ]

    # An indirect table is not the binding. Every indirect form is rejected
    # like `indirect=True`, including the positional third argument and a
    # `**mapping` that can hide the keyword, and each names the shape.
    for source in (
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
            "projection_calls but its parametrize table is an indirect table, "
            "not the scenario rows, so the control row never runs in the owner"
        ]

    # `list(SCENARIOS)` is the same table and binds the owner.
    list_scenarios = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_LIST_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert list_scenarios == []

    # `tuple(SCENARIOS)` is the same rows as `list(SCENARIOS)`, so it binds the
    # owner too.
    tuple_scenarios = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_TUPLE_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert tuple_scenarios == []

    # A conversion that does not produce the same rows is still refused, and
    # its reason names the conversion instead of claiming no SCENARIOS
    # reference.
    conversion = pin_problems(
        VALID_SCALE_SOURCE,
        "scale_fixture.py",
        OWNER_ENUMERATE_SCENARIOS_SOURCE,
        "decomposition_fixture.py",
    )
    assert conversion == [
        "decomposition_fixture.py: test_rows asserts the scenario projection_calls "
        "but its parametrize table converts SCENARIOS with enumerate(), so the "
        "control row may not run in the owner"
    ]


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
