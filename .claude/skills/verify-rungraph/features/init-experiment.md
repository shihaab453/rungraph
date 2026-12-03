# Start a manifest

Init lets a user point `runevidence` at an experiment folder that has no manifest and get a starter `runevidence.json` that records every file with its sha256 and size and turns each `runs/<name>/` subfolder into a run. It refuses to overwrite an existing manifest unless forced, and a forced replace keeps a backup.

## Sub-features

- `init-new` writes `runevidence.json` in a folder that has none.
- `init-validates` the new manifest passes `validate --strict`.
- `init-refuse-exists` refuses to overwrite without `--force` and writes nothing.
- `init-refuse-loss` refuses `--force` when the old manifest holds data the scan would drop, and writes nothing.
- `init-force-backup` with `--force --accept-loss`, saves the old manifest as `runevidence.json.bak` and replaces it.

## How to get to it (user POV)

- Run `runevidence init <folder> [--name NAME] [--id ID]` in a terminal.
- Re-run with `--force` (and `--accept-loss` if it says so) to regenerate.

## Driving it with rgverify

Preconditions:

- Baseline preconditions from [README](./README.md) hold and doctor is healthy.
- A user folder with no manifest. Create it by hand: `mkdir -p "$RUN_DIR/work/mine/runs/a" "$RUN_DIR/work/mine/data"`, `printf 'x,y\n1,2\n' > "$RUN_DIR/work/mine/data/train.csv"`, `printf '{"accuracy": 0.91}\n' > "$RUN_DIR/work/mine/runs/a/metrics.json"`.

- **Before.** Run `$RGV files --run-id "$RUN" --label init-before mine`. Two files, no `runevidence.json`.
- **Init.** Run `$RGV cli --run-id "$RUN" --label init-new --expect-exit 0 -- runevidence init mine --name "My experiment"`. Stdout has `Wrote .../work/mine/runevidence.json` and `1 runs, 2 artifacts, 0 results (adapter: generic)`.
- **After.** Run `$RGV files --run-id "$RUN" --label init-after mine`. Three files: the two data files with unchanged sha256, plus `mine/runevidence.json`.
- **Second view.** Run `$RGV cli --run-id "$RUN" --label init-validates --expect-exit 0 -- runevidence validate mine --strict`. Ends with `OK: 0 errors, 0 warnings (exit 0)`. Optionally `runevidence inspect mine` shows run `run-a` and artifacts `data-train.csv` and `runs-a-metrics.json`.
- **Refuse overwrite.** Run `$RGV cli --run-id "$RUN" --label init-refuse-exists --expect-exit 2 -- runevidence init mine`. Stderr or stdout says `already exists. Use --force to overwrite it.`; a `files` listing shows `runevidence.json` unchanged.
- **Refuse loss.** Run `$RGV cli --run-id "$RUN" --label init-refuse-loss --expect-exit 2 -- runevidence init mine --force --name "Renamed"`. Output says `the existing manifest holds data that init --force would drop. Nothing was written.` and `Re-run with --accept-loss to replace it.`; no `.bak` appears.
- **Forced replace with backup.** Run `$RGV cli --run-id "$RUN" --label init-force-backup --expect-exit 0 -- runevidence init mine --force --accept-loss --name "Renamed"`. Stdout starts `Saved the previous manifest to .../mine/runevidence.json.bak`. Then `$RGV files --run-id "$RUN" --label init-force-after mine` shows `runevidence.json.bak` whose sha256 equals the `runevidence.json` sha256 from `init-after`.

## Gotchas

- The loss gate fires even on an untouched generated manifest (it counts the recorded project name and runs), so `--force` alone exits 2. That is the delivered behavior, not a bug in the recipe.
- A later forced init whose old manifest is byte-identical to the newest backup reuses it (`The previous manifest is already saved in ...`) instead of creating `runevidence.json.bak.2`. To prove a second generation, change the manifest first.
- `--accept-loss` without `--force` is a usage error (exit 2).
- `init` hashes everything in the folder, including stray files you created during setup. Keep the scenario folder minimal.
- The generic adapter does not invent results or claims; `0 results` is expected.
