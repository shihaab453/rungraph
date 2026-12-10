"""The public text check is one caller away from mattering.

`scripts/check_public_text.py` exits 0 on a clean file and 2 on a flagged one,
but nothing invokes it, so on its own it cannot fail a review. This module pins
the CI job that calls it on a pull request title and body, and pins the four
properties that make the call trustworthy: the job is guarded to the
`pull_request` event by one job-level key on its own exact line, the payload
reaches the script through the two environment values and through no other
expression anywhere in the job, both `run` bodies are pinned as whole programs,
the trigger stays the bare `pull_request:` with no filter under it, and neither
the workflow nor the job declares a `defaults` block that could replace the
shell of a step which does not name one.

The job runs the objective rules only: an em dash, an HTML comment and a
co-author trailer. No name list is passed, so no private vocabulary is involved.

The workflow is read as lines and parsed as YAML. The line view pins the exact
lines: structure is read from stripped non-comment lines, so a commented-out
guard or run line can never satisfy an assertion, prose is read from the comment
lines on purpose, and the job block is bounded by indentation, so a renamed key
fails loudly instead of silently matching a neighbouring job. Beside the line
view, the file is loaded with `yaml.safe_load` and the parsed job is asserted
too, for two reasons: a misindented key leaves every text assertion green while
GitHub rejects the whole workflow and no check reports at all, and a parsed
`run` body is the only view of a command sequence that one surviving line
cannot forge.

PyYAML is not a direct dependency of this package: the `dev` extra installs
pytest and jsonschema only, and PyYAML arrives with the adapter packages under
`packages/`. The test job installs those adapters before it runs pytest (see
`.github/workflows/ci.yml`), so the parse nodes always have it in CI, and a
local install of `.[dev]` alone does not. The import is therefore guarded: with
no PyYAML, or with a PyYAML that is present but fails to import, the module
skips once with that reason instead of failing collection. The other fix,
adding PyYAML to the `dev` extra, would work as well, but it is a packaging
change and this branch is test-only plus the workflow job and the counts block.
"""

from __future__ import annotations

import re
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
SCRIPT = ROOT / "scripts" / "check_public_text.py"

JOB = "public-text-advisory"
JOB_TITLE = "public text (advisory)"
JOB_NAME = f"name: {JOB_TITLE}"

# The guard sits on the job, which is four spaces in. The run line is the bare
# script invocation, with no shell fallback after it.
GUARD_TEXT = "if: github.event_name == 'pull_request'"
GUARD = "    " + GUARD_TEXT
RUN = "run: python scripts/check_public_text.py pr-title.txt pr-body.txt"

# The only two GitHub expressions the job may carry, as env entries and as the
# parsed values. Every other expression, dotted, bracketed, indexed or
# otherwise, is an extra element and fails the payload assertions below.
PAYLOAD_TITLE = "PR_TITLE: ${{ github.event.pull_request.title }}"
PAYLOAD_BODY = "PR_BODY: ${{ github.event.pull_request.body }}"
PAYLOAD = (PAYLOAD_TITLE, PAYLOAD_BODY)
PAYLOAD_VALUES = (
    "${{ github.event.pull_request.title }}",
    "${{ github.event.pull_request.body }}",
)

WRITE_STEP = "Write the pull request title and body to files"
CHECK_STEP = "Check the title and body for objective hazards"

# Every key the reviewed job carries, and no other. A key such as `defaults`
# with a rewritten shell, or a second condition, would sit outside the text
# pins while changing what GitHub runs.
REVIEWED_JOB_KEYS = {
    "name",
    "if",
    "runs-on",
    "timeout-minutes",
    "permissions",
    "steps",
}

# The write step's `run` body, one entry per line, in order. The parsed view
# keeps the indentation and the trailing newline that a block scalar has, so a
# command added before, after or beside the program changes this string.
WRITE_RUN = (
    "\n".join(
        [
            "set -euo pipefail",
            "python - <<'PY'",
            "import os",
            'for name, path in (("PR_TITLE", "pr-title.txt"), ("PR_BODY", "pr-body.txt")):',
            '    with open(path, "w", encoding="utf-8", newline="\\n") as handle:',
            '        handle.write(os.environ.get(name) or "")',
            "PY",
        ]
    )
    + "\n"
)

