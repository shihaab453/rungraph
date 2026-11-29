# Rescan and merge: accepting new observations without losing authored evidence

Status: DESIGN PROPOSAL. Nothing is implemented.

## 0. Changes in this version

v2 keeps v1's route (`runevidence rescan`), key, caps and `init --force` policy, and corrects four points: a refusal
is one fixed sentence with no interpolated detail; the digest is rewritten only when every result on the artifact is
comparable (`changed_digest_conflict`, `--accept-digest`); value equality compares decoded JSON values exactly, with
the delivered NaN rule; and the backup follows validation, immediately before the write. No schema, locator kind or
value kind changes.

Every code anchor below is verified against `main` at `9ca95e6`.

## 1. Problem and scope

A resumed TensorBoard run adds observations to a folder that already has an authored manifest, and no delivered
command can absorb them:

- `init --force` regenerates from adapter output (`src/runevidence/cli.py:1470-1489`), backs the old file up
  (`cli.py:2775-2813`) and reports the loss afterwards (`cli.py:2895-2927`), after results, claims, relationships,
  editable fields and the volatile flag are gone.
- `rehash` re-records bytes only; it refuses an artifact read through a structured locator (`edit.py:250-263`), and
  `--refresh-locators` is 0.5-only and refuses a changed value (`edit.py:460-462`, `549-555`).
- `add` tracks new files without reading them and refuses a tracked file (`edit.py:657-753`).

The route that adds observations destroys authored work; the route that preserves it cannot add observations. In
scope: one bounded merge command, TensorBoard first, existing schema versions, no implicit migration,
all-or-nothing writes. Out of scope: renamed files, invalid manifests, version migration, workspace documents,
other adapters.

## 2. Merge model and value matrix

### 2.1 Three surface classes

- **Observed**: re-derived from bytes: an artifact's `sha256` and `size_bytes`, and, for a new entry, every field
  the adapter emits.
- **Established**: fixed at creation: artifact `path`, result `id`, and the references implied by them.
- **Authored**: written by a person through `result`, `run`, `artifact`, `evidence` or `relationship`
  (`src/runevidence/authoring.py:101-118`, `121-152`, `262-271`, `310-322`), or supplied at creation then editable.

The merge writes only observed fields, adds entries only for observations with no key, and preserves every
established and authored field verbatim.

### 2.2 The default write set

A real run writes exactly this:

1. Append runs, artifacts and results the extraction produces and the manifest does not already key.
2. Replace `sha256` and `size_bytes` on a rediscovered, non-volatile artifact when the observed digest differs,
   but only when every result whose `artifact_id` names it is inside the merge key space (4.1). Otherwise the plan
   refuses with `changed_digest_conflict`: nothing is written, the exit is 2, and `--accept-digest` accepts the
   unverified bytes. Rewriting it would treat bytes as current that an uncompared result was recorded against; for
   a structured locator, `rehash` will not refresh those bytes without re-verifying each value (`edit.py:250-263`,
   `549-555`), and with no write `validate` reports `hash-mismatch` and leaves the artifact untrusted
   (`checks/files.py:1298-1330`).
3. Change nothing else, and keep the existing entries and their field order.

`--accept-values` adds a fourth write: replace `value` on a result whose key matched and whose recorded value
differs. `--prune-stale` adds a fifth: remove an uncited result whose key the extraction no longer produces.

The document is built at the JSON level: `load_raw` re-parses the snapshot (`manifest.py:539-542`), new entries
are appended in writer shape (`artifact_to_dict`, `manifest.py:468-492`; `model_dump` rules, `models.py:487-518`),
and `validate_manifest` re-validates it. Then: cap checks, backup, one `save_raw` that stages the text, re-checks
the snapshot and replaces the file (`manifest.py:545-583`). A refused plan and a dry run create no backup; the
backup is written only after the document validates and immediately before the atomic write, using the generation
rule of `_backup_existing` (`cli.py:2775-2847`): `.bak`, `.bak.2`, and so on, and a newest generation holding the
current bytes as a regular non-alias file is reused, not duplicated. A stale-bytes refusal in `save_raw` leaves the
manifest untouched and the same backup in place.

### 2.3 Value matrix

