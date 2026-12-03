# Validate an experiment

Validate lets a user check one experiment folder against its `runevidence.json` and learn, offline and without writing anything, which recorded files are missing or changed, which recorded values no longer match their source file, and which claims are now at risk. The exit code tells scripts the outcome.

## Sub-features

- `validate-clean` passes an untouched experiment with exit 0.
- `validate-broken` reports root causes and at-risk claims with exit 1 after files are deleted or edited.
- `validate-json` reports the same findings as machine-readable JSON.
- `validate-missing` reports a folder without a manifest with exit 2.
- `validate-strict` passes a folder with no warnings under `--strict`.
- `validate-readonly` writes nothing to the experiment folder.
- `inspect` summarizes runs, artifacts, results and claims, then runs the same checks.

## How to get to it (user POV)

- Run `runevidence validate <folder>` (or the manifest path) in a terminal.
- Add `--json` for machine-readable output, `--strict` to fail on warnings.
- Run `runevidence inspect <folder>` for a summary plus the same findings.

## Driving it with rgverify

Preconditions:

- Baseline preconditions from [README](./README.md) hold and doctor is healthy.
- `$RGV seed --run-id "$RUN" generic-experiment` copied `examples/generic-experiment` to `work/generic-experiment`.

- **Clean pass.** Validate the untouched copy. Run `$RGV cli --run-id "$RUN" --label validate-clean --expect-exit 0 -- runevidence validate generic-experiment`. Stdout ends with `OK: 0 errors, 0 warnings (exit 0)`.
- **Inspect.** Summarize it. Run `$RGV cli --run-id "$RUN" --label inspect-clean --expect-exit 0 -- runevidence inspect generic-experiment`. Stdout lists `claim-tuned-perfect` and `claim-tuning-helps` and ends with `Findings:` then `OK: 0 errors, 0 warnings (exit 0)`.
- **Read-only proof, before.** Run `$RGV files --run-id "$RUN" --label validate-readonly-before generic-experiment`. Ten files are listed.
- **Break it.** As a user would: `rm "$RUN_DIR/work/generic-experiment/data/test.csv"` and `sed -i 's/"accuracy": 1.0/"accuracy": 0.75/' "$RUN_DIR/work/generic-experiment/runs/tuned/metrics.json"`.
- **Broken report.** Run `$RGV cli --run-id "$RUN" --label validate-broken --expect-exit 1 -- runevidence validate generic-experiment`. Stdout contains `ERROR missing-file [test-data]`, `ERROR hash-mismatch [tuned-metrics]`, `ERROR result-value-mismatch [tuned-accuracy]` (records `1.0`, file contains `0.75`), `ERROR claim-at-risk [claim-tuned-perfect]`, `ERROR claim-at-risk [claim-tuning-helps]`, and ends with `FAIL: 5 errors, 0 warnings (exit 1)`.
- **JSON report.** Run `$RGV cli --run-id "$RUN" --label validate-json --expect-exit 1 -- runevidence validate generic-experiment --json`. Stdout is one JSON object with `"ok": false`, `"exit_code": 1`, `"counts": {"error": 5, ...}` and the same five `findings[].code` values.
- **Read-only proof, after.** Run `$RGV files --run-id "$RUN" --label validate-readonly-after generic-experiment`. Nine files; every sha256 except `runs/tuned/metrics.json` matches the before listing, and `runevidence.json` is byte-identical.
- **Missing manifest.** Run `$RGV cli --run-id "$RUN" --label validate-missing --expect-exit 2 -- runevidence validate no-such-folder`. Stdout has `ERROR manifest-not-found` and ends with `INVALID: manifest could not be checked (exit 2)`.
- **Strict.** Run `$RGV cli --run-id "$RUN" --label validate-strict --expect-exit 0 -- runevidence validate generic-experiment-clean --strict` after `$RGV seed --run-id "$RUN" generic-experiment-clean --from examples/generic-experiment`. Exit 0 because the example has no warnings. `--strict` turns a warning into exit 1; the warning-only case is listed under Not yet mapped in [README](./README.md).

## Gotchas

- `validate` prints only problems; use `inspect` when you need to see what the manifest records.
- A changed file produces both `hash-mismatch` and (if a JSON locator reads it) `result-value-mismatch`; deleting the shared test set puts both claims at risk. Count all five errors, not just the first.
- Paths in the manifest are relative to the manifest folder, so the copied example validates from `work/`. Do not "fix" a failure by validating the checkout's `examples/` instead.
- `sed -i` differs on macOS (`sed -i ''`). On Windows edit the file with Python or PowerShell.
- The second seed of the same example needs a different NAME; `seed` refuses an existing folder.
