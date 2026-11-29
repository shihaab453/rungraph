# Rescan and merge: accepting new observations without losing authored evidence

Status: DESIGN PROPOSAL. Nothing is implemented.

## 0. Changes in this version

v6 tightens eight points: artifacts suppressed by an own-file or volatile-parent filter become `authored_preserved`
rather than `not_found`; every `lstat` outcome for a recorded directory is defined, including symlink and junction;
case-insensitive equality never matches a path or carries a digest; `RESCAN_EXPENSIVE_TAGS` is removed because the
adapter ranks a profile failure above an exhausted budget; a csv-cell result on a missing artifact is `orphaned`;
the init fallout list adds the forced-init test that ignores its exit code; the JSON digest example lists only
reasons that coexist on one artifact; and the parser-contract projections are described as order-preserving.
`init --json` stays dropped; `init --force` gains only `--accept-loss`; no schema, locator kind or value changes.

Every code anchor below is verified against `main` at `9ca95e6`. `tb/adapter.py` means
`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py`.

## 1. Problem and scope

A resumed TensorBoard run adds observations to a folder that already has an authored manifest, and no delivered
command can absorb them:

- `init --force` regenerates from adapter output (`src/runevidence/cli.py:1464-1489`), backs the old file up
  (`cli.py:2775-2813`) and reports the loss afterwards (`cli.py:2895-2927`), once results, claims and attributes
  are gone.
- `rehash` re-records bytes only; it refuses an artifact read through a structured locator (`edit.py:250-261`), and
  `--refresh-locators` is 0.5-only and refuses a changed value (`edit.py:462-463`, `545-555`).
- `add` tracks new files without reading them and refuses a tracked file (`edit.py:657-753`).

The route that adds observations destroys authored work; the route that preserves it cannot add observations. In
scope: one bounded merge command, TensorBoard first, existing schema versions, no implicit migration, all-or-nothing
writes. Out of scope: renamed files, invalid manifests, version migration, workspace documents, other adapters.

## 2. Merge model and value matrix

### 2.1 Three surface classes

- **Observed**: re-derived from bytes: an artifact's `sha256` and `size_bytes`, and, for a new entry, every field
  the adapter emits.
- **Established**: fixed at creation: artifact `path`, result `id`, and the references implied by them.
- **Authored**: written by a person through `result`, `run`, `artifact`, `evidence` or `relationship`
  (`src/runevidence/authoring.py:101-152`, `262-371`), or supplied at creation then editable.

The merge writes only observed fields, adds entries only for observations with no key, and preserves every
established and authored field verbatim.

### 2.2 The default write set

A real run writes exactly this:

1. Append runs, artifacts and results the extraction produces and the manifest does not already key.
2. Replace `sha256` and `size_bytes` on a rediscovered, non-volatile, same-type **file** artifact when the observed
   digest or size differs, but only when every result whose `artifact_id` names it was actually examined: its
   artifact is a parsed event file, its locator kind is enabled and its tag is selected. A matched, differing or
   stale result was examined; an `out_of_scope`, `authored_preserved`, `volatile` or `orphaned` result was not. If
   one was not examined and the digest or size differs, the plan refuses with `changed_digest_conflict`: nothing
   written, exit 2, and `--accept-digest` accepts the unverified bytes. An artifact with no results may have its
   digest updated. A directory artifact is never a digest target, and neither is a suppressed artifact (2.4 (d)).
   Otherwise `rehash` will not refresh such bytes without re-verifying each value
   (`edit.py:250-261`, `545-555`), and `validate` reports `hash-mismatch` (`checks/files.py:1298-1330`).
3. Change nothing else, and keep the existing entries and their field order.

`--accept-values` adds a fourth write: replace `value` on an examined result whose key matched and whose recorded
value differs. `--prune-stale` adds a fifth: remove an uncited stale result. `--accept-digest` resolves a
`changed_digest_conflict` by writing the observed `sha256` and `size_bytes`.

The document is built at the JSON level: `load_raw` re-parses the snapshot (`manifest.py:539-542`), new entries are
appended in writer shape (`artifact_to_dict`, `manifest.py:468-492`; `models.py:487-518`), and `validate_manifest`
re-validates it. Then: cap checks, backup, one `save_raw` that stages the text, re-checks the snapshot and replaces
the file (`manifest.py:544-583`). A refused plan and a dry run create no backup; the backup is written only after the
document validates and immediately before the atomic write, using the generation rule of `_backup_existing`
(`cli.py:2775-2847`): `.bak`, `.bak.2`, and so on, and a newest generation holding the current bytes as a regular
non-alias file is reused, not duplicated.

### 2.3 Value matrix

| Surface | Class | Winner | Reported as |
| --- | --- | --- | --- |
| `project.id/name`, `run.id`, `artifact.id`, `result.id` | established | manifest | never merged |
| `project.description/tags/metadata` | authored | manifest | preserved |
| `run.name/started_at/params/metadata/conditions` | authored | manifest | preserved |
| `artifact.path` | established | manifest | match key, never rewritten; the loaded manifest path is reserved |
| `artifact.sha256`, `size_bytes` | observed | folder, for a file artifact, when every result was examined and the type is unchanged | `bytes_updated`, else `changed_digest_conflict`; directories and suppressed artifacts are never digest targets |
| `artifact.volatile` | authored | manifest | preserved; suppresses reads |
| `artifact.kind/dataset_id/metadata/run_id` | authored | manifest | preserved |
| `result.name` | authored | manifest | preserved; not identity |
| `result.locator/artifact_id/run_id` | established | manifest | part of the key |
| `result.value` | authored and observed | conflict | `changed_conflict` unless `--accept-values` |
| `evidence`, `relationships`, `conditions` | authored | manifest | preserved verbatim |

A matched result keeps its recorded `name` (`result edit` may replace an adapter name, and a sibling file renames
bare results without changing ids; `tb/tests/test_tensorboard_adapter.py:1207-1224`). A matched artifact keeps its
manifest `id`: `add` derives a slug id (`edit.py:730`) while the adapter hashes the path (`tb/adapter.py:760-761`).