| Surface | Class | Winner | Reported as |
| --- | --- | --- | --- |
| `project.id/name`, `run.id`, `artifact.id`, `result.id` | established | manifest | never merged |
| `project.description/tags/metadata` | authored | manifest | preserved |
| `run.name/started_at/params/metadata/conditions` | authored | manifest | preserved |
| `artifact.path` | established | manifest | artifact match key |
| `artifact.sha256`, `size_bytes` | observed | folder, unless volatile or an out-of-key result names it | `bytes_updated`, else `changed_digest_conflict` |
| `artifact.volatile` | authored | manifest | preserved; suppresses reads |
| `artifact.kind/dataset_id/metadata/run_id` | authored | manifest | preserved |
| `result.name` | authored | manifest | preserved; not identity |
| `result.locator/artifact_id/run_id` | established | manifest | part of the key |
| `result.value` | authored and observed | conflict | `changed_conflict` unless `--accept-values` |
| `result.metadata`, `metric_definition` | authored | manifest | preserved |
| `evidence`, `relationships`, `conditions` | authored | manifest | preserved verbatim |

A matched result keeps its recorded `name` (`result edit` may have replaced an adapter name, and a sibling file
renames bare results without changing ids; `test_tensorboard_adapter.py:1207-1224`), and a matched artifact keeps
its manifest `id`: `add` derives a slug id (`edit.py:730`) while the adapter hashes the path
(`adapter.py:760-766`), so matching by id would duplicate every such artifact.

Equality at a matched key is exact over the decoded JSON value: same JSON kind and value, no tolerance, so JSON `5`
(int) and `5.0` (float) differ. Two NaNs match (the rule `values_match` applies; `checks/results.py:138-144`); only
`results[*].value` may hold the legacy token (`manifest.py:254-283`), every other position rejects it, and
TensorBoard bytes can carry a NaN scalar.

### 2.4 Stale is computed, never stored

No `stale` field, no schema change. A result is stale when it has a structured locator of a kind this adapter
owns, its artifact is rediscovered, the tag filter selects its tag, and the extraction does not produce its key.
It stays, is reported, and `validate` keeps reporting `locator-mismatch` (`checks/results.py:525-575`) until it is
pruned or the bytes are restored; stale is reported, not fatal. An unrediscovered run or artifact is kept and
listed under `not_found`.

## 3. Reader and re-extract profile

`rescan` uses the delivered reading surface:

```text
adapter.discover(root)  then  adapter.extract(root, discovery, project_id=..., project_name=...,
    tag_filter=..., include_*=...)
```

The include flags are the init flags with the same names and capability checks (`cli.py:1347-1462`,
`cli.py:3258-3340`). Passing the manifest's project id and name keeps the extraction's ids and names identical to
the earlier `init`; the extracted project is otherwise discarded.

Preflight, before discovery or any read:

1. **Adapter**: installed and merge-capable (section 6).
2. **Schema target**: apply the adapter's flag-to-version rule without reading (`adapter.py:234-267`) and require
   equality with `manifest.schema_version`.
3. **Kind coverage**: every structured locator kind present must be enabled by its flag: `tensorboard-string`
   `--include-strings`, `tensorboard-histogram` `--include-histograms`, `tensorboard-image` `--include-images`,
   `tensorboard-audio` `--include-audio`, `tensorboard-tensor` `--include-tensors`, `tensorboard-tf2-image` and
   `tensorboard-tf2-audio` `--include-tf2-media`, `tensorboard-tf2-histogram` `--include-tf2-histograms`, plain
   `tensorboard` by the default profile. Otherwise a 0.8 image manifest rescanned with `--include-audio` alone
   keeps its schema and reports every image as stale.
4. **Existing caps**: refuse if the manifest already exceeds a cap in section 7.

Reading inherits every delivered bound; section 7.3 lists each one with its limit and its enforcing file.

Two inherited properties, stated not fixed: a non-event file's digest and size come from separate stats, so a
mid-scan change can mix moments, as in `init`; a volatile artifact is not read, so its results are neither
compared nor added.

### 3.1 Tag filter scoping

`--tags` selects what the extraction produces, so it must not mean "everything else was removed". A result is a
stale candidate only when the filter selects its tag; every other result is `out_of_scope`, preserved and counted.

## 4. Identity and ordering

### 4.1 What the merge keys on

Runs match by `run.id`; artifacts by `artifact.path`; results by the observation key. A hand-added run for a
folder the adapter discovers stays separate, because run identity is the id, and its name collision is a note.

