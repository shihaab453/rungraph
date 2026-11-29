# MLflow environment claims: bounded v1 design (RFC v0.1)

Status: **DESIGN PROPOSAL. NOTHING IMPLEMENTED AND NOTHING AUTHORIZED BY THIS DOCUMENT.**

The MLflow adapter copies a fixed set of MLflow-reported environment claims into schema 0.1
`run.metadata.mlflow.claims`. It does not parse environment declarations, write conditions, or feed
comparability. Every value is recorded as claim text, never as execution truth.

## 0. Changes in this version

v0.1, first design. The shape is fixed:

- one nested metadata key, `run.metadata.mlflow.claims`, with a fixed marker and a fixed eight-key value set
  (sections 2 and 3);
- one new free-form artifact kind, `environment-declaration`, for three exact paths (section 6);
- no schema, CLI, route, pin, evidence, relationship, condition or result change.

Anchors were verified at `main` (`4f9d5ab`). Three frequently cited positions are off:

- `_experimental_comparability_bridge.py:101-115` is `DIMENSION_ORDER`; the environment field mapping is
  `:108-117` (environment at `:116`).
- `_experimental_comparability_bridge.py:417-429` is `_add_dimension`; the two environment reads are
  `:827-830` (legacy `run.metadata.environment`) and `:861-864` (first-class `conditions.environment`).
- `adapter.py:169-206` spans result-ID allocation and the metadata block; the run metadata whitelist itself is
  `:185-206`.

One behaviour reversal needs admission (section 10): `user_id` and `source_name` are today deliberately excluded
(`adapter.py:34-36`, `packages/runevidence-mlflow/README.md:71-76`, `docs/adapters.md:60-62`, `:313-315`), and a
privacy test asserts they never appear (`packages/runevidence-mlflow/tests/test_mlflow_adapter.py:519-571`). Claims
put both in the manifest as text, under a marker.

## 1. Problem and scope

The adapter records run identity, lifecycle, status, params and metric summaries, and nothing about the environment
(`adapter.py:185-206`). MLflow does record client-side claims about the environment: source name and type, source
version, user, entry point, and the source git commit and branch where known. A store may also carry a version tag.
Those claims are written by the MLflow client into `meta.yaml`'s run fields and its `tags:` list (the same tags may
also exist as `tags/` files, which this adapter only hashes). They are not signed, and anyone with write access to a
file store can edit them. They are declarations, not observations.

This design copies a closed set of those declarations into the existing free-form 0.1 run metadata, with a marker
that says what they are. It deliberately does not answer whether two runs had the same executed environment. That
question needs declarations parsed, a comparison decision, and a separate admission.

A claim is not a RunEvidence `EvidenceReference`. Nothing here creates evidence, relationships, conditions or
results, and no claim is used for selection, validation or comparison.

## 2. Recorded shape

```json
"metadata": {
  "mlflow": {
    "experiment_id": "0",
    "experiment_name": "Default",
    "run_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
    "run_name": "baseline",
    "lifecycle_stage": "active",
    "status": "FINISHED",
    "claims": {
      "basis": "mlflow-run-metadata-claim",
      "values": {
        "entry_point": "train",
        "git_branch": "main",
        "git_commit": "4f9d5ab8c0e1d2f3a4b5c6d7e8f90123456789ab",
        "mlflow_version": "2.22.2",
        "source_name": "file:///srv/proj/train.py",
        "source_type": "LOCAL",
        "source_version": "4f9d5ab8c0e1d2f3a4b5c6d7e8f90123456789ab",
        "user": "alice"
      }
    }
  }
}
```

Rules:

1. `claims` appears only on a run, never on project metadata. It is appended after the existing run keys, so a
   manifest without claims keeps today's key order.
2. `basis` is the fixed string `mlflow-run-metadata-claim`. It is never derived from input and never varies.
   A consumer that finds `claims` without this exact marker must treat the object as unknown metadata.
3. `values` contains only the keys in section 3, in sorted key order. Unknown tags, including
   `mlflow.runName`, `team` and `mlflow.datasets`, are never copied.
4. Every value is a non-empty JSON string. There are no nulls, numbers, booleans, lists or nested objects.
5. When no claim value survives, `claims` is omitted entirely. An empty `values` object and a `claims` object with
   only `basis` are both forbidden.
6. Claims stay inside `run.metadata`, which is `dict[str, Any]` (`models.py:644`). No schema file, model field,
   manifest version or writer changes. `RunConditions.environment` (`models.py:611`) is not touched.

