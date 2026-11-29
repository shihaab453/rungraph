# MLflow environment claims: three reported tags (RFC v0.5)

Status: **DESIGN PROPOSAL. NOTHING IMPLEMENTED AND NOTHING AUTHORIZED BY THIS DOCUMENT.**

Base: a `main` that contains the delivered rescan merge (`2ee4b86` or later), needed only so the docs anchors
below resolve. The adapter imports nothing from that feature (section 6).

The MLflow adapter copies up to three machine-validated, MLflow-reported values from a run's tag files into
schema 0.1 `run.metadata.mlflow.reported`. It does not parse environment declarations, write conditions, or
feed comparability. Every value is recorded as a reported tag, never as execution truth.

## 0. Changes in this version

- The canonical-path guard is a frozen predicate in the adapter, not an import from `runevidence.rescan`, so any
  declared-compatible core 0.1.1 works (section 4).
- `mlflow_version` requires at least one dot (`[0-9]+(\.[0-9]+)+((rc|post|dev)[0-9]+)?`); a bare `2` is omitted
  as a numeric id (section 3).
- A symlinked root omits claims on POSIX with `dir_fd` and can record them through the Windows fallback; the
  privacy wording says what the alphabets forbid, not that no value can name a person (sections 1 and 4).
- `git_commit` accepts exactly 40 or 64 lowercase hexadecimal characters (SHA-1 or SHA-256). Shorter, longer,
  uppercase or mixed-case values are omitted, so a short hex-shaped username no longer passes.
- `source_type` uses the six values MLflow 2.22.2 defines (`LOCAL`, `PROJECT`, `NOTEBOOK`, `JOB`, `RECIPE`,
  `UNKNOWN`). The earlier `PIPELINE` value is removed; a value outside the set is omitted.
- `mlflow.version` is normally absent: stock MLflow does not write it as a run tag (the client version is stored
  in `MLmodel`), so the example carries only `git_commit` and `source_type`, and a `mlflow_version` entry appears
  only when some tool wrote that tag.
- A tag file is read only when its constructed path is canonical; otherwise that run's values are omitted, so the
  normalizing reader cannot resolve a different file. An unreadable file is omitted by the helper but still hashed,
  so it can still refuse `init` as delivered (sections 4 and 7).

The delivered exclusions stand: `source_name`, the run's `source_version` field, `user_id`, `artifact_uri`,
`artifact_location` and arbitrary tags stay out (`adapter.py:34-36`, `packages/runevidence-mlflow/README.md:71-76`,
`docs/adapters.md:313-315`), and the privacy test (`test_mlflow_adapter.py:520-566`) is unchanged and passes.
Verified anchors: `_experimental_comparability_bridge.py` `DIMENSION_ORDER` `:95-105`, `FIELDS` `:107-117`
(`environment` `:116`), `_add_dimension` `:410`, and environment reads `:827-830` and `:861-864`;
`adapter.py` metadata block `:185-199`; `summaries.py` `read_bounded` `:219-254`.

## 1. Problem and scope

The adapter records run identity, lifecycle, status, params and metric summaries, and nothing about the
environment (`adapter.py:185-199`). MLflow records client-side declarations: the source type for most runs, the
git commit when the client knew a revision, and the client version only where a tool wrote that tag. In a file
store these are tag files under `<run>/tags/`, one per key. They are unsigned and editable by anyone with write
access, so they are declarations, not observations. This design copies up to three into existing free-form 0.1 run
metadata with a marker that says what they are, and does not answer whether two runs shared an executed
environment: that needs declarations parsed, a comparison decision, and a separate admission.

The values are bounded by machine patterns rather than free text. The alphabets forbid separators, spaces, URIs
and free text, so no field can hold a path or a URI. A client can still choose a value shaped like a commit
(including a 40-hex account name), a numeric id, or the literal enum token, and the marker labels every value a
client claim, not verified truth. `source_name` and `user_id` stay out, exactly as documented today.

## 2. Recorded shape

```json
"metadata": {
  "mlflow": {
    "run_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
    "status": "FINISHED",
    "reported": {
      "basis": "mlflow-run-tag",
      "values": {
        "git_commit": "4f9d5ab8c0e1d2f3a4b5c6d7e8f90123456789ab",
        "source_type": "LOCAL"
      }
    }
  }
}
```

