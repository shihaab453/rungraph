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
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "tests" / "test_docs_contract.py"
CITATION_TEST = "test_doc_citations_resolve_at_declared_base"

# A visited citation is accounted for when the iteration updates one of these
# counters or appends a message to `problems`.
COUNTERS = frozenset({"seen", "compared", "checked", "filtered", "excepted"})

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


def _increments_counter(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.AugAssign)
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
    """True when this statement counts the citation or reports it as a problem."""
    if statement is None:
        return False
    if _increments_counter(statement) or _appends_problem(statement):
        return True
    if isinstance(statement, ast.If):
        return any(
            _increments_counter(inner) or _appends_problem(inner)
            for inner in statement.body
        )
    return False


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
    """Every `continue` whose iteration was not counted or reported first."""
    parents, blocks = _statement_blocks(loop)
    offenders: list[ast.Continue] = []
    for node in ast.walk(loop):
        if not isinstance(node, ast.Continue):
            continue
        block, index = blocks[id(node)]
        if index and _records_outcome(block[index - 1]):
            continue
        # `if problem is None: continue` follows an `if judged: compared += 1`
        # one level up; the citation was judged and counted just before it.
        ancestor = parents.get(id(node))
        while ancestor is not None and not isinstance(ancestor, ast.If):
            ancestor = parents.get(id(ancestor))
        if ancestor is not None:
            outer_block, outer_index = blocks[id(ancestor)]
            if outer_index and _records_outcome(outer_block[outer_index - 1]):
                continue
        offenders.append(node)
    return offenders


def _has_zero_guard(function: ast.FunctionDef) -> bool:
    """True when a `not <counter>` branch skips or fails the run."""
    for node in ast.walk(function):
        if not isinstance(node, ast.If) or not isinstance(node.test, ast.UnaryOp):
            continue
        if not isinstance(node.test.op, ast.Not):
            continue
        if not isinstance(node.test.operand, ast.Name):
            continue
        if node.test.operand.id not in GUARD_COUNTERS:
            continue
        for statement in node.body:
            for inner in ast.walk(statement):
                if isinstance(inner, ast.Attribute) and inner.attr in {"skip", "fail"}:
                    return True
                if isinstance(inner, ast.Raise):
                    return True
    return False


def _citation_loop(function: ast.FunctionDef) -> ast.For | None:
    for node in ast.walk(function):
        if not isinstance(node, ast.For):
            continue
        call = node.iter
        if (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "finditer"
        ):
            return node
    return None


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
    loop = _citation_loop(function)
    if loop is None:
        return [f"{path}: {CITATION_TEST} has no citation loop"]
    problems = [
        f"{path}:{node.lineno}: a citation is skipped without being counted or reported"
        for node in _bare_continues(loop)
    ]
    if not _has_zero_guard(function):
        problems.append(
            f"{path}: {CITATION_TEST} has no zero-compared guard, so a tree that "
            f"resolves documents but compares no citation passes"
        )
    return problems


def test_docs_contract_guard_fails_closed():
    """Every citation the guard visits is compared or reported, never dropped.

    The citation test walks each `token` at `path:line` in the docs. Each visit
    must land in a bucket: compared, filtered by a declared shape rule, excepted
    by the recorded baseline, or reported in `problems`. A bare `continue` is a
    silent fifth bucket, so a checkout with no compareable citation looks like a
    pass. The test also has to skip when it compared none, so an empty or fully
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