The key is `(artifact.path, locator.kind, locator.tag, locator.step, locator.occurrence, locator.element or 0)`;
the result `id` is deliberately not part of it: `result add` accepts a caller-chosen id (`authoring.py:82-98`), and
a result id embeds the run id and the adapter's artifact id (`adapter.py:768-787`), so two manifests describing the
same bytes can hold two ids; key matching compares the observations, while id matching would append a duplicate. A
result the extraction adds takes the adapter's id, but its `artifact_id` and `run_id` are rewritten to the matched
artifact's and run's manifest ids, so it references entries that exist.

A result is outside the key space, and reported `authored_preserved`, when its locator is null, is a string pointer,
names a kind this adapter does not produce, or names an artifact the manifest does not hold. It is never compared,
never stale and never pruned. Ambiguity is refused: two results with the same key, or two artifacts with the same
path, stop the merge before any write.

### 4.2 Worked conflict matrix

| Case | Classification | Default | Opt-in | Exit |
| --- | --- | --- | --- | --- |
| Resumed run writes a second event file in the same folder | same run, new path, all new keys | added, old results unchanged | none | 0 |
| Same event file grew (new tags or steps) | digest updated, new keys | added + `bytes_updated` | none | 0 |
| Bytes changed under a string-locator or tag-filtered result | digest cannot be rewritten safely | `changed_digest_conflict`, no write | `--accept-digest` | 2, then 0 |
| Another event with the same `(tag, step)` appended | occurrence N appears | added, earlier occurrences unchanged | none | 0 |
| Value changed at an existing key | key matches, value differs | `changed_conflict`, no write | `--accept-values` | 2, then 0 |
| Event inserted or deleted before an occurrence | key names another record or vanishes | `changed_conflict` or `stale` | `--accept-values` or `--prune-stale` | 2 or 0 |
| A tag or step disappeared | key absent | `stale`, kept, reported | `--prune-stale` | 0, or 2 if cited |
| A removed result is cited | key absent, cited | `stale` + `refused_cited`, kept | none; prune refuses | 2 with `--prune-stale` |
| File renamed in the same folder | new path, new keys | old `stale`, new added, digest hint | none | 0 |
| File moved to another folder | new run id, artifact, keys | old `stale`, new added | none | 0 |
| Identical bytes copied to a second path | new artifact, new keys | added, duplicate-digest note | none | 0 |
| Two results share one key, or two artifacts share one path | ambiguous identity | refuse, no write | none | 2 |
| Schema differs from the flag target | profile mismatch | refuse, no discovery | `migrate` first | 2 |
| A locator kind present but its flag missing | profile mismatch | refuse, no discovery | add the flag | 2 |
| Volatile artifact whose bytes changed | observed fields suppressed | preserved, not examined | rehash `--no-volatile` | 0 |

"Event inserted before an occurrence" is the positional hazard `rehash` warns about: locators are positional, so an
insertion or deletion can retarget an occurrence even when its value is unchanged (`edit.py:570-574`); the merge
cannot tell an insertion from an edit.

### 4.3 Ordering

New entries are appended deterministically: runs by id, artifacts by path, results by
`(artifact path, tag, step, occurrence, element)`; discovery order cannot affect output, the guarantee the adapter
already makes (`test_tensorboard_adapter.py:1188-1205`), and existing entries are never reordered.

## 5. Checker and consumers

No checker change is required or proposed. `validate` keeps its meaning: stale results surface as the existing
`locator-mismatch` and `result-value-mismatch` (`checks/results.py:525-575`), a kept digest as `hash-mismatch`
(`checks/files.py:1298-1330`), and missing artifacts as missing files; no new finding code, so no consumer learns
one. `check_graph` is reused as `rehash` uses it, changed ids as `broken` and `claim_at_risk` subjects printed
(`src/runevidence/checks/graph.py:135-157`, `407-446`; `edit.py:412-416`). `inspect`, `report`, `db_export`, the
workspace reader, `add` and `rehash` are unchanged, `--refresh-locators` stays 0.5-only, and `init --force` changes
only as section 7.1 says.

The merge's gate is structural: `validate_manifest` must accept the merged document. It does not claim every kept
value still matches the folder; `validate` is that authority, and the report says when it kept a stale result or
digest.

## 6. Adapter and CLI

### 6.1 Capability