`mlflow_version` is absent because a stock store has no `mlflow.version` tag. When a tool wrote one, `values`
carries `git_commit`, `mlflow_version` and `source_type` in sorted order, under the same rules.

1. `reported` appears only on a run, never on project metadata. It is appended after `unreadable` and
   `unreadable_reasons`, and every other run key is unchanged, so a manifest without it keeps today's bytes.
2. `basis` is the fixed string `mlflow-run-tag`. It is never derived from input and never varies. A consumer that
   finds `reported` without this exact marker must treat the object as unknown metadata.
3. `values` contains only the three keys in section 3, in sorted key order, and only those that passed their
   pattern. Unknown tags, including `mlflow.runName`, `mlflow.source.name`, `mlflow.user`, `team` and
   `mlflow.datasets`, are never copied.
4. Every value is a non-empty JSON string, with no nulls, numbers, booleans, lists or nested objects. When no
   value survives, `reported` is omitted; an empty `values` object and a `reported` object with only `basis` are
   forbidden.
5. `reported` stays inside `run.metadata`, which is `dict[str, Any]` (`models.py:644`), so no schema file, model
   field, manifest version or writer changes and `RunConditions.environment` (`models.py:611`) is not touched.

The name is `reported`, not a claim word: the object records what a store reported, and nothing in it is an
evidence claim or a verifier input. The adapter emits schema 0.1 (`Manifest.schema_version` defaults to `0.1`,
`models.py:2207`); a first-class environment field would need a new manifest version, because each version pins
its literal and dispatch is explicit (`manifest.py:321-348`). `reported` avoids that.

## 3. Source: three tag files

Each key has one source file and one acceptance pattern, with no fallback, precedence or comparison, so two
disagreeing places cannot produce a chosen value.

| Reported key | File under `<run>/tags/` | Stored only when the whole value matches | Bound |
| --- | --- | --- | --- |
| `git_commit` | `mlflow.source.git.commit` | `[0-9a-f]{40}\|[0-9a-f]{64}` | 1024 bytes |
| `mlflow_version` | `mlflow.version` | `[0-9]+(\.[0-9]+)+((rc\|post\|dev)[0-9]+)?` | 1024 bytes |
| `source_type` | `mlflow.source.type` | one of `LOCAL`, `PROJECT`, `NOTEBOOK`, `JOB`, `RECIPE`, `UNKNOWN` | 1024 bytes |

- **The tag file is the source, not `meta.yaml`.** A real store writes one plain file per tag value at
  `<run>/tags/<key>` and leaves `meta.yaml` with `tags: []`, `entry_point_name: ''` and `source_version: ''`; the
  shipped fixture shows that layout. For these keys `meta.yaml` is a legacy stub whose `tags:` list serves only
  the delivered `mlflow.runName` fallback (`adapter.py:498-527`), and its integer `source_type:` is not read. One
  file per key also means there is no duplicate rule to break.
- **No YAML, no newline stripping, no normalisation.** A tag file is a value, not a document: bytes are decoded as
  strict UTF-8 and matched whole, with no `splitlines`, `strip`, `rstrip` or newline translation. YAML-looking
  bytes (`---`, quotes, `null`, `!!python/object`) are literal characters that fail the patterns, and a trailing
  newline is omitted, not repaired. There is no case fold (`local` fails), no prefix removal (`v2.22.2` fails) and
  no truncation.
- **A commit is exactly 40 or 64 lowercase hex characters.** SHA-1 and SHA-256 spellings are accepted whole; 6, 7,
  39, 41, 63 and 65 characters are omitted, as are uppercase and mixed-case values. A short hex string is also a
  plausible username or opaque id, so the strict length removes those values. The commit is never compared with
  `source_version`, never written to `run.metadata.source_revision`, and never read as a revision.
- **A version needs at least one dot.** Accepted: `2.22.2`, `2.22.0rc1`, `3.0.0dev0`, `2.22.2post1`.
  Rejected: `2`, `v2.22.2`, `2.22.2+local`, `2.22.2.post1`, `2.22.2rc`, `2.22.2rc1x`, `2.22.2-RC1`,
  ` 2.22.2` (section 9 lists the vectors). The dot requirement drops a bare integer, which is more likely a
  numeric id than a client version; a dot before the suffix is rejected because the suffix is not a dotted
  numeric segment, and `+local` needs a `+`, which the alphabet lacks.
