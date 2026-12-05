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
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "tests" / "test_docs_contract.py"
CITATION_TEST = "test_doc_citations_resolve_at_declared_base"
SCALE_MEMORY = ROOT / "tests" / "test_scale_memory.py"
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

# One row of each fail-open shape: two variants that pin the same bytes with no
# digest column, a total read count with no split, and a projection count with
# no row count. The checker must report all three.
FAIL_OPEN_PIN_SOURCE = '''
@pytest.mark.parametrize(
    "variant,output_bytes,projections",
    [("identical", 161_424, 500), ("re-pathed", 161_424, 500)],
)
def test_full_set_baseline_250_rows(scale_fixtures, variant, output_bytes, projections):
    facts = {}
    assert facts["read_member_manifest"] == 750
'''

FAIL_OPEN_DECOMPOSITION_SOURCE = '''
def test_rows(head, base):
    assert head.counts["projection_calls"] == 500
'''


def _increments_counter(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.AugAssign)
        and isinstance(statement.op, ast.Add)
        and isinstance(statement.target, ast.Name)
        and statement.target.id in COUNTERS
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


def _bare_continues(loop: ast.For) -> list[ast.Continue]:
    """Every `continue` whose iteration did not record an outcome first.

    The record must be the previous statement in the same block. An earlier
    `if` does not count, and neither does a counter one level up: only a record
    on the path that reaches this `continue` does.
    """
    _parents, blocks = _statement_blocks(loop)
    offenders: list[ast.Continue] = []
    for node in ast.walk(loop):
        if not isinstance(node, ast.Continue):
            continue
        block, index = blocks[id(node)]
        if index and _records_outcome(block[index - 1]):
            continue
        offenders.append(node)
    return offenders


def _incremented_in_loop(loop: ast.For, name: str) -> bool:
    return any(
        isinstance(node, ast.AugAssign)
        and isinstance(node.op, ast.Add)
        and isinstance(node.target, ast.Name)
        and node.target.id == name
        for node in ast.walk(loop)
    )


def _walk_own(function: ast.FunctionDef):
    """Walk the function's own statements, not a nested def's."""
    pending: list[ast.AST] = [function]
    while pending:
        node = pending.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            yield child
            pending.append(child)


def _has_zero_guard(function: ast.FunctionDef, loop: ast.For) -> bool:
    """True when a `not <counter>` branch after the loop skips or raises.

    The counter must be incremented inside the citation loop, so a guard on a
    variable that is never updated always skips, and the guard must come after
    the loop so it can see the final count. A guard inside an unused nested
    def does not count.
    """
    loop_end = loop.end_lineno or loop.lineno
    for node in _walk_own(function):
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
        for statement in node.body:
            for inner in ast.walk(statement):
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


def guard_problems(source: str, path: str) -> list[str]:
    """Return every fail-open shape in the citation guard, as `path:line` text."""
    tree = ast.parse(source, filename=path)
    function = next(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == CITATION_TEST
        ),
        None,
    )
    if function is None:
        return [f"{path}: no {CITATION_TEST} to guard"]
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
    problems = [
        f"{path}:{node.lineno}: a citation is skipped without being counted or reported"
        for node in _bare_continues(loop)
    ]
    if not _has_zero_guard(function, loop):
        problems.append(
            f"{path}: {CITATION_TEST} has no zero-compared guard after the loop "
            f"on a counter the loop increments, so a tree that resolves documents "
            f"but compares no citation passes"
        )
    return problems


def test_docs_contract_guard_fails_closed():
    """Every citation the guard visits records an outcome, never drops it.

    The citation test walks each `token` at `path:line` in the docs. Each visit
    must land in a bucket: compared, filtered by a declared shape rule, excepted
    by the recorded baseline, or reported in `problems`. A bare `continue` is a
    silent fifth bucket, so a checkout with no compareable citation looks like a
    pass. The test also has to skip when it saw none, so an empty or fully
    filtered run cannot look green either.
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


def _function_named(tree: ast.AST, name: str) -> ast.FunctionDef | None:
    return next(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == name
        ),
        None,
    )


def _parametrize_table(
    function: ast.FunctionDef,
) -> tuple[list[str], list[tuple]] | None:
    """The argument names and literal rows of the function's parametrize table."""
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
        rows = [
            tuple(ast.literal_eval(value) for value in element.elts)
            for element in cases.elts
            if isinstance(element, ast.Tuple)
        ]
        return argnames, rows
    return None


def _asserted_keys(tree: ast.AST) -> set[str]:
    """Every string key read in an assert, so a pin is a comparison, not a comment."""
    keys: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assert):
            continue
        for child in ast.walk(node.test):
            if (
                isinstance(child, ast.Subscript)
                and isinstance(child.slice, ast.Constant)
                and isinstance(child.slice.value, str)
            ):
                keys.add(child.slice.value)
    return keys


def pin_problems(
    scale_source: str,
    scale_path: str,
    decomposition_source: str,
    decomposition_path: str,
) -> list[str]:
    """Return every pinned row that cannot distinguish the cases it lists."""
    problems: list[str] = []
    scale_tree = ast.parse(scale_source, filename=scale_path)
    function = _function_named(scale_tree, BASELINE_ROWS)
    if function is None:
        return [f"{scale_path}: no {BASELINE_ROWS} to guard"]

    table = _parametrize_table(function)
    if table is None:
        problems.append(
            f"{scale_path}: {BASELINE_ROWS} has no readable parametrize table"
        )
    else:
        argnames, rows = table
        digest_names = [name for name in argnames if "sha" in name or "digest" in name]
        if "output_bytes" in argnames and not digest_names:
            bytes_index = argnames.index("output_bytes")
            variant_index = argnames.index("variant") if "variant" in argnames else 0
            by_bytes: dict[int, list[str]] = {}
            for row in rows:
                if len(row) <= bytes_index:
                    continue
                by_bytes.setdefault(row[bytes_index], []).append(
                    str(row[variant_index])
                )
            for value, variants in by_bytes.items():
                if len(variants) > 1:
                    problems.append(
                        f"{scale_path}: variants {variants} all pin output_bytes="
                        f"{value} and the table has no digest column, so the row "
                        f"cannot tell them apart"
                    )

    keys = _asserted_keys(function)
    if "read_member_manifest" in keys and not {
        "target_reads",
        "baseline_reads",
    } <= keys:
        problems.append(
            f"{scale_path}: {BASELINE_ROWS} pins the total read_member_manifest but "
            f"not target_reads and baseline_reads, so any split with the same "
            f"total passes"
        )

    decomposition_tree = ast.parse(
        decomposition_source, filename=decomposition_path
    )
    decomposition_keys = _asserted_keys(decomposition_tree)
    if (
        "projection_calls" in decomposition_keys
        and "projection_rows" not in decomposition_keys
    ):
        problems.append(
            f"{decomposition_path}: projection_calls is pinned but no row records "
            f"projection_rows, so a projection that drops an identical evidence "
            f"object is invisible"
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
    variant, the reads need the split, and the four-object control needs
    `projection_rows`.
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
        + "\nFIX: add a digest per variant, pin the target/baseline split, and "
        "record projection_rows in the four-object control"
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
        "decomposition_fixture.py: projection_calls is pinned but no row "
        "records projection_rows, so a projection that drops an identical "
        "evidence object is invisible",
    ]