`Adapter` gains one class attribute, following the delivered optional-protocol precedent
(`src/runevidence/adapters/base.py:80-93`): `supports_rescan_merge: ClassVar[bool] = False`; only the TensorBoard
adapter sets `True` (`adapter.py:189-196`). The merge is adapter-neutral, comparing two validated manifests by the
key in section 4, so no adapter method is added and the frozen `extract` signature does not change, and the flag
keeps a future adapter from being merged by accident.

### 6.2 Command surface

```text
runevidence rescan PATH [--adapter NAME] [--tags PATTERN]...
    [--include-strings] [--include-histograms] [--include-images]
    [--include-audio] [--include-tensors] [--include-tf2-media]
    [--include-tf2-histograms] [--accept-values] [--prune-stale] [--accept-digest]
    [--dry-run] [--json]
```

`PATH` is a folder containing the manifest or the manifest file, as with `rehash` and `add`; the merge root is the
manifest's folder (`manifest.py:206-214`). A real run takes the folder writer lock before load and holds it through
save; a dry run takes none. There is no `--name`, `--id`, `--force`, `--all` or `--volatile`.
`--adapter` defaults to inference: if every structured locator is a `tensorboard*` kind and at least one exists,
use `tensorboard`; otherwise refuse and require the flag. `--accept-values`, `--prune-stale` and `--accept-digest`
are independent and all are allowed with `--dry-run`, where they change the report only; `--accept-digest` accepts
the refusal in 2.2.

### 6.3 Output and exit codes

Text output is grouped and stable:

```text
Rescanned /lab/runs with tensorboard (schema 0.5)
  12 added, 340 unchanged, 1 changed, 0 digest conflicts, 2 stale, 0 refused cited
  artifact logs/events.out.tfevents.2: sha256 1a2b -> 3c4d, 4096 -> 8192 bytes
  + tb-res-0a1b2c3d loss @ 5 (logs/events.out.tfevents.2)
  ! tb-res-4d5e6f70 val_loss @ 3: recorded 0.5, observed 0.42
  ~ tb-res-77889900 acc @ 1: no longer observed (cited by claim-baseline)
  = 3 authored results preserved outside the tensorboard locator space
Re-read these claims; they rest on what changed: claim-baseline
Wrote /lab/runs/runevidence.json
Next: runevidence validate /lab/runs
```

`--json` prints one document and no prose. Each class carries an array of items by id; `unchanged` is ids only,
`not_found` lists kept runs and artifacts the folder no longer has, `changed_digest_conflict` names the artifact,
the results it could not compare and whether `--accept-digest` accepted it, and `refused_cited` is a subset of
`stale` that blocks the write only when `--prune-stale` is given:

```json
{"format": "runevidence-rescan-v1", "version": "0.1", "ok": true, "exit_code": 0,
 "manifest": "runevidence.json", "adapter": "tensorboard", "schema_version": "0.5",
 "dry_run": false, "wrote": true, "backup": "runevidence.json.bak.3",
 "counts": {"added": 12, "unchanged": 340, "changed_conflict": 1, "changed_digest_conflict": 1,
            "stale": 2, "refused_cited": 0, "authored_preserved": 3, "bytes_updated": 1,
            "not_found": 0},
 "added": [{"kind": "result", "id": "tb-res-0a1b2c3d", "name": "loss @ 5"}],
 "changed_conflict": [{"id": "tb-res-4d5e6f70", "recorded": 0.5, "observed": 0.42}],
 "changed_digest_conflict": [{"artifact": "tb-art-1a2b", "outside": ["tb-res-9f8e"], "accepted": true}],
 "stale": [{"id": "tb-res-77889900", "cited_by": ["claim-baseline"]}],
 "unchanged": ["tb-res-11111111"], "refused_cited": [], "authored_preserved": [],
 "not_found": [], "claims_at_risk": ["claim-baseline"], "notes": []}
```

Exit codes reuse the delivered constants (`src/runevidence/checks/__init__.py:46-48`): `0` when the merge wrote,
when a dry run validated, or when nothing needed writing; `2` for a refusal, a value or digest conflict, or an
I/O or validation error, including a dry run that describes a refused merge. A real run with stale results but no
conflict exits `0`, because keeping a stale result is the designed outcome. A refusal prints one fixed sentence
(7.2) and nothing else; `--json` carries the same code and sentence with the arrays computed so far.

## 7. Migration, refusals and fixed texts

### 7.1 No migration, and the `init --force` replacement policy

`rescan` never migrates; `runevidence migrate` remains the only route that changes the declared version.
`init --force` keeps its replace meaning, but replacement becomes explicit:

1. No existing file: unchanged.
2. Existing manifest declares 0.2 to 0.11: unchanged refusal (`cli.py:1313-1340`); `rescan` is the route for new
   observations there.
3. Existing manifest parses, is supported, and holds no records (empty runs, artifacts, results, evidence and
   relationships, project with only `id` and `name`): `--force` proceeds as today.
4. Otherwise `--force` requires `--accept-loss`; without it the command prints the full loss report and refuses.
   "Otherwise" covers any record, any authored project field, and any file that does not parse, including one
   declaring an unknown version such as 0.12 and one with a JSON syntax error. Those are the current silent holes:
   `_declared_manifest_version` returns a version without validating (`cli.py:1295-1305`), and `_backup_existing`
   returns before any loss report when the old file cannot load (`cli.py:2795-2798`).
5. With `--accept-loss`, backup, write and report happen; `--json` emits the report. `--accept-loss` without
   `--force` is a usage error.

The loss report is corrected before it becomes the gate: it must count a removed artifact by path (`cli.py:2899`,
`2908-2910`), compare the authored `dataset_id` as well as `run_id`, `kind` and `metadata` (`authoring.py:121`),
and report a byte count and digest for an unparseable file.

### 7.2 Fixed texts

Line breaks inside an entry are layout only. Except for the two I/O entries, which keep their delivered two-line
form, each entry is one fixed sentence; the table key is the `--json` report code.

```text
RESCAN_NOT_MERGEABLE: ERROR: the adapter has no result-merge capability; nothing was written
RESCAN_SCHEMA_MISMATCH: ERROR: the manifest and adapter schemas for these flags differ; nothing was written
RESCAN_KIND_FLAG: ERROR: a structured locator kind is not enabled by the given flags; nothing was written
RESCAN_ALREADY_CAPPED: ERROR: the manifest already exceeds the result or tag limit; nothing was written
RESCAN_CAP: ERROR: the merged manifest would exceed the result or tag limit; nothing was written
RESCAN_SIZE: ERROR: the merged manifest would exceed the manifest size limit; nothing was written
RESCAN_DUPLICATE_KEY: ERROR: two results record the same observation; nothing was written
RESCAN_DUPLICATE_PATH: ERROR: two artifacts record the same path; nothing was written
RESCAN_ID_COLLISION: ERROR: a newly observed entry would reuse an existing id; nothing was written
RESCAN_CONFLICT: ERROR: a recorded value no longer matches the folder; nothing was written
RESCAN_CITED_PRUNE: ERROR: a result that is no longer observed is cited; nothing was written
RESCAN_ADAPTER_UNKNOWN: ERROR: the adapter is not installed; nothing was written
RESCAN_CHANGED_DIGEST: ERROR: an artifact changed and one of its results was not compared; nothing was written
RESCAN_BACKUP_FAILED: ERROR: could not back up the existing manifest: DETAIL
Nothing was written; PATH is unchanged.
RESCAN_WRITE_FAILED: ERROR: could not write PATH: DETAIL
PATH was not replaced. Its previous contents are also saved in BACKUP.
```

The fixed entries interpolate nothing: no manifest id, path, count, schema, flag or adapter name, and no second
paragraph follows. That follows the delivered adapter refusals
(`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:140-179`, each one sentence ending
`; nothing was written`), and it is what lets a test pin the whole line
(`packages/runevidence-tensorboard/tests/test_tensorboard_adapter.py:54-56`);
a message that echoed a manifest or request value could not be pinned and could replay untrusted text. Guidance
(`migrate` first, add the missing kind flag, remove a cited reference, `--accept-values`, `--accept-digest`,
`--prune-stale`) lives only in the user guide and the successful report's `Next:` line (`cli.py:1976`). Ids and
values appear only in `--json` arrays, never in a refusal sentence.

The two I/O codes keep the delivered `init --force` texts and their detail policy verbatim: backup failure prints
the OS detail, then `Nothing was written; PATH is unchanged.` (`cli.py:1516-1517`); write failure prints the OS
detail, then `PATH was not replaced. Its previous contents are also saved in BACKUP.` (`cli.py:1522-1524`). They are
the documented exception: the texts interpolate the manifest path passed and the backup chosen, and the write text
cannot claim nothing was written once the backup exists. Lock (`cli.py:154-165`), stale-bytes (`manifest.py:567`) and
load (`cli.py:118-150`) texts are kept; an empty folder reports the adapter's own text (`adapter.py:229-234`).