Equality at a matched key uses the exact decoded JSON kind and value: same kind, same value, no tolerance, so JSON
`5` (int) and `5.0` (float) differ. The only rule borrowed from `values_match` is its NaN branch, where NaN equals
NaN (`checks/results.py:138-144`); its `isclose` tolerance is never used. Only `results[*].value` may hold the
legacy token (`manifest.py:254-283`), every other position rejects it, and TensorBoard bytes can carry a NaN scalar.

### 2.4 One decision tree, twelve classes

No `stale` field and no schema change. Classes are computed and reported, never stored. This tree is the only
precedence: every artifact and result gets exactly one class, and no later rule reclassifies an earlier match.

A result is **examined** only when all three hold: its artifact is an event file the adapter parsed
(`_tensorboard_path_matches` is true and the path is in the extraction event set), its locator kind is enabled by
the flags, and its tag is selected by `--tags`. Every other result is unexamined.

Artifact class, first match wins, over the union of recorded artifacts and discovered files:

(a) recorded volatile and rediscovered, then filtered before extract: `volatile`.
(b) a discovered file at a recorded directory artifact's path: `changed_type_conflict`.
(c) a recorded directory artifact, checked with `lstat`: a directory is `unchanged`, reported as directory present
    with digest not re-verified and never as no longer in the folder; a regular file, symlink, junction or any other
    non-directory is `changed_type_conflict`, with no type claim about what the target is; absent is `not_found`.
(d) suppressed before extract by an own-file filter (the recorded artifact's path is the loaded manifest path or a
    recorded backup generation of it) or by a volatile-parent prefix filter: `authored_preserved` (reason `own-file`
    or `volatile-parent`), never `not_found` and never a digest target.
(e) no discovery match: `not_found`.
(f) rediscovered with a different digest or size while at least one result on it was not examined:
    `changed_digest_conflict`.
(g) a discovered path with no recorded artifact: `added`.
(h) otherwise: `unchanged`, counted in `bytes_updated` when a digest or size is written.

Result class, first match wins, after the artifact class:

(a) artifact `volatile`: `volatile`.
(b) artifact `not_found`: `orphaned`.
(c) artifact `changed_type_conflict`, or artifact `authored_preserved` for `own-file` or `volatile-parent`:
    `authored_preserved` (reason `type-conflict`, `own-file` or `volatile-parent`), never pruned.
(d) locator null, locator a string, a foreign locator kind, or an `artifact_id` the manifest does not hold:
    `authored_preserved`.
(e) the artifact is not an event file the adapter parsed (`_tensorboard_path_matches` false, or absent from the
    extraction event set): `authored_preserved` (reason `not-event-file`), never stale, never pruned.
(f) kind not enabled or tag not selected: `out_of_scope`.
(g) key matched and the value is equal: `unchanged`.
(h) key matched and the value differs: `changed_conflict`.
(i) key absent and examined: `stale`. `refused_cited` is its cited subset; with `--prune-stale` it becomes
    `pruned` unless cited.

A produced observation with no recorded result key is `added`. Across artifacts and results the twelve primary
names are `added`, `unchanged`, `changed_digest_conflict`, `changed_type_conflict`, `changed_conflict`, `volatile`,
`not_found`, `orphaned`, `out_of_scope`, `authored_preserved`, `stale` and `pruned`. `refused_cited` is a subset of
`stale`, not a thirteenth class. A refused plan stops at its first code (7.2); only the error document is printed.

## 3. Reader and re-extract profile

`rescan` uses the delivered reading surface (`cli.py:1464`, `cli.py:1482-1488`):

```text
adapter.discover(root)  then  adapter.extract(root, discovery, project_id=..., project_name=...,
    tag_filter=..., include_*=...)
```

The include flags are the init flags with the same names and capability checks (`cli.py:1347-1462`,
`cli.py:3258-3340`). The manifest's project id and name are passed so the project identity is unchanged and the
collision set matches (`tb/adapter.py:282`, `439`); extraction ids do not depend on them: run, artifact and result
ids derive from relative paths and hashes (`tb/adapter.py:756-788`). The extracted project is otherwise discarded.

Preflight, before discovery or extraction:

1. **Manifest**: a missing path is `RESCAN_MISSING_MANIFEST`; `stat` it and refuse `RESCAN_SIZE` above 64 MiB before
   load; a file that does not load is `RESCAN_LOAD_FAILED`.
2. **Adapter**: resolve it from `--adapter` or, absent, infer it from the manifest's locator kinds
   (`RESCAN_ADAPTER_UNKNOWN`, `RESCAN_ADAPTER_INFERENCE`); require merge-capable (`RESCAN_NOT_MERGEABLE`).
3. **Schema**: require schema 0.5 or later and equality between `schema_for_flags(**flags)` (`tb/adapter.py:237-263`)
   and `manifest.schema_version`. Below 0.5, migrate or regenerate with `init` and reconcile.
4. **Existing caps**: refuse if the manifest already exceeds a cap in 7.3.

Reading inherits every delivered bound (7.3). Discovery is the delivered `adapter.discover`: it sorts each directory
into a materialized list, so memory is O(files), and extraction reads event files through the delivered protected
snapshot. Rescan claims nothing stronger and inherits the moment-mixing bound: a non-event file's digest and size
come from separate stats, so a mid-scan change can mix moments.

**Own files before extract.** Remove from `discovery.files` the resolved loaded manifest path yielded by the writer
lock and every recorded backup generation of it (`<name>.bak`, `<name>.bak.N`), whatever the file is called. The
delivered `discover` excludes only the default `runevidence.json` names (`models.py:103-115`), so a manifest loaded
from another name would otherwise be read as content. This filter runs before the volatile filter. A recorded
artifact at the loaded path or at a recorded backup generation is `authored_preserved` (reason `own-file`) and is
never `not_found` or a digest target (2.4 (d)); an extracted event artifact whose path equals the loaded path refuses
`RESCAN_DUPLICATE_PATH`.

