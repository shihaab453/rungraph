---
name: verify-rungraph
description: "Drive the runevidence and rungraph command-line tools from this checkout the way a user does (offline CLI: commands, stdout, exit codes, manifests and workspace files written) and capture transcript evidence. Use to prove a CLI behavior change end to end, to reproduce a user-visible bug, or before claiming a rungraph/runevidence feature works. Not a replacement for pytest."
---

# Verify rungraph (runevidence + rungraph CLIs)

This repo ships two console commands from one Python package (`runevidence` in `pyproject.toml`):

- `runevidence`: checks one ML experiment folder against its `runevidence.json` manifest (missing files, changed sha256, broken claims, wrong recorded values) and authors that manifest (`init`, `rehash`, `add`, ...).
- `rungraph`: composes several experiment folders into a `rungraph.json` workspace (`discover`, `init`, `validate`, `report`, `impact`, `compare`, ...).

Both are short-lived, offline CLIs. There is no server, port, login or database to keep alive. A user "touches" them by typing a command and reading stdout, stderr, the exit code, and the files it wrote. Optional adapter packages live in `packages/runevidence-*` and are a secondary surface. The Python library (`import runevidence`) is internal; verify through the CLI.

Everything here goes through one helper: `.claude/skills/verify-rungraph/scripts/rgverify.py` (standard library only, executable, also works as `python .claude/skills/verify-rungraph/scripts/rgverify.py ...` on Windows). Run it from the repo root. Below, `RGV` means that path.

```bash
RGV=.claude/skills/verify-rungraph/scripts/rgverify.py
export RGVERIFY_ROOT=/tmp/rungraph-verify    # parent of all runs (default: system temp dir + /rungraph-verify)
RUN=verify-$(date +%Y%m%d-%H%M%S)
RUN_DIR=$RGVERIFY_ROOT/$RUN                   # holds run.json, venv/, work/, evidence/
```

## Launch

```bash
$RGV launch --run-id "$RUN"              # core only
$RGV launch --run-id "$RUN" --adapters   # core plus the seven adapter packages
```

What it does: creates `$RUN_DIR` (the parent comes from `--root DIR`, else `RGVERIFY_ROOT`, else the system temp dir plus `/rungraph-verify`), builds a fresh venv there, and does a regular (not editable) `pip install` of this checkout, the same kind of install a user gets. The run root must be outside this checkout, and so must the run directory it resolves to: every subcommand refuses a root or a resolved run directory that is the checkout or inside it, and a root that exists but is not a directory, before creating or deleting anything. A root that holds a line break (CR, LF, VT, FF, U+001C to U+001E, NEL, U+2028 or U+2029), or a path the root resolves to that holds one, is refused with `REFUSED: root must be a single line. Nothing touched.`, and a resolved run directory that holds one is refused with `REFUSED: run directory must be a single line. Nothing touched.`, because the generated console scripts are line based. A run id that is a symlink, or resolves to a directory with a different name, is refused with `REFUSED: run id <id> resolves to a different directory; use a real directory name. Nothing touched.` It writes a `run.json` marker recording the checkout path, git HEAD, branch, expected version, whether the tree was already dirty, the absolute run directory it was written for, and a fingerprint of uncommitted source edits plus the contents of untracked source files.

Ready means the last line is `READY: runevidence <version> installed from <sha> (<branch>)`, with ` (dirty tree)` appended when the checkout had uncommitted or untracked source changes at launch, preceded by `RUN_ID=`, `RUN_DIR=` and `EVIDENCE_DIR=` lines. Any other ending is a failed launch: run cleanup for that run id, fix, and relaunch with a new run id. A launch takes a few seconds on a warm cache and up to about a minute on a cold one (pydantic download is cached by pip after the first time).

Isolation: every run has its own venv, scratch `work/` folder and `evidence/` folder, so two concurrent runs can work side by side with different run ids. Nothing is installed into the repo `.venv` or the system Python, and the CLIs never touch the network. The venv build, the install and every run command drop `PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV` and `PYTHONSTARTUP`, so a host environment pointing at this checkout cannot leak into the run. `launch` refuses an existing run id with `Pick another --run-id, or remove the old run directory with rm -rf <dir>`. Cleanup keeps `evidence/` and `run.json`, so the old run id stays refused after cleanup: relaunch with a new run id, or remove the old run directory with `rm -rf`.

Teardown is the Cleanup section. There is nothing left running to stop: each `cli` call starts and finishes its own command.

## Doctor

```bash
$RGV doctor --run-id "$RUN"
```

