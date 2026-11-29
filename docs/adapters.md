# Writing a RunEvidence adapter

An adapter teaches `runevidence init` how to read a folder that some tool
(or some lab convention) wrote, and turn it into a manifest. The checks
themselves never change per tool: adapters only produce manifests.

## The interface

```python
from pathlib import Path
from runevidence.adapters import Adapter, Discovery
from runevidence.models import Manifest


class MyToolAdapter(Adapter):
    name = "mytool"                    # used as: runevidence init --adapter mytool
    description = "Folders written by MyTool >= 2.0"

    def discover(self, root: Path) -> Discovery:
        """Look, don't touch. Return the files that matter and anything you
        recognized (run folders, tool version) in `details`."""

    def extract(self, root: Path, discovery: Discovery, *, project_id: str, project_name: str) -> Manifest:
        """Build the manifest: artifacts with sha256, runs, and (if the tool
        records them in plain JSON/CSV) results with locators."""
```

`Discovery` is a small dataclass: `root`, `files` (POSIX paths relative to
root) and a free-form `details` dict passed from `discover` to `extract`.

The reference implementation is `src/runevidence/adapters/generic.py`
(about 60 lines). For a complete separate package (its own `pyproject.toml`,
entry point, tests and example), copy the layout of
[`packages/runevidence-hydra`](../packages/runevidence-hydra).

### When the folder is not yours to read

If `root` holds nothing your adapter recognizes (for example, none of the
run folders it looks for), raise `runevidence.adapters.AdapterError` with a
message saying what was expected and what to try instead. `runevidence init`
prints `ERROR: adapter '<name>' cannot read <folder>: <message>`, exits 2 and
writes nothing. Do not silently return an empty manifest: the user most
likely pointed at the wrong folder or picked the wrong adapter.

## Rules

1. **Read-only.** Never write into `root`. The CLI decides where the manifest goes.
2. **Offline.** No network calls.
3. **Never execute or deserialize experiment files.** No `pickle.load`,
   `torch.load`, `joblib.load`, `yaml.load` without `SafeLoader`, `exec`, or
   importing code from the folder. Hash raw bytes with
   `runevidence.hashing.sha256_file`; parse only plain data formats (JSON,
   CSV, safely loaded YAML, or text logs), using safe parsers.
4. **Relative POSIX paths** in every `Artifact.path`.
5. **Unique IDs** across runs, artifacts, results and evidence (one namespace).
6. **Tool-specific detail goes in `metadata` / `params`**, never in new
   top-level fields. The core schema stays domain-agnostic.
7. **Do not invent claims.** Adapters may fill results that the tool recorded;
   `evidence` is for people to write.