### 7.3 Caps

| Bound | Limit and source |
| --- | --- |
| artifacts, folders, depth | 1,000,000 files, 10,000 folders, 64 deep (`checks/files.py:30-32`) |
| results and entries after merge | 10,000 each (`checks/__init__.py:60`), also the adapter's extract budget (`adapter.py:126`) |
| tag bytes after merge | 16 MiB (`checks/__init__.py:61`) |
| per-file reads | 128 MiB event file (`checks/files.py:282`), 50 MiB other structured reads (`locator_profiles.py:15`) |
| extraction text and histogram bytes | 16 MiB each (`adapter.py:128-130`) |
| evidence and relationship scans | one pass over the loaded manifest, bounded by the manifest cap |
| manifest text | 64 MiB, staged in memory before any write |
| when each is checked | before the backup and before any write; exceeding one refuses with the text above |

## 8. Per-module admission checklist

| Module | Change | Reason |
| --- | --- | --- |
| `src/runevidence/rescan.py` (new) | pure plan/apply: classify, compare, build document and report | one testable core, no I/O |
| `src/runevidence/cli.py` | `cmd_rescan` and parser, `rescan` appended last in the subparser block; reuse `_writer_lock`, `_load_or_report`, `_edit_error`; factor backup generation out of `_backup_existing`; `init` gains `--accept-loss`/`--json` | no duplicate lock, backup or error paths |
| `src/runevidence/adapters/base.py` | `supports_rescan_merge = False` | explicit capability |
| TensorBoard adapter | `supports_rescan_merge = True`; expose `schema_for_flags(...)` shared with `extract` | first merge-capable adapter; one version rule, not two |
| `src/runevidence/authoring.py` | public `cited_by(raw, target)` over `_citations` | same citation rule as `result remove` (`authoring.py:310-322`) |
| `checks/*`, `manifest.py` | no change; reuse `_tensorboard_cap`, `check_graph`, `load_raw`, `save_raw` | no new code or finding |
| `tests/test_rescan*.py` (new), `tests/test_init_backups.py` | section 9; `--accept-loss` cases | behavior, refusal and replacement coverage |

`ROUTES` pins registration order: `rescan` appends last and the tuple and its count move together, 39 today (adapter-tags) to 40. Pins:
`tests/test_experimental_cli_parser_contract.py` (`ROUTES`, the count, both route projections, the recomputed CLI LF/CRLF pair with the previous pair added to
`HISTORICAL_26_ROUTE_CLI_HASH` for both disjointness checks and the `source()` union, `READER_HASH` and its historical tuple plus the staged-reader route set),
`tests/test_experimental_versioned_manifest.py`'s route set, `tests/test_cli_adapter_tags.py`'s `ROUTES[-1]` and count pin, `tests/test_cli_writer_admission.py`'s count and
classification. A real `rescan` is a writer: it takes the existing lock and joins `WRITERS` with `writer_argv`/`writer_exp`; `--dry-run` takes none and stays with
`test_read_only_and_out_of_scope_writers_do_not_take_the_lock`. `init --accept-loss` and `init --json` change the CLI bytes and the flag surface (`init` has no `--json`
today, so it is added): recompute `CLI_HASH` and name `--accept-loss` in the README. Docs: a README route row and flag reference, `docs/tensorboard-guide.md` (resumed runs,
init acknowledgement), the `docs/adapters.md` capability bullet, and `tests/test_docs_contract.py::test_readme_names_every_public_cli_route` plus
`::test_every_public_route_flag_is_named_in_the_reference`.

## 9. Verification plan

1. Resumed run writes a second event file in the same folder: one run, new artifact, added results, exit 0,
   `validate` passes.
2. Same file grows: digest updated, added results, exit 0.
3. Same `(tag, step)` appended inside one file: occurrence 1 added, occurrence 0 unchanged, exit 0.
4. Inserted event before an occurrence: `changed_conflict`, exit 2, file bytes identical, no backup.
5. Same case with `--accept-values`: new value written, digest updated, `validate` passes.
6. Tag removed: `stale` listed and kept, digest updated, exit 0, and `validate` reports the stale locator.
7. Cited removal: `stale` and `refused_cited` listed; exit 0 without the flag; `--prune-stale` exits 2 with no
   write. Uncited removal with the flag: entry gone, exit 0.