Read-only. Prints one `PASS`/`FAIL` line per check and ends with `DOCTOR: healthy` (exit 0) or `DOCTOR: NOT healthy, do not drive this run` (exit 1). It checks: the marker belongs to `rgverify`, is valid JSON and has the complete shape launch writes with the right field types (a missing field or a wrong-typed one prints `FAIL marker: <path> <problem>` and exits 1); the marker's `run_id` equals the run directory name, so a marker copied in from another run prints `FAIL marker: <path> belongs to run '<other>', not '<this>'` and exits 1; the marker's recorded `run_dir` equals the resolved run directory, so a marker copied to a second root that reuses the same run id prints `FAIL marker: <path> belongs to run directory <other>, not <this>` and exits 1; the run was built from this checkout; both binaries exist; the launch tree was clean or dirty; `runevidence --version` equals the version in `pyproject.toml`; `rungraph --help` exits 0; the imported package lives in the run venv or a directory strictly inside it (a sibling such as `venv-copy` is not inside, and an editable or leaked install fails too); git HEAD has not moved since launch; no source edits under `src/`, `packages/` or `pyproject.toml` since launch, including the contents of untracked source files and a tracked file holding non-UTF-8 bytes; `work/` and `evidence/` are still plain directories outside the checkout (a symlink, a broken symlink, a plain file or one that resolves inside the checkout is a `FAIL`). On a run launched with `--adapters`, it also checks that all seven adapter packages are installed and registered in the run venv. A missing binary gives a `FAIL` binary line and `NOT healthy`; the checks that need it are skipped rather than crashing. A `FAIL` on freshness or source edits means the install is stale: launch a new run to test the current code.

Run doctor first, and again whenever an output looks impossible.

## Drive

Seed a scratch copy of a checked-in example, then run real commands against it. Never drive the files under `examples/` directly: several commands write the manifest, and those fixtures are byte-exact (see `.gitattributes`).

```bash
$RGV seed --run-id "$RUN" generic-experiment                 # copies examples/generic-experiment to work/generic-experiment
$RGV seed --run-id "$RUN" ws --from examples/workspace-study  # copies to work/ws
$RGV cli  --run-id "$RUN" --label validate-clean --expect-exit 0 -- runevidence validate generic-experiment
$RGV files --run-id "$RUN" --label after-init mine            # sha256 + size listing of work/mine
```

- `cli` runs the command with `cwd=work/`, so paths are relative to `work/`. A leading `runevidence` or `rungraph` is always replaced by the binary inside the run venv, never whatever is first on your PATH. Shell features (pipes, `>`, `&&`) are not interpreted; for file edits that set up a scenario (deleting a file, changing a metric), do them with ordinary shell commands on `$RUN_DIR/work/...`, then prove the effect through `cli`.
- `cli` starts the command in `work/` but does not confine it: it is not a sandbox. A relative path that contains `..` and an absolute path can both reach outside the run and write elsewhere on the machine. Use relative paths without `..` for evidence inside the run, and only run commands you mean to run.
- `--expect-exit N` turns the step into an assertion: the helper exits 0 when the command's exit code equals N, else prints `EXPECTATION FAILED` and exits 1. Without it the helper exits with the command's own exit code.
- `files` lists every file under a `work/` subfolder with sha256 and size. Take one before and one after a writing command to prove what was (and was not) written. The transcript records `exit: 0` or `exit: 1`, and a failed listing (a missing folder or file) makes `summary` exit 1. Its listing is checked as a whole: the delimiter line, the numeric file count and the row count must agree.
- Stable handles to assert on, from real output: the summary line `OK: 0 errors, 0 warnings (exit 0)` / `FAIL: N errors, M warnings (exit 1)` / `INVALID: manifest could not be checked (exit 2)`; finding lines `ERROR <code> [<subject>]: ...` where `<code>` is a public, never-renamed finding code (README "What it checks"); with `--json`, the keys `ok`, `exit_code`, `counts`, `findings[].code`. Workspace: `OK: exit 0` / `FAIL: exit 1` and `claim <id>: supported|at-risk`.

Exit-code contract (README "Exit codes"): `0` no errors, `1` evidence problems (or warnings under `--strict`), `2` could not decide (missing or invalid manifest, bad arguments, a refused write). Writing commands that exit `2` write nothing.

The feature map in [`features/README.md`](features/README.md) is the recipe book: pick the feature, follow its steps literally. Run one feature per run id.

## Evidence

