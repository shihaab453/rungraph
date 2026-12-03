# rungraph verification map

This directory is the maintained source for verifying the user-facing behavior of the `runevidence` and `rungraph` command-line tools. Read this index before driving, then use the matching feature file as the recipe. The harness is `rgverify.py`, described in [`../SKILL.md`](../SKILL.md).

## Baseline preconditions

- From the repo root: `RGV=.claude/skills/verify-rungraph/scripts/rgverify.py`, `export RGVERIFY_ROOT=/tmp/rungraph-verify`, `RUN=verify-<unique suffix>`, `RUN_DIR=$RGVERIFY_ROOT/$RUN`. The run root and the run directory it resolves to must be outside the checkout, the root must be a single line, and the root must be a directory; every command refuses one that is the checkout or inside it.
- `$RGV launch --run-id "$RUN"` ended with a `READY:` line. Use `--adapters` only for adapter features.
- `$RGV doctor --run-id "$RUN"` ends with `DOCTOR: healthy`; `work/` and `evidence/` are plain directories outside the checkout and `evidence/` exists.
- Each feature seeds its own scratch folders under `$RUN_DIR/work/` with `$RGV seed`. Never point a command at `examples/` in the checkout.
- Never drive a run directory that this verification did not launch.

## Driving conventions

- Run one feature per run id. The order below is a reading order, not a script for a single run: several features reuse `generic-experiment` and `ws`, a second seed of the same name refuses, and a fixture mutated by one feature breaks a later feature. Launch a fresh run for each feature.
- Every command runs through `$RGV cli --run-id "$RUN" --label <feature-id>-<step> --expect-exit <N> -- <command>`. Paths in `<command>` are relative to `$RUN_DIR/work/`. A label is one line and valid UTF-8.
- `seed NAME` takes a path relative to `work/`; an absolute name and a name that resolves to `work/` itself (`.`, `./`, `sub/..`) are refused, and a nested relative name like `nw/a` is fine.
- Scenario setup that a user would do by hand (delete a file, edit a metric, write a new file) uses plain shell commands on `$RUN_DIR/work/...`. Setup is not proof; the following `cli` step is.
- Treat every command as literal. Keep quoted names, IDs and flags unchanged.
- Assert on the stable handles: exit code, the final summary line, `ERROR <code> [<subject>]` finding lines, `--json` keys (`ok`, `exit_code`, `findings[].code`).
- Writing commands: take `$RGV files` before and after, so the transcript proves exactly which bytes changed.

## Proof and skip reporting

- CLI proof is the evidence transcript: `command:` (display), `argv:` (the typed argument list, the exact replayable form; `runevidence` and `rungraph` resolve from the run venv when that venv is on `PATH`), cwd, stdout, stderr, exit code and the expected-exit verdict. Replay from `argv:` when a command line needs an exact re-run.
- Mutation proof includes a read-only second view (`validate`, `inspect` or a `files` listing) after the writing command.
- Finish with `$RGV summary --run-id "$RUN"` and include its output; it exits 0 only with at least one checked expectation, no failed expectation, no failed files listing, no unreadable transcript, and no step without an expectation that exited nonzero or did not start.
- Report an unreachable path with the attempted command and the unmet precondition.
- Do not report a skipped entry point as verified through a different path.
- `$RGV cleanup --run-id "$RUN"` at the end; evidence stays in `$RUN_DIR/evidence/`.

## Feature entry contract

Each feature file starts with an H1 title and one paragraph describing the user-visible behavior. It then uses exactly four H2 sections in this order.

1. `Sub-features` lists short IDs with one line for each behavior.
2. `How to get to it (user POV)` lists every user entry point.
3. `Driving it with rgverify` starts with `Preconditions:` and uses labeled bullets that pair each user action with an exact command and observable result.
4. `Gotchas` lists traps that can waste or invalidate a verification run.

Keep implementation details out of the map. Name only user paths, stable handles, required state, commands, and observable proof.

## Features

- [Validate an experiment](./validate-experiment.md) covers `runevidence validate` and `inspect` on clean, broken, missing and strict cases, text and JSON.
- [Start a manifest](./init-experiment.md) covers `runevidence init`, the overwrite refusal, the `--force --accept-loss` backup, and validating the result.
- [Accept intended changes](./accept-changes.md) covers `runevidence rehash` (dry run and real) and `runevidence add`, including their refusals.
- [Build and check a workspace](./workspace.md) covers `rungraph discover`, `init`, `validate` and `report`, including a broken member.
- [Query recorded results](./query-results.md) covers `rungraph impact` and `compare`, and `runevidence compare`, `leaderboard` and `runs`.

Not yet mapped (add a file when you verify one): the warning-only `--strict` case (a folder whose only findings are warnings, where `validate` exits 0 without `--strict` and 1 with it), adapters (`runevidence init --adapter <name>`, `adapters`, `adapter-tags`, `rescan`), schema migration (`migrate`, `conditions`, `capture`), result/evidence/relationship authoring, the SQLite cache (`db-export`, `db-check`, `db-query`, `db-import`), review gates (`fingerprint`, `coverage-gate`, `review-gate`, `*-diff`), comparability (`comparability`, `assess`), workspace authoring (`patch`, `member`, `claim`, `relationship`) and `graph`.
