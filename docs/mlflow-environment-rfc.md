# MLflow environment claims: three reported tags (RFC v0.3)

Status: **DESIGN PROPOSAL. NOTHING IMPLEMENTED AND NOTHING AUTHORIZED BY THIS DOCUMENT.**

The MLflow adapter copies three machine-validated, MLflow-reported values from a run's tag files into schema 0.1
`run.metadata.mlflow.reported`. It does not parse environment declarations, write conditions, or feed
comparability. Every value is recorded as a reported tag, never as execution truth.

## 0. Changes in this version

- Values come from the run's tag files, `<run>/tags/<key>`, one file per key, never from `meta.yaml`
  (section 3). The set is three keys, `git_commit`, `mlflow_version` and `source_type`, each accepted only
  when the whole value matches a fixed machine pattern, so `entry_point`, `git_branch`, `source_version` and
  every other free-text value are dropped.
- One metadata key, `run.metadata.mlflow.reported`, with the fixed marker `mlflow-run-tag` (section 2), and one
  free-form artifact kind, `environment-declaration`, for three basenames at any depth under a run's
  `artifacts/` (section 6).
- No new refusal and no new exit code: an absent, oversized, unreadable or malformed tag file is omitted
  (section 7).

The delivered exclusions stand. `source_name`, the run's `source_version` field, `user_id`, `artifact_uri`,
`artifact_location` and arbitrary tags stay out (`adapter.py:34-36`, `packages/runevidence-mlflow/README.md:71-77`,
`docs/adapters.md:313-315`), and the privacy test that asserts they never appear
(`packages/runevidence-mlflow/tests/test_mlflow_adapter.py:519-571`) is unchanged and still passes. The only
scope difference is that the three specific reported tags in section 3 are read.

Anchors were verified at `main` (`4f9d5ab`). Three frequently cited positions are off:

- `_experimental_comparability_bridge.py:95-105` is `DIMENSION_ORDER`; the field mapping is `:107-117`, with
  `environment` at `:116`. `:417-429` is `_add_dimension`; the two environment reads are `:827-830` (legacy
  `run.metadata.environment`) and `:861-864` (first-class `conditions.environment`). `adapter.py:169-206` spans
  result-ID allocation and the metadata block; the run metadata whitelist itself is `:185-199`.

## 1. Problem and scope

The adapter records run identity, lifecycle, status, params and metric summaries, and nothing about the
environment (`adapter.py:185-199`). MLflow does record client-side declarations about it: the source type, the
MLflow client version where a tool wrote it, and the source git commit where the client knew it. In a file store
those are tag files, one file per key under `<run>/tags/`. They are not signed, and anyone with write access to
the store can edit them, so they are declarations, not observations. This design copies three of them into
existing free-form 0.1 run metadata with a marker that says what they are. It deliberately does not answer
whether two runs had the same executed environment: that needs declarations parsed, a comparison decision, and a
separate admission.

The three values are bounded by machine patterns rather than free text. That is what keeps the delivered privacy
boundary strict: no accepted value can contain a path separator, a colon, a space, a newline or `@`, so no
absolute path or URI can be stored and no field is a name or free-text position. `source_name` and `user_id`
stay out, exactly as documented today.

## 2. Recorded shape

An excerpt of the run's `metadata` object:

```json
"metadata": {
  "mlflow": {
    "run_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
    "status": "FINISHED",
    "reported": {
      "basis": "mlflow-run-tag",
      "values": {
        "git_commit": "4f9d5ab8c0e1d2f3a4b5c6d7e8f90123456789ab",
        "mlflow_version": "2.22.2",
        "source_type": "LOCAL"
      }
    }
  }
}
```

Rules:

1. `reported` appears only on a run, never on project metadata. It is appended after `unreadable` and
   `unreadable_reasons`, and every other run key is unchanged, so a manifest without it keeps today's bytes.