Every `cli` and `files` call writes one numbered file to `$RUN_DIR/evidence/` (`001-<label>.txt`, `002-<label>.files.txt`, ...). The number is the first free one at or above the next sequence, so a candidate already held by a file, directory or symlink is skipped instead of chosen: a collision cannot fail the write after the command ran. The numeric prefix grows past three digits, so step 1000 is `1000-<label>.txt` and is still counted. The filename stem is the sanitized label cut to 120 characters (the full label stays in the `label:` line), so a very long label still gets a transcript on a filesystem that caps names at 255 bytes. `work/` and `evidence/` must be plain directories outside the checkout; a missing `evidence/` is refused before a `cli` command runs, so a command can never write with no transcript, and `cli` and `files` also refuse an `evidence/` with no write bit (mode 0555) or one that is not accessible for writing, printing `REFUSED: <path>/evidence is not writable. Nothing touched.` before the command runs or the listing is taken. A label must be one line and valid UTF-8: a label with a line break, U+2028 or a `---` line is refused with `REFUSED: label must be a single line. Nothing touched.`, and one that cannot be encoded is refused with `REFUSED: label must be valid UTF-8. Nothing touched.` A `cli` transcript holds the label, cwd, `command:` display line, `argv:` exact list, exit code, expected exit and verdict as UTF-8 header lines, one line each, then the streams in a length-prefixed format: a line `--- stdout (N bytes) ---`, the raw stdout bytes, one separator newline, a line `--- stderr (M bytes) ---`, the raw stderr bytes and one final newline. Each header line is split on its first `:` and the key and value are stripped, so `expected exit:0` is still recognized; a present line with an empty or non-numeric value is unreadable at `summary` time. The final newline is the last byte of the file: any byte appended after it makes the transcript malformed. `N` and `M` are byte lengths and are authoritative: a reader extracts exactly `N` bytes after the stdout marker and exactly `M` bytes after the stderr marker, and the separator newlines are not part of either stream. The helper writes the file with `write_bytes`, so invalid UTF-8 and a stream without a final newline survive unchanged and there is no newline translation. The console rendering of the same step labels the sections for the operator and may replace invalid bytes with U+FFFD; the evidence file does not. A `files` transcript holds the label, target, file count, exit status, then the sha256 and size rows. `argv:` is `json.dumps` of the typed argument list, the exact replayable form; `command:` is only the display form, quoted so an argument with spaces stays one token. Every user-derived header value is escaped so it cannot add a line: `cwd:`, `command:`, `listing of:` and each listing row path escape CR, LF, VT, FF, U+001C to U+001E, NEL, U+2028 and U+2029. The display-only `EVIDENCE`, `RUN_DIR` and `EVIDENCE_DIR` lines and the summary run line get the same escaping, so a newline in a root cannot split terminal output. Non-UTF-8 bytes in an argument or path are recorded as visible backslash escapes. `runevidence` and `rungraph` in a replayed `argv:` resolve from the run venv when that venv is on `PATH`. Print the index and counts with:

```bash
$RGV summary --run-id "$RUN"   # exit 0 only with at least one checked expectation, no failed expectation, no failed files listing, and clean unasserted steps
```

The summary reports how many expectations were checked, how many failed, and how many steps ran without an expectation. It exits 1 when `evidence/` is missing, when no expectation was checked, when a transcript is unreadable (a 0-byte file, no label line, neither a command with an exit code nor a files entry, a command transcript missing its stdout or stderr section or carrying bytes after the final newline, a files transcript whose bytes after the header do not start with the exact `--- sha256  size  path ---` delimiter line, whose `files:` count is not a number, whose row count differs from that count (a lone `(missing or empty)` row counts as zero), or that holds a row which is not `<sha256>  <size>  <path>` as bytes (a blank or malformed row), or an expected-exit line with no parseable number, including an empty value), or when a step without an expectation exited nonzero or did not start. It reads each transcript as bytes and decodes only the header before the first `--- ` line, so a stream's bytes cannot affect the header. It recomputes each checked expectation from the recorded exit and the expected number and ignores the stored `MET`/`NOT MET` word: a transcript that records exit 1 against expected exit 0 fails even if its text says `MET`. A checked expectation that is not met prints `FAIL: N expectation(s) failed`, a failed files listing prints a `FAIL` line naming its transcript, and an unreadable transcript prints `FAIL: <name> is not a readable transcript`; all three also exit 1.

Evidence transcripts and `run.json` contain absolute local paths. Redact them before pasting evidence into a public artifact.

Proof standards:

- Drive the real user path: the installed console scripts with the arguments a user types. Do not import internals, call test helpers, or edit a manifest by hand to make a step pass.
- Capture the action and the resulting state: the command transcript plus a second, read-only view of the state (for example `validate` after `rehash`, or a `files` listing after `init`).
- Verify side effects alongside output: files created, manifest bytes changed or unchanged (`files` sha256 before and after), backups written.
- Dry runs: prove `--dry-run` writes nothing by comparing `files` listings before and after, not by trusting the `Dry run: nothing was written.` line.
- No mocks are needed: the tools are offline and read only local files.
- Label every step with the feature ID and entry point from the map (for example `--label validate-broken-json`).
- If a step cannot be reached (missing adapter, unmet precondition), report the attempted command and the unmet precondition. Never report an entry point as verified through a different one.

## Cleanup

```bash
$RGV cleanup --run-id "$RUN"
ls "$RUN_DIR/evidence"   # proof survives: transcripts are still here
```

