"""The public text check is one caller away from mattering.

`scripts/check_public_text.py` exits 0 on a clean file and 2 on a flagged one,
but nothing invokes it, so on its own it cannot fail a review. This module pins
the CI job that calls it on a pull request title and body, and pins the three
properties that make the call trustworthy: the job is guarded to the
`pull_request` event, the payload reaches the script through the environment
rather than a shell interpolation of the body, and the job stays out of the
required set.

The workflow is read as text, not parsed as YAML. The standard library has no
YAML parser, and PyYAML arrives only through the adapter extras, so importing
it would break a core-only install at collection time. The job block is bounded
by indentation and each assertion names the exact line shape it wants, so a
renamed key fails loudly instead of silently matching a neighbouring job.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
SCRIPT = ROOT / "scripts" / "check_public_text.py"

JOB = "public-text-advisory"
JOB_NAME = 'name: public text (advisory)'

# A job key or a job-level key sits at two spaces of indent. Everything below it
# is indented further, so the first line that is not closes the block.
_NEXT_TOP_LEVEL = re.compile(r"^  [^ #]")


def workflow_lines() -> list[str]:
    """The workflow split into lines, so CRLF on a Windows checkout is irrelevant."""
    return WORKFLOW.read_text(encoding="utf-8").splitlines()


def job_block() -> list[str]:
    """Return the workflow lines of the advisory public text job.

    The comment above the job key is part of the block: it is where the job
    records that it is advisory and names the owner-only ruleset step.
    """
    lines = workflow_lines()
    keys = [index for index, line in enumerate(lines) if line.strip() == JOB + ":"]
    assert len(keys) == 1, f"expected exactly one {JOB!r} job key, found {len(keys)}"
    start = keys[0]
    key = start
    while start > 0 and lines[start - 1].startswith("  #"):
        start -= 1
    end = len(lines)
    for index in range(key + 1, len(lines)):
        if _NEXT_TOP_LEVEL.match(lines[index]):
            end = index
            break
    return lines[start:end]


def test_public_text_job_reads_the_event_payload_through_the_environment() -> None:
    assert SCRIPT.is_file(), "the job must call a script that exists"
    block = job_block()
    text = "\n".join(block)

    # A push to main carries no pull request title or body, so the job is
    # guarded to the event that has one.
    assert "if: github.event_name == 'pull_request'" in text
    # The workflow also triggers on the event, so the guard is not the only
    # thing that has to be right.
    assert "  pull_request:" in workflow_lines()

    # Ubuntu only: the checker needs nothing else and a matrix would add no
    # coverage.
    runs_on = [line.strip() for line in block if line.strip().startswith("runs-on:")]
    assert runs_on == ["runs-on: ubuntu-latest"], runs_on
    assert "matrix." not in text

    # The title and body enter through the environment. Each appears exactly
    # once, on its own env line, so a value written straight into a `run:`
    # script would show up as a third occurrence and fail here.
    payload = [line.strip() for line in block if "github.event.pull_request." in line]
    assert payload == [
        "PR_TITLE: ${{ github.event.pull_request.title }}",
        "PR_BODY: ${{ github.event.pull_request.body }}",
    ], payload
    # The step that writes the files reads the environment, never the script
    # text of the body.
    assert "os.environ" in text
    assert "PR_TITLE" in text and "PR_BODY" in text

    # The script runs on both files with no name list, so only the objective
    # rules run: an em dash and a co-author trailer.
    assert "python scripts/check_public_text.py pr-title.txt pr-body.txt" in text
    assert "--tokens" not in text


def test_public_text_job_is_advisory_and_outside_the_required_checks() -> None:
    block = job_block()
    text = "\n".join(block)
    assert JOB_NAME in text, "the job name must say it is advisory"

    # The required set is a repository ruleset, which a repository change cannot
    # edit. The comment must name that owner-only step and must not claim the
    # job is required.
    assert "not in the recorded required checks" in text
    assert "main-pr-ci-guardrails" in text
    assert "owner must add" in text

    # No job in this workflow can declare itself required; the only source of
    # that state is the ruleset named above.
    workflow = "\n".join(workflow_lines())
    assert "required: true" not in workflow
    assert "required-checks:" not in workflow