# The check step's `run` body is the bare invocation and nothing else.
CHECK_RUN = "python scripts/check_public_text.py pr-title.txt pr-body.txt"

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


def parsed_document() -> dict:
    """The workflow loaded as YAML, with a parse failure named as an assertion."""
    relative = WORKFLOW.relative_to(ROOT)
    try:
        document = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise AssertionError(
            f"{relative} is not valid YAML, so GitHub rejects the whole workflow "
            f"and every required check stops reporting. Fix the indentation or "
            f"syntax at {error}."
        ) from error
    assert isinstance(document, dict), f"{relative} must parse to a mapping"
    return document


def parsed_job() -> dict:
    """The parsed job mapping, with the shape checks the text view cannot make."""
    relative = WORKFLOW.relative_to(ROOT)
    document = parsed_document()
    jobs = document.get("jobs")
    assert isinstance(jobs, dict), f"{relative} must have a jobs mapping"
    assert all(isinstance(job, dict) for job in jobs.values()), (
        f"every key under jobs in {relative} must be a job mapping, so a key "
        f"misindented to job level fails here"
    )
    assert JOB in jobs, f"{relative} must carry the {JOB!r} job"
    job = jobs[JOB]
    assert isinstance(job, dict), f"the {JOB!r} job in {relative} must be a mapping"
    return job