**Volatile before extract.** Remove every discovered file whose normalized key equals a recorded volatile file
artifact, or that lies under a recorded volatile directory artifact's path prefix, from `discovery.files` before
`extract`, classifying that artifact and its results `volatile`. Filter the discovery, not the extraction's output,
so no reader touches those bytes; a volatile directory's prefix means files inside it are never read, never
digested and never reported `not_found` when the directory is absent. A recorded nonvolatile artifact whose path lies
under that prefix is `authored_preserved` (reason `volatile-parent`), not `not_found` (2.4 (d)). If no file remains,
do not call `extract` (it refuses an empty list, `tb/adapter.py:230-234`): skip extraction, report a preserved no-op
merge, and write nothing. A filtered volatile artifact is never `not_found`.

### 3.1 Tag filter scoping

`--tags` selects what the extraction produces, so it must not mean "everything else was removed". A result whose tag
the filter does not select is `out_of_scope`, preserved and counted, not `stale`. Likewise a result whose kind flag is
off is `out_of_scope`. A 0.8 image manifest rescanned with `--include-images` alone keeps its schema and reports its
audio results as `out_of_scope`, not stale.

## 4. Identity and ordering

### 4.1 The path key

Artifacts match only on a normalized raw key from the on-disk or recorded path: absolute, a leading `./` stripped,
and backslashes folded to `/` on Windows alone; on POSIX a backslash is an ordinary name byte and is never folded.
Case is never folded into the key. `_rescan_key(path)` reuses `_key(_on_disk(root, artifact))` (`edit.py:132-147`)
for the absolute step and applies separator folding from the raw spelling on Windows alone; it never runs the whole
of `_norm`, which folds backslashes on every platform.

A recorded artifact matches a discovered path, and may receive its digest, only when the raw spellings are equal
after that separator and leading `./` normalization. Case-insensitive equality (`normcase`: folding on Windows,
identity on POSIX) is used only to detect collisions and to report a case variant, never to match, so `logs/X` and
`logs/x` are two artifacts on every platform, and a digest is never attached across that difference. When only a case
variant exists on disk, the recorded artifact is `not_found`, its results are `orphaned`, and the variant is added as
a new artifact with its own id; the report names the pair as a case variant. A later rescan matches the added
spelling to itself and keeps the old spelling `not_found`.

Two recorded artifacts with one raw key refuse `RESCAN_DUPLICATE_PATH`. Two results with the same observation key
refuse `RESCAN_DUPLICATE_KEY`. The recorded `artifact.path` is never rewritten.

The observation key is `(artifact.path, locator.kind, locator.tag, locator.step, locator.occurrence,
getattr(locator, "element", 0))`. The result `id` is deliberately not part of it: `result add` accepts a caller-chosen
id (`authoring.py:82-98`), and a result id embeds the run id and the adapter's artifact id (`tb/adapter.py:764-788`),
so two manifests describing the same bytes can hold two ids and id matching would append a duplicate.

Runs match by `run.id`; a hand-added run for a discovered folder stays separate, and its name collision is a note.
A new result takes the adapter's id, but its `artifact_id` is the matched
artifact's manifest id and its `run_id` is that artifact's manifest `run_id`, not the adapter run's. A new artifact
path may add the adapter run; a matched path does not. If a matched artifact records no `run_id`, the adapter run is
added and used, because `Result.run_id` is required; that is the only case where a matched artifact adds a run. A
result is `authored_preserved` when its locator is null, is a string pointer, names a kind this adapter does not
produce, names an artifact the manifest does not hold, or sits on a non-event file. The tree in 2.4 is authoritative
and classifies by artifact first, so a result whose artifact is `not_found` is `orphaned` whatever its locator kind.
A csv-cell result on a TensorBoard rescan is therefore `authored_preserved`, not stale, only while its artifact is
present; once that artifact is missing from disk the result is `orphaned` and is never pruned. Directory artifacts
are never digest targets.

### 4.2 Worked conflict matrix

| Case | Classification | Default | Opt-in | Exit |
| --- | --- | --- | --- | --- |
| Resumed run writes a second event file in the same folder | same run, new path, all new keys | added, old results unchanged | none | 0 |
| Same event file grew (new tags or steps) | every result examined, digest differs | added + `bytes_updated` | none | 0 |
| Bytes changed under an unexamined result | digest cannot be rewritten safely | `changed_digest_conflict`, no write | `--accept-digest` | 2, then 0 |
| Value changed at an existing key | key matches, value differs | `changed_conflict`, no write | `--accept-values` | 2, then 0 |
| Event inserted or deleted before an occurrence | key names another record or vanishes | `changed_conflict` or `stale` | `--accept-values` or `--prune-stale` | 2 or 0 |
| A tag or step disappeared | key absent, result examined | `stale`, kept, reported | `--prune-stale` | 0, or 2 if cited |
| A removed result is cited | key absent, cited | `stale` + `refused_cited`, kept | none; prune refuses | 2 with `--prune-stale` |
| A kind's flag is off, or its tag is filtered out | artifact rediscovered, not compared | `out_of_scope`, kept | none | 0 |
| A recorded result sits on a non-event file | not an event result | `authored_preserved`, kept | none | 0 |
| File renamed or moved | old path not rediscovered | old artifact `not_found`, results `orphaned`, new added (new run on move) | none | 0 |
| Two results share one key, or two artifacts share one key | ambiguous identity | refuse, no write | none | 2 |
| `logs/X` is recorded and only `logs/x` is on disk | case variant, never a match | `logs/X` `not_found`, its results `orphaned`, `logs/x` added, no digest carried over | none | 0 |
| Schema differs from the flag target | profile mismatch | refuse, no discovery | `migrate` first | 2 |
| A file appears at a recorded directory path | type changed | `changed_type_conflict`, no write | none | 2 |
| A symlink, junction or other non-directory appears at a recorded directory path | `lstat` says non-directory | `changed_type_conflict`, no write, no claim about the target | none | 2 |
| A recorded directory is present | `lstat` says directory | `unchanged`, digest not re-verified | none | 0 |
| A recorded directory is absent | path absent from discovery | `not_found`, kept | none | 0 |
| A recorded artifact is the loaded manifest or a recorded backup generation | own-file filter | `authored_preserved` (own-file), never `not_found` or a digest target | none | 0 |
| A recorded artifact lies inside a recorded volatile directory | volatile-parent filter | `authored_preserved` (volatile-parent), results preserved, never `not_found` | none | 0 |

