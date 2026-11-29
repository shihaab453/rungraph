# runevidence-mlflow

A [RunEvidence](https://github.com/shihaab453/rungraph/blob/main/README.md) adapter for local MLflow **file stores**. It
turns an `mlruns/` directory into a starter `runevidence.json`: one Run per
MLflow run folder, the run's params, experiment metadata, hashes for every
file, and one Result per readable metric history.

The MLflow library is not needed. This adapter reads only the plain files MLflow
writes on disk. It does not contact a tracking server, resolve a tracking URI,
open `artifact_uri`, or follow `artifact_location`.

## Install

Neither package is on PyPI. From the root of a clone of this repository,
install core and the adapter together in editable mode:

```
pip install -e . -e ./packages/runevidence-mlflow
runevidence adapters        # should now list "mlflow"
```

The adapter requires `runevidence>=0.1.1,<0.2.0`: it uses the plugin adapter API
and stays within the same minor release while core is pre-1.0. Installing both
local paths lets pip satisfy that requirement from the clone. If core in that
range is already installed,
`pip install -e ./packages/runevidence-mlflow` is enough.

For a regular (non-editable) install, install core first, then the adapter:

```
pip install .
pip install ./packages/runevidence-mlflow
```

`runevidence-mlflow` and `runevidence` share the same pre-1.0 version policy:
a breaking adapter API change bumps core's minor version, and the adapter's
declared range is updated in the same release.

## Use

Point `init` at the project folder containing `mlruns/`, or directly at the
file-store folder:

```
runevidence init --adapter mlflow .
runevidence init --adapter mlflow ./mlruns
runevidence validate --strict .
```

A run is recognized only when both levels have valid metadata:
`<experiment>/meta.yaml` and `<experiment>/<run>/meta.yaml`. The folder may be
the store root or an `mlruns/` folder inside a project. A run folder is a run
only when it sits directly under a valid experiment folder; arbitrary
`meta.yaml` files deeper in `artifacts/` are just hashed files.

For each run the manifest records:

| Field | Taken from |
| --- | --- |
| `params` | `params/` files, copied as exact UTF-8 strings; nested names such as `optimizer/name` are kept |
| `started_at` | `start_time` in run `meta.yaml`, converted from milliseconds to UTC |
| `name` | `run_name`, or a legacy string `mlflow.runName` tag in `meta.yaml`, or the run id |
| `metadata.mlflow.experiment_id`, `experiment_name` | the enclosing experiment's `meta.yaml` |
| `metadata.mlflow.run_id`, `run_name`, `lifecycle_stage`, `status` | whitelisted run metadata; `run_id` falls back to older `run_uuid` |
| `metadata.mlflow.unreadable` | metric files that could not be summarized |
| `metadata.mlflow.reported` | up to three machine-validated values copied from the run's tag files |

`metadata.mlflow.reported` carries `git_commit`, `mlflow_version` and
`source_type` when those values survive their patterns. The tag files are
`tags/mlflow.source.git.commit` (exactly 40 or 64 lowercase hexadecimal
characters), `tags/mlflow.version` (dotted, with an optional `rc`, `post` or
`dev` suffix; stock MLflow writes no such tag) and `tags/mlflow.source.type`
(one of `LOCAL`, `PROJECT`, `NOTEBOOK`, `JOB`, `RECIPE`, `UNKNOWN`). Each file
is read whole, bounded at 1024 bytes and decoded as strict UTF-8. The marker
`basis: "mlflow-run-tag"` labels every value a client claim, never execution
truth. When no value survives, the key is absent.

MLflow persists run status as an integer enum in the file store. Known values
are recorded by name (`1` RUNNING, `2` SCHEDULED, `3` FINISHED, `4` FAILED, `5`
KILLED); an unknown integer is preserved, and a string status is kept as-is.

Project metadata lists each experiment's `experiment_id`, `name`, and
`lifecycle_stage`. Nothing else from `meta.yaml` is copied. In particular,
`user_id`, `source_name`, source versions, arbitrary tags, `artifact_uri`, and
`artifact_location` stay out of the manifest. Only the three reportable tag
files above are read; every other run tag, including `mlflow.source.name`,
`mlflow.source.git.branch` and `mlflow.user`, is hashed but never copied. Those
URIs are never opened, even when they point at a local folder. Only files
physically inside the scanned folder are tracked.

Every ordinary file is hashed, including experiment and run `meta.yaml`, params,
tags, artifacts, unrelated project files, and files under `.trash`. Files in
`.trash` may therefore be preserved by the manifest, but they never become runs.
`conda.yaml`, `requirements.txt` and `python_env.yaml` at any depth under a
recognized run's `artifacts/` are labelled `environment-declaration`; the same
names under `params/`, `tags/` or `metrics/`, or outside `artifacts/`, keep their
existing kind. These files are only hashed, never parsed or resolved.

### Metric histories

MLflow metric files are lines of `timestamp value step` or, in older stores,
`timestamp value` (step 0). A metric name comes from the path under
`metrics/`, so `metrics/train/loss` becomes `train/loss`.

One Result is recorded per readable metric file, linked to the metric file's
artifact id. There is no locator because RunEvidence compares locator values
only for JSON files. The recorded value is the row with the greatest
`(step, timestamp, value)`, not the last line on disk. Result metadata keeps the
chosen `step` and `timestamp_ms`.

`validate` detects changed metric bytes through their hash. For schema 0.1/0.2
MLflow summaries, `rehash` re-reads the recorded summary after accepting the
new bytes and updates `value`, `step` and `timestamp_ms` in the same manifest,
preserving authored claims, relationships, annotations, volatile flags and
project fields. **RE-10:** if the summary cannot be re-read, the value is left
unchanged and `validate --strict` can still exit 0; changed bytes do not always
mean the summary is stale, and validation makes no scientific truth or general
freshness claim.

Run `rehash PATH ARTIFACT_ID` on the metric artifact to accept and refresh it.
If the summary is structurally unreadable, fix or restore the metric file;
regenerating the manifest with `init --force` is not required and would discard
authored values. See the
[central safe refresh procedure](https://github.com/shihaab453/rungraph/blob/main/docs/adapters.md#refreshing-mlflow-results-safely-re-10).

A metric file that is empty, malformed, non-finite (for example `nan` or
`inf`), not valid UTF-8, or uses an unsupported row shape produces no Result at
all. Its raw bytes are still hashed, and its path is listed in
`metadata.mlflow.unreadable` on that run. RunEvidence does not summarize a
partial log when one row is bad.

## Limits

- File stores only. There is no server, REST API, SQL store, tracking URI
  resolution, or network access.
- No URI following. `artifact_uri` and `artifact_location` are metadata only.
- Symlinks and Windows directory junctions are skipped, including links that
  stay inside the folder, so a scan can never wander outside the requested
  root. Each physical folder is entered at most once per scan, so a link loop
  cannot repeat files under ever longer paths.
- Broken, unsafe, or wrong-shape experiment/run `meta.yaml` is a hard error:
  `init` prints an `AdapterError` message and exits 2 without writing. YAML is
  read with `yaml.safe_load`, so tags such as `!!python/object` are refused.
- A folder with no recognized runs is refused with a message describing the
  expected layout; use `--adapter generic` if you only want every file hashed.
- Pointing at a single run folder or a single experiment folder is not
  supported. Point at the store or the project folder containing `mlruns/`.
- No Results are invented for missing metrics, and no evidence claims are
  inferred.
- Each metric history file is capped at 50 MiB, and each metric line at 64 KiB;
  an over-cap or malformed history is recorded without a Result rather than
  read without a bound.

## Development

```
pip install -e . -e "./packages/runevidence-mlflow[dev]"
python -m pytest packages/runevidence-mlflow/tests
```

The tests use the synthetic store in `examples/mlflow-file-store/`.

License: Apache-2.0.
