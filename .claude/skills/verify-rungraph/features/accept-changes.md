# Accept intended changes

Rehash and add let a user record that a change was intended, without hand-editing digests: `rehash` re-records the sha256 and size of chosen artifacts (and refreshes JSON-located result values in changed files), and `add` starts tracking a new file. Both preview with `--dry-run` and refuse, writing nothing, when the request is ambiguous or a file is missing.

## Sub-features

- `rehash-dry-run` previews the re-record and leaves the manifest byte-identical.
- `rehash-run` re-records a run's files so `validate` passes again.
- `rehash-value-refresh` updates a JSON-located result value and prints `old -> new` plus the claims to re-read.
- `rehash-needs-target` refuses a bare `rehash` with no targets and no `--all`.
- `add-file` tracks a new file so `validate --strict` passes.
- `add-missing` refuses a path that does not exist and writes nothing.

## How to get to it (user POV)

- Run `runevidence rehash <folder> <artifact-id|run-id|path|glob>... [--dry-run]` or `--all`.
- Run `runevidence add <folder> <file>... [--kind KIND] [--dry-run]`.

## Driving it with rgverify

Preconditions:

- Baseline preconditions from [README](./README.md) hold and doctor is healthy.
- `$RGV seed --run-id "$RUN" generic-experiment` copied the example to `work/generic-experiment`.
- The user re-ran the tuned run: `sed -i 's/"accuracy": 1.0/"accuracy": 0.75/' "$RUN_DIR/work/generic-experiment/runs/tuned/metrics.json"`.

- **Failing state.** Run `$RGV cli --run-id "$RUN" --label rehash-before --expect-exit 1 -- runevidence validate generic-experiment`. Shows `hash-mismatch [tuned-metrics]` and `result-value-mismatch [tuned-accuracy]`.
- **Dry run.** Run `$RGV files --run-id "$RUN" --label rehash-dry-before generic-experiment`, then `$RGV cli --run-id "$RUN" --label rehash-dry-run --expect-exit 0 -- runevidence rehash generic-experiment run-tuned --dry-run`, then `$RGV files --run-id "$RUN" --label rehash-dry-after generic-experiment`. Stdout ends `Dry run: nothing was written.`; both listings have the same `runevidence.json` sha256.
- **Real rehash.** Run `$RGV cli --run-id "$RUN" --label rehash-run --expect-exit 0 -- runevidence rehash generic-experiment run-tuned`. Stdout has `tuned-metrics: sha256 33fa63b7a5ac... -> faa3e97e6acf..., 76 -> 77 bytes`, `result tuned-accuracy (test_accuracy): 1.0 -> 0.75`, `Re-read these claims; they rest on what changed: claim-tuned-perfect, claim-tuning-helps`, `Re-recorded 1 file and 1 result value (2 already up to date)` and `Wrote .../runevidence.json`.
- **Second view.** Run `$RGV cli --run-id "$RUN" --label rehash-validate --expect-exit 0 -- runevidence validate generic-experiment`. Ends `OK: 0 errors, 0 warnings (exit 0)`. Then `$RGV files --run-id "$RUN" --label rehash-after generic-experiment` shows a new `runevidence.json` sha256.
- **Needs a target.** Run `$RGV cli --run-id "$RUN" --label rehash-needs-target --expect-exit 2 -- runevidence rehash generic-experiment`. Output says `name what to re-record (artifact IDs, run IDs, paths or globs), or pass --all for everything`.
- **Add a file.** `printf 'notes\n' > "$RUN_DIR/work/generic-experiment/NOTES.md"`. Run `$RGV cli --run-id "$RUN" --label add-file --expect-exit 0 -- runevidence add generic-experiment generic-experiment/NOTES.md --kind report`. Stdout has `Added 1 artifact`. Then `$RGV cli --run-id "$RUN" --label add-validate --expect-exit 0 -- runevidence validate generic-experiment --strict`.
- **Add missing.** Run `$RGV cli --run-id "$RUN" --label add-missing --expect-exit 2 -- runevidence add generic-experiment generic-experiment/NOPE.md`. Output has `does not exist` and `Nothing was written.`

## Gotchas

- `add` resolves FILE relative to the current folder, not the manifest folder: from `work/`, write `generic-experiment/NOTES.md`. Plain `NOTES.md` exits 2 with `'NOTES.md' does not exist`.
- The value refresh happens only because the file's digest changed and the result has a scalar JSON locator. A wrong value next to an unchanged file stays an error.
- Passing all checks after `rehash` does not make a claim true. `claim-tuned-perfect` ("100% test accuracy") still validates with 0.75 recorded; the CLI tells you to re-read the listed claims.
- A target that is both an artifact ID and a folder is ambiguous and exits 2; use `id:`, `run:`, `path:`, `folder:` or `glob:` prefixes.