"Event inserted before an occurrence" is the positional hazard `rehash` warns about: locators are positional, so an
insertion or deletion can retarget an occurrence even when its value is unchanged (`edit.py:570-574`); the merge
cannot tell an insertion from an edit.

### 4.3 Ordering

New entries are appended deterministically: runs by id, artifacts by normalized path, results by
`(artifact path, locator.kind, tag, step, occurrence, element)`; discovery order cannot affect output, as the adapter
already guarantees (`tb/tests/test_tensorboard_adapter.py:1191-1204`), and existing entries are never reordered.

## 5. Checker and consumers

No checker change is required or proposed. `validate` keeps its meaning: stale results surface as the existing
`locator-mismatch` and `result-value-mismatch` (`checks/results.py:525-575`), a kept digest as `hash-mismatch`
(`checks/files.py:1298-1330`), and missing artifacts as missing files; no new finding code. `check_graph` is reused
as `rehash` uses it (`checks/graph.py:133-145`, `407-446`; `edit.py:412-416`). `inspect`, `report`, `db_export`, the
workspace reader, `add`, `rehash` and `--refresh-locators` are unchanged; `init --force` changes only as 7.1 says.

The merge's gate is structural: `validate_manifest` must accept the merged document, not that every kept value still
matches the folder; `validate` is that authority, and the report names a kept stale result, orphaned result or digest.

## 6. Adapter and CLI

### 6.1 Capability

`Adapter` gains two optional protocol members with defaults, beside the `ClassVar` precedent
(`src/runevidence/adapters/base.py:68-69`) and the optional summary protocol (`base.py:79-93`):
```python
supports_rescan_merge: ClassVar[bool] = False

def schema_for_flags(self, **flags) -> Optional[str]:
    return None
```

The merge gate is an AND: `supports_rescan_merge is True` **and** `schema_for_flags(**flags)` returns a non-None
version. A class with the flag but an inherited `None`, or a method returning a version with the flag false, is not
merge-capable and refuses `RESCAN_NOT_MERGEABLE`; the two failures are tested separately. The TensorBoard adapter
sets both (`tb/adapter.py:190-199`): `supports_rescan_merge = True`, and `schema_for_flags` returns the version its
flag ladder already selects (`tb/adapter.py:237-263`), which `extract` calls too so there is one version rule. The
core asks the resolved instance through `available_adapters`/`get_adapter`, never importing the adapter package.

### 6.2 Command surface

```text
runevidence rescan PATH [--adapter NAME] [--tags PATTERN]...
    [--include-strings] [--include-histograms] [--include-images]
    [--include-audio] [--include-tensors] [--include-tf2-media]
    [--include-tf2-histograms] [--accept-values] [--prune-stale] [--accept-digest]
    [--dry-run] [--json]
```

`PATH` is a folder containing the manifest or the manifest file, as with `rehash` and `add`; the merge root is the
manifest's folder (`manifest.py:205-214`). A real run takes the folder writer lock before load and holds it through
save; a dry run takes none. There is no `--name`, `--id`, `--force`, `--all` or `--volatile`. `--adapter` defaults to
inference: when at least one structured locator is a `tensorboard*` kind and the adapter is installed and
merge-capable, use `tensorboard`; foreign kinds do not block, and anything else refuses. The accept and prune flags
are allowed with `--dry-run`, where they change the report only.

### 6.3 Output and exit codes

Text output is grouped and stable:
```text
Rescanned /lab/runs with tensorboard (schema 0.5)
  1 added, 3 unchanged, 1 changed, 1 digest conflict, 0 type conflicts, 1 stale,
  1 out of scope, 1 volatile, 1 orphaned, 1 authored-preserved, 0 pruned,
  1 not found, 1 refused cited
  artifact logs/events.out.tfevents.2: sha256 1a2b -> 3c4d, 4096 -> 8192 bytes
    (digest accepted; 1 result was not compared)
  d runs/plots: directory present (digest not re-verified)
  + tb-res-0a1b2c3d loss @ 5 (logs/events.out.tfevents.2)
  ! tb-res-4d5e6f70 val_loss @ 3: recorded 0.5, observed 0.42 (accepted)
  = tb-res-33333333 val_acc @ 2: tag not selected (preserved)
  = tb-res-55555555 acc @ 1: not an event result (preserved)
  ~ tb-res-77889900 acc @ 1: no longer observed (cited by claim-baseline)
  v tb-art-5e6f7a8b logs/events.out.tfevents.4: volatile, not read
  o tb-res-3c4d5e6f loss @ 1: artifact no longer in the folder (kept)
  ? tb-art-6f7a8b9c logs/events.out.tfevents.1: no longer in the folder (kept)
Re-read these claims; they rest on what changed: claim-baseline
Wrote /lab/runs/runevidence.json
Next: runevidence validate /lab/runs
```

`--json` prints one document and no prose. Every class carries a count and an array, and every count in `counts`
equals its array length. `bytes_updated` is every digest write, including an accepted `changed_digest_conflict`, and
has its own array. `accepted_values` is a report of replaced values, not a class, so it sits outside `counts` and
its length is not a class count. `changed_conflict` and `changed_digest_conflict` also carry `accepted`. `cited_by`
uses bare ids, with a relationship citation written `relationship:<index>` into the manifest's `relationships` array.
Non-finite numbers (`NaN`, `Infinity`, `-Infinity`) are encoded as those strings and dumped with `allow_nan=False`,
because TensorBoard bytes can carry a NaN scalar:

```json
{"format": "runevidence-rescan-v1", "version": "0.1", "ok": true, "exit_code": 0,
 "manifest": "runevidence.json", "adapter": "tensorboard", "schema_version": "0.5",
 "dry_run": false, "wrote": true, "backup": "runevidence.json.bak.3",
 "counts": {"added": 1, "unchanged": 3, "changed_conflict": 1, "changed_digest_conflict": 1,
            "changed_type_conflict": 0, "stale": 1, "out_of_scope": 1, "volatile": 1,
            "orphaned": 1, "authored_preserved": 1, "pruned": 0, "not_found": 1,
            "bytes_updated": 1},
 "added": [{"kind": "result", "id": "tb-res-0a1b2c3d", "name": "loss @ 5"}],
 "unchanged": [{"kind": "result", "id": "tb-res-11111111"}, {"kind": "result", "id": "tb-res-22222222"},
               {"kind": "artifact", "id": "tb-art-dir01", "path": "runs/plots", "directory": true, "digest_verified": false}],
 "changed_conflict": [{"id": "tb-res-4d5e6f70", "recorded": 0.5, "observed": 0.42, "accepted": true}],
 "accepted_values": [{"id": "tb-res-4d5e6f70", "recorded": 0.5, "observed": 0.42}],
 "changed_digest_conflict": [{"artifact": "tb-art-1a2b", "outside": ["tb-res-33333333"],
                              "accepted": true}],
 "changed_type_conflict": [],
 "stale": [{"id": "tb-res-77889900", "cited_by": ["claim-baseline"]}],
 "refused_cited": [{"id": "tb-res-77889900", "cited_by": ["claim-baseline"]}],
 "out_of_scope": [{"id": "tb-res-33333333", "reason": "tag-not-selected"}],
 "volatile": [{"kind": "artifact", "id": "tb-art-5e6f7a8b"}],
 "orphaned": [{"id": "tb-res-3c4d5e6f"}],
 "authored_preserved": [{"kind": "result", "id": "tb-res-55555555", "reason": "not-event-file"}],
 "pruned": [], "not_found": [{"kind": "artifact", "id": "tb-art-6f7a8b9c"}],
 "bytes_updated": [{"artifact": "tb-art-1a2b", "sha256": ["1a2b", "3c4d"], "size_bytes": [4096, 8192]}],
 "claims_at_risk": ["claim-baseline"], "notes": []}
```

The error document is the same envelope with `ok: false`, `wrote: false`, `backup` set only when a write failure left
one, `code` set to the 7.2 key or I/O code, `error` to that text without `ERROR: `, and arrays computed so far; before
load, `adapter` and `schema_version` are null and counts are zero.

Exit codes reuse the delivered constants (`src/runevidence/checks/__init__.py:46-48`): `0` when the merge wrote, when
a dry run validated, or when nothing needed writing; `2` for a refusal, an unaccepted value or digest conflict, a
type conflict, or an I/O or validation error, including a dry run that describes a refused merge. A real run with
stale or orphaned results but no conflict exits `0`, because keeping them is the designed outcome. A no-op prints the
text below; it exits 0, creates no backup and never calls `save_raw`:

```text
Rescanned /lab/runs with tensorboard (schema 0.5)
  Nothing to merge: 0 added, 340 unchanged, 0 changed
The manifest is unchanged and no backup was made
Next: runevidence validate /lab/runs
```

## 7. Migration, refusals and fixed texts

### 7.1 No migration, and the `init --force` replacement policy

`rescan` never migrates; `runevidence migrate` remains the only route that changes the declared version.
`init --force` keeps its replace meaning, but replacement becomes explicit:

1. No existing file: unchanged. A manifest declaring 0.2 to 0.11 is an unchanged refusal (`cli.py:1313-1340`). Below
   0.5, migrate it, or move it aside and regenerate with `init`; from 0.5 to 0.11, `rescan` is the route.
2. Existing manifest parses and the loss report (below) is empty: `--force` proceeds as today.
3. Otherwise `--force` requires `--accept-loss`; without it the command prints the full loss report and refuses
   before any backup.
4. A file that does not load (JSON syntax error, unknown version such as 0.12, schema error) always requires
   `--accept-loss`; without it, print its byte count and sha256 and refuse before any backup.
5. With `--accept-loss`, backup, write and report happen. `--accept-loss` without `--force` is a usage error.

The parsed model is **empty** when it holds no runs, artifacts, results, evidence or relationships, its project
description is null, and its tags and metadata are empty. An empty model always has an empty loss report. The report
is computed before the backup, and a refusal without the flag creates no backup. It counts every old result, claim and
relationship, a dropped artifact by normalized path (4.1), a dropped run by id, and edited fields. It never compares
`dataset_id`: that field requires schema 0.2 (`models.py:2245-2246`), which is refused before regeneration. The
acknowledgement is bound to the snapshot read: `init --force` replaces it through `save_raw`, whose `expected_bytes`
check narrows but does not eliminate the race between the check and `os.replace` (`manifest.py:544-568`); no atomicity
is claimed against an uncooperative writer, the same caveat as every delivered save.

Fallout in delivered tests and docs: every `init --force` over a non-empty fixture needs `--accept-loss` or an emptied
fixture, in `tests/test_init_backups.py`, `tests/test_edit.py:127` (the volatile-loss forced init),
`tests/test_dogfood_mlp_regressions.py:144/154/164`, `tests/test_dogfood_regressions.py:90`, and
`tests/test_cli_writer_admission.py`'s `make_exp` fixtures at its `init --force` calls. `tests/test_edit.py:104`
forces init over the generic example's authored results and ignores the exit code, so it would pass without
exercising the rewrite; it must assert the new refusal and then the acknowledged write. In `tests/test_cli.py`, line
189 has an empty loss report and passes; line 206 fails at extraction. `WRITERS`, `writer_argv` and `writer_exp` in
`tests/test_cli_writer_admission.py` gain `rescan` and need a 0.5 TensorBoard fixture that forces a write; the
unparseable-file test and the exact-text loss assertions change with the flag. The parser contract's two hardcoded
historical route projections need `rescan` added: exclusion projections that preserve `ROUTES` order and compare
against ordered lists (`tests/test_experimental_cli_parser_contract.py:292`, `294`), never sorted. The README
"Backups from `init --force`" prose and a new section in `docs/adapters.md` must name `--accept-loss`, which no
existing page covers. On the delivered parser, `--a` is ambiguous between `--adapter` and `--accept-loss`; `--ac`
and `--ad` resolve uniquely, so scripts should use those or the full names.