Cleanup refuses any folder without a valid, complete, correctly typed `rgverify` marker, and a marker whose `run_id` is not the run directory name is refused the same way, so a copied marker cannot delete another run's `venv/` or `work/`. A marker whose recorded `run_dir` is a different directory is refused the same way even when the run id matches, so a marker copied to a second root cannot authorize removal there either. It first checks the `evidence/` folder it is about to keep: a symlink (including a broken one), a non-directory, or one that resolves inside the checkout prints `REFUSED: <path> is not a plain directory. Nothing touched.` (or `resolves inside the checkout`), and a missing `evidence/` prints `REFUSED: <path> is missing; this run was not launched or was modified. Nothing touched.`. Before removing either entry it checks both: if `venv/` or `work/` is a symlink or not a plain directory, it prints `REFUSED: <path> is not a plain directory; refusing to remove it. Nothing touched.`; if either resolves inside the checkout, it prints `REFUSED: <path> resolves inside the checkout. Nothing touched.` and leaves both in place. Nothing is removed on any refusal. It removes only `venv/` and `work/` of that one run, and keeps `evidence/` and `run.json`. It never kills anything by name (nothing is left running). Run it after every failed iteration too. Cleanup does not clear the existing-run refusal: the marker stays, so after cleanup relaunch with a new run id. Delete an old run's evidence yourself with `rm -rf <root>/<run-id>` once it is no longer needed.

## Helpers

`scripts/rgverify.py` subcommands, all taking `--run-id ID` (required except `launch`) and `--root DIR`:

| Subcommand | Purpose | Exit |
| --- | --- | --- |
| `launch [--adapters]` | Fresh venv + regular install of this checkout; records a clean or dirty tree | 0 ready, non-zero on failure |
| `doctor` | Read-only health, adapters and staleness check | 0 healthy, 1 not |
| `seed NAME [--from DIR]` | Copy a repo folder (default `examples/NAME`) into `work/NAME`; NAME is relative to `work/` (nested `nw/a` is fine) | 0, or refuses an absolute NAME, a NAME that resolves to `work/` itself (`.`, `./`, `sub/..`), outside the repo or `work/`, a missing or non-plain `work/` or `evidence/`, an unsafe NAME, an existing target or a file on the parent chain |
| `cli --label L [--expect-exit N] -- CMD...` | Run one command in `work/`, record transcript; L is one line and valid UTF-8; refuses a read-only `evidence/` before the command runs | see Drive |
| `files --label L [DIR]` | sha256 listing of `work/DIR`; L is one line and valid UTF-8; refuses a read-only `evidence/` | 0, 1 if missing |
| `summary` | Index of the evidence with expectation counts | 0 all checked met and at least one checked, and every transcript readable, 1 otherwise |
| `cleanup` | Remove venv and work, keep evidence; refuses a missing, symlinked or non-plain `evidence/` | 0, or refuses a missing or invalid marker (including a different `run_dir`), or an unsafe `evidence/` |

A run id may contain only letters, digits, dots and hyphens, must not be empty, `.` or `..`, and is capped at 100 characters. An invalid run id is refused before anything is created, and a longer one prints `REFUSED: run id is too long (max 100 characters). Nothing touched.` A run id that is a symlink, or that resolves to a directory with a different name, is refused with `REFUSED: run id <id> resolves to a different directory; use a real directory name. Nothing touched.` A multi-line root, or a root whose resolved path is multi-line, is refused with `REFUSED: root must be a single line. Nothing touched.`, and a resolved run directory that is multi-line is refused with `REFUSED: run directory must be a single line. Nothing touched.` Commands that need the run's files (`doctor`, `seed`, `cli`, `files`, `summary`, `cleanup`) refuse an unsafe or escaping run id, and every one of them refuses a `run.json` whose `run_id` is not the run directory name or whose recorded `run_dir` is a different directory, so a marker copied from another run, or copied between two roots that reuse the same run id, cannot authorize work or removal. `seed`, `cli` and `files` refuse a run whose `work/` was cleaned up instead of recreating it. All of them also refuse a `work/` or `evidence/` that is not a plain directory outside the checkout, `cli` and `files` refuse an `evidence/` that is not writable, and `cli`, `files` and `cleanup` refuse a missing `evidence/` before running, listing or removing anything.

Tests are separate: the fast suite is `.venv/bin/python -m pytest -q` (scale tests are excluded by default; the three differential base arms skip unless their `RUNEVIDENCE_DIFF_BASE*` worktrees exist).

## Keeping this skill honest

This skill lives in the project skill directory, `.claude/skills/verify-rungraph/`, and there is one copy. When a CLI command, message, exit code or example changes, update the matching file in `features/` in the same change and re-run that feature. A periodic maintenance pass walks that update loop.
