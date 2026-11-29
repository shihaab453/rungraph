# Authoring JSON files

The authoring commands accept one small JSON object from a local file. They validate it against
the manifest schema and the existing references before writing; a refusal writes nothing. Use
`--dry-run` to inspect the planned change first.

These files are inputs to `runevidence result`, `runevidence evidence`, `runevidence
relationship`, `rungraph claim` and `rungraph relationship`. A file contains **one object**, not
an array and not a patch envelope.

## Result (`runevidence result add|edit --file RESULT.json`)

For `add`, required: `id`, `run_id`, `name`. Optional: `value` (default `null`),
`artifact_id`, `locator`, `metadata`, and schema-0.2+ fields such as `metric_definition`.
For `edit`, only `id` is required: the supplied fields are merged into the existing result, so
omitted fields are preserved.

```json
{
  "id": "tuned-accuracy",
  "run_id": "run-tuned",
  "name": "test_accuracy",
  "value": 0.91,
  "artifact_id": "tuned-metrics",
  "locator": "/eval/accuracy"
}
```

`locator` is a JSON Pointer string for a `.json` artifact, or an object such as
`{"kind": "jsonl", "line": 1, "pointer": "/accuracy"}` (schema 0.3+) or
`{"kind": "csv-cell", "row": 2, "column": 1, "header": "accuracy"}` (schema 0.4+). From
schema 0.3 onward a locator needs `artifact_id`; 0.1/0.2 accept the legacy string form without
one. A targeted artifact without a recorded digest is a warning in 0.1/0.2 and a
`locator-no-digest` error from 0.3 onward. `remove --id ID` refuses while another result,
claim or relationship cites it.

## Evidence / claim (`runevidence evidence add|edit --file CLAIM.json`)

For `add`, required: `id`, `claim`. Optional: `supports` (default `[]`), `contradicts`
(default `[]`), `source`, `metadata`. For `edit`, only `id` is required and supplied fields are
merged. IDs name results, artifacts, runs or other evidence in the same manifest.

```json
{
  "id": "claim-tuning-helps",
  "claim": "Tuning improves test accuracy over the baseline.",
  "supports": ["tuned-accuracy", "baseline-accuracy"],
  "contradicts": [],
  "source": "REPORT.md#C2"
}
```

## Relationship (`runevidence relationship add --file RELATIONSHIP.json`)

Required: `source`, `target`, `type`. Optional: `note`. Relationships have no ID; remove one by
its zero-based `--index` in the recorded array.

```json
{
  "source": "run-tuned",
  "target": "run-baseline",
  "type": "derived_from",
  "note": "same setup, lower learning rate"
}
```

`type` is one of the manifest relationship types (`supports`, `contradicts`, `derived_from`,
`reported_in`, `result_of`, `produced_by`, `input_to`). Workspace relationships have the
stricter rule: they refuse `supports`/`contradicts` because workspace claims are the only
claim-citation mechanism.

## Workspace claim (`rungraph claim add|edit --file CLAIM.json`)

For `add`, required: `id`, `claim`. Optional: `supports`, `contradicts`, `source`,
`metadata`. For `edit`, only `id` is required and supplied fields are merged. A reference is
either `{"member": "exp-a", "id": "acc-a"}` or `{"claim": "another-workspace-claim"}`.

```json
{
  "id": "a-beats-b",
  "claim": "Method A beats B on the shared split.",
  "supports": [{"member": "exp-a", "id": "acc-a"}],
  "contradicts": [{"member": "exp-b", "id": "acc-b"}]
}
```

## Workspace relationship (`rungraph relationship add --file RELATIONSHIP.json`)

Required: `id`, `type`, `source`, `target`. Optional: `note`. Source and target use the same
qualified `{"member": "id", "id": "local-id"}` or `{"claim": "workspace-claim-id"}` forms; a
claim reference is one key, not `{"claim", "id"}`.

```json
{
  "id": "a-and-b-share-data",
  "type": "derived_from",
  "source": {"member": "exp-b", "id": "run-b"},
  "target": {"member": "exp-a", "id": "run-a"}
}
```

## Editing and removal

- `add` refuses an ID that already exists; `edit` requires the ID to exist.
- `remove --id ID` refuses while another object cites it. Remove or edit the citing claim or
  relationship first.
- A link must use an endpoint kind its relationship allows: claims support or contradict
  results, artifacts or runs; `result_of` links a result to a run; `reported_in` links a result
  to an artifact; `produced_by` and `input_to` link an artifact to a run; `derived_from` links
  artifact-to-artifact or run-to-run.
- Every command takes the manifest/workspace stale-byte check; a concurrent edit is refused
  rather than overwritten. `--json` returns a machine-readable success or error document.

## Artifact metadata and removal (`runevidence artifact edit|remove`)

Required: `id`. Editable fields: `kind`, `dataset_id`, `run_id`, `metadata`, `volatile`.
Supplied fields are merged; omitted fields are preserved.

```json
{
  "id": "tuned-metrics",
  "kind": "metrics",
  "dataset_id": "ds-shared"
}
```

`id`, `path`, `sha256`, `size_bytes`, `artifact_type` and `digest_format` are refused here:
identity, path and bytes belong to `add`/`rehash`, and directory format belongs to
`add --directory`. This is the CLI route for setting `dataset_id` on schema 0.2+.