### 7.2 Fixed texts, streams and precedence

Every rescan-specific refusal is one fixed, value-free line ending `; nothing was written`
(`packages/runevidence-tensorboard/tests/test_tensorboard_adapter.py:589`). All rescan text goes to stdout; stderr
stays empty, and `--json` prints only the document. The include-capability refusal maps here too, so no adapter name,
path or adapter text is echoed.
```text
RESCAN_MISSING_MANIFEST: ERROR: no manifest was found to rescan; nothing was written
RESCAN_SIZE: ERROR: the manifest exceeds the size limit; nothing was written
RESCAN_LOAD_FAILED: ERROR: the manifest could not be loaded; nothing was written
RESCAN_ADAPTER_UNKNOWN: ERROR: the adapter is not installed; nothing was written
RESCAN_ADAPTER_INFERENCE: ERROR: cannot infer a merge-capable adapter for this manifest; nothing was written
RESCAN_NOT_MERGEABLE: ERROR: the adapter has no result-merge capability; nothing was written
RESCAN_SCHEMA_MISMATCH: ERROR: the manifest and adapter schemas for these flags differ; nothing was written
RESCAN_INVALID_TAGS: ERROR: invalid --tags pattern; nothing was written
RESCAN_ALREADY_CAPPED: ERROR: the manifest already exceeds the result or tag limit; nothing was written
RESCAN_SCAN_LIMIT: ERROR: the folder exceeds the scan limit; nothing was written
RESCAN_EXTRACT_FAILED: ERROR: the adapter could not produce the requested results; nothing was written
RESCAN_DUPLICATE_KEY: ERROR: two results record the same observation; nothing was written
RESCAN_DUPLICATE_PATH: ERROR: two artifacts record the same path; nothing was written
RESCAN_ID_COLLISION: ERROR: a newly observed entry would reuse an existing id; nothing was written
RESCAN_CHANGED_DIGEST: ERROR: an artifact changed and one of its results was not compared; nothing was written
RESCAN_TYPE_CONFLICT: ERROR: a recorded artifact changed type on disk; nothing was written
RESCAN_CONFLICT: ERROR: a recorded value no longer matches the folder; nothing was written
RESCAN_CITED_PRUNE: ERROR: a result that is no longer observed is cited; nothing was written
RESCAN_CAP: ERROR: the merged manifest would exceed the result or tag limit; nothing was written
RESCAN_STAGED_SIZE: ERROR: the merged manifest text would exceed the size limit; nothing was written
RESCAN_MERGED_INVALID: ERROR: the merged manifest is not valid; nothing was written
RESCAN_BACKUP_FAILED: ERROR: could not back up the existing manifest; nothing was written
```

`AdapterError` maps to `RESCAN_SCAN_LIMIT` when it wraps `ScanLimitError` (`checks/files.py:35`) and to
`RESCAN_EXTRACT_FAILED` otherwise. `InvalidTagPattern` maps to `RESCAN_INVALID_TAGS`: the pattern is compiled before
discovery, so a bad pattern never reaches extraction. `TagPatternTooExpensive` has no refusal of its own, because the
adapter ranks a profile failure above an exhausted matching budget (`tb/adapter.py:182-187`: `_PROFILE = 1`,
`_EXPENSIVE = 3`, `_BUDGET = 4`); a budget that surfaces alone reaches the command as an `AdapterError` and maps to
`RESCAN_EXTRACT_FAILED` with its value-free text. A failed include-capability check maps to `RESCAN_EXTRACT_FAILED`,
and a `ValidationError` from the merged document to `RESCAN_MERGED_INVALID`. No source text is echoed. One code wins;
the first condition in this order is the only line printed:

1. admission: `BUSY` or `LOCK_UNAVAILABLE`, before load;
2. `MISSING_MANIFEST`;
3. pre-load `SIZE`, by `stat`;
4. `LOAD_FAILED`;
5. adapter: `ADAPTER_UNKNOWN`, `ADAPTER_INFERENCE`, `NOT_MERGEABLE`;
6. `SCHEMA_MISMATCH`;
7. `INVALID_TAGS`;
8. `ALREADY_CAPPED`;
9. discovery or extraction, including an include-capability refusal: `SCAN_LIMIT`, `EXTRACT_FAILED`;
10. identity: `DUPLICATE_KEY`, `DUPLICATE_PATH`, `ID_COLLISION`;
11. `CHANGED_DIGEST`;
12. `TYPE_CONFLICT`;
13. `CONFLICT` (value);
14. `CITED_PRUNE`;
15. post-prune `CAP`;
16. `STAGED_SIZE`;
17. `MERGED_INVALID`;
18. execution: stale bytes, `BACKUP_FAILED`, `WRITE_FAILED`.

`ALREADY_CAPPED` needs only the loaded manifest, so it precedes discovery. The post-prune `CAP` follows identity and
`CITED_PRUNE` because the merged count depends on which results are pruned; checking it earlier would report a cap
the prune removes. Reused delivered sentences keep their exact bytes and stream: `BUSY_TEXT` and
`LOCK_UNAVAILABLE_TEXT` (`cli.py:154-165`); the stale-bytes sentence `Manifest changed since it was loaded. Review
the current manifest and retry.` (`manifest.py:567`) followed by `Nothing was written.` as `_edit_error` prints it.
The one exception to the one-line rule is `RESCAN_WRITE_FAILED`, which runs after the backup exists and names both
paths in the delivered two-line form (`cli.py:1522-1524`); `RESCAN_BACKUP_FAILED` is a refusal and stays one line.
Guidance lives only in the user guide and the report's `Next:` line (`cli.py:1976`); ids and values appear only in
`--json` arrays.