- **`mlflow.version` is normally absent.** The stock client writes no version tag: `mlflow.utils.mlflow_tags`
  defines no version key, and the client version is written into an `MLmodel` file as `mlflow_version`
  (`mlflow/models/model.py:68`). The file exists only when another tool tagged the run, so a normal store yields
  two values, and a tool-written value is still a client claim stored only when it matches.
- **The source type is a closed set from MLflow 2.22.2.** `SourceType` in `mlflow/entities/source_type.py`
  (v2.22.2) maps exactly `NOTEBOOK`, `JOB`, `PROJECT`, `LOCAL`, `UNKNOWN` and `RECIPE`. There is no `PIPELINE`;
  recipes report `RECIPE`. A value outside the set, including `local`, `LOCAL ` or `CONTAINER`, is omitted; a
  missing tag file is not an error, because the type is written for most runs and the commit only when known.
- **Privacy is an alphabet rule, not an authenticity rule.** The alphabets forbid separators, spaces, URIs and
  free text, so no field can hold a path or a URI. A client can still choose a value shaped like a commit
  (including a 40-hex account name), a numeric id, or the literal enum token, and the marker labels every value
  a client claim, not verified truth; `entry_point`, `git_branch` and `source_version` are gone.
- **Bound.** One kibibyte per file (`MAX_REPORTED_BYTES = 1024`), omitted whole rather than truncated. Three reads
  per run cap the text examined at 3 KiB, and `reported` never reaches the bridge, so its 16 KiB environment bound
  (`_experimental_comparability_bridge.py:143-144`) plays no part here.

## 4. Reader profile, canonical path and bounds

1. `_read_experiments` (`adapter.py:340-387`) walks each run folder, so the helper is called there with the live
   `root` and the run-relative folder `run_dir` when the info dict is built (`adapter.py:368-377`). Its signature
   is `_read_reported(root, run_dir)`. It reads three fixed paths and never lists `tags/`.
