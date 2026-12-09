"""The public text check is one caller away from mattering.

`scripts/check_public_text.py` exits 0 on a clean file and 2 on a flagged one,
but nothing invokes it, so on its own it cannot fail a review. This module pins
the CI job that calls it on a pull request title and body, and pins the three
properties that make the call trustworthy: the job is guarded to the
`pull_request` event, the payload reaches the script through the environment
rather than a shell interpolation of the body, and the job stays out of the
required set.

The job runs the objective rules only: an em dash, an HTML comment and a
co-author trailer. No name list is passed, so no private vocabulary is involved.

The workflow is read as lines and parsed as YAML. The line view pins the exact
lines: structure is read from stripped non-comment lines, so a commented-out
guard or run line can never satisfy an assertion, prose is read from the comment
lines on purpose, and the job block is bounded by indentation, so a renamed key
fails loudly instead of silently matching a neighbouring job. Beside the line
view, one node loads the file with `yaml.safe_load` and checks the parsed job,
because a misindented key leaves every text assertion green while GitHub rejects
the whole workflow and no check reports at all. PyYAML is installed in every job
that runs pytest (the test job imports `yaml` after installing the adapters), so
the module imports it directly.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
SCRIPT = ROOT / "scripts" / "check_public_text.py"

JOB = "public-text-advisory"
JOB_TITLE = "public text (advisory)"
JOB_NAME = f"name: {JOB_TITLE}"

# The guard sits on the job, which is four spaces in. The run line is the bare
# script invocation, with no shell fallback after it.
GUARD = "    if: github.event_name == 'pull_request'"
RUN = "run: python scripts/check_public_text.py pr-title.txt pr-body.txt"

# A job key or a job-level key sits at two spaces of indent. Everything below it
# is indented further, so the first line that is not closes the block.
_NEXT_TOP_LEVEL = re.compile(r"^  [^ #]")


def workflow_lines() -> list[str]:
    """The workflow split into lines, so CRLF on a Windows checkout is irrelevant."""
    return WORKFLOW.read_text(encoding="utf-8").splitlines()


def _is_comment(line: str) -> bool:
    """True for a YAML comment line at any indent."""
    return line.lstrip().startswith("#")


def significant(lines: list[str]) -> list[str]:
    """The stripped non-comment, non-blank lines of a block.

    Assertions run over this view, so a commented-out `if:` or a commented-out
    run line is absent rather than a matching substring. A line that only
    appears in prose cannot stand in for the structure it describes.
    """
    return [line.strip() for line in lines if line.strip() and not _is_comment(line)]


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


def on_block() -> list[str]:
    """Return the workflow's top-level `on:` block."""
    lines = workflow_lines()
    keys = [index for index, line in enumerate(lines) if line.strip() == "on:"]
    assert len(keys) == 1, f"expected exactly one 'on:' block, found {len(keys)}"
    start = keys[0]
    end = len(lines)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.strip() and not line.startswith((" ", "\t")) and not _is_comment(line):
            end = index
            break
    return lines[start:end]


def test_workflow_parses_as_yaml_and_keeps_the_public_text_job_guarded() -> None:
    relative = WORKFLOW.relative_to(ROOT)
    try:
        document = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise AssertionError(
            f"{relative} is not valid YAML, so GitHub rejects the whole workflow "
            f"and every required check stops reporting. Fix the indentation or "
            f"syntax at {error}."
        ) from error

    # The parsed view catches what the line assertions cannot: a key at the
    # wrong level, which the text still reads as present but GitHub rejects.
    assert isinstance(document, dict), f"{relative} must parse to a mapping"
    jobs = document.get("jobs")
    assert isinstance(jobs, dict), f"{relative} must have a jobs mapping"
    assert all(isinstance(job, dict) for job in jobs.values()), (
        f"every key under jobs in {relative} must be a job mapping, so a key "
        f"misindented to job level fails here"
    )
    assert JOB in jobs, f"{relative} must carry the {JOB!r} job"
    job = jobs[JOB]
    assert job.get("name") == JOB_TITLE, (
        f"the parsed {JOB!r} job in {relative} must be named {JOB_TITLE!r}"
    )
    assert job.get("if") == "github.event_name == 'pull_request'", (
        f"the parsed {JOB!r} job in {relative} must keep its pull_request-only "
        f"condition, found {job.get('if')!r}"
    )

    # YAML 1.1 reads a bare `on` key as the boolean True, so try both spellings.
    triggers = document.get("on", document.get(True))
    assert isinstance(triggers, dict), f"{relative} must have an on mapping"
    assert "pull_request" in triggers, f"{relative} must subscribe to pull_request"