8. Rename in place, then move to another folder: old `stale`, new added, hint printed, nothing removed, exit 0.
9. Two files in one folder sharing a tag and step: both results present, the bare name preserved, the new name
   qualified.
10. Schema mismatch: refusal, exit 2, discovery never called (patch `discover` to fail if reached), no backup.
    Missing kind flag: same, before discovery.
11. Narrow `--tags`: out-of-scope results preserved, `stale` empty, exit 0.
12. `--dry-run`: full report, no write, no backup, no lock taken.
13. Stale bytes: mutate the manifest between load and save, exit 2, old bytes intact. Busy and unavailable locks:
    delivered texts, exit 2.
14. Caps: patch `TENSORBOARD_MAX_ENTRIES` to 2 and merge to 3; patch the 64 MiB constant below the staged text;
    both refuse with their fixed text.
15. Idempotence: a second rescan is a no-op, reports "nothing to merge", leaves the file byte-identical and no
    backup.
16. Volatile artifact: digest stays null, results not compared, exit 0. Authored name, metadata,
    `metric_definition`, project fields, evidence and relationships appear unchanged in the merged document.
17. `init --force`: a 0.1 manifest with records refuses without `--accept-loss`, writes with it and reports removed
    artifacts and `dataset_id`; an empty 0.1 proceeds; an unparseable file refuses without the flag and reports
    bytes and digest with it.
18. Digest conflict: change an artifact's bytes that a string-pointer result or a tag-filtered result names; nothing
    is written, the fixed `RESCAN_CHANGED_DIGEST` line prints, exit 2, and `validate` reports `hash-mismatch`. With
    `--accept-digest`: digest updated, merge written, exit 0, the uncompared result named.
19. Backup order: a refusal, a dry run and a failed `validate_manifest` create no backup; a failed write leaves the
    manifest unchanged, and retrying from the same bytes reuses that identical backup, not `.bak.2`.
20. Pins and docs: 40 routes with `rescan` last and the order intact, the recomputed LF/CRLF pair and `READER_HASH` passing every disjointness
    check, the writer and read-only admission classification holding, and the docs contract green with `rescan`, `init --accept-loss` and `init --json` named.

## 10. Decisions requested

1. **`init --force` gate.** Recommended: `--accept-loss` when the old file holds any record, any authored project
   field, or does not parse; `--force` alone for an empty supported manifest; correct the loss report; add `--json`.
   Alternative: JSON only, which leaves replacement one mistyped command away.
2. **Renamed or moved files.** Recommended: no adoption in v1; a digest match between an added and an unrediscovered
   artifact is a printed hint only. Alternative: `--adopt-moved`, with its own identity and citation rules.
3. **Value equality.** Recommended: exact equality of the decoded JSON value, same kind and value, no tolerance,
   with the NaN rule in 2.3; not `compare_tensorboard`'s read-time tolerances (`locator_profiles.py:343-383`).
4. **Exit code for kept stale results.** Recommended: `0`, with `validate` as the checker. Alternative: `1`, which
   makes a designed outcome look like a failed merge and collides with findings.
5. **Manifest size cap.** Recommended: 64 MiB of staged UTF-8 text, the only new constant here; no delivered
   manifest cap exists, and the result and tag caps bound entries, not bytes.
6. **Adapter inference.** Recommended: infer `tensorboard` only when every structured locator is a `tensorboard*`
   kind; refuse otherwise. Alternative: require `--adapter` always, simpler but verbose.
7. **Pinned init texts.** Recommended: leave the refusal strings alone, since `test_init_backups.py:443-446` and
   `test_migrate_0_5.py:36-40` pin them; mention `rescan` in the guide. Alternative: append a pointer and update them.
8. **Targeted value acceptance.** Recommended: `--accept-values` is global for v1 and the report names every
   replaced id. Alternative: `--accept-value ID`, safer but a second surface.

## 11. Non-goals

- No new schema version, locator kind, value kind or finding code.
- No migration, and no repair of an invalid manifest.
- No adoption of renamed or moved files, and no rewrite of artifact paths.
- No removal of a run or artifact, even when nothing refers to it any more.
- No merge for adapters without the capability flag.
- No new reader, second parse or extra verification, and no change to `init` without `--force`, `rehash`, `add` or
  a checker.
- No workspace-wide merge; each member manifest is rescanned alone.
- No `--volatile`, `--all`, `--name` or `--id` on `rescan`.