8. **No absolute paths in the manifest.** Tools often record the machine's
   working folder (Hydra's `cwd`, `output_dir`). Leave those out: they leak
   user names and break the "move the folder and it still validates" promise.
9. **Keep tool dependencies out of core.** Anything that needs PyYAML or a
   tool's library lives in the adapter package
   (`tests/test_adapters.py::test_core_never_imports_tool_libraries`).

## Publishing an adapter

Ship it as its own package (for example `runevidence-mytool`) and register it
with an entry point in that package's `pyproject.toml`:

```toml
[project.entry-points."runevidence.adapters"]
mytool = "runevidence_mytool:MyToolAdapter"
```

After `pip install runevidence-mytool`, it shows up in `runevidence adapters`
and works with `runevidence init --adapter mytool`. Built-in names cannot be
overridden, and a plugin that fails to import is skipped rather than
breaking the CLI.

## Testing an adapter

Build a tiny fake folder in a pytest `tmp_path`, run `discover` and
`extract`, save the manifest with `runevidence.manifest.save_manifest`, then
assert `run_checks(load_manifest(folder)).findings == []`. That proves your
manifest is valid and consistent with the files on disk.

## Monorepo adapters and CI

Adapters that live in this repository go under `packages/<name>/` with
their tests in `packages/<name>/tests/`. Add that tests folder to
`testpaths` in the root `pyproject.toml`, start the test module with
`pytest.importorskip("<your_module>")` so a core-only setup still passes, and
add an install step plus a `get_adapter("<name>")` check to
`.github/workflows/ci.yml`, so CI fails instead of silently skipping if the
package stops installing.

## Available adapters

### `generic` (built in)

Any folder. Hashes every file; each `runs/<name>/` subfolder becomes a run.
No params, results or claims.

### `lightning` (`packages/runevidence-lightning`)

A PyTorch Lightning `CSVLogger` base directory holds `version_*/metrics.csv`. Any folder containing
`metrics.csv` is a run (the `version_*` layout is the common case). The adapter hashes every file
and turns every numeric cell into a schema 0.4
result with a `csv-cell` locator. Names are `<metric> @ <step>`; sparse/empty cells are skipped.
It uses the protected descriptor walk and refuses where POSIX directory-descriptor support is
unavailable.

```bash
pip install -e . -e ./packages/runevidence-lightning
runevidence init lightning_logs/ --adapter lightning
runevidence validate lightning_logs/ --strict
```

### `keras` (`packages/runevidence-keras`)

A Keras history CSV saved with `index_label="epoch"` holds one run's per-epoch metrics. The
adapter records every file as a hashed artifact and every numeric metric cell as a schema 0.4
result with a `csv-cell` locator; names are `<metric> @ <epoch>`. It uses the strict CSV profile
that verification uses, so a malformed file is refused rather than partially imported. Keras'
default `to_csv` writes an empty index header, which the strict profile cannot address; save with
`index_label="epoch"`. The adapter uses the protected descriptor walk and refuses on hosts
without POSIX directory-descriptor support; use `--adapter generic` there.

```bash
pip install -e . -e ./packages/runevidence-keras
runevidence init runs/ --adapter keras
runevidence validate runs/ --strict
```

### `sacred` (`packages/runevidence-sacred`)

A Sacred `FileStorageObserver` base directory holds one folder per run with `run.json`,
`config.json`, `metrics.json`, `cout.txt` and copied artifacts. The adapter records one run per
folder containing `run.json`, the configuration as params, every file as a hashed artifact, and
every scalar metric value as a schema 0.3 result with a JSON Pointer locator into
`metrics.json`. Names are `<metric> @ <step>`, with a stable suffix for repeated steps;
non-scalar and parseable non-finite values are skipped. A file that fails the strict JSON
locator profile is retained as an artifact but listed under `metadata.sacred.unreadable`, and
`runevidence inspect` shows that note. Content files are read through the protected descriptor
walk (never a resolve-then-read path pair) with a 50 MiB cap; artifacts are stream-hashed through
the same walk, so a parent swapped after discovery cannot expose an outside file. An unreadable
file or directory refuses `init` with exit 2 and no manifest, and a host without POSIX
directory-descriptor support refuses `--adapter sacred` rather than using the unprotected
fallback. No Sacred installation is required, and an external symlink is never read.

```bash
pip install -e . -e ./packages/runevidence-sacred
runevidence init runs/ --adapter sacred
runevidence validate runs/ --strict
```

### `wandb` (`packages/runevidence-wandb`)

A local W&B run folder holds `wandb-summary.json` (or `files/wandb-summary.json`), the
configuration in `files/config.yaml`, and `files/wandb-metadata.json`. The adapter records one
run per such folder, the YAML configuration as params, every file as a hashed artifact, and
every finite numeric summary value as a schema 0.3 result with a JSON Pointer locator. Keys
beginning with `_` (W&B bookkeeping such as `_runtime`) and non-numeric/non-finite values are
skipped. It uses the protected descriptor walk and refuses hosts without POSIX
directory-descriptor support; no W&B package is required. See
`examples/wandb-summary/`.

```bash
pip install -e . -e ./packages/runevidence-wandb
runevidence init wandb/ --adapter wandb
runevidence validate wandb/
```

### `hydra` (`packages/runevidence-hydra`)

For projects run with [Hydra](https://hydra.cc). Install it next to
RunEvidence (Hydra itself is not needed, only PyYAML). From the repository
root, install the local core and adapter together:

```
pip install -e . -e ./packages/runevidence-hydra
runevidence adapters                      # lists "hydra"
runevidence init --adapter hydra path/to/project
runevidence validate path/to/project
```

How it reads the folder:

- **Runs:** every folder that holds a `.hydra/` subfolder, at any depth. So
  Hydra's defaults (`outputs/<date>/<time>/`,
  `multirun/<date>/<time>/<job number>/`) and custom `hydra.run.dir` /
  `hydra.sweep.dir` locations all work. Run IDs come from the folder path,
  e.g. `run-multirun-2026-10-25-19-16-16-1`. Pointing `init` at a single run
  folder also works (that folder becomes the one run).
- **params:** the composed config from `.hydra/config.yaml`.
- **metadata.hydra:** `overrides` (from `overrides.yaml`), `choices`
  (config-group picks such as `optimizer: adam`; Hydra's own `hydra/*` groups
  are left out), `job_name`, `job_num` (sweep jobs only), `override_dirname`,
  `mode` (`RUN` or `MULTIRUN`), `version`, and `sweep_dir` for jobs inside a
  folder with `multirun.yaml`.
- **started_at:** parsed from Hydra's default `<date>/<time>` folder names
  when present (for sweep jobs this is the sweep's start). Otherwise empty.
- **Artifacts:** every file, hashed. Files inside a run folder get its
  `run_id` (the innermost run if folders nest). `.hydra/*` and
  `multirun.yaml` get `kind: "config"`; `*.log` in a run folder gets
  `kind: "log"`.
- **Not recorded:** results (Hydra stores no metrics), claims, and the
  absolute paths in `hydra.yaml`.

Edge cases:

- **No `.hydra/` anywhere:** `init` exits 2 and writes nothing. Runs started
  with `hydra.output_subdir=null` have no `.hydra/` folder, so they cannot be
  recognized; use `--adapter generic` for those.
- **A `.hydra/` file that will not parse** (broken YAML, an unsafe tag such
  as `!!python/object`, or the wrong shape) is still hashed, its contents are
  skipped, and its path is listed in `metadata.hydra.unreadable`, with a
  short reason per path in `metadata.hydra.unreadable_reasons`. YAML is only
  read with `yaml.safe_load`, so nothing in it is ever executed.
- **YAML aliases that expand too far or refer to themselves.** Anchors and
  aliases let a file of a few hundred bytes describe billions of values, or
  a structure that contains itself. Each parsed `.hydra/` file is converted
  without recursion and under fixed limits, counted after aliases are
  expanded: 100,000 values, 2,000,000 characters of text (keys, strings and
  integer digits) and 64 nesting levels. Conversion stops as soon as a limit
  is passed, so memory stays bounded. A file over a limit, a self-referencing
  alias, or nesting too deep for the YAML/JSON parser is treated like any
  other unreadable file: hashed, contents skipped, reason recorded. Normal
  anchors and `<<` merges well under the limits are expanded as before.
- **YAML-only values** (dates, `.nan`, sets, non-string keys) are converted
  to plain JSON (`"2026-10-25"`, `"nan"`, a sorted list, string keys), so the
  manifest stays standard JSON.
- **Scripts that imitate Hydra's layout** with `config.json` /
  `overrides.json` instead of YAML (like `examples/dogfood-mlp-sweep`) are
  read too.

Example: `examples/hydra-sweep/` is real Hydra 1.3.8 output (one single run,
one two-job sweep). Its `runevidence.json` is exactly what the adapter
writes, and a test checks that it still does.

### `mlflow` (`packages/runevidence-mlflow`)

Reads an **existing local MLflow file store**. MLflow itself is not needed;
the adapter parses plain files and uses PyYAML's safe loader for metadata.
Package version `0.1.1` follows the core release line and requires
`runevidence>=0.1.1,<0.2.0`. No package is published to PyPI by this workflow.

From the repository root, install both editable packages together:

```bash
pip install -e . -e ./packages/runevidence-mlflow
runevidence adapters                          # lists "mlflow"
runevidence init --adapter mlflow path/to/mlruns
runevidence validate path/to/mlruns --strict
```

For regular installs, install the local core **first**, so the adapter's
dependency is already satisfied:

```bash
pip install .
pip install ./packages/runevidence-mlflow
```

You can instead point `init` at a project containing `mlruns/`. Paths in the
manifest are relative to whichever root you choose. The recognized layout is:

```text
mlruns/
  <experiment-id>/
    meta.yaml
    <run-id>/
      meta.yaml
      params/<parameter-name>
      metrics/<metric-name>
      tags/<tag-name>
      artifacts/<logged-files>
```

How it reads the folder:

- **Experiments and runs:** experiment/run metadata identifies the runs.
  Experiment details go in `metadata.mlflow`; run metadata records the
  experiment and original run IDs. A copied `meta.yaml` inside an artifact
  does not create another run.
- **Params:** UTF-8 text files under `params/`, kept as strings, including
  numeric-looking values. Nested keys retain `/` in their names.
- **Start time:** `start_time` is read as milliseconds since the Unix epoch
  and converted to UTC.
- **Results:** one summary per readable metric history under `metrics/`.
  Rows are `timestamp value step`, or the legacy `timestamp value` format
  with step zero. The summary uses the greatest `(step, timestamp, value)`,
  so an out-of-order append does not pick the wrong step. This follows
  [MLflow's file-store metric selection](https://github.com/mlflow/mlflow/blob/v2.22.2/mlflow/store/tracking/file_store.py).
  Results link to the hashed metric file. No claims are inferred.
- **Artifacts:** ordinary files inside the selected root are hashed,
  including metadata, params, metric histories and logged artifacts. Files
  under a recognized run belong to that run. Experiment metadata and
  project files have no producing run.
- **Reported environment tags:** `metadata.mlflow.reported` copies up to
  three run tag files, each read whole and bounded at 1024 bytes:
  `tags/mlflow.source.git.commit` (exactly 40 or 64 lowercase hex
  characters), `tags/mlflow.version` (dotted, optional `rc`/`post`/`dev`
  suffix; stock MLflow writes no version tag) and `tags/mlflow.source.type`
  (one of `LOCAL`, `PROJECT`, `NOTEBOOK`, `JOB`, `RECIPE`, `UNKNOWN`).
  Values are recorded in sorted key order under the fixed marker
  `basis: "mlflow-run-tag"`; absent, non-canonical, oversize, undecodable,
  unreadable or pattern-failing files are omitted, and the key is absent
  when nothing survives. One tag file is the only source for each claim, so
  `meta.yaml` `source_name`, `user_id`, `source_version`, `entry_point_name`
  and other tags are still ignored. These are client-written declarations,
  not execution truth: a client can choose a value shaped like a commit, a
  numeric id or the enum token, and no reported value feeds conditions,
  comparability or verification.
- **Environment declarations:** `conda.yaml`, `requirements.txt` and
  `python_env.yaml` at any depth under a run's `artifacts/` (including
  `artifacts/<model>/` written by `log_model`) get artifact kind
  `environment-declaration`. The same basenames under `params/`, `tags/` or
  `metrics/`, or outside a run's `artifacts/`, keep their existing kind. The
  files are hashed only; nothing parses, resolves or compares them.

Limits and edge cases:

- This supports on-disk file stores only, with no tracking server, database,
  API calls or network access. `artifact_uri` and `artifact_location` are
  neither followed nor copied. External artifacts must be copied inside the
  selected root to be tracked. All symlinks and Windows directory junctions
  are skipped, including links whose targets are inside the root. Each
  physical folder is also entered at most once per scan, so a link loop
  cannot make discovery repeat files under ever longer paths. A root that is
  itself reached through a link or junction is read normally.
- Machine-specific metadata such as user IDs, source paths and arbitrary
  tags is not copied into the manifest. Params remain the values you logged,
  so check them before sharing a manifest if they contain private paths.
- `.trash/` is not imported as runs. Files still present there are hashed.
- No recognized runs: `init` exits 2 and writes nothing. Point it at the
  file-store root or a project containing `mlruns/`, or use `--adapter generic`.
  A single experiment folder or run folder is not a supported root.
- Invalid or unsafe metadata YAML is refused with an adapter error. Nothing
  is executed. Empty, malformed, non-finite or unsupported metric histories
  produce no result; their paths are listed in `metadata.mlflow.unreadable`
  with a reason in `metadata.mlflow.unreadable_reasons`. A bad row invalidates
  the whole summary. The file bytes are still hashed.
- Metric logs are plain text. Core value locators support JSON only, so these
  results have no locator. On schema 0.1/0.2, `validate` verifies each summary
  through the adapter and `rehash` refreshes it; on 0.3–0.11 the existing
  `result-unverified` warning still applies.

#### MLflow metric summaries (RE-10)

On schema 0.1/0.2, a locator-less metric result is verified against its file:

- `validate` re-reads the summary and compares value, step and timestamp
  exactly. A difference is `result-value-mismatch`, and claims resting on the
  result are reported at risk. The digest of the parsed bytes must match the
  recorded digest, so a file that changes mid-check is reported, not accepted.
- `rehash` refreshes a selected summary from the bytes it accepts. It also
  repairs a summary that already disagrees with an unchanged file, so a
  manifest made stale by an older RunEvidence is fixed by selecting the metric
  (or `--all`); `init --force` is not required.
- A volatile metric file is not read. `validate` warns that the summary is not
  verified; `rehash` leaves it and prints a NOTE; `--no-volatile` records the
  digest and refreshes it.
- If no installed adapter claims the result, `validate` reports
  `result-unverified` and `rehash` accepts the bytes with a NOTE. It is never
  silently clean.
- A migrated 0.3–0.11 manifest keeps its existing `result-unverified` warning
  for the locator-less result and is not refreshed this way.

Metric histories are read under a declared bound: 50 MiB, 1,000,000 lines and
64 KiB per line. A history over a bound, or one that is malformed, non-finite
or not valid UTF-8, produces no result at `init`, is listed in
`metadata.mlflow.unreadable` with a reason, and makes `validate` warn.
`rehash` refuses the edit while a selected result's summary cannot be read; a
history that was already unreadable at `init` has no result, so accepting its
bytes only updates the digest and the warning persists until `init --force`.
The reader refuses symlinks and non-regular files.

Example: [examples/mlflow-file-store](../examples/mlflow-file-store) is a
small synthetic store with two runs. Copy it before running `init` if you
want to keep the checked-out example untouched.

### `tensorboard` (`packages/runevidence-tensorboard`)

For folders that hold TensorBoard event files (`.tfevents`). TensorFlow and
the `protobuf` runtime are **not** needed: the adapter uses the dependency-free
reader in core. Install it next to RunEvidence:

```
pip install -e . -e ./packages/runevidence-tensorboard
runevidence adapters                      # lists "tensorboard"
runevidence init --adapter tensorboard path/to/project
runevidence validate path/to/project
```

How it reads the folder:

- **Artifacts:** every regular file except RunEvidence's own manifest and
  backups. Non-event files keep the generic adapter's IDs and have no
  `run_id`. Event files (basename contains `.tfevents`, case-insensitively)
  get `tb-art-<16 hex of SHA-256(path)>`.
- **Runs:** one per directory that directly contains event files. Nested
  directories are separate runs and the experiment root is `.`. The run ID is
  `tb-run-<16 hex SHA-256(os.fsencode(dir_rel))>` and the name is the
  directory's relative path, so two event files in one directory share a run.
- **Results:** every selected supported scalar in discovery order, then record
  order, then `Summary.Value` order. A result ID is built from the run ID,
  artifact ID, tag, step and occurrence; a single-file `(tag, step)` group is
  named `tag @ step` (with ` #occurrence` for repeats), and a group spanning
  files is `tag @ step [basename] #<16-hex digest>`. The locator is the schema
  0.5 `{"kind": "tensorboard", ...}` object.
- **Filtering:** `init --tags PATTERN` (repeatable) keeps tags matching a
  full-string glob (`*`, `?`, `\` escapes, no character classes), capped at
  1,024 code points with a shared 50,000,000-unit budget. Without a filter an
  unrepresentable tag refuses `init`; with one it is skipped.
- **Profile:** TFRecord framing and CRC, the strict protobuf subset, and
  rank-0/rank-1[1] float and double scalars; the same reader the checker uses.
  Every event file is profile-checked even when the filter selects nothing.
- **Budgets:** 10,000 selected results and 16 MiB of selected tag UTF-8 bytes
  per manifest. The event file cap is 128 MiB.
- **One read:** the artifact digest and the parsed scalars come from the same
  protected read, so a file that changes during extraction refuses instead of
  producing a digest/parse mismatch.
- **Volatile:** a regular event artifact cannot be `--volatile`; matching one
  stops `init` before any backup or save, even when it has no selected result.
- **String tensors (0.6):** `init --include-strings` records scalar-shaped
  `DT_STRING` summaries as `tensorboard-string` results in a schema 0.6
  manifest. Without the flag the adapter writes schema 0.5 and ignores them.
  The per-value cap is 64 KiB and selected string bytes share a 16 MiB budget.
- **Histograms (0.7):** `init --include-histograms` records legacy
  `HistogramProto` summaries as structured `HistogramValue` results in schema
  0.7, with 1,024 buckets and a 16 MiB histogram-JSON budget. TF2 `[k,3]`
  tensor histograms are not recorded.
- **Images and audio (0.8):** `init --include-images` and `init --include-audio`
  record legacy `Summary.Image` and `Summary.Audio` payloads as digest-only
  `ImageValue`/`AudioValue` references in schema 0.8. PNG and RIFF/WAVE only;
  the bytes stay in the event file and `validate` re-hashes them.
- **Numeric tensors (0.9):** `init --include-tensors` records float32, float64,
  int32 and int64 tensors as canonical `TensorValue` digests in schema 0.9,
  with 1-8 dimensions and at most 1,000,000 elements. The scalar/string readers
  keep their own entries; every other dtype is skipped.

Without a media or tensor flag the adapter emits `Manifest05`; the flags select
0.6 (strings), 0.7 (histograms), 0.8 (media) or 0.9 (tensors), and
`runevidence validate` verifies the resulting locators.

#### Scalar tag inventory (`adapter-tags`)

`runevidence adapter-tags PATH --adapter tensorboard` lists the distinct
supported scalar tags in one folder, the number of scalar entries for each, and
a literal `init --tags` pattern for each. It is read-only: it reads event files
and prints one listing, and it writes nothing.

- **No manifest, no schema:** the route reads no `runevidence.json`, writes
  none, and produces no schema, result, locator, or value. It reports scalar
  tags only, and it does not assess claim validity or promise that replaying the
  patterns selects the same entries within one `init` budget.
- **Text mode:** one row per line, the JSON-escaped tag and the count, for
  example `"eval/acc" 3`. A folder with no supported scalar tags prints
  `no scalar tags were found` and exits `0`.
- **Envelope mode (`--json`):** one `runevidence-adapter-tags-v1` document with
  `rows` (`tag`, `kind`, `count`, `pattern`), `totals` (`tags`, `entries`,
  `tag_bytes`, `event_files`) and `exit_code`. A refusal is one document on
  stdout with `ok: false`, its `code` and fixed `error`; a text refusal writes
  one `ERROR: ...` line to stderr and leaves stdout empty. Every refusal exits
  `2`; success exits `0`.
- **Caps:** the walk is bounded at 1,000,000 entries, depth 64 and 10,000
  folders; at most 1,024 event paths and 16 MiB of event-path bytes are seen;
  each event file is at most 128 MiB and the total read at most 512 MiB; the
  scan admits 2,000,000 entries and 64 MiB of tag bytes; the inventory keeps at
  most 10,000 distinct tags and 16 MiB of distinct tag bytes. Any cap refuses
  the whole listing with one fixed text and no rows.
- **Patterns:** `\`, `*`, and `?` are escaped and every other code point is
  literal. A pattern is `null` above 1,024 code points or when the tag contains
  U+0000.

#### Rescan and merge (`rescan`)

`runevidence rescan PATH --adapter tensorboard` folds new observations into an
existing schema 0.5 to 0.11 manifest instead of writing a fresh one. Existing
entries keep their ids and their order; the merge only appends new entries,
refreshes the bytes of changed artifacts and, on request, replaces a recorded
value or drops an uncited stale result. The declared schema does not change and
`rescan` never migrates.

- **Identity:** an artifact matches by its canonical relative path, and a
  result by the tuple of that path, locator kind, tag, step, occurrence and
  element. A leading `./` is ignored, separators fold only on Windows, and case
  is significant on a case-sensitive filesystem.
- **Classes:** every entry falls into one of `added`, `unchanged`, a changed
  verdict (value, digest or type conflict), `stale`, `out_of_scope`,
  `orphaned`, `authored_preserved` or `not_found`; an unrecorded non-regular
  discovery is reported separately as `skipped`. The text report names each
  entry, and `--json` prints one `runevidence-rescan-v1` document whose counts
  equal its arrays.
- **Opt-ins:** the `--include-*` flags select both what is compared and the
  schema the adapter would write, and that schema must equal the manifest's
  declared version, so a 0.7 manifest needs `--include-histograms`. A recorded
  kind that the flags do not select is `out_of_scope` (reason
  `kind-not-enabled`) and stays in the manifest. `--tags` narrows the
  comparison further: an unselected tag is `out_of_scope`
  (`tag-not-selected`) and is never reported stale, so a narrow rescan cannot
  prune results outside its filter.
- **Values and digests:** a value that no longer matches refuses the whole merge
  (`RESCAN_CONFLICT`, exit 2, nothing written) unless `--accept-values` is
  given. A changed artifact digest is refreshed automatically when every result
  on that artifact was compared; when some result was not compared the artifact
  reports a digest conflict and needs `--accept-digest`. A stale result is kept
  and reported; `--prune-stale` removes only results that no claim, evidence or
  relationship cites, and refuses when a selected stale result is cited.
- **No backup on a refusal or a dry run:** a real merge writes the replaced
  manifest as the next `runevidence.json.bak` generation (`.bak`, `.bak.2`, and
  so on) before replacing it, after building, validating, capping and staging
  the document in memory. A refusal is one fixed line on stdout and exits `2`
  with the manifest byte-identical and no backup. `--dry-run` prints the same
  report and the delivered `Dry run: nothing was written.` line, takes no lock,
  makes no backup and calls no write.
- **Refused surface:** preflight refuses a recorded directory or `volatile`
  artifact, RunEvidence's own manifest or a backup generation as an artifact,
  a path spelling that is not a canonical relative path, and a recorded path
  that is already a directory, symlink, FIFO or socket. These are refused
  before discovery, so a dry run cannot report them as a type change; a recorded
  path that changes type after preflight is dropped from extraction and
  reported as a type conflict, never merged.
- **Caps:** the same 10,000-result and 16 MiB tag budgets as `init`, plus a
  64 MiB manifest file and 64 MiB of staged text; the event-file read stays
  128 MiB. A merged document that would exceed a limit is refused before the
  backup.
- **Relation to `init --force`:** `rescan` never replaces the manifest. A forced
  `init` over a manifest that still holds results, claims or relationships is
  no longer silent: a schema 0.1 manifest, or a file that does not parse,
  reports what it would lose and needs `--accept-loss`, while a manifest that
  declares schema 0.2 to 0.11 keeps its existing refusal. For 0.5 to 0.11
  `rescan` is the route that adds new observations.

See the [complete TensorBoard guide](tensorboard-guide.md) for the flag table, caps and
per-kind behavior. See
[Schema 0.5 TensorBoard scalar locators](../README.md#schema-05-tensorboard-scalar-locators-slice-d).