def test_public_text_job_reads_the_event_payload_through_the_environment() -> None:
    assert SCRIPT.is_file(), "the job must call a script that exists"
    block = job_block()
    lines = significant(block)

    # The guard is a job-level key on its own exact line. A guard moved to a
    # step, commented out, or widened to a second event is not this guard.
    assert block.count(GUARD) == 1, f"expected exactly one {GUARD!r} at job indent"
    assert [line for line in lines if line.startswith("if:")] == [
        "if: github.event_name == 'pull_request'"
    ], "the only condition must be the pull_request guard"

    # The workflow subscribes to the pull request event.
    trigger = significant(on_block())
    assert trigger[0] == "on:", trigger
    assert "pull_request:" in trigger, trigger

    # Ubuntu only: the checker needs nothing else and a matrix would add no
    # coverage.
    runs_on = [line for line in lines if line.startswith("runs-on:")]
    assert runs_on == ["runs-on: ubuntu-latest"], runs_on
    assert not any("matrix." in line for line in lines)

    # The title and body enter through the environment. Each appears exactly
    # once, on its own exact env line, so any inline use outside the env block,
    # bracketed or not, adds an element and fails.
    payload = [line for line in lines if "github.event.pull_request." in line]
    assert payload == [
        "PR_TITLE: ${{ github.event.pull_request.title }}",
        "PR_BODY: ${{ github.event.pull_request.body }}",
    ], payload
    assert lines.count("env:") == 1, "the job must carry one env block"
    env_at = lines.index("env:")
    assert lines[env_at + 1 : env_at + 3] == payload, (
        "the payload must be the two values of the env block"
    )

    # The write step is the Python program that reads os.environ. Its lines are
    # pinned in order, so a shell write or an edited program fails rather than
    # passing on one surviving word.
    program = [
        "python - <<'PY'",
        "import os",
        'for name, path in (("PR_TITLE", "pr-title.txt"), ("PR_BODY", "pr-body.txt")):',
        'with open(path, "w", encoding="utf-8", newline="\\n") as handle:',
        'handle.write(os.environ.get(name) or "")',
        "PY",
    ]
    program_at = lines.index(program[0])
    assert lines[program_at : program_at + len(program)] == program, (
        "the environment write step changed"
    )

    # The check step is exactly the bare script invocation. A shell fallback, an
    # appended command or continue-on-error would let a flagged line pass, so
    # the run lines are compared in full and neither escape is allowed.
    run_lines = [line for line in lines if line.startswith("run:")]
    assert run_lines == ["run: |", RUN], run_lines
    assert not any("continue-on-error" in line for line in lines)
    assert not any("||" in line for line in lines)
    assert not any("--tokens" in line for line in lines)


def test_public_text_job_is_advisory_and_outside_the_required_checks() -> None:
    block = job_block()
    lines = significant(block)
    assert JOB_NAME in lines, "the job name must say it is advisory"

    # The required set is a repository ruleset, which a repository change cannot
    # edit. The prose must name that owner-only step, must not claim the job is
    # required, and must list all three rules the script applies.
    comments = "\n".join(line.strip() for line in block if _is_comment(line))
    assert "not in the recorded required checks" in comments
    assert "main-pr-ci-guardrails" in comments
    assert "owner must add" in comments
    assert "em dash" in comments and "HTML comment" in comments
    assert "co-author trailer" in comments

    # No job in this workflow can declare itself required; the only source of
    # that state is the ruleset named above.
    workflow = significant(workflow_lines())
    assert not any("required: true" in line for line in workflow)
    assert not any("required-checks:" in line for line in workflow)
