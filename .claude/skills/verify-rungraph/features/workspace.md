# Build and check a workspace

A workspace lets a user compose several experiment folders, each with its own `runevidence.json`, under one `rungraph.json`, then validate every member and the cross-member claims together. `rungraph` finds members, writes the workspace document, and reports which claims are supported or at risk.

## Sub-features

- `ws-validate-clean` validates the shipped two-member study with exit 0 and every claim `supported`.
- `ws-validate-broken` marks the dependent member and workspace claims `at-risk` with exit 1 after a member file changes.
- `ws-report` prints evidence, claim states and impact; `--json` gives the same as `rungraph-report` JSON.
- `ws-discover` lists manifests under a root with member IDs.
- `ws-init` writes `rungraph.json` from discovery; `--dry-run` writes nothing.
- `ws-init-refuse-exists` refuses to overwrite without `--force`.

## How to get to it (user POV)

- Run `rungraph validate <root> [--strict] [--json]`.
- Run `rungraph report <root> [--json|--markdown]`.
- Run `rungraph discover <root>` then `rungraph init <root> --id ID --name NAME [--dry-run]`.

## Driving it with rgverify

Preconditions:

- Baseline preconditions from [README](./README.md) hold and doctor is healthy.
- `$RGV seed --run-id "$RUN" ws --from examples/workspace-study` copied the study (members `baseline` and `tuned`).

- **Clean study.** Run `$RGV cli --run-id "$RUN" --label ws-validate-clean --expect-exit 0 -- rungraph validate ws --strict`. Stdout has `baseline (baseline): 0 errors, 0 warnings`, `tuned (tuned): 0 errors, 0 warnings`, `claim tuned-higher: supported`, and ends `OK: exit 0`.
- **Report.** Run `$RGV cli --run-id "$RUN" --label ws-report --expect-exit 0 -- rungraph report ws`. Stdout has `Current evidence:`, `Claims:` with `tuned-higher [workspace]: supported` and ends `exit 0`.
- **Break a member.** `printf '{"accuracy": 0.4}\n' > "$RUN_DIR/work/ws/tuned/metrics.json"`.
- **Broken study.** Run `$RGV cli --run-id "$RUN" --label ws-validate-broken --expect-exit 1 -- rungraph validate ws`. Stdout has `tuned (tuned): 3 errors, 0 warnings`, `claim claim-baseline: supported`, `claim claim-tuned: at-risk`, `claim tuned-higher: at-risk`, ends `FAIL: exit 1`.
- **Broken report JSON.** Run `$RGV cli --run-id "$RUN" --label ws-report-json --expect-exit 1 -- rungraph report ws --json`. Stdout is a JSON object with `"format": "rungraph-report"` and `"exit_code": 1`.
- **New workspace from folders.** `$RGV seed --run-id "$RUN" nw/a --from examples/generic-experiment` and `$RGV seed --run-id "$RUN" nw/b --from examples/workspace-study/baseline`. Run `$RGV cli --run-id "$RUN" --label ws-discover --expect-exit 0 -- rungraph discover nw`. Stdout is two lines, `a  prov-a` and `b  prov-b` (path, member ID).
- **Init dry run, before.** Run `$RGV files --run-id "$RUN" --label ws-init-dry-before nw`.
- **Init dry run.** Run `$RGV cli --run-id "$RUN" --label ws-init-dry --expect-exit 0 -- rungraph init nw --id study --name Study --dry-run`. Stdout `Would write .../nw/rungraph.json with 2 members.`
- **Init dry run, after.** Run `$RGV files --run-id "$RUN" --label ws-init-dry-after nw`. Both listings have the same file count and sha256 values, and neither has `nw/rungraph.json`.
- **Init.** Run `$RGV cli --run-id "$RUN" --label ws-init --expect-exit 0 -- rungraph init nw --id study --name Study`. Stdout `Wrote .../nw/rungraph.json (2 members).`; a `files` listing now includes `nw/rungraph.json` and every member file keeps its sha256.
- **Second view.** Run `$RGV cli --run-id "$RUN" --label ws-init-validate --expect-exit 0 -- rungraph validate nw --strict`. Ends `OK: exit 0`.
- **Refuse overwrite.** Run `$RGV cli --run-id "$RUN" --label ws-init-refuse-exists --expect-exit 2 -- rungraph init nw --id study --name Study`. Output is a `rungraph-error` JSON object with `"code": "exists"` and `"rungraph.json already exists; use --force"`.

## Gotchas

- Workspace commands never rewrite member manifests. If a member file changed bytes after `rungraph` ran, something else wrote it.
- `rungraph init` prints its refusal as JSON even without `--json`. Assert on the `code` field, not on prose.
- `rungraph discover` and `init` derive each member ID from the member path (`nw/a` becomes `prov-a`, `experiments/a` would become `prov-experiments-a`), not from the manifest's project ID. Use those IDs in `impact --from` nodes for a generated workspace.
- Exit 2 covers empty discovery, duplicate or nested manifests, and load failures; exit 1 means evidence problems.
- `seed` with a nested NAME (`nw/a`) creates the parent folder; the parent itself must not already be a seeded example.
