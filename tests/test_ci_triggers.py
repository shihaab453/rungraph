"""Pins on the CI workflow's triggers, so a pull request branch runs once.

``.github/workflows/ci.yml`` started its ``on:`` block with a bare ``push:``,
so a push to a pull request branch started the whole matrix twice: once for the
push event and once for the pull_request event. The two runs carry different
concurrency refs, so neither cancels the other.

The push trigger is now the main branch only. A pull request branch is covered
by the pull_request event, and main still gets a push run for post-merge
verification. Tag pushes no longer run the matrix either, which is intended
because nothing publishes from this workflow.

Each node parses the workflow as YAML and asserts one trigger shape. Restoring
the bare ``push:``, opening its branch filter to ``**`` or deleting a trigger
turns the matching node red, so a later edit cannot quietly re-enable the
duplicate run.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def _triggers() -> dict[Any, Any]:
    """Return the workflow's ``on:`` mapping, parsed from the YAML file."""
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(workflow, dict), f"{WORKFLOW} does not parse as a mapping"
    # A YAML 1.1 loader reads the unquoted ``on`` key as the boolean ``True``;
    # a 1.2 loader keeps the string. Accept either, never both.
    keys = [key for key in (True, "on") if key in workflow]
    assert len(keys) == 1, f"{WORKFLOW} has no single trigger mapping: {sorted(map(repr, workflow))}"
    triggers = workflow[keys[0]]
    assert isinstance(triggers, dict), f"{WORKFLOW} trigger block is not a mapping: {triggers!r}"
    return triggers


def test_push_trigger_is_the_main_branch_only():
    """A push runs the matrix on main only, never on a branch or a tag."""
    triggers = _triggers()
    assert "push" in triggers, "the push trigger is missing, so main gets no post-merge run"
    push = triggers["push"]
    assert isinstance(push, dict), f"the push trigger has no filter, so every branch and tag runs: {push!r}"
    assert set(push) == {"branches"}, f"the push trigger carries an unexpected filter: {sorted(push)}"
    branches = push["branches"]
    names = [branches] if isinstance(branches, str) else list(branches)
    assert names == ["main"], f"the push trigger is not the main branch only: {names!r}"
    assert all("*" not in name for name in names), f"the push trigger matches a wildcard: {names!r}"


def test_pull_request_trigger_stays_unfiltered():
    """Every pull request runs the matrix, with no path, branch or type filter."""
    triggers = _triggers()
    assert "pull_request" in triggers, "the pull_request trigger is missing, so pull requests run nothing"
    assert triggers["pull_request"] is None, (
        "the pull_request trigger has a filter beneath it: "
        f"{triggers['pull_request']!r}"
    )


def test_workflow_dispatch_trigger_stays_enabled():
    """A manual dispatch still runs the matrix."""
    triggers = _triggers()
    assert "workflow_dispatch" in triggers, "the workflow_dispatch trigger is missing"