`remove --id ARTIFACT_ID` untracks one artifact and leaves its file on disk. It refuses while
a result names it through `artifact_id`, a run condition selects it as the evaluation dataset
or model checkpoint, or a claim or relationship cites it. Remove or edit those references
first, then remove the artifact.

`remove --id ARTIFACT_ID --with-results` also removes every result whose `artifact_id` is the
artifact, in the same validated edit. It refuses if any of those results is cited by a claim or
relationship; conditions, claims or relationships naming the artifact itself always refuse.
The result IDs, names and values are not rewritten, and results on other artifacts are
preserved in order.


## TensorBoard locator byte refresh (`runevidence rehash PATH ID --refresh-locators`)

On a schema 0.5 through 0.11 manifest, this verifies every recorded TensorBoard
locator from one protected read, using the scanner `validate` uses for that
schema, and updates only the artifact `sha256` and `size_bytes`. It handles all
nine kinds: scalar, string, histogram, image, audio, tensor, TF2 image, TF2
audio and TF2 histogram. Each is identified by `(tag, step, occurrence)`, plus
a zero-based `element` in `0..63` for TF2 image and audio, and occurrence counts
per artifact, per counting family and per exact `(tag, step)` in wire order.
Scalars keep the delivered tolerance comparison; the other eight kinds are
compared exactly, as `validate` compares them. Result values must already match;
record an intentional change with `result edit` first. Only explicit exact IDs
are accepted, and `--all`, volatile and directory targets are refused. A target
that also reads a `jsonl`, `csv-cell`, JSON-pointer or locator-less result is
refused with the fixed sentence `the artifact reads a <kind> result, which this
command does not refresh`; unrelated artifacts are accepted.

The manifest-wide cap is 10,000 eligible results, 16 MiB of tag UTF-8 bytes and
16 MiB of selected histogram JSON, checked before any event-file read. The
reader keeps its per-value limits, including 64 KiB of string text, 1,024
histogram buckets, 16 MiB per media payload, 1,000,000 tensor elements and 64
TF2 media elements. A digest change prints:

```text
<id>: accepted new event bytes; recorded TensorBoard locators are positional within their counting family, so a duplicate insertion or deletion can retarget an occurrence or a TF2 media element even when its value is unchanged
```

After the per-file lines, notes and claims, the command prints one per-kind
tally in a fixed order:

```text
  Checked 4 results: 3 tensorboard, 1 tensorboard-string
```

A dry run prints `Would check` instead, and only nonzero kinds appear.

## Rescanning beside authored files (`runevidence rescan PATH`)

`rescan` merges new adapter observations into an existing manifest. It reads the
manifest, appends new runs, artifacts and results, and rewrites only an artifact
digest or an accepted result value. Evidence, relationships, run conditions,
run and artifact metadata, and every authored ID are carried through untouched.
The only removal option is `--prune-stale`, and it removes only a result no
claim or relationship cites.

What happens to what you authored:

- **Claims and relationships** always survive. A claim that cites a result the
  merge changed, found stale, or reported as an orphan, or an artifact that
  disappeared, is named in `claims_at_risk`. When `--prune-stale` would remove a
  cited result the merge refuses (`RESCAN_CITED_PRUNE`, exit 2, nothing written).
- **Conditions and run metadata** survive because recorded runs are never
  rewritten; a run is appended only when a new artifact or result needs it.
- **Results the adapter never compares** are kept and reported as
  `authored_preserved` with a reason: `no-locator`, `locator-string`,
  `foreign-locator` (another tool's locator), `not-event-file` (an event locator
  on a file the adapter did not parse), `no-artifact`, `unknown-artifact`,
  `excluded-path` (a file discovery legitimately does not yield) or
  `type-conflict`.
- **Results outside the selected surface** are `out_of_scope` with
  `kind-not-enabled` or `tag-not-selected`, and stay in the manifest.
- **Results on a file that disappeared** are `orphaned`; the artifact itself is
  `not_found`. Neither is pruned.

The report is the audit trail. It lists every entry by class with its `kind` and
`id`: `added`, `unchanged`, `changed_conflict`, `changed_digest_conflict`,
`changed_type_conflict`, `stale`, `out_of_scope`, `orphaned`,
`authored_preserved`, `not_found` and `skipped` (a path outside the ten
classes). `stale` and `refused_cited` name the claim ids that cite each stale
result, and a citation through a relationship is written `relationship:<index>`.
The report also carries `pruned`, the byte writes in `metrics.bytes_updated`,
the replaced values in `metrics.accepted_values`, `claims_at_risk` and advisory
`notes`. Each count equals its array length, so you can assert that a merge
touched only what you expected.

For a declared 0.5 to 0.11 manifest, `init --force` is the wrong tool: it
refuses. If you do force `init` over a schema 0.1 manifest that holds authored
data, it requires `--accept-loss`, prints the loss report first, and keeps the
previous manifest as the usual backup generation.

## Run (`runevidence run PATH --add|--edit --file RUN.json`)

Required for `add`: `id`. Optional: `name`, `started_at` (ISO 8601), `params`, `metadata`,
and schema-0.2+ `conditions` (the same six children as the `conditions` command). `edit` merges
the supplied fields; `id` is immutable. `--remove --id RUN_ID` refuses while an artifact or
result names the run, a relationship uses it, or a claim cites it.

```json
{
  "id": "run-tuned",
  "name": "Tuned",
  "params": {"learning_rate": 0.01},
  "conditions": {"evaluation_split": "test", "source_revision": "9f2c1ab"}
}
```
