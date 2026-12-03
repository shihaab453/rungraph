# Query recorded results

Query commands let a user read what an experiment or a workspace recorded, without opening artifact files: which claims depend on a result (`rungraph impact`), one metric across members (`rungraph compare`), two runs side by side (`runevidence compare`), runs ranked by a metric (`runevidence leaderboard`), and the list of runs (`runevidence runs`). They are read-only and say so in their output.

## Sub-features

- `impact-known` lists the claims that depend on one workspace node with exit 0.
- `impact-unknown` reports an unknown node as `unresolved` with exit 2.
- `ws-compare` lists one metric's recorded value per member.
- `run-compare` diffs params and results of two runs in one manifest.
- `leaderboard` ranks runs by a metric; an absent metric lists every run as missing.
- `runs` lists runs with params and artifact/result counts.

## How to get to it (user POV)

- Run `rungraph impact <root> --from <node>`; nodes look like `result:<member>#<result-id>`.
- Run `rungraph compare <root> --metric <name> [--text|--json]`.
- Run `runevidence compare <folder> --base <run-id> --target <run-id>`.
- Run `runevidence leaderboard <folder> --metric <name> --direction max|min [--top N]`.
- Run `runevidence runs <folder>`.

## Driving it with rgverify

Preconditions:

- Baseline preconditions from [README](./README.md) hold and doctor is healthy.
- `$RGV seed --run-id "$RUN" ws --from examples/workspace-study` and `$RGV seed --run-id "$RUN" generic-experiment` are present and untouched.

- **Impact.** Run `$RGV cli --run-id "$RUN" --label impact-known --expect-exit 0 -- rungraph impact ws --from "result:tuned#tuned-accuracy"`. Stdout is `rungraph-impact` JSON whose `claims` are `claim-tuned` (member `tuned`) and `tuned-higher` (member `null`), with `"unresolved": []`.
- **Unknown node.** Run `$RGV cli --run-id "$RUN" --label impact-unknown --expect-exit 2 -- rungraph impact ws --from "result:tuned#nope"`. JSON has `"unresolved": [` listing `"result:tuned#nope"`, and `"exit_code": 2`.
- **Workspace compare.** Run `$RGV cli --run-id "$RUN" --label ws-compare --expect-exit 0 -- rungraph compare ws --metric test_accuracy --text`. Stdout has `Rows (2):`, `baseline/run-baseline/baseline-accuracy: 0.5`, `tuned/run-tuned/tuned-accuracy: 0.9`.
- **Run compare.** Run `$RGV cli --run-id "$RUN" --label run-compare --expect-exit 0 -- runevidence compare generic-experiment --base run-baseline --target run-tuned`. Stdout has `"learning_rate": 0.1 -> 0.03 [changed]`, `"test_accuracy": 0.5 -> 1.0 [changed] (target minus baseline: +0.5)` and `No artifact files were opened or checked.`
- **Leaderboard.** Run `$RGV cli --run-id "$RUN" --label leaderboard --expect-exit 0 -- runevidence leaderboard generic-experiment --metric test_accuracy --direction max`. Stdout ranks `1. run-tuned ("tuned"): 1.0` above `2. run-baseline ("baseline"): 0.5`.
- **Leaderboard, absent metric.** Run `$RGV cli --run-id "$RUN" --label leaderboard-missing --expect-exit 0 -- runevidence leaderboard generic-experiment --metric nope --direction max`. Stdout has `Eligible: 0/2 runs` and `Missing metric: 2 runs.`
- **Runs.** Run `$RGV cli --run-id "$RUN" --label runs --expect-exit 0 -- runevidence runs generic-experiment`. Stdout has `Runs (2):` with `run-baseline (baseline): 3 artifacts, 1 results`.
- **Read-only proof.** `$RGV files` on `ws` and `generic-experiment` before and after the queries show identical listings.

## Gotchas

- These commands read recorded values only; they pass on a folder whose files are broken. Pair them with `validate` before trusting a number.
- `rungraph impact` prints JSON by default and uses exit 2, not 1, for an unknown node.
- An absent metric in `leaderboard` is exit 0 with an empty ranking, not an error.
- `rungraph compare` reports pair comparability as `unavailable` for the shipped study because it records no run conditions; that is expected.
- Quote node IDs: `#` starts a shell comment when it follows a space.
