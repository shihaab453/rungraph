"""Pins on the CI workflow's triggers, so a pull request branch runs once.

``.github/workflows/ci.yml`` started its ``on:`` block with a bare ``push:``,
so a push to a pull request branch started the whole matrix twice: once for the
push event and once for the pull_request event. The two runs carry different
concurrency refs, so neither cancels the other.

The push trigger is now the main branch only. A pull request branch is covered
by the pull_request event, and main still gets a push run for post-merge
verification. Tag pushes no longer run the matrix either, which is intended
because nothing publishes from this workflow.

Each node parses the workflow as YAML and asserts one trigger shape. The push
branch list must be a real list holding exactly ``main``, the trigger set must
be exactly the three events, and ``pull_request`` must stay unfiltered. A bare
``push:``, a scalar or mapping branch filter, an added ``release:`` or
``schedule:`` trigger and a filter under ``pull_request`` each turn a named
node red, so a later edit cannot quietly re-enable the duplicate run or add an
event the workflow never had.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def _on_block() -> tuple[Any, dict[Any, Any]]:
    """Return the parser's ``on`` key and its mapping, read from the YAML file."""
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(workflow, dict), f"{WORKFLOW} does not parse as a mapping"
    # A YAML 1.1 loader reads the unquoted ``on`` key as the boolean ``True``;
    # a 1.2 loader keeps the string. Accept either, never both. The key the
    # parser produced is returned so a node can report it.
    keys = [key for key in (True, "on") if key in workflow]
    assert len(keys) == 1, f"{WORKFLOW} has no single trigger mapping: {sorted(map(repr, workflow))}"
    triggers = workflow[keys[0]]
    assert isinstance(triggers, dict), f"{WORKFLOW} trigger block is not a mapping: {triggers!r}"
    return keys[0], triggers


def _triggers() -> dict[Any, Any]:
    """Return the workflow's ``on:`` mapping, parsed from the YAML file."""
    return _on_block()[1]


def test_push_trigger_is_the_main_branch_only():
    """A push runs the matrix on main only, never on a branch or a tag."""
    triggers = _triggers()
    assert "push" in triggers, "the push trigger is missing, so main gets no post-merge run"
    push = triggers["push"]
    assert isinstance(push, dict), f"the push trigger has no filter, so every branch and tag runs: {push!r}"
    assert set(push) == {"branches"}, f"the push trigger carries an unexpected filter: {sorted(push)}"
    branches = push["branches"]
    assert isinstance(branches, list), (
        "the push trigger's branches is not a list, so its shape is unpinned: "
        f"{branches!r}"
    )
    # These two run before the exact equality, so each can be the assertion
    # that actually fails: a non-string or wildcard element is reported as
    # itself instead of as a generic list mismatch.
    non_strings = [name for name in branches if not isinstance(name, str)]
    assert not non_strings, f"the push trigger's branches holds a non-string element: {non_strings!r}"
    wildcards = [name for name in branches if "*" in name]
    assert not wildcards, f"the push trigger's branches matches a wildcard: {wildcards!r}"
    assert branches == ["main"], f"the push trigger is not the main branch only: {branches!r}"


def test_trigger_set_is_exactly_the_three_events():
    """The trigger set is exactly push, pull_request and workflow_dispatch."""
    key, triggers = _on_block()
    # The keys inside the block stay strings; only the top-level bare ``on``
    # becomes ``True`` under a YAML 1.1 loader, which ``key`` names.
    assert set(triggers) == {"push", "pull_request", "workflow_dispatch"}, (
        f"the trigger set under {key!r} is not exactly push, pull_request and "
        f"workflow_dispatch: {sorted(map(repr, triggers))}"
    )


def test_pull_request_trigger_stays_unfiltered():
    """Every pull request runs the matrix, with no path, branch or type filter."""
    triggers = _triggers()
    assert "pull_request" in triggers, "the pull_request trigger is missing, so pull requests run nothing"
    filters = triggers["pull_request"]
    # A null trigger and an empty mapping are the same thing to GitHub: both
    # run on every pull request with no filter. Anything else is a filter.
    assert filters is None or filters == {}, (
        f"the pull_request trigger has a filter beneath it: {filters!r}"
    )


def test_workflow_dispatch_trigger_stays_enabled():
    """A manual dispatch still runs the matrix."""
    triggers = _triggers()
    assert "workflow_dispatch" in triggers, "the workflow_dispatch trigger is missing"