The adapter emits schema 0.1 (`Manifest.schema_version` defaults to `0.1`, `models.py:2207`). A first-class
environment field would need a new manifest version, because each version pins its literal and dispatch is explicit
(`models.py:2534-2540`, `manifest.py:321-348`). Claims avoid that by living in metadata.

## 3. Claim set and ordering

Each claim key has exactly one exact source. There is no precedence rule, no fallback, and no comparison between a
field and a tag, so two disagreeing sources cannot produce a chosen value.

| Claim key | Exact source | Stored form | Omitted when | Bound |
| --- | --- | --- | --- | --- |
| `entry_point` | run `meta.yaml` key `entry_point_name` | string | absent, `""`, or non-string | 1024 UTF-8 bytes |
| `git_branch` | tag key `mlflow.source.git.branch` | string | tag absent, `""`, or non-string | 1024 UTF-8 bytes |
| `git_commit` | tag key `mlflow.source.git.commit` | string | tag absent, `""`, or non-string | 1024 UTF-8 bytes |
| `mlflow_version` | tag key `mlflow.version` | string | tag absent, `""`, or non-string | 1024 UTF-8 bytes |
| `source_name` | run `meta.yaml` key `source_name` | string | absent, `""`, or non-string | 1024 UTF-8 bytes |
| `source_type` | tag key `mlflow.source.type` | string | tag absent, `""`, or non-string | 1024 UTF-8 bytes |
| `source_version` | run `meta.yaml` key `source_version` | string | absent, `""`, or non-string | 1024 UTF-8 bytes |
| `user` | run `meta.yaml` key `user_id` | string | absent, `""`, or non-string | 1024 UTF-8 bytes |

Notes on the table:

- `source_type` is the only claim read from a tag where a run field also exists, because the field is an integer
  enum (`source_type: 4` in the example fixture) and the rule is text only. `mlflow.source.type` is the text form
  the client writes, so nothing is translated. An integer field is never stringified.
- `source_version` is not interpreted as a git commit even when the value looks like one. `git_commit` comes only
  from its own tag. A store that records no tag gets no `git_commit`.
- `mlflow.version` is not part of the run metadata this adapter reads today. The key is recorded only if a store
  carries that exact tag, for example from a tool that writes it. It is normally absent.
- The tag mirrors `mlflow.source.name`, `mlflow.user` and `mlflow.project.entryPoint` are not read, because the run
  fields already supply those claims and reading both would need a precedence rule.
- Values are copied exactly. Whitespace is preserved; only the empty string counts as absent. No strip, case fold,
  path normalisation, URI decoding or truncation is applied.

The 1024-byte bound matches the core string bound used for recorded conditions
(`_experimental_comparability_bridge.py:140`, `conditions_authoring.py:55`). Eight values of at most 1024 bytes plus
eight keys stay under 9 KiB, well inside the 16 KiB environment bound the bridge applies
(`_experimental_comparability_bridge.py:143-144`), although claims never reach that code.

## 4. Reader profile and bounds

1. Run metadata is read once, as today, through `_read_yaml_mapping` (`adapter.py:421-437`). That call already
   refuses non-UTF-8 bytes, invalid YAML under `safe_load`, and a document that is not a mapping.
2. Claims are computed from the same decoded mapping in `_read_experiments` (`adapter.py:340-388`), where `run_doc`
   and `run_rel` are live. No second read, no new file open, and no artifact content read are added.
3. The `tags` list is scanned once. Only the eight recognised keys are retained, and the duplicate set holds at most
   eight keys, so memory does not grow with the number of arbitrary tags.
4. Each source value is checked against `MAX_CLAIM_BYTES = 1024` by its UTF-8 length before it is stored. A
   multi-byte value can be under 1024 code points and still refuse because its encoded length is over the bound.
5. No new dependency, parser, loader or YAML feature is used. The adapter still does not import `mlflow`.
6. Claims do not change params, run name, start time, status, artifacts, artifact kinds, results or project
   metadata. They only add one run metadata key.
7. Ordering is deterministic: fixed sources, sorted claim keys, and no set iteration in output. The same store
   yields the same manifest bytes on every run.

Work bound: one pass over at most the tags list already loaded by `yaml.safe_load`, plus at most eight bounded
string comparisons.

## 5. No-invention matrix and consumers