2. `basis` is the fixed string `mlflow-run-tag`. It is never derived from input and never varies. A consumer that
   finds `reported` without this exact marker must treat the object as unknown metadata.
3. `values` contains only the three keys in section 3, in sorted key order, and only those that passed their
   pattern. Unknown tags, including `mlflow.runName`, `mlflow.source.name`, `mlflow.user`, `team` and
   `mlflow.datasets`, are never copied.
4. Every value is a non-empty JSON string. There are no nulls, numbers, booleans, lists or nested objects.
5. When no value survives, `reported` is omitted entirely. An empty `values` object and a `reported` object with
   only `basis` are both forbidden.
6. `reported` stays inside `run.metadata`, which is `dict[str, Any]` (`models.py:644`), so no schema file, model
   field, manifest version or writer changes and `RunConditions.environment` (`models.py:611`) is not touched.

The name is `reported`, not a claim word: the object records what a store reported, and nothing in it is an
evidence claim, an assertion, or a verifier input.

The adapter emits schema 0.1 (`Manifest.schema_version` defaults to `0.1`, `models.py:2207`). A first-class
environment field would need a new manifest version, because each version pins its literal and dispatch is
explicit (`manifest.py:321-348`). `reported` avoids that by living in metadata.

## 3. Source: three tag files

Each key has exactly one exact source file and one acceptance pattern. There is no fallback, no precedence rule
and no comparison between sources, so two disagreeing places cannot produce a chosen value.

| Reported key | File under `<run>/tags/` | Stored only when the whole value matches | Bound |
| --- | --- | --- | --- |
| `git_commit` | `mlflow.source.git.commit` | `[0-9a-fA-F]{7,64}` | 1024 bytes |
| `mlflow_version` | `mlflow.version` | `[0-9]+(\.[0-9]+)*([-+.][0-9A-Za-z]+(\.[0-9A-Za-z]+)*)?` | 1024 bytes |
| `source_type` | `mlflow.source.type` | one of `LOCAL`, `PROJECT`, `NOTEBOOK`, `JOB`, `PIPELINE` | 1024 bytes |

Notes on the table:

- **The tag file is the source, not `meta.yaml`.** A real file store writes one plain file per tag value at
  `<run>/tags/<key>` and leaves the run's `meta.yaml` with `tags: []`, `entry_point_name: ''` and
  `source_version: ''`; the shipped fixture already shows that layout, with `tags/model_family` beside a
  `meta.yaml` saying `tags: []`. For these keys `meta.yaml` is a legacy stub: its `tags:` list keeps serving
  only the delivered `mlflow.runName` name fallback (`adapter.py:498-527`).
- **One file per key, so no duplicate rule.** A directory holds at most one file of a given name, and there is
  no tie to break.
- **No YAML, no newline stripping, no normalisation.** A tag file is a value, not a document: its bytes are
  decoded as strict UTF-8 and matched whole, so `---`, quotes, `null`, `!!python/object` and block scalars are
  literal characters that fail the patterns. There is no `splitlines`, `strip`, `rstrip` or newline translation,
  so MLflow's value alone matches and a file ending in a newline is omitted, not repaired. No case fold (so
  `local` is omitted), no prefix removal (so `v2.22.2` is omitted), no truncation, and uppercase hex is stored
  without lowercasing.
- **Why a version pattern this shape.** A version begins with digits, continues in dot-separated numeric
  segments, and may carry separator-led segments (`+ubuntu.1`, `.dev0`, `.post1`). Spellings without a
  separator, such as `2.22.0rc1`, do not match and are omitted.
- **Absence is normal, and the commit maps nowhere else.** `mlflow.source.type` is written for most runs, the
  commit only when the client knew a git revision, and `mlflow.version` only when a tool tagged it, so a missing
  file is not an error. The commit is not compared with `source_version`, not written to
  `run.metadata.source_revision`, and not read as a revision by any policy.