### 7.3 Caps

| Bound | Limit and source |
| --- | --- |
| manifest file, pre-load | 64 MiB by `stat` before load |
| staged text | 64 MiB of staged UTF-8 text before any write |
| artifacts, folders, depth | 1,000,000 files, 10,000 folders, 64 deep (`checks/files.py:30-32`) |
| merged result total | 10,000, including locator-less results; eligible TensorBoard entries 10,000 (`checks/__init__.py:60`) and the adapter's extract budget (`tb/adapter.py:126`) |
| tag bytes after merge | 16 MiB (`checks/__init__.py:61`) |
| per-file reads | 128 MiB event file (`checks/files.py:282`), 50 MiB other structured reads (`locator_profiles.py:15`) |
| extraction text and histogram-JSON bytes | 16 MiB each (`tb/adapter.py:128`, `130`); string bytes share the text budget |
| when each is checked | before the backup and before any write; exceeding one refuses with the text above |

The citation index in 8 is a complexity bound, not a cap: it bounds work, not accepted content, and never refuses.

## 8. Per-module admission checklist

| Module | Change | Reason |
| --- | --- | --- |
| `src/runevidence/rescan.py` (new) | `_rescan_key`, the decision tree, classify/compare, plan build, report and JSON | one testable core, no I/O |
| `src/runevidence/cli.py` | `cmd_rescan` and parser, `rescan` appended last in the subparser block; reuse `_writer_lock`, `_edit_error`, `save_raw` and the backup generation factored out of `_backup_existing`; filter the loaded manifest path and its backup generations from discovery; load through rescan's own one-line refusals, not `_load_or_report`, whose multi-line finding report does not match 7.2; `init` gains `--accept-loss` only | no duplicate lock, backup or write path; value-free load refusal |
| `src/runevidence/adapters/base.py` | `supports_rescan_merge = False`; `schema_for_flags` returning `None` | explicit, defaulted capability |
| TensorBoard adapter | both members; one `schema_for_flags` shared with `extract` | first merge-capable adapter; one version rule, not two |
| `src/runevidence/authoring.py` | `build_citation_index(raw)`: one pass over results, evidence and relationships, returning `{target: [bare id or relationship:<index>]}`; `cited_by(index, target)` reads that index | one pass per merge, not one scan per stale result |
| `checks/*`, `manifest.py` | no change; reuse `_tensorboard_cap`, `check_graph`, `load_raw`, `save_raw` | no new code or finding |
| `tests/test_rescan*.py` (new), `tests/test_init_backups.py` | section 9; `--accept-loss` cases | behavior, refusal and replacement coverage |

`ROUTES` pins registration order: `rescan` appends last and the tuple and count move from 39 to 40. Every live pin
moves: `tests/test_experimental_cli_parser_contract.py` (`ROUTES`, its count, both hardcoded historical route
projections, the recomputed CLI LF/CRLF pair with the previous 39-route pair in a new `HISTORICAL_39_ROUTE_CLI_HASH`
rather than `HISTORICAL_26`, joined to the historical union and both disjointness checks, `READER_HASH` and its
historical tuple plus the staged-reader route set), `tests/test_experimental_versioned_manifest.py`'s `current_public`
set and count, `tests/test_cli_writer_admission.py`'s `len(sub.choices)` and writer classification, and
`tests/test_cli_adapter_tags.py`'s five pins (`871-881`): `rescan` is last, `adapter-tags` second last, count 40.

A real `rescan` is a writer: it takes the existing lock and joins `WRITERS` with `writer_argv`/`writer_exp`, which
need a 0.5 TensorBoard fixture that forces a write. `--dry-run` is pinned by `dry_run_argv` and
`test_dry_run_succeeds_under_a_held_writer_lock_without_fsync`, not by the read-only test. `init --accept-loss`
changes the CLI bytes and flag surface, so `CLI_HASH` is recomputed; `init` gains no `--json`. Docs: a README route
row, `--accept-loss` in the flag reference and backup prose, the TensorBoard guide, a new capability section in
`docs/adapters.md`, and the docs-contract tests `test_readme_names_every_public_cli_route` and
`test_every_public_route_flag_is_named_in_the_reference`.

## 9. Verification plan

1. Resumed run writes a second event file: one run, new artifact, added results, exit 0, `validate` passes.
2. Same file grows: every result examined, digest updated, added results, exit 0.
3. Same `(tag, step)` appended inside one file: occurrence 1 added, occurrence 0 unchanged, exit 0.
4. Inserted event before an occurrence: `changed_conflict`, exit 2, bytes identical, no backup. With
   `--accept-values`: value written, digest updated, `wrote: true`, `validate` passes.
5. Tag removed: `stale` kept, digest updated, exit 0, and `validate` reports the stale locator.
6. Cited removal: `stale` + `refused_cited`, exit 0; `--prune-stale` exits 2 with no write. Uncited with the flag:
   `pruned`, exit 0.
7. Rename in place, then move: old artifact `not_found`, results `orphaned`, new added, exit 0, and `--prune-stale`
   removes nothing orphaned.
8. Two files sharing a tag and step: both results present, the bare name preserved, the new name qualified.
9. Schema mismatch: refusal, exit 2, discovery never called (patch `discover` to fail), no backup. A valid 0.5
   manifest mixing csv-cell and tensorboard runs on default flags keeps csv-cell `authored_preserved`.
10. Narrow `--tags`: out-of-scope preserved, `stale` empty, exit 0. A 0.8 manifest with `--include-images` alone
    reports audio results `out_of_scope`, not stale, and keeps schema 0.8. An over-expensive `--tags` pattern that
    surfaces alone refuses `RESCAN_EXTRACT_FAILED`, never a separate tags code; when the same extraction also hits a
    profile failure, the adapter's profile text wins and no tags code exists to compete with it.