| Dimension | v1 output | Mechanical reason | Residual risk |
| --- | --- | --- | --- |
| `dataset_identity` | none | no `dataset_id`, no artifact `kind: dataset`; environment files get a different kind | a user may read `source_name` as a dataset name, which the marker and key names do not suggest |
| `dataset_version` | none | no hash is promoted to a version label; `Artifact.sha256` stays a file hash | a hash of `conda.yaml` is not a lockfile hash |
| `evaluation_split` | none | `mlflow.datasets` and dataset tags are not read; no conditions are written | none |
| `evaluation_protocol` | none | no protocol object; source name, type and entry point are not protocols | a user may mistake `source_type` for a protocol label |
| `environment` | claims only | claims live at `run.metadata.mlflow.claims`; no `run.metadata.environment`, no `conditions.environment` | claims read like a description of the executed environment unless the marker is respected |
| comparability | unchanged | the bridge reads only `run.metadata.environment` (`_experimental_comparability_bridge.py:827-830`) and `conditions.environment` (`:861-864`), listed at `:116` | none inside the bridge; the risk is a reader bypassing it |

The environment dimension stays `not_represented`, default `optional`, basis `PROPOSED`
(`comparability.py:57-58`). Copying claims cannot change that table, because no bridge input path reads
`metadata.mlflow`. The bridge's canonical whole-value equality (`_experimental_comparability_bridge.py:334`) never
sees a claim. The environment dimension resolves the entire JSON value of `conditions.environment` or
`run.metadata.environment`, not subkeys, so even a future claim-to-environment mapping would need an explicit
decision rather than a merge.

Schema 0.1 cannot carry conditions at all: `Run.conditions` is 0.2-only (`models.py:646`), and a 0.1 manifest with
a conditions key is refused (`models.py:2241-2244`). The adapter writes nothing to an authored 0.2 manifest;
`conditions` and `capture` remain the only writers of `conditions.environment` (`capture.py:50-77`,
`conditions_authoring.py:72-79`).

Environment file presence is likewise not evidence. Three known declarations are labelled on the artifact
(section 6), and no other code path consults that label.

No check reads a claim either. The only `metadata.mlflow` keys the checker inspects are `unreadable` and
`unreadable_reasons` (`checks/results.py:1634-1655`), on both project and run metadata. A claim therefore cannot
produce, suppress or downgrade a finding.

## 6. Adapter and CLI

- Add `MAX_CLAIM_BYTES = 1024` beside the metric caps (`adapter.py:561-563`) and one private
  `_read_claims(doc, rel) -> Optional[dict]` helper. The helper returns the complete `claims` object, or `None`
  when `values` would be empty.
- Call the helper from `_read_experiments` while building the run info dict (`adapter.py:368-377`), and store the
  result under a new `"claims"` key in that dict. In `extract`, after the `unreadable_reasons` block
  (`adapter.py:196-199`), append `mlflow["claims"] = info["claims"]` only when it is not `None`.
- Refusal order is unchanged: YAML read, run id, experiment match, run name, status and start time all run before
  claims (`adapter.py:360-377`). A run with two defects reports the earlier one.
- Extend `_kind` (`adapter.py:682-693`). `Artifact.kind` is a free-form string (`models.py:688-692`), so no field
  or schema change is needed:

| Exact path, relative to the selected root | Kind |
| --- | --- |
| `<run>/artifacts/conda.yaml` | `environment-declaration` |
| `<run>/artifacts/requirements.txt` | `environment-declaration` |
| `<run>/artifacts/python_env.yaml` | `environment-declaration` |

Everything else keeps its current kind. The three files are still hashed with every other file
(`adapter.py:132-151`), still belong to their run, and are never opened by the claim reader or by any parser.

No CLI flag, route, entry point, adapter API, package dependency or version pin changes. The package keeps
`runevidence>=0.1.1,<0.2.0` (`docs/adapters.md:248-249`) and version `0.1.1`. `claims_summary` and the summary
reader are untouched.

## 7. Migration, refusals, and fixed texts

No migration is added. An existing manifest keeps its bytes; claims appear the next time `init` writes a starter
manifest. `init --force` already replaces authored content and is not changed. `validate`, `rehash`, `conditions`
and `capture` never add claims.

| Input | Outcome | Text |
| --- | --- | --- |
| claim field absent | omitted | none |
| claim field `""` | omitted | none |
| claim field non-string (int, bool, list, mapping, null) | omitted | none |
| claim tag absent | omitted | none |
| claim tag `""` | omitted | none |
| claim tag value non-string | omitted | none |
| unknown tag key | ignored | none |
| duplicate recognised claim tag key | refuse the run metadata | D1 |
| claim text over 1024 UTF-8 bytes | refuse the run metadata | D2 |
| `tags` present but not a list | refuse | existing: `run metadata {rel!r} has a 'tags' value that is not a list.` |
| tag entry not a mapping, or no string `key` | refuse | existing: `run metadata {rel!r} has a tag entry without a string 'key'.` |
| `meta.yaml` not UTF-8 | refuse | existing: `could not read run metadata {rel!r}: {exc}` |
| invalid YAML | refuse | existing message at `adapter.py:428-432` |
| run metadata not a mapping | refuse | existing: `run metadata {rel!r} must be a YAML mapping, not a list.` |
| bad `run_id`, `experiment_id`, `status`, `start_time`, `run_name` | refuse | existing texts, unchanged |