- **The privacy guarantee is the alphabet.** A hex string, a dotted version and a five-value enum cannot express
  `/`, `\`, `:`, a space, a newline or `@`, so no stored value can be an absolute path or a URI, and no key is a
  name field: the only letters allowed sit behind a digit-led version, so no bare account name fits. The keys
  that once admitted arbitrary text, `entry_point`, `git_branch` and `source_version`, are gone.
- **Bound.** One kibibyte per file (`MAX_REPORTED_BYTES = 1024`), omitted whole rather than truncated. Three
  reads per run cap the tag text examined at 3 KiB, independent of how many arbitrary tags a run carries, and
  `reported` never reaches the bridge, so its 16 KiB environment bound
  (`_experimental_comparability_bridge.py:143-144`) plays no part here.

## 4. Reader profile and bounds

1. `_read_experiments` (`adapter.py:340-387`) already walks each run folder, so the helper is called there with
   the live `root`, `run_dir` and `run_rel` when the info dict is built (`adapter.py:368-377`). It reads three
   fixed paths and never lists `tags/`, so the work does not grow with the number of tags.
2. Each path is read with `read_bounded` (`summaries.py:219-253`), already imported at `adapter.py:68`. That call
   opens every parent component with `O_NOFOLLOW|O_DIRECTORY` and the leaf with `O_NOFOLLOW|O_NONBLOCK`, reads at
   most `cap + 1` bytes (`summaries.py:150-168`), and returns `over-cap` instead of partial bytes. A symlinked
   `tags` folder, a FIFO, a directory in place of the file, a missing file and a permissions failure all become
   "no value".
3. Bytes are decoded with strict UTF-8 and no error handler, so an invalid sequence and an encoded surrogate are
   both omitted: no `surrogatepass`, no `errors="replace"`. The match is `re.fullmatch` (`re` is imported at
   `adapter.py:52`), and the decoded string is never stripped, folded or sliced before or after it.
4. No new dependency, parser, loader or YAML feature, and the adapter still does not import `mlflow`. The helper
   never raises, so it cannot add, remove or reorder an existing refusal.
5. Nothing else changes: params, run name, start time, status, artifacts, artifact kinds outside the three
   declaration basenames, results and project metadata keep today's values. Three reads in fixed order and three
   sorted keys with no set iteration make the same store yield the same bytes. Work bound: three bounded reads of
   at most 1025 bytes each per run.

## 5. No-invention matrix and consumers

| Dimension | v0.3 output | Mechanical reason | Residual risk |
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
(`comparability.py:57-58`). The bridge resolves the entire JSON value of `conditions.environment` or
`run.metadata.environment`, never subkeys, so a future mapping would need an explicit decision, not a merge.
Schema 0.1 cannot carry conditions at all (`models.py:2242-2243`), and the adapter writes nothing to an authored
0.2 manifest; `conditions` and `capture` remain the only writers of `conditions.environment`.

No check reads a reported value. The only `metadata.mlflow` keys the checker inspects are `unreadable` and
`unreadable_reasons` (`checks/results.py:1634-1655`), on both project and run metadata, so nothing here can
produce, suppress or downgrade a finding. What consumers do with the new bytes, none of which infers truth or
comparability:

- `runs --metadata` and the workspace `runs` copy `run.metadata` verbatim (`run_inventory.py:61-78`,
  `workspace_consumers.py:531-560`); `runs --summaries` keeps its five-field `mlflow` whitelist
  (`run_inventory.py:11-22`) and never shows `reported`. `db-export` stores `run.metadata` as JSON text
  (`db_export.py:73`) and `db-check` compares it through the same serialisation (`:207-213`), so the object
  round-trips exactly or the check fails.
- Fingerprint v1 hashes run `metadata` and artifact `kind` (`run_fingerprint.py:29-31`) on schema 0.1 (`:140`),
  so a reported object or the new kind changes the digest and nothing else does.
- `inspect` and `report` print the artifact kind label (`report.py:129-133`) and display no reported value.

## 6. Adapter and CLI

- Add `MAX_REPORTED_BYTES = 1024` beside the metric caps (`adapter.py:561-563`), constants for the patterns and
  the closed source-type set, and one helper `_read_reported(root, run_dir)` returning the complete `reported`
  object, or `None` when no value survives.
- Call the helper from `_read_experiments` while building the run info dict (`adapter.py:368-377`), store the
  result under a new `"reported"` key, and in `extract`, after the `unreadable_reasons` block (`adapter.py:199`),
  append `mlflow["reported"] = info["reported"]` only when it is not `None`.
- Refusal order is unchanged: YAML read, run id, experiment match, run name, status and start time all run before
  the helper (`adapter.py:360-377`), and the helper cannot raise, so a run with a delivered defect reports it as
  it does today.
- Extend `_kind` (`adapter.py:682-693`). `Artifact.kind` is a free-form string (`models.py:688-691`), so no field
  or schema change is needed:

| Path relative to the selected root | Kind |
| --- | --- |
| `<run>/artifacts/` plus `conda.yaml`, `requirements.txt` or `python_env.yaml` | `environment-declaration` |
| the same three names at any depth under `<run>/artifacts/` | `environment-declaration` |
| `<run>/params/conda.yaml` | `param`, unchanged |
| `<run>/tags/requirements.txt` | `tag`, unchanged |
| `<run>/metrics/python_env.yaml` | `metrics`, unchanged |
| `conda.yaml` outside a run's `artifacts/` | `None`, unchanged |

- The nested case is the real one: `mlflow.log_model` and `save_model` write these three files into a model
  subfolder beside `MLmodel`, so the common path is `artifacts/<model>/...`. A basename rule at any depth covers
  both. The files are still hashed (`adapter.py:132-150`), still belong to their run, and are never opened for
  content: no parser, no `pip` resolution, no lockfile interpretation.

No CLI flag, route, entry point, adapter API, package dependency or version pin changes: the package keeps
`runevidence>=0.1.1,<0.2.0` (`docs/adapters.md:247-248`) and version `0.1.1`, and `claims_summary` is untouched.

## 7. Migration, refusals, and fixed texts

No migration is added. An existing manifest keeps its bytes; `reported` appears the next time `init` writes a
starter manifest. `init --force` already replaces authored content and is not changed. `validate`, `rehash`,
`conditions` and `capture` never add `reported`.

| Input | Outcome |
| --- | --- |
| tag file absent, unreadable, or not a regular file (directory, FIFO, symlink, linked `tags` folder) | omitted |
| tag file over 1024 bytes, or bytes that are not valid UTF-8 or encode a surrogate | omitted |
| empty value, or a value that fails its pattern (case, prefix, separator, whitespace, newline) | omitted |
| one key invalid, a sibling key valid | the valid key is stored |
| a key present only in `meta.yaml` `tags:`, or `meta.yaml` `source_name`, `user_id`, an absolute `entry_point_name` or a branch-shaped tag | ignored |
| malformed run `meta.yaml` with a delivered defect | refused with the delivered text and exit 2, unchanged |
| no value survives | no `reported` key |

No new message, `AdapterError` or exit code. A store whose three tag files are all invalid is a successful
import with a normal run and no `reported`; `init` exits 0. Exit 2 remains only for the delivered refusals: no
runs found, and invalid, unsafe or wrong-shape metadata. The only new strings are the key `reported`, the marker
`mlflow-run-tag`, the three reported key names and the artifact kind `environment-declaration`.

## 8. Per-module admission checklist

| File | Change | Why admitted |
| --- | --- | --- |
| `packages/runevidence-mlflow/src/runevidence_mlflow/adapter.py` | One clause in the whitelist bullet at `:30-33`; `MAX_REPORTED_BYTES`; `_read_reported`; one info-dict key; one append in `extract`; the `_kind` declaration rule. The exclusion sentence at `:34-36` is unchanged | The tag knowledge belongs to the adapter, not core; the delivered exclusion stands |
| `packages/runevidence-mlflow/tests/test_mlflow_adapter.py` | Tag-file, absence, pattern, oversize, encoding, legacy-`meta.yaml`, nested-declaration and lifecycle tests; the exact-dict assertion at `:197-204` is unchanged, and none of the example assertions gain a `reported` key | Expected bytes change only where a store carries a valid reported tag; the privacy assertion at `:519-571` is unchanged |
| `packages/runevidence-mlflow/README.md` | One `metadata.mlflow.reported` row in the table at `:58-65`, and one sentence naming the three tag files. The exclusion paragraph at `:71-77` keeps `user_id`, `source_name`, source versions and arbitrary tags | The package documents its own output, and the exclusion still holds |
| `docs/adapters.md` | One reported-tags bullet and one declaration-kind bullet in the `mlflow` section at `:282-300`; the machine-specific metadata note at `:313-315` is unchanged | The adapter page is the user-facing contract |
| `README.md` | One clause in the `mlflow` bullet at `:1223-1234` | Names the reported tags and the unparsed declarations |

The docstring clause added at `:30-33` reads: ``metadata.mlflow.reported`` holds three machine-validated values
copied from the run's tag files, ``mlflow.source.git.commit``, ``mlflow.version`` and ``mlflow.source.type``,
which are what the store reported, not execution truth. The exclusion sentence at `:34-36` stays as written.

No other file. In particular: no `src/runevidence/` change, no `schema/*.json` regeneration, no CLI route, no
`pyproject.toml` version or dependency change, no test outside the MLflow package, and no change to
`examples/mlflow-file-store`.

## 9. Verification plan

Run `python -m pytest packages/runevidence-mlflow/tests -q` and
`python -m pytest tests/test_adapter_unreadable_integration.py tests/test_mlflow_summary_verification.py -q`.

1. **Tag-file source.** A synthetic run whose `meta.yaml` has `tags: []`, `entry_point_name: ''` and
   `source_version: ''`, with `tags/mlflow.source.git.commit`, `tags/mlflow.version` and `tags/mlflow.source.type`
   as plain files: assert the exact `reported` object, the fixed `basis`, sorted keys, and each value equal to
   the file bytes.
2. **No tags.** The shipped example and a run with no `tags/` folder: assert `"reported" not in
   run.metadata["mlflow"]`, no `values` key and no `basis`.
3. **Pattern rejections.** One case per pattern: commit values of 6 and 65 hex characters, a 7-character non-hex
   value, `v2.22.2`, `2.22.2/rc1`, `2.22.2\n`, `local`, `LOCAL `, `CONTAINER`, `4`. Assert each key is absent,
   the others still recorded, nothing normalised, and a 7-character uppercase hex value accepted unchanged.
4. **Oversize and encoding.** A 1025-byte tag file, an invalid UTF-8 byte, and an encoded lone surrogate: each is
   omitted, `init` exits 0, the run is recorded, and the three files are still hashed with kind `tag`.
5. **Legacy `meta.yaml` only.** A run whose `meta.yaml` carries `source_name`, `user_id`, an absolute
   `entry_point_name` and `tags:` entries for `mlflow.source.git.commit` and `mlflow.source.git.branch`: assert no
   `reported` key, no `entry_point` or `git_branch` value, and none of those strings in the dump, with the
   delivered privacy test at `:519-571` unchanged.
6. **Declarations.** `artifacts/model/conda.yaml`, `artifacts/model/requirements.txt` and
   `artifacts/model/python_env.yaml` get kind `environment-declaration`, as do the same basenames directly under
   `artifacts/`. `params/conda.yaml`, `tags/requirements.txt`, `metrics/python_env.yaml` and a `conda.yaml` outside
   `artifacts/` keep `param`, `tag`, `metrics` and `None`. One declaration carries invalid UTF-8 and a
   `!!python/object` tag: `init` succeeds, all are hashed, nothing derives from their bytes.
7. **Example unchanged.** The exact dict at `:197-204` needs no edit, `reported` is absent on both runs, no example
   artifact has kind `environment-declaration`, and `validate --strict` exits 0.
8. **Lifecycle and consumers.** Copy the example, add one valid tag file, run `init`, `validate --strict`,
   `migrate runevidence.json --to 0.2`, then author `conditions.environment` with the `conditions` command. Run
   `validate` and `rehash`, assert the authored value is byte-identical, that the migrated manifest keeps
   `metadata.mlflow.reported`, and that a fresh `extract` emits no `conditions` and no `run.metadata.environment`
   key. `db-export` then `db-check` exit 0 and round-trip the metadata; `runs --json --metadata` returns the same
   `reported` object; a fingerprint digest is stable across two identical extracts and changes when a tag value
   changes; `inspect` shows the declaration kind.
9. **Regression.** Full adapter suite plus the two integration files above; `git diff --stat` touches only the
   five admitted files.

## 10. Decisions requested

**D-1. Admit `run.metadata.mlflow.reported`.** One nested 0.1 metadata key with the fixed marker
`mlflow-run-tag` and the three-key set in section 3. No schema field, version bump, evidence, relationship,
condition or result value is added, so no 0.12 is needed: admission covers the key, its marker, the three
source files and the three patterns, and nothing else.

**D-2. Admit the `environment-declaration` artifact kind.** Three basenames at any depth under a run's
`artifacts/`, no parsing and no content claims. `kind` is already free-form (`models.py:688-691`), so this is
vocabulary, not schema.

**D-3. Confirm the omission policy.** Every invalid, oversized, unreadable or non-matching tag file is omitted;
there is no new refusal, no new message and no new exit code. A malformed run `meta.yaml` still refuses as
delivered.

**D-4. Future decision on declarations.** A later RFC may parse `conda.yaml`, `requirements.txt` and
`python_env.yaml`. That RFC must define a declared marker distinct from execution truth and a comparability
decision for the environment dimension. This design reserves nothing in `conditions` and no future key in
`metadata.mlflow.reported`; an implementation of D-1 does not commit to D-4.

No decision is requested about `source_name`, `user_id`, artifact URIs or the privacy boundary. The delivered
exclusion stands, and the privacy test that enforces it is neither edited nor weakened.

## 11. Non-goals

- No `source_name`, no `user_id`, no `entry_point`, no `git_branch`, no `source_version`, no absolute source path,
  no account name, no `artifact_uri`, no `artifact_location` and no free-text value of any kind.
- No dataset identity or version, no `dataset_id`, no artifact kind `dataset`, no split, metric definition, source
  revision or preprocessing condition; `mlflow.datasets` input tags are not read.
- No parsing, freezing or comparing of environment declarations. `conda.yaml`, `requirements.txt` and
  `python_env.yaml` are hashed artifacts with a label, never a lockfile, a pip resolution, or an executed
  environment.
- No `conditions` write, no `capture` merge, no change to authored `conditions.environment`, and no comparability
  input or output. A reported value never sets the environment dimension, never becomes
  `run.metadata.source_revision`, and no verdict changes.
- No evidence, relationships, annotations, locators or result metadata from reported values, and no
  `mlflow.source.name`, `mlflow.source.git.repoURL`, `mlflow.source.git.branch`, `mlflow.user`, `mlflow.parentRunId`,
  `mlflow.note.content` or `mlflow.log-model.history`.
- No arbitrary tag copy, no directory listing of `tags/`, no tag-derived params, and no tag-derived name beyond
  `mlflow.runName` (`adapter.py:498-527`).
- No signature, authenticity or tamper check. A reported value is unverified by construction, including values
  edited by hand in a file store.
- No new CLI flag, route, adapter method, package version bump or dependency pin change.
- No schema 0.12, no 0.2+ manifest emission, and no new first-class field.