11. `--dry-run`: full report, no write, no backup, no lock.
12. Stale bytes: mutate between load and save, exit 2, old bytes intact. Busy and unavailable locks: delivered
    texts, exit 2, on stdout.
13. Caps: patch `TENSORBOARD_MAX_ENTRIES` to 2 and merge to 3, refusing `RESCAN_CAP`. Load a document under the
    staged-text limit and merge observations past it, refusing `RESCAN_STAGED_SIZE` with old bytes intact and no
    `stat` stub. Stub `stat` above 64 MiB and refuse `RESCAN_SIZE`.
14. Idempotence: a second rescan prints the no-op text, leaves the file byte-identical, creates no backup and never
    calls `save_raw`.
15. Volatile: a volatile file's digest stays null, results not compared, exit 0; an unreadable or over-cap volatile
    non-event file is never read. A volatile directory is filtered by prefix, so files inside it are never read or
    reported `not_found` when absent; a separately recorded nonvolatile artifact inside it, and its results, are
    `authored_preserved` (reason `volatile-parent`), never `not_found` or pruned, and its digest is not refreshed. A
    folder where every file is volatile or own-manifest skips `extract` and writes nothing.
16. `init --force`: a non-empty 0.1 manifest refuses without `--accept-loss`, creates no backup, and writes with it,
    reporting removed artifacts (no `dataset_id`); an empty 0.1 proceeds; an unparseable file needs the flag.
17. Digest conflict: change bytes a string-pointer or out-of-scope result names; `RESCAN_CHANGED_DIGEST`, exit 2,
    `validate` reports `hash-mismatch`. With `--accept-digest`: digest updated, exit 0, the result in `outside`.
18. Directories: a file at a directory path refuses `RESCAN_TYPE_CONFLICT`, exit 2, no write, no backup. A symlink or
    junction at a recorded directory path also refuses `RESCAN_TYPE_CONFLICT` through `lstat`, with no claim about
    what the target is; a symlink to a directory and a symlink to a file behave alike. A present directory is
    `unchanged` with `digest_verified: false` and a `d` line, never `not_found`; a removed one is `not_found`, kept,
    not pruned.
19. Path key: on POSIX `logs\x` is a distinct file. A leading `./` is stripped on every platform, so `./logs/x` and
    `logs/x` match; separator differences normalize to one key on Windows alone, so `logs\x` and `logs/x` match
    there. A case difference never matches on any host: record `logs/X`, remove it, and leave only `logs/x`, then
    `logs/X` is `not_found`, its results are `orphaned`, `logs/x` is added, no digest is attached across the pair, and
    the report names the case variant. Two artifacts with one raw key still refuse `RESCAN_DUPLICATE_PATH`.
20. Citation index: one build over results, evidence and relationships; a relationship citation reports
    `relationship:<index>`; 10,000 stale results do not rescan the manifest per result.
21. Backup order: a refusal, a dry run and a failed `validate_manifest` create no backup; a failed write leaves the
    manifest unchanged, and a retry reuses that identical backup, not `.bak.2`.
22. JSON: one document, no prose, `allow_nan=False`, NaN/Infinity as strings, every count equal to its array length,
    `bytes_updated` covering an accepted digest, `accepted_values` outside `counts`, error envelope.
23. Pins and docs: 40 routes with `rescan` last, the recomputed LF/CRLF pair, `HISTORICAL_39_ROUTE_CLI_HASH` and
    `READER_HASH` disjoint, the writer and dry-run admission classification, and the docs contract green.
24. Own files: load `evidence.json` beside an event file; discovery drops it and `evidence.json.bak.2`; a recorded
    artifact at either path is `authored_preserved` with reason `own-file`, never `not_found`, and its digest
    unchanged; an adapter artifact at that path refuses `RESCAN_DUPLICATE_PATH`.
25. Capability: a class with `supports_rescan_merge = True` and an inherited `schema_for_flags` returning `None`, and
    a class with a real `schema_for_flags` and the flag false, each refuse `RESCAN_NOT_MERGEABLE` separately.

## 10. Decisions requested

1. **Targeted value acceptance.** Recommended: global `--accept-values` for v1, with every replaced id reported.
   Alternative: `--accept-value ID`, safer but a second surface.
2. **Exit code for kept stale results.** Recommended: `0`, with `validate` as the checker. Alternative: `1`, which
   makes a designed outcome look like a failed merge and collides with findings.
3. **Manifest size cap.** Recommended: 64 MiB, by `stat` before load and again on the staged text; the only new
   constant here. No delivered manifest cap exists, and the entry and tag caps bound entries, not bytes.
4. **Adapter inference.** Recommended: infer `tensorboard` when at least one structured locator is a `tensorboard*`
   kind and the adapter is installed and merge-capable; foreign kinds do not block. Alternative: always require it.
5. **Pinned init texts.** Recommended: leave the delivered refusals alone, since `test_init_backups.py:443-446` and
   `test_migrate_0_5.py:36-40` pin them; mention `rescan` in the guide. Alternative: append a pointer.

## 11. Non-goals

- No new schema version, locator kind, value kind or finding code; no migration, and no repair of an invalid manifest.
- No adoption of renamed or moved files, and no rewrite of artifact paths.
- No removal of a run or artifact; only an uncited stale result can be pruned, and an orphaned result never is.
- No directory digest verification, and no self-tracking of the manifest or its backups.
- No merge unless both capability members are present and `schema_for_flags` returns a version.
- No new reader, second parse or extra verification, and no change to `init` without `--force`, `rehash`, `add` or
  a checker. No `init --json`; `--accept-loss` is the only new `init` flag.
- No kind-coverage preflight, no workspace-wide merge, and no `--volatile`, `--all`, `--name` or `--id` on `rescan`;
  an unselected kind is `out_of_scope`.