D1:

```text
run metadata {rel!r} has more than one {key!r} tag; MLflow writes at most one, and RunEvidence will not choose
between them.
```

D2:

```text
run metadata {rel!r} has a claim {key!r} longer than 1024 UTF-8 bytes; RunEvidence records claims verbatim and
never truncates them.
```

Rules for D1 and D2:

- Duplicate means the same recognised tag key appears in more than one entry, regardless of the values and even
  when the values are equal. Presence is key-based. A non-string value still counts as present for this check.
- `{rel!r}` and `{key!r}` are Python reprs, so quotes and newlines in a path or key are escaped. Neither message
  echoes a claim value, and D2 names the claim key rather than the source tag key.
- A malformed run `meta.yaml` still refuses exactly as delivered. Claims never downgrade a refusal to a partial
  read, and never add a fallback value.

## 8. Per-module admission checklist

| File | Change | Why admitted |
| --- | --- | --- |
| `packages/runevidence-mlflow/src/runevidence_mlflow/adapter.py` | Docstring at `:30-39`; `MAX_CLAIM_BYTES`; `_read_claims`; one info-dict key; one append in `extract`; three `_kind` paths | The claim knowledge belongs to the adapter, not core |
| `packages/runevidence-mlflow/tests/test_mlflow_adapter.py` | Claim-set, absence, duplicate, malformed, non-UTF-8, over-bound, environment-artifact and authored-conditions tests; update the exact-dict assertion at `:197-204` and the privacy assertion at `:519-571` | Existing expected bytes and the privacy boundary both change |
| `packages/runevidence-mlflow/README.md` | Add a `metadata.mlflow.claims` row to the table at `:58-65`; rewrite the exclusion paragraph at `:71-76`; name the environment-declaration paths in the artifact section | The package documents its own output |
| `docs/adapters.md` | New claims and environment-file bullets in the `mlflow` section at `:283-300`; rewrite the exclusion at `:313-315`; limits at `:303-330` | The adapter page is the user-facing contract |
| `README.md` | One clause in the `mlflow` bullet at `:1223-1232` | Names the new metadata and the unparsed declarations |

No other file. In particular: no `src/runevidence/` change, no `schema/*.json` regeneration, no CLI route, no
`pyproject.toml` version or dependency change, no test outside the MLflow package.

Proposed docstring replacement for the exclusion sentence at `adapter.py:34-36`: `user_id` and `source_name` are
copied as unverified claims in `metadata.mlflow.claims`; `artifact_uri`, `artifact_location`, arbitrary tags and
`mlflow.source.git.repoURL` stay out. The package README sentence at `:73-75` gets the same split.

## 9. Verification plan

Run `python -m pytest packages/runevidence-mlflow/tests -q` and
`python -m pytest tests/test_adapter_unreadable_integration.py tests/test_mlflow_summary_verification.py -q`.

1. **All claims.** A synthetic run with `entry_point_name`, `source_name`, `source_version`, `user_id`, and tags
   `mlflow.source.type`, `mlflow.source.git.commit`, `mlflow.source.git.branch`, `mlflow.version`: assert the exact
   `claims` object, the fixed `basis`, sorted `values` keys, and that every value equals the stored text.
2. **No claims.** A run with empty fields and `tags: []`: assert `"claims" not in run.metadata["mlflow"]`, no
   `values` key, and no `basis`.
3. **Duplicates.** Two `mlflow.source.git.commit` entries, once with equal values and once with different values:
   both refuse with D1, `init` exits 2, and no manifest is written.
4. **Malformed tags.** `tags: {}` and a list entry without a string `key`: assert the two existing texts verbatim.
5. **Non-string values.** `mlflow.source.git.commit: 123`, `source_name: 7`, and the default `source_type: 4`:
   assert the keys are absent, the run still extracts, and no value was stringified.
6. **Non-UTF-8.** Write invalid UTF-8 bytes in run `meta.yaml`: assert the existing read refusal, `init` exit 2,
   and no claims object anywhere.