2. **The constructed path must be canonical before anything is read.** For each key the helper builds
   `f"{run_dir}/tags/{key}"` and applies `_canonical_reported_path`, a frozen module-private predicate: relative,
   `/`-separated, no backslash, not absolute or drive-qualified, no leading `./`, no `.`, `..` or empty
   component, no trailing `/`, no U+0000, valid UTF-8, and equal to its own rescan-style key (fold `\` only on
   Windows, strip a leading `./`). It mirrors `canonical_relative_path` (`rescan.py:170-191`), but the adapter
   defines it locally, so no import from `runevidence.rescan` and any declared-compatible core 0.1.1 works;
   adapter tests pin the vectors in section 9. A failure omits all three values for that run, with no message.
3. **Why the guard is required.** `read_bounded` rewrites `rel_path` with `rel_path.replace("\\", "/")`
   (`summaries.py:228`) before rejecting empty, `.` and `..` components (`summaries.py:231`), so on POSIX a run
   folder named `a\b` would read `a/b/tags/...`, a different file. The guard makes the opened path identical to
   the named path. On Windows the reader's fold and the filesystem both treat `\` as a separator, so that
   identity rests on the predicate rejecting every backslash and drive prefix, not on the reader.
4. Each path is read with `read_bounded` (`summaries.py:219-254`), already imported at `adapter.py:68`. That call
   opens every parent with `O_NOFOLLOW|O_DIRECTORY` (`summaries.py:141-146`) and the leaf with
   `O_NOFOLLOW|O_NONBLOCK`, reads at most `cap + 1` bytes (`summaries.py:150-168`), and returns `over-cap`. A
   symlinked `tags` folder, a FIFO, a directory in place of the file, a missing file and a permissions failure all
   become "no value".
5. **A symlinked root is POSIX-specific.** The CLI resolves the input path (`cli.py:1207`), so the root passed to
   `init` is not a symlink; only a direct adapter call can see one. On POSIX with `dir_fd`, `read_bounded` opens
   the root with `O_NOFOLLOW|O_DIRECTORY` (`summaries.py:238`), that open fails, and every bounded read is non-ok,
   so no run yields `reported`. On hosts without `dir_fd` (the Windows fallback, `summaries.py:233-234`),
   `_read_direct` checks each child with `lstat` but never the root (`summaries.py:181-208`), so a symlinked root
   can be followed and claims recorded. Discovery follows the linked root on both paths because `_within` compares
   real paths (`adapter.py:697-702`); runs, params and hashed artifacts are recorded as today. No message and no
   exit-code change.
6. Bytes are decoded with strict UTF-8 and no error handler, so an invalid sequence and an encoded surrogate are
   omitted: no `surrogatepass`, no `errors="replace"`. The match is `re.fullmatch` (`re` is imported at
   `adapter.py:52`), and the string is never stripped, folded or sliced.
7. No new dependency, parser, loader or YAML feature, and the adapter still does not import `mlflow`. The helper
   never raises, so it cannot add, remove or reorder an existing refusal.
8. Nothing else changes: params, run name, start time, status, artifacts, other artifact kinds, results and
   project metadata keep today's values, and fixed read order with sorted keys makes the same store yield the same
   bytes. The bound is three reads of at most 1025 bytes each per run.

## 5. No-invention matrix and consumers

| Dimension | v0.5 output | Mechanical reason | Residual risk |
| --- | --- | --- | --- |
| `dataset_identity` | none | no `artifact.metadata.dataset_id` and no artifact kind `dataset`; the new kind is `environment-declaration` | a reader may read a model folder's declarations as a dataset payload |
| `dataset_version` | none | no reported value becomes a version label; `Artifact.sha256` is a file hash and counts as a dataset version only for `kind: dataset` | the hash of a `conda.yaml` reads like a lockfile hash |
| `evaluation_split` | none | no `run.metadata.evaluation` and no `conditions.evaluation_split` are written | none |
| `metric_definition` | none | result metadata is untouched; `result.metadata.metric_definition` remains the only source | none |
| `evaluation_protocol` | none | no protocol object exists, and `source_type` is not mapped to one | a reader may read `LOCAL` as a protocol label |
| `preprocessing` | none | no relationships are created, so no `derived_from` chain exists | none |
| `source_revision` | none | `run.metadata.source_revision` is untouched and `git_commit` stays under `metadata.mlflow.reported`; no path maps it, in 0.1 metadata or `conditions.source_revision` | the commit is the value a reader will most want to treat as the compared revision |
| `model_checkpoint` | none | no artifact kind `checkpoint` and no `model_checkpoint_artifact_id`; a model subfolder's files keep their existing kinds except the three declarations | a `log_model` folder reads like a checkpoint |
| `environment` | none | the bridge reads `run.metadata.environment` (`:827-830`) and `conditions.environment` (`:861-864`) only; `metadata.mlflow` is never a bridge input (`:107-117`) | a reader may take reported tags for the executed environment |
| comparability (all nine) | unchanged | `DIMENSION_ORDER` (`:95-105`) and every per-dimension source are untouched, so each observation, conflict and verdict is what it is today | a reader bypassing the bridge and reading `reported` directly |

The environment dimension stays `not_represented`, default `optional`, basis `PROPOSED`
(`comparability.py:57-58`). The bridge resolves the entire value of `conditions.environment` or
`run.metadata.environment`, never subkeys, so a future mapping needs a decision, not a merge; schema 0.1 cannot
carry conditions (`models.py:2242-2243`).

No check reads a reported value; the only `metadata.mlflow` keys the checker inspects are `unreadable` and
`unreadable_reasons` (`checks/results.py:1636-1655`), so nothing here can produce, suppress or downgrade a finding.
Consumers, none of which infers truth or comparability:

- `runs --metadata` and the workspace `runs` copy `run.metadata` verbatim (`run_inventory.py:61-78`,
  `workspace_consumers.py:531-560`); `runs --summaries` keeps its five-field `mlflow` whitelist
  (`run_inventory.py:11-22`) and never shows `reported`.
- `runevidence run` renders `run_details`, which carries the run id, name, start time, params, result rows,
  artifact id/path/kind and unreadable inputs, and never `run.metadata` (`run_details.py:163-172`), so no reported
  value is printed there; the declaration kind does appear in its produced-artifact rows.
- `db-export` stores `run.metadata` as JSON text (`db_export.py:73`) and `db-check` compares the same
  serialisation (`:207-213`), so the object round-trips exactly or the check fails.
- Fingerprint v1 hashes run `metadata` and artifact `kind` (`run_fingerprint.py:29-31`) on schema 0.1 (`:140`),
  so a reported object or the new kind changes the digest and nothing else does.
- `inspect` and `report` print the artifact kind label (`report.py:129-133`) and display no reported value.

## 6. Adapter and CLI

- Add `MAX_REPORTED_BYTES = 1024` beside the metric caps (`adapter.py:561-563`), constants for the two patterns
  and the closed source-type set, and one helper `_read_reported(root: Path, run_dir: str) -> Optional[dict[str, Any]]`
  returning the complete `reported` object, or `None` when no value survives. The canonical check is the local
  `_canonical_reported_path` predicate (section 4), so no `runevidence.rescan` import is added; `runevidence`
  stays a dependency for `summaries`, already imported (`adapter.py:68`).
- Call the helper from `_read_experiments` while building the run info dict (`adapter.py:368-377`), store the
  result under a new `"reported"` key, and in `extract`, after the `unreadable_reasons` block (`adapter.py:199`),
  append `mlflow["reported"] = info["reported"]` only when it is not `None`.
- Refusal order is unchanged: YAML read, run id, experiment match, run name, status and start time all run before
  the helper (`adapter.py:360-377`), and the helper cannot raise, so a delivered defect reports as it does today.
- Extend `_kind` (`adapter.py:682-693`). `Artifact.kind` is a free-form string (`models.py:688-691`), so no field
  or schema change is needed:

| Path relative to the selected root | Kind |
| --- | --- |
| `conda.yaml`, `requirements.txt` or `python_env.yaml` at any depth under `<run>/artifacts/`, including directly under it | `environment-declaration` |
| `<run>/params/conda.yaml` | `param`, unchanged |
| `<run>/tags/requirements.txt` | `tag`, unchanged |
| `<run>/metrics/python_env.yaml` | `metrics`, unchanged |
| `conda.yaml` outside a run's `artifacts/` | `None`, unchanged |

- The nested case is the real one: `mlflow.log_model` and `save_model` write these three files into a model
  subfolder beside `MLmodel`, so the common path is `artifacts/<model>/...`; a basename rule at any depth covers
  both. The files are still hashed (`adapter.py:132-150`), still belong to their run, and are never opened for
  content: no parser, no `pip` resolution, no lockfile interpretation.

No CLI flag, route, entry point, adapter API, package dependency or version pin changes: the package keeps
`runevidence>=0.1.1,<0.2.0` (`docs/adapters.md:247-248`) and version `0.1.1`, and `claims_summary` is untouched.

## 7. Migration, refusals, and fixed texts

No migration is added; an existing manifest keeps its bytes and `reported` appears when `init` next writes a
starter manifest. `init --force` is unchanged, and `validate`, `rehash`, `conditions` and `capture` never add it.

| Input | Outcome |
| --- | --- |
| tag file absent, or not a regular file (directory, FIFO, symlink, linked `tags` folder, or a linked root on POSIX) | omitted by the helper |
| tag file over 1024 bytes, or bytes that are not valid UTF-8 or encode a surrogate | omitted by the helper; the file is still hashed |
| tag file unreadable by the artifact hash pass (for example a permission failure) | omitted by the helper; the same file is still hashed as an artifact, so an unreadable tag file can still refuse init as delivered |
| constructed tag path that is not canonical (backslash, empty, `.` or `..` component, leading `./`) | all three values omitted for that run |
| empty value, or a value that fails its pattern (length, case, prefix, separator, whitespace, newline) | omitted |
| one key invalid, a sibling key valid | the valid key is stored |
| a key present only in `meta.yaml` `tags:`, or `meta.yaml` `source_name`, `user_id`, an absolute `entry_point_name` or a branch-shaped tag | ignored |
| malformed run `meta.yaml` with a delivered defect | refused with the delivered text and exit 2, unchanged |
| no value survives | no `reported` key |

No new message, `AdapterError` or exit code. A store whose tag files are absent or invalid is a successful import
with a normal run and no `reported`, and `init` exits 0. One case is not exit 0: the helper omits the claim, but
every discovered file is still hashed (`adapter.py:132-150`), so a file that cannot be read during hashing still
raises the delivered adapter error and exits 2. The helper alone cannot raise; the hashing pass is what refuses.

The only new strings are the key `reported`, the marker `mlflow-run-tag`, the three reported key names and the
artifact kind `environment-declaration`.

## 8. Per-module admission checklist

| File | Change | Why admitted |
| --- | --- | --- |
| `packages/runevidence-mlflow/src/runevidence_mlflow/adapter.py` | One clause in the whitelist bullet at `:30-32`; `MAX_REPORTED_BYTES`; the two patterns, the source-type set and `_canonical_reported_path`; `_read_reported(root, run_dir)`; one info-dict key; one append in `extract`; the `_kind` declaration rule. The exclusion sentence at `:34-36` is unchanged | The tag knowledge belongs to the adapter, not core; the delivered exclusion stands |
| `packages/runevidence-mlflow/tests/test_mlflow_adapter.py` | Tag-file, absence, pattern accept/reject, oversize, encoding, local-predicate vectors, POSIX-gated linked root, legacy-`meta.yaml`, nested-declaration and lifecycle tests; the exact-dict assertion at `:197-204` is unchanged, and none of the example assertions gain a `reported` key | Expected bytes change only where a store carries a valid reported tag; the privacy assertion at `:520-566` is unchanged |
| `packages/runevidence-mlflow/README.md` | One `metadata.mlflow.reported` row in the table at `:58-65`, and one sentence naming the three tag files. The exclusion paragraph at `:71-76` keeps `user_id`, `source_name`, source versions and arbitrary tags | The package documents its own output, and the exclusion still holds |
| `docs/adapters.md` | One reported-tags bullet and one declaration-kind bullet in the `mlflow` section (`:243-301`); the machine-specific metadata note at `:313-315` is unchanged | The adapter page is the user-facing contract |
| `README.md` | One clause in the `mlflow` bullet at `:1247-1258` | Names the reported tags and the unparsed declarations |

The docstring clause added at `:30-32` reads: ``metadata.mlflow.reported`` holds up to three machine-validated
values copied from the run's tag files, ``mlflow.source.git.commit``, ``mlflow.version`` (only when a tool wrote
it) and ``mlflow.source.type``, which are what the store reported, not execution truth. The exclusion sentence at
`:34-36` stays as written.

No other file: no `src/runevidence/` change, no `schema/*.json` regeneration, no CLI route, no `pyproject.toml`
version or dependency change, no test outside the MLflow package, and no change to `examples/mlflow-file-store`.

## 9. Verification plan

Run `python -m pytest packages/runevidence-mlflow/tests -q` and
`python -m pytest tests/test_adapter_unreadable_integration.py tests/test_mlflow_summary_verification.py -q`.

1. **Tag-file source.** A synthetic store with `tags: []`, `entry_point_name: ''` and `source_version: ''`, plus
   `tags/mlflow.source.git.commit` (40 lowercase hex) and `tags/mlflow.source.type`: assert the exact `reported`
   object, the fixed `basis`, sorted keys and values equal to the file bytes. A second fixture adds a
   tool-written `mlflow.version` file and gets three keys.
2. **No tags.** The shipped example and a run with no `tags/`: `"reported"` absent, no `values` and no `basis`.
3. **Pattern vectors.** Commit: accept 40 and 64 lowercase hex; reject 6, 7, 39, 41, 63, 65, uppercase, mixed
   case and non-hex. Version: accept `2.22.2`, `2.22.0rc1`, `3.0.0dev0`, `2.22.2post1`; reject `2`, `2.`,
   `v2.22.2`, `2.22.2+local`, `2.22.2.post1`, `2.22.2rc`, `2.22.2rc1x`, `2.22.2-RC1`, ` 2.22.2`. Source type:
   accept all six; reject `local`, `LOCAL `, `PIPELINE`, `CONTAINER`, `4`. Each rejection leaves the key absent,
   siblings stored, nothing normalised.
4. **Oversize and encoding.** A 1025-byte file, invalid UTF-8 and a lone surrogate are omitted, `init` exits 0,
   and the files are hashed with kind `tag`. A file unreadable for hashing is omitted by the helper but refuses
   `init` with the delivered error and exit 2 (use a non-root runner or a permission monkeypatch).
5. **Legacy `meta.yaml`.** `source_name`, `user_id`, an absolute `entry_point_name` and commit/branch `tags:`
   entries: no `reported`, no `entry_point` or `git_branch` value, none of those strings in the dump, privacy test
   `:520-566` unchanged.
6. **Non-canonical path and linked root.** On POSIX, a run folder named `a\b` beside a decoy
   `a/b/tags/mlflow.source.type`: no `reported` object and the decoy value never appears. Exercise
   `_canonical_reported_path` with backslash, `..`, `./`, absolute, drive-qualified, trailing-slash, empty-
   component, NUL and invalid-UTF-8 vectors. On POSIX with `dir_fd` (`summaries.py:147`), extract through a
   symlinked root: the linked root records the run and artifacts but no `reported`, and `init` exits 0. Skip the
   linked-root assertion where `dir_fd` is unavailable, because the Windows fallback can follow the root.
7. **Declarations.** The three basenames at `artifacts/model/` and directly under `artifacts/` get
   `environment-declaration`; `params/conda.yaml`, `tags/requirements.txt`, `metrics/python_env.yaml` and a
   `conda.yaml` outside `artifacts/` keep `param`, `tag`, `metrics` and `None`. One declaration carries invalid
   UTF-8 and `!!python/object`: `init` succeeds, all are hashed, nothing derives from their bytes.
8. **Example unchanged.** The dict at `:197-204` needs no edit, `reported` is absent on both runs, no example
   artifact has the declaration kind, and `validate --strict` exits 0.
9. **Lifecycle and consumers.** Copy the example, add tags and a declaration artifact (`artifacts/model/conda.yaml`)
   to the copy, `init`, `validate --strict`, migrate to 0.2, author `conditions.environment`; `validate` and
   `rehash` keep authored bytes, the migrated manifest keeps `reported`, and a fresh `extract` emits no
   `conditions` or `run.metadata.environment`. `db-export`/`db-check` round-trip it; `runs --json --metadata`
   shows it, `--summaries` does not, and `runevidence run --id <id> --json` prints none; the fingerprint digest is
   stable and changes with a tag value; `inspect` shows `environment-declaration`.
10. **Regression.** Full adapter suite plus the two integration files; `git diff --stat` touches only five files.

## 10. Decisions requested

**D-1. Admit `run.metadata.mlflow.reported`.** One nested 0.1 metadata key with the fixed marker `mlflow-run-tag`
and the three-key set in section 3, each under its exact pattern or closed set. No schema field, version bump,
evidence, relationship, condition or result value is added, so no 0.12 is needed.

**D-2. Admit the `environment-declaration` artifact kind.** Three basenames at any depth under a run's
`artifacts/`, no parsing and no content claims; `kind` is already free-form (`models.py:688-691`), so this is
vocabulary, not schema.

**D-3. Confirm the omission policy.** Every absent, invalid, oversized, non-canonical or unreadable tag file is
omitted; there is no new refusal, message or exit code. Hashing still refuses a file it cannot read, and a
malformed run `meta.yaml` still refuses as delivered.

**D-4. Future decision on declarations.** A later RFC may parse the three files and must define a declared marker
distinct from execution truth plus a comparability decision. This design reserves nothing; D-1 does not commit
to D-4.

No decision is requested about `source_name`, `user_id`, artifact URIs or the privacy boundary. The delivered
exclusion stands, and the privacy test that enforces it is neither edited nor weakened.

## 11. Non-goals

- No `source_name`, no `user_id`, no `entry_point`, no `git_branch`, no `source_version`, no absolute source path,
  no `artifact_uri`, no `artifact_location` and no free-text value of any kind.
- No dataset identity or version, no `dataset_id`, no artifact kind `dataset`, no split, metric definition, source
  revision or preprocessing condition; `mlflow.datasets` input tags are not read.
- No parsing, freezing or comparing of environment declarations: the three files are hashed artifacts with a
  label, never a lockfile, a pip resolution or an executed environment.
- No `conditions` write, no `capture` merge, no change to authored `conditions.environment`, and no comparability
  input or output; a reported value never sets the environment dimension or `run.metadata.source_revision`.
- No evidence, relationships, annotations, locators, result metadata or arbitrary tag copies, and no
  `mlflow.source.name`, `mlflow.source.git.repoURL`, `mlflow.source.git.branch`, `mlflow.user`, `mlflow.parentRunId`,
  `mlflow.note.content`, `mlflow.log-model.history` or tag-derived params and names beyond `mlflow.runName`.
- No path resolution, symlink following, spelling repair or normalisation (a non-canonical tag path is omitted,
  not fixed) and no signature, authenticity or tamper check: a reported value is unverified by construction.
- No new CLI flag, route, adapter method, package version bump, dependency pin change, schema 0.12, 0.2+ emission
  or new first-class field.
