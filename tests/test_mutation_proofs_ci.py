"""The shipped mutation-proof registry is only a promise until a job runs it.

``scripts/check_mutation_proofs.py`` proves that each registered guard fails its
own node once the guard is removed, and ``scripts/mutation_proofs.json`` ships
one real entry. Nothing called the runner, so a false pin in that file could
still merge. This module pins the advisory CI job that runs exactly those two
paths on a pull request, and pins that the job is advisory: its name says so and
its comment records that adding it to the required ruleset is an owner step.

The workflow is parsed with ``yaml.safe_load`` so a misindented key cannot hide
behind a text search, and the job's command is asserted as one whole line, so a
trailing fallback command cannot ride along in the same ``run`` string.

PyYAML is not a direct dependency of this package: the ``dev`` extra installs
pytest and jsonschema only, and PyYAML arrives with the adapter packages under
``packages/``. The test job installs those adapters before it runs pytest (see
``.github/workflows/ci.yml``), so these nodes have it in CI, while a local
install of ``.[dev]`` alone does not. The import is therefore guarded and the
module skips once with that reason instead of failing collection.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

yaml = pytest.importorskip(
    "yaml",
    reason=(
        "PyYAML comes from the adapter packages that the CI test job installs "
        "before pytest; a local install of the dev extra alone does not "
        "provide it"
    ),
    exc_type=ImportError,
)

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
REGISTRY = ROOT / "scripts" / "mutation_proofs.json"

JOB_KEY = "mutation-proofs-advisory"
JOB_TITLE = "mutation proofs (advisory)"
COMMAND = (
    "python scripts/check_mutation_proofs.py "
    "--tree . --registry scripts/mutation_proofs.json"
)


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _job() -> dict:
    jobs = _workflow().get("jobs") or {}
    assert JOB_KEY in jobs, f"the workflow has no {JOB_KEY} job"
    return jobs[JOB_KEY]


def _triggers(workflow: dict) -> object:
    """Return the ``on`` value, which YAML 1.1 may read as the boolean True."""
    for key in ("on", True):
        if key in workflow:
            return workflow[key]
    return {}


def _job_comment() -> str:
    """Return the comment block directly above the job key, joined to one line."""
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    index = lines.index(f"  {JOB_KEY}:")
    block: list[str] = []
    for line in reversed(lines[:index]):
        if not line.startswith("  #"):
            break
        block.append(line[3:].strip())
    return " ".join(reversed(block))


def test_the_job_runs_the_runner_against_the_shipped_registry() -> None:
    job = _job()
    assert job["name"] == JOB_TITLE
    assert job["runs-on"] == "ubuntu-latest"
    commands = [
        step["run"].strip()
        for step in job["steps"]
        if isinstance(step.get("run"), str)
    ]
    assert COMMAND in commands, commands
    entries = json.loads(REGISTRY.read_text(encoding="utf-8"))
    assert isinstance(entries, list) and entries, "the shipped registry is empty"


def test_the_job_runs_on_a_pull_request() -> None:
    assert "pull_request" in _triggers(_workflow())
    assert _job()["if"] == "github.event_name == 'pull_request'"


def test_the_job_is_advisory_and_outside_the_required_set() -> None:
    job = _job()
    assert job["name"].endswith("(advisory)")
    assert not job["name"].startswith("pytest (")
    comment = _job_comment()
    assert "NOT a required ruleset context" in comment, comment
    assert "owner must add" in comment, comment