7. **Over bound.** A 1025-byte `source_name`: assert D2, exit 2, no manifest, and that the value does not appear in
   the captured error text.
8. **Environment artifacts.** Write `artifacts/conda.yaml` with invalid UTF-8 and a `!!python/object` tag,
   plus `requirements.txt` and `python_env.yaml`: assert `init` succeeds, all three are hashed with `sha256_file`,
   each has kind `environment-declaration`, no result or claim mentions them, and the manifest contains no key
   derived from their bytes. A same-named file outside `artifacts/` keeps kind `None`.
9. **Authored conditions survive.** Copy the example, run `init`, `migrate runevidence.json --to 0.2`, then set
   `environment` to `{"python": "3.12"}` with the `conditions` command. Run `validate` and `rehash` on a metric,
   then assert the stored `conditions.environment` is byte-identical and that a fresh `extract` emits no
   `conditions` and no `environment` key.
10. **Example updated.** The example store has `source_name: file:///tmp/train.py` and
    `user_id: synthetic-user`, so its exact-dict test at `:197-204` must gain those two claims and nothing else.
11. **Privacy boundary.** Rewrite `:519-571` relationally: `artifact_uri`, `artifact_location`, the outside URI,
    `secret-team` and `secret.txt` stay out of the manifest; `/private/source/train.py` and `secret-person` appear
    only at `claims.values.source_name` and `claims.values.user`, and never as an artifact path, run name, result
    value or locator.
12. **Regression.** `runevidence init --adapter mlflow <copy>` on a temporary copy of
    `examples/mlflow-file-store`, then `runevidence validate <copy> --strict`, exits 0; `git diff --stat` touches
    only the five admitted files.

## 10. Decisions requested

**D-1. Admit `run.metadata.mlflow.claims`.** One nested 0.1 metadata key with the fixed marker and eight-key set in
section 3. No schema field, version bump, evidence, relationship, condition or result value is added, so no 0.12 is
needed. The panel is asked to admit the key, its marker string and the exact source table.

**D-2. Admit the `environment-declaration` artifact kind.** Three exact run artifact paths, no parsing and no
content claims. `kind` is already free-form (`models.py:688-692`), so this is vocabulary, not schema.

**D-3. Confirm the privacy reversal.** Copying `source_name` and `user` reverses a documented exclusion and an
existing test. Claims may contain an absolute path or an account name. Residual guarantees: claims are not paths,
locators or validation inputs; nothing is resolved or followed; `artifact_uri`, `artifact_location`, arbitrary tags,
repo URLs and file contents stay out; moving the folder does not invalidate a claim because no claim is checked
against the filesystem. There is no opt-out in v1, because a flag would be a CLI change. If the panel rejects the
reversal, the alternative is to drop `source_name` and `user` and accept a six-key claim set.

**D-4. Confirm the refusal policy.** Duplicates and over-bound text refuse (D1, D2); absent, empty and non-string
values are omitted. A malformed run meta still refuses as delivered.

**D-5. Future decision on declarations.** A later RFC may parse `conda.yaml`, `requirements.txt` and
`python_env.yaml`. That RFC must define a declared/claims marker distinct from execution truth and a comparability
decision for the environment dimension. This design reserves nothing in `conditions` and no future key in
`metadata.mlflow.claims`; an implementation of D-1 does not commit to D-5.

## 11. Non-goals

- No dataset identity or version, no `dataset_id`, and no artifact kind `dataset`. An environment file is not a
  dataset.
- No split, protocol, metric definition, source revision or preprocessing condition. `mlflow.datasets` input tags
  are not read.
- No parsing, freezing or comparing of environment declarations. `conda.yaml`, `requirements.txt` and
  `python_env.yaml` are hashed artifacts with a label, never a lockfile, a pip resolution, or an executed
  environment.
- No `conditions` write, no `capture` merge, and no change to authored `conditions.environment`.
- No comparability input or output. Claims never set the environment dimension, and no comparable verdict changes.
- No evidence, relationships, annotations, locators or result metadata from claims.
- No `artifact_uri`, `artifact_location`, `mlflow.source.git.repoURL`, `mlflow.parentRunId`,
  `mlflow.note.content` or `mlflow.log-model.history`.
- No arbitrary tag copy, no tag-derived params, and no tag-derived run name beyond the existing
  `mlflow.runName` rule (`adapter.py:498-527`).
- No signature, authenticity or tamper check. A claim is unverified by construction, including claims that were
  edited by hand in a file store.
- No new CLI flag, route, adapter method, package version bump or dependency pin change.
- No schema 0.12, no 0.2+ manifest emission, and no new first-class field.
