"""Reconstruct the discovery errors that precede the nested block.

This helper lives outside the ``scale``-marked module so its unit test runs in
the default suite. It is test support only; production ``discover`` passes
``result.errors`` straight to ``_preflight`` before any nested text exists.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from runevidence.workspace import CONSTRUCTION_REFUSAL, NESTING_REFUSAL


def discover_earlier_errors(
    errors: list[str], members: list[Any]
) -> list[str]:
    """The errors that precede the nested block, reconstructed from members.

    A member load error is ``f"{path}: {error}"``. A folder literally named
    "nested manifest" would make such an error start with the nested prefix, so
    the member-error multiset is checked before the prefix heuristic. That keeps
    a real earlier error that a bare prefix filter would drop.
    """
    expected = Counter(
        f"{item.path}: {item.error}" for item in members if item.error is not None
    )
    earlier: list[str] = []
    for error in errors:
        if error in (NESTING_REFUSAL, CONSTRUCTION_REFUSAL):
            continue
        if expected[error] > 0:
            expected[error] -= 1
            earlier.append(error)
            continue
        if error.startswith("duplicate manifest: "):
            earlier.append(error)
            continue
        if error.startswith("nested manifest: "):
            continue
        earlier.append(error)
    return earlier