def _strings(node: object) -> list[str]:
    """Every string value under a parsed node, in document order."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        found: list[str] = []
        for value in node.values():
            found.extend(_strings(value))
        return found
    if isinstance(node, list):
        found = []
        for item in node:
            found.extend(_strings(item))
        return found
    return []


def test_workflow_parses_as_yaml_and_keeps_the_public_text_job_guarded() -> None:
    relative = WORKFLOW.relative_to(ROOT)
    document = parsed_document()
    job = parsed_job()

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
    # The bare trigger parses to None. Any filter, whether `paths`, `types`,
    # `branches` or `branches-ignore`, parses to a mapping here and would stop
    # the job running on most of the pull requests it exists for while every
    # text assertion above still read the key as present.
    assert triggers["pull_request"] is None, (
        f"the pull_request trigger in {relative} must stay the bare trigger, "
        f"found {triggers['pull_request']!r}; a filter under it silently stops "
        f"this job running on the pull requests it exists for"
    )


def test_public_text_job_has_no_defaults_and_only_the_reviewed_keys() -> None:
    relative = WORKFLOW.relative_to(ROOT)
    document = parsed_document()

    # A workflow-level `defaults.run.shell` applies to every step that does not
    # name its own shell. A shell of the form `bash -c "{0} || true"` would run
    # the check step's command and discard its exit 2, so a flagged body would
    # pass while every text pin still read the step as present and bare.
    assert "defaults" not in document, (
        f"{relative} must not set a workflow-level defaults block: a "
        f"defaults.run.shell would replace the shell of every step that does "
        f"not name one, so the check step's exit 2 could be swallowed"
    )

    job = parsed_job()
    assert "defaults" not in job, (
        f"the {JOB!r} job in {relative} must not override defaults, because a "
        f"rewritten shell would run the check step without failing on its exit 2"
    )
    assert set(job) == REVIEWED_JOB_KEYS, (
        f"the {JOB!r} job in {relative} must carry exactly the reviewed keys "
        f"{sorted(REVIEWED_JOB_KEYS)}, found {sorted(job)}; an added key can "
        f"change what GitHub runs while every text pin stays green"
    )


def test_public_text_job_reads_the_event_payload_through_the_environment() -> None:
    assert SCRIPT.is_file(), "the job must call a script that exists"
    job = parsed_job()
    block = job_block()
    lines = significant(block)

    # The guard is one job-level key on its own exact line at job indentation. A
    # guard moved to a step is indented further, a commented-out guard is gone
    # from this view, and a widened guard changes the text, so each fails here.
    # The parsed `if` assertion above is the second line of defence.
    assert [line for line in block if line.strip() == GUARD_TEXT] == [GUARD], (
        f"the pull_request guard must be exactly one line, {GUARD!r}, at job "
        f"indentation"
    )
    assert [line for line in lines if line.startswith("if:")] == [GUARD_TEXT], (
        "the only condition must be the pull_request guard"
    )

    # The trigger block is the four keys, with the push branch filter that
    # keeps a branch push from running the matrix twice and the other three
    # bare. A `paths` or `branches` filter under `pull_request` is a line
    # inside the block, so it fails this comparison.
    trigger = significant(on_block())
    assert trigger == [
        "on:",
        "push:",
        "branches: [main]",
        "pull_request:",
        "workflow_dispatch:",
    ], f"the on block must be the three events with the main push filter, found {trigger}"

    # Ubuntu only: the checker needs nothing else and a matrix would add no
    # coverage.
    runs_on = [line for line in lines if line.startswith("runs-on:")]
    assert runs_on == ["runs-on: ubuntu-latest"], runs_on
    assert not any("matrix." in line for line in lines)

    # The title and body enter through the environment. Every line of the job
    # that carries an expression must be one of the two env entries, so an
    # inline use in a run body, bracketed or indexed or dotted, adds a third
    # element and fails, and so does a different expression.
    expressions = [line for line in lines if "${{" in line]
    assert expressions == list(PAYLOAD), (
        "the only expressions allowed in the job are the two environment "
        f"payload values, found {expressions}"
    )
    assert lines.count("env:") == 1, "the job must carry one env block"
    env_at = lines.index("env:")
    assert lines[env_at + 1 : env_at + 3] == list(PAYLOAD), (
        "the payload must be the two values of the env block"
    )

    # The parsed view cannot be forged by one surviving line: any string value
    # carrying an expression, at any depth, must be one of the two payloads.
    parsed_expressions = [text for text in _strings(job) if "${{" in text]
    assert parsed_expressions == list(PAYLOAD_VALUES), (
        "the only expressions allowed anywhere in the parsed job are the two "
        f"environment payload values, found {parsed_expressions}"
    )

    # Both run bodies are pinned whole, as the parsed programs GitHub runs. An
    # appended command, a redirect, a truncated program or a replaced
    # interpreter changes the string, so a flag cannot be swallowed after the
    # checker or before it.
    steps = job.get("steps")
    assert isinstance(steps, list), "the job must have a steps list"
    assert len(steps) == 4, (
        f"the job must be checkout, setup-python and the two steps below, "
        f"found {len(steps)} steps"
    )
    assert steps[0].get("uses") == "actions/checkout@v7", steps[0]
    assert steps[1].get("uses") == "actions/setup-python@v7", steps[1]
    assert steps[2] == {
        "name": WRITE_STEP,
        "env": {"PR_TITLE": PAYLOAD_VALUES[0], "PR_BODY": PAYLOAD_VALUES[1]},
        "shell": "bash",
        "run": WRITE_RUN,
    }, "the environment write step changed"
    assert steps[3] == {"name": CHECK_STEP, "shell": "bash", "run": CHECK_RUN}, (
        "the check step must be the bare script invocation with an explicit "
        "bash shell, so no workflow or job default shell can swallow its exit 2"
    )

    # `continue-on-error` is read from the parsed mapping, so an escaped key
    # spelling such as "continue\x2don-error" satisfies the text pin below but
    # not this one. Neither the job nor any step may allow a failure.
    assert job.get("continue-on-error") is not True, (
        "the job must not set continue-on-error, or a flagged body would not "
        "fail the check"
    )
    for index, step in enumerate(steps):
        assert step.get("continue-on-error") is not True, (
            f"step {index} must not set continue-on-error, or a flagged body "
            f"would not fail the check"
        )

    # The same two bodies in the line view, plus the text-level escapes.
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
