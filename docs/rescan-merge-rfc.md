# Rescan and merge: accepting new observations without losing authored evidence

Status: DESIGN PROPOSAL. Nothing is implemented.

## 0. Changes in this version

v7.2 refines v7.1: preflight `lstat`s every recorded path and refuses a symlink, directory, FIFO, socket or other
non-regular file as `RESCAN_UNSUPPORTED_ARTIFACT`, so an in-root file symlink `init` recorded is refused honestly,
not as a type change; after discovery, discovered spellings are checked and paths re-`lstat`ed before extraction, so
a vanished path is `not_found` and one that became non-regular is `changed_type_conflict` (2.3, 3). The error envelope
names an existing backup, the conflict matrix drops `init --force --accept-loss` for a 0.5 to 0.11 surface, and the
no-op line counts stale, orphaned and out-of-scope results when nonzero. No schema, locator kind or value changes;
anchors are verified against `main` at `9ca95e6`, and `tb/adapter.py` is the TensorBoard adapter module.

## 1. Problem and scope

A resumed TensorBoard run adds observations to a folder that already has an authored manifest, and no delivered
command can absorb them:

- `init --force` regenerates from adapter output (`src/runevidence/cli.py:1464-1489`), backs the old file up
  (`cli.py:2775-2813`) and reports the loss afterwards (`cli.py:2895-2927`).
- `rehash` re-records bytes only; it refuses an artifact read through a structured locator (`edit.py:250-261`), and
  `--refresh-locators` refuses a changed value (`edit.py:462-463`, `545-555`). `add` tracks new files without reading
  them and refuses a tracked file (`edit.py:657-753`).

The route that adds observations destroys authored work; the route that preserves it cannot add observations. In
scope: one bounded merge over a manifest whose recorded artifacts are canonical relative file paths with no volatile
flag; TensorBoard first; existing schemas; all-or-nothing writes. Out of scope: renamed files, directory and volatile
artifacts, invalid manifests, migration, workspaces and other adapters.

## 2. Merge model and value matrix

The three surface classes are **observed**, re-derived from bytes (`sha256`, `size_bytes`, every field of a new
entry); **established**, fixed at creation (`artifact.path`, result `id`, their references); and **authored**, written
through `result`, `run`, `artifact`, `evidence` or `relationship` (`authoring.py:101-152`, `262-371`). The merge writes
only observed fields, adds entries only for observations with no key, and preserves every other field verbatim.

### 2.1 The default write set

1. Append runs, artifacts and results the extraction produces and the manifest does not already key.
2. Replace `sha256` and `size_bytes` on a rediscovered same-type **file** artifact when the observed digest or size differs, but only
   when every result whose `artifact_id` names it was examined: its artifact is a parsed event file, its locator kind is enabled
   and its tag is selected. A matched, differing or stale result was examined; an `out_of_scope`, `authored_preserved` or
   `orphaned` result was not. Otherwise the plan refuses `changed_digest_conflict`: nothing written, exit 2, and `--accept-digest`
   accepts the unverified bytes. With no results, the digest may be updated. `rehash` will not refresh such bytes without
   re-verifying each value (`edit.py:250-261`, `545-555`), and `validate` reports `hash-mismatch` (`checks/files.py:1298-1330`).
3. Change nothing else, and keep the existing entries and their field order.

`--accept-values` adds a fourth write: replace `value` on an examined result whose key matched and whose recorded value
differs. `--prune-stale` adds a fifth: remove an uncited stale result. `--accept-digest` resolves a
`changed_digest_conflict` by writing the observed `sha256` and `size_bytes`.

Reading completes first: the preflight recorded-path `lstat`, discovery, the discovered-spelling check, the
post-discovery re-`lstat` and extraction (3). The document is then built at the JSON level: `load_raw` re-parses the
snapshot (`manifest.py:539-542`), new entries are appended in writer shape (`artifact_to_dict`,
`manifest.py:468-492`; `models.py:487-518`). From there exactly one sequence runs, and 7.2 lists the codes in this
same order:

1. build the document: classify every artifact and result (2.3), attach digests, apply `--accept-values` and
   `--prune-stale`, and compute the report;
2. `validate_manifest` the merged document (`RESCAN_MERGED_INVALID`);
3. check the caps on it (`RESCAN_CAP`, 7.3);
4. stage the text with `dump_raw` and measure its UTF-8 bytes (`RESCAN_STAGED_SIZE`);
5. compare the manifest's current bytes with `loaded.source_bytes` (stale bytes);
6. write the backup (`RESCAN_BACKUP_FAILED`);
7. call `save_raw`, which stages again and repeats the byte comparison immediately before `os.replace`
   (`manifest.py:544-583`) (stale bytes);
8. replace the file (`RESCAN_WRITE_FAILED`).

A refused plan and a dry run create no backup: the backup is written only after the document validates and its text
fits, immediately before the write, with the generation rule of `_backup_existing` (`cli.py:2775-2847`), reusing a
newest `.bak.N` that holds the current bytes as a regular non-alias file. A stale-bytes refusal at step 7 happens after
the backup exists, so it may leave the backup in place; steps 1 to 5 never do.

### 2.2 Value matrix

| Surface | Class | Winner | Reported as |
| --- | --- | --- | --- |
| `project.id/name`, `run.id`, `artifact.id`, `result.id` | established | manifest | never merged |
| `project.description/tags/metadata`, `run.name/started_at/params/metadata/conditions` | authored | manifest | preserved |
| `artifact.path` | established | manifest | match key, never rewritten; canonical spelling is enforced at preflight (3) |
| `artifact.sha256`, `size_bytes` | observed | folder, for a recorded file, when every result was examined | `metrics.bytes_updated`, else `changed_digest_conflict` |
| `artifact.kind/dataset_id/metadata/run_id` | authored | manifest | preserved |
| `result.name` | authored | manifest | preserved; not identity |
| `result.locator/artifact_id/run_id` | established | manifest | part of the key |
| `result.value` | authored and observed | conflict | `changed_conflict` unless `--accept-values` |
| `evidence`, `relationships`, `conditions` | authored | manifest | preserved verbatim |

A matched result keeps its recorded `name` (`tb/tests/test_tensorboard_adapter.py:1207-1224`), and a matched artifact
keeps its manifest `id`: `add` derives a slug id (`edit.py:730`), the adapter hashes the path (`tb/adapter.py:760-761`).

Equality at a matched key uses the exact decoded JSON kind and value, so `5` (int) and `5.0` (float) differ. The only
rule borrowed from `values_match` is its NaN branch, where NaN equals NaN (`checks/results.py:138-144`); its `isclose`
tolerance is never used. Only `results[*].value` may hold the legacy token (`manifest.py:254-283`).

### 2.3 One decision tree, ten classes

No `stale` field and no schema change. This tree is the only precedence: every artifact and result gets exactly one
class, computed and reported, never stored. A result is **examined** only when its artifact is an event file the
adapter parsed (`_tensorboard_path_matches` is true and the path is in the extraction event set), its locator kind is
enabled, and its tag is selected by `--tags`. Every other result is unexamined.

Artifact class, first match wins. Preflight `lstat`s every recorded path before discovery (3, step 4), so a
non-regular recorded path is refused there; after discovery every discovered path is re-`lstat`ed before extraction.
Over the union of recorded artifacts and the surviving discovered files:

(a) a recorded path `lstat`ed `ENOENT` at preflight, or a discovered path vanished at the re-check: `not_found`
    (a case variant, 4.1); a vanished path is dropped from the extraction set.
(b) a discovered path became a directory, symlink, FIFO, socket or other non-regular file at the re-check:
    `changed_type_conflict`, no claim about a symlink or junction target, never read; an unrecorded one is not added.
(c) a regular file discovery did not yield (an ignored directory): `authored_preserved` (`excluded-path`), never
    stale, never pruned, no digest comparison.
(d) rediscovered with a different digest or size and any result on it not examined: `changed_digest_conflict`.
(e) a discovered path with no recorded artifact: `added`.
(f) otherwise: `unchanged`, counted in `metrics.bytes_updated` when a digest or size is written.

An `lstat` raising `OSError` or `UnicodeError` other than `ENOENT` refuses `RESCAN_EXTRACT_FAILED` at both points.

Result class, first match wins, after the artifact class:

(a) artifact `not_found`: `orphaned`.
(b) artifact `changed_type_conflict` or `authored_preserved`: `authored_preserved`, with the artifact's reason
    (`type-conflict` or `excluded-path`), never pruned.
(c) locator null, a locator string, a foreign locator kind, or an `artifact_id` the manifest does not hold:
    `authored_preserved`.
(d) the artifact is not an event file the adapter parsed: `authored_preserved` (reason `not-event-file`), never stale
    and never pruned.
(e) kind not enabled or tag not selected: `out_of_scope`.
(f) key matched and equal: `unchanged`. (g) key matched and different: `changed_conflict`.
(h) key absent and examined: `stale`; kept, or removed when `--prune-stale` is set and it is uncited, and cited when a
    claim or relationship names it.

An appended run is `added`, and so is a produced observation with no recorded result key. The ten primary classes are `added`,
`unchanged`, `changed_digest_conflict`, `changed_type_conflict`, `changed_conflict`, `not_found`, `orphaned`, `out_of_scope`,
`authored_preserved` and `stale`. `refused_cited` is the cited subset of `stale`; `pruned` is its removed subset, disjoint from
the kept results. Neither is a class, neither enters `counts`, and the `stale` array lists every stale result once with
`"pruned": true` when removed. A refused plan stops at its first code (7.2) and prints only the error document.

## 3. Reader and re-extract profile

`rescan` uses the delivered reading surface (`cli.py:1464`, `cli.py:1482-1488`):

```text
lstat every recorded path (preflight),  then  adapter.discover(root),
    then  check every discovered spelling, then re-lstat every discovered path and drop the vanished and non-regular,
    then  adapter.extract(root, discovery, project_id=..., project_name=..., tag_filter=..., include_*=...)
```

The include flags are the init flags with the same names and capability checks (`cli.py:1347-1462`,
`cli.py:3258-3340`). The manifest's project id and name are passed so the project identity and collision set are
unchanged (`tb/adapter.py:282`, `439`); extraction ids derive from relative paths and hashes (`tb/adapter.py:756-788`).

Preflight, before discovery or extraction:

1. **Manifest**: a missing path is `RESCAN_MISSING_MANIFEST`; `stat` it and refuse `RESCAN_SIZE` above 64 MiB before
   load; a file that does not load is `RESCAN_LOAD_FAILED`.
2. **Adapter**: resolve it from `--adapter` or, absent, infer it from the manifest's locator kinds
   (`RESCAN_ADAPTER_UNKNOWN`, `RESCAN_ADAPTER_INFERENCE`); require merge-capable (`RESCAN_NOT_MERGEABLE`).
3. **Schema**: require schema 0.5 or later and equality between `schema_for_flags(**flags)` (`tb/adapter.py:237-263`)
   and `manifest.schema_version`. Below 0.5, migrate or regenerate with `init`.
4. **Artifact surface**: refuse `RESCAN_UNSUPPORTED_ARTIFACT` when any recorded artifact has `artifact_type` other than `"file"`
   (a recorded directory is refused here first), has `volatile` true, resolves to the loaded manifest path or a backup
   generation (`backup_generation`, `models.py:103-109`), or satisfies `is_own_file` (`models.py:111-115`), which covers
   the default `runevidence.json` name and every backup name at the root. Refuse `RESCAN_NONCANONICAL_PATH` unless every
   recorded `artifact.path` is relative, `/`-separated, has no backslash, has no U+0000, has no empty component (`a//b`),
   has no trailing `/`, is not absolute or drive-qualified, has no leading `./`, has no `.` or `..` component, and
   satisfies `_rescan_key(path) == path`; that is the only accepted spelling, and nothing is rewritten for the caller.
   Then `lstat` every recorded path: a symlink, directory, FIFO, socket or other non-regular file refuses
   `RESCAN_UNSUPPORTED_ARTIFACT` (an `init`-recorded file symlink must not become a false type change); `ENOENT`
   proceeds to `not_found`; any other `OSError` or `UnicodeError` refuses `RESCAN_EXTRACT_FAILED`.
5. **Tags**: compile every `--tags` pattern with `TagFilter`; an `InvalidTagPattern` refuses `RESCAN_INVALID_TAGS`
   before discovery (`cli.py:1458-1462`).
6. **Existing caps**: refuse if the manifest already exceeds a cap in 7.3.

Reading inherits every delivered bound (7.3). Discovery is the delivered `adapter.discover`, which materializes a
sorted list, so memory is O(files); extraction reads event files through the delivered protected snapshot. A non-event
file's digest and size come from separate stats, so a mid-scan change can mix moments.

**Recorded paths before discovery.** Step 4 `lstat`s every recorded path, so a symlink, directory, FIFO or socket
already there is `RESCAN_UNSUPPORTED_ARTIFACT` before `discover`; `ENOENT` leaves `not_found`, and another error
refuses `RESCAN_EXTRACT_FAILED`, so an `init`-recorded file symlink is never called a type change.

**Discovered paths after discovery.** Immediately after `discover`, check every discovered spelling with the step-4
rule; a non-canonical name, including a POSIX backslash or one not valid UTF-8, refuses `RESCAN_NONCANONICAL_PATH`
before `extract` and before the adapter's `_refuse_paths` guard (`tb/adapter.py:729-737`) can make it
`RESCAN_EXTRACT_FAILED`. Then re-`lstat` each path: `ENOENT` removes it and its recorded artifact is `not_found`; a
non-regular result is removed and a recorded one is `changed_type_conflict`; another error refuses
`RESCAN_EXTRACT_FAILED`; the rest are read. An empty set skips `extract` (`tb/adapter.py:230-234`), but classification
still runs: an absent file is `not_found`, a regular file discovery did not yield is `authored_preserved`
(`excluded-path`), so an empty pass writes nothing but is never a silent no-op.

**Own files.** Remove the loaded manifest path, every backup generation name (`models.py:103-109`) and any path whose
resolved form equals the resolved loaded manifest. `discover` excludes only the default `runevidence.json` names
(`models.py:111-115`), so a manifest loaded from another name would otherwise be read as content; preflight already
refuses a recorded artifact there, so this only stops an untracked own file from being added.

`--tags` selects what extraction produces, so it must not mean "everything else was removed": a result whose tag or
kind the flags do not select is `out_of_scope`, preserved and counted, not `stale`. A 0.8 image manifest rescanned
with `--include-images` alone keeps its schema and reports its audio results as `out_of_scope`.

## 4. Identity and ordering

### 4.1 The path key

Every recorded `artifact.path` is canonical before the merge starts (3, step 4), so one spelling names one file. Both
sides of a match go through `_rescan_key(path)`, a new helper in `rescan.py`: it strips a leading `./`, folds `\` to
`/` on Windows alone, and never folds case. On POSIX a backslash is an ordinary name byte. It is not
`_key(_on_disk(root, artifact))`: `_on_disk` runs `_norm`, which folds backslashes on every platform
(`edit.py:132-141`), and `_key` case-folds through `normcase` (`edit.py:144-147`), which would match a case variant.

Recorded and extracted paths key through `_rescan_key`, so a matched artifact's results align on one spelling, and with
canonical recorded paths and a key that never folds case, key equality is exact identity: digest attachment needs no
second rule. On POSIX, when only a case variant exists on disk, the recorded spelling does not `lstat` and is
`not_found` with `orphaned` results; on a case-insensitive filesystem it `lstat`s as a regular file discovery did not
yield, so it is `authored_preserved` (`excluded-path`). Either way the disk spelling is added with its own id, no digest
crosses the pair, the report names the variant, and a later rescan keeps the old spelling out of the match.

The same spelling rule covers every discovered path before identity is computed: a non-canonical spelling cannot equal
a canonical recorded path, so it could only be added, and it refuses `RESCAN_NONCANONICAL_PATH` immediately after
discovery and before extraction, before any key comparison and any write, so a run never writes a manifest its next
run refuses. On POSIX a backslash name is the reachable case, and the check precedes the adapter's own guard.

Two recorded artifacts with one key refuse `RESCAN_DUPLICATE_PATH`; two results with one observation key refuse
`RESCAN_DUPLICATE_KEY`. The recorded `artifact.path` is never rewritten. The observation key is
`(_rescan_key(artifact.path), locator.kind, locator.tag, locator.step, locator.occurrence, getattr(locator, "element",
0))`, with the matched artifact's recorded path on both sides. The result `id` is not part of it: `result add` accepts a
caller-chosen id (`authoring.py:82-98`) and an id embeds the run id and adapter artifact id (`tb/adapter.py:764-788`).

Runs match by `run.id`; a hand-added run for a discovered folder stays separate, and its name collision is a note. A new result
takes the adapter's id, but its `artifact_id` and `run_id` are the matched artifact's manifest values. A new artifact path may
add the adapter run; a matched path does not, except when it records no `run_id`. The tree in 2.3 classifies by artifact first,
so a result whose artifact is `not_found` is `orphaned` whatever its locator kind; a csv-cell result on a TensorBoard rescan is
`authored_preserved` only while its artifact is present, and `orphaned` and never pruned once it is missing.

### 4.2 Worked conflict matrix

| Case | Classification | Default | Opt-in | Exit |
| --- | --- | --- | --- | --- |
| Resumed run writes a second event file in the same folder | same run, new path, all new keys | added, old results unchanged | none | 0 |
| Same event file grew (new tags or steps) | every result examined, digest differs | added + `bytes_updated` | none | 0 |
| Bytes changed under an unexamined result | digest cannot be rewritten safely | `changed_digest_conflict`, no write | `--accept-digest` | 2, then 0 |
| Value changed at an existing key | key matches, value differs | `changed_conflict`, no write | `--accept-values` | 2, then 0 |
| Event inserted or deleted before an occurrence | key names another record or vanishes | `changed_conflict` or `stale` | `--accept-values` or `--prune-stale` | 2 or 0 |
| A tag or step disappeared | key absent, result examined | `stale`, kept, reported | `--prune-stale` | 0, or 2 if cited |
| A removed result is cited | key absent, cited | `stale`, listed in `refused_cited`, kept | none; prune refuses | 2 with `--prune-stale` |
| A recorded result sits on a non-event file, or its tag or kind is not selected | not compared | `authored_preserved` or `out_of_scope`, kept | none | 0 |
| File renamed or moved | old path not rediscovered | old artifact `not_found`, results `orphaned`, new added (new run on move) | none | 0 |
| `logs/X` is recorded and only `logs/x` is on disk | case variant, never a match | `logs/X` `not_found` (POSIX) or `authored_preserved` (case-insensitive disk), its results `orphaned` or preserved, `logs/x` added, no digest carried over | none | 0 |
| A directory, symlink, FIFO or socket sits at a recorded file's path | non-regular at preflight, or at the post-discovery re-check | `RESCAN_UNSUPPORTED_ARTIFACT` before discovery; `changed_type_conflict` if it appears after discovery | none | 2 |
| A discovered file vanishes before the re-check | `lstat` `ENOENT` after discovery | dropped from extraction, its recorded artifact `not_found` | none | 0 |
| A recorded regular file exists but discovery did not yield it | ignored directory | `authored_preserved` (`excluded-path`), kept | none | 0 |
| A recorded artifact is the loaded manifest, an own-file name, a backup generation, a directory or a volatile file, or its path is not canonical | refused surface | refuse before discovery | none; authored `artifact remove`, or `rehash` | 2 |

"Event inserted before an occurrence" is the positional hazard `rehash` warns about: locators are positional, so an
insertion or deletion can retarget an occurrence even when its value is unchanged (`edit.py:570-574`).

`init --force --accept-loss` is not a route here: `init` still refuses a 0.5 to 0.11 manifest (7.1); remove the artifact with an authored edit or use `rehash`.

### 4.3 Ordering

New entries are appended deterministically: runs by id, artifacts by `_rescan_key(path)`, results by
`(_rescan_key(artifact path), locator.kind, tag, step, occurrence, element)`; discovery order cannot affect output, as
the adapter already guarantees (`tb/tests/test_tensorboard_adapter.py:1191-1204`), and existing entries stay in place.
An appended run is one `added` entry with kind `run`, ordered before the artifacts of its folder.

## 5. Checker and consumers

No checker change is proposed: `validate` keeps its meaning, reporting stale results as the existing `locator-mismatch`
and `result-value-mismatch` (`checks/results.py:525-575`), a kept digest as `hash-mismatch`
(`checks/files.py:1298-1330`), and missing artifacts as missing files. `check_graph` is reused as `rehash` uses it
(`checks/graph.py:133-145`, `407-446`; `edit.py:412-416`); `inspect`, `report`, `db_export`, the workspace reader,
`add`, `rehash` and `--refresh-locators` are unchanged. The gate is structural: `validate_manifest` must accept the
merged document, not that every kept value still matches the folder; `validate` is that authority.

## 6. Adapter and CLI

### 6.1 Capability

`Adapter` gains two optional protocol members with defaults, beside the `ClassVar` precedent
(`src/runevidence/adapters/base.py:68-69`) and the optional summary protocol (`base.py:79-93`):
```python
supports_rescan_merge: ClassVar[bool] = False

def schema_for_flags(self, **flags) -> Optional[str]:
    return None
```

The gate is an AND: the flag is true **and** `schema_for_flags(**flags)` returns a non-None version. A class with the
flag but an inherited `None`, or a method returning a version with the flag false, is not merge-capable and refuses
`RESCAN_NOT_MERGEABLE`; the two failures are tested separately. The TensorBoard adapter sets both
(`tb/adapter.py:190-199`), and its `schema_for_flags` returns the version its flag ladder already selects
(`tb/adapter.py:237-263`), which `extract` calls too.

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
save, so every refusal happens under the lock; a dry run takes none, and the accept and prune flags only change its
report. There is no `--name`, `--id`, `--force`, `--all` or `--volatile`. `--adapter` defaults to inference: one
`tensorboard*` structured locator plus an installed merge-capable adapter, and foreign kinds do not block.

### 6.3 Output and exit codes

```text
Rescanned /lab/runs with tensorboard (schema 0.5)
  3 added, 4 unchanged, 1 changed, 1 digest conflict, 0 type conflicts, 1 stale (0 pruned, 1 cited),
  1 out of scope, 1 orphaned, 1 authored-preserved, 1 not found
  artifact logs/events.out.tfevents.2: sha256 1a2b -> 3c4d, 4096 -> 8192 bytes
    (digest accepted; 1 result was not compared)
  + run tb-run-7c1d2e3f (logs-2)
  + tb-art-9f8e7d6c logs-2/events.out.tfevents.1
  + tb-res-0a1b2c3d loss @ 5 (logs-2/events.out.tfevents.1)
  ! tb-res-4d5e6f70 val_loss @ 3: recorded 0.5, observed 0.42 (accepted)
  = tb-res-33333333 val_acc @ 2: tag not selected (preserved)
  = tb-res-55555555 acc @ 1: not an event result (preserved)
  ~ tb-res-77889900 acc @ 1: no longer observed (cited by claim-baseline)
  o tb-res-3c4d5e6f loss @ 1: artifact no longer in the folder (kept)
  ? tb-art-6f7a8b9c logs/events.out.tfevents.1: no longer in the folder (kept)
Re-read these claims; they rest on what changed: claim-baseline
Wrote /lab/runs/runevidence.json
Next: runevidence validate /lab/runs
```

Detail lines may name ids, paths and recorded and observed values. Guidance, meaning any advice about what to do next,
appears only on the `Next:` line and in the user guide (`cli.py:1976`). A dry run prints the same report and then the
delivered `Dry run: nothing was written.` line (`cli.py:1969`), in place of `Wrote` and `Next:`.

`--json` prints one document and no prose. Every class carries a count and an array, and every count in `counts` equals its
array length. Every class and metric array element carries `kind` and `id`; `metrics.bytes_updated` is every digest write,
including an accepted `changed_digest_conflict`, and `metrics.accepted_values` is every replaced value; both are metrics with
their own arrays, so summing the classes never double-counts a write. `refused_cited` and `pruned` repeat stale ids as subset
views and are not counts. `cited_by` uses bare ids, with a relationship citation written `relationship:<index>`. Non-finite
numbers (`NaN`, `Infinity`, `-Infinity`) are encoded as strings and dumped with `allow_nan=False`:

```json
{"format": "runevidence-rescan-v1", "version": "0.1", "ok": true, "exit_code": 0,
 "manifest": "runevidence.json", "adapter": "tensorboard", "schema_version": "0.5",
 "dry_run": false, "wrote": true, "backup": "runevidence.json.bak.3",
 "counts": {"added": 3, "unchanged": 4, "changed_conflict": 1, "changed_digest_conflict": 1,
            "changed_type_conflict": 0, "stale": 1, "out_of_scope": 1, "orphaned": 1, "authored_preserved": 1, "not_found": 1},
 "added": [{"kind": "run", "id": "tb-run-7c1d2e3f", "name": "logs-2"},
           {"kind": "artifact", "id": "tb-art-9f8e7d6c", "path": "logs-2/events.out.tfevents.1"},
           {"kind": "result", "id": "tb-res-0a1b2c3d", "name": "loss @ 5"}],
 "unchanged": [{"kind": "result", "id": "tb-res-11111111"}, {"kind": "result", "id": "tb-res-22222222"},
               {"kind": "artifact", "id": "tb-art-3c4d5e6f"}, {"kind": "artifact", "id": "tb-art-5e6f7a8b"}],
 "changed_conflict": [{"kind": "result", "id": "tb-res-4d5e6f70", "recorded": 0.5, "observed": 0.42, "accepted": true}],
 "changed_digest_conflict": [{"kind": "artifact", "id": "tb-art-1a2b", "outside": ["tb-res-33333333"], "accepted": true}],
 "changed_type_conflict": [], "pruned": [],
 "stale": [{"kind": "result", "id": "tb-res-77889900", "cited_by": ["claim-baseline"], "pruned": false}],
 "refused_cited": [{"kind": "result", "id": "tb-res-77889900", "cited_by": ["claim-baseline"]}],
 "out_of_scope": [{"kind": "result", "id": "tb-res-33333333", "reason": "tag-not-selected"}],
 "orphaned": [{"kind": "result", "id": "tb-res-3c4d5e6f"}],
 "authored_preserved": [{"kind": "result", "id": "tb-res-55555555", "reason": "not-event-file"}],
 "not_found": [{"kind": "artifact", "id": "tb-art-6f7a8b9c"}],
 "metrics": {"bytes_updated": [{"kind": "artifact", "id": "tb-art-1a2b", "sha256": ["1a2b", "3c4d"], "size_bytes": [4096, 8192]}],
             "accepted_values": [{"kind": "result", "id": "tb-res-4d5e6f70", "recorded": 0.5, "observed": 0.42}]},
 "claims_at_risk": ["claim-baseline"], "notes": []}
```

The error document is the same envelope with `ok: false`, `wrote: false`, `backup` naming the generation whenever one
exists, including a step-7 stale-bytes refusal after the backup was created, and `null` otherwise, `code` set to the
7.2 key, the I/O code, or `null` for the delivered stale-bytes refusal, `error` to that text without `ERROR: `, and
arrays computed so far. A type conflict under `--dry-run` is reported this way: `ok: false`, `code`
`RESCAN_TYPE_CONFLICT`, the computed `changed_type_conflict` array, exit 2.

Exit codes reuse the delivered constants (`src/runevidence/checks/__init__.py:46-48`): `0` when the merge wrote, when a
dry run validated, or when nothing needed writing; `2` for a refusal, an unaccepted value or digest conflict, a type
conflict, or an I/O or validation error. A real run with stale or orphaned results but no conflict exits `0`. A no-op
prints the text below, exits 0, creates no backup and never calls `save_raw`:

```text
Rescanned /lab/runs with tensorboard (schema 0.5)
  Nothing to merge: 0 added, 337 unchanged, 0 changed, 1 stale, 1 orphaned, 1 out of scope
The manifest is unchanged and no backup was made
Next: runevidence validate /lab/runs
```

The `stale`, `orphaned` and `out_of_scope` counts are appended only when nonzero; added, unchanged and changed always appear.

## 7. Migration, refusals and fixed texts

### 7.1 No migration, and the `init --force` replacement policy

`rescan` never migrates; `runevidence migrate` remains the only route that changes the declared version.
`init --force` keeps its replace meaning, but replacement becomes explicit:

1. No existing file: unchanged. An existing manifest declaring 0.2 to 0.11 is an unchanged refusal
   (`cli.py:1313-1340`); below 0.5, migrate or regenerate with `init`, and from 0.5 to 0.11 `rescan` is the route. An
   existing manifest that parses with an empty loss report (below) lets `--force` proceed as today.
2. Otherwise `--force` requires `--accept-loss`; without it the command prints the loss report (byte count and sha256
   for a file that does not load) and refuses before any backup.
3. With `--accept-loss`, backup, write and report happen. `--accept-loss` without `--force` is a usage error.

The parsed model is **empty** when it holds no runs, artifacts, results, evidence or relationships, its project
description is null, and its tags and metadata are empty, and it always has an empty loss report. The report is
computed before the backup; it counts every old result, claim and relationship, a dropped artifact by key (4.1), a
dropped run by id, and edited fields. It never compares `dataset_id`: that field requires schema 0.2
(`models.py:2245-2246`), which is refused before regeneration.

The acknowledgement must be bound to the snapshot it describes, so `init --force` replaces the file through
`save_raw`, not `save_manifest` (`cli.py:1510-1524`): it reads the old bytes once, computes the loss report from that
snapshot, backs up, and passes those bytes as `expected_bytes`, which `save_raw` re-checks before `os.replace`
(`manifest.py:544-583`); the check narrows but does not eliminate the race with an uncooperative writer. The payload is
serialized exactly as `dump_manifest` does (`manifest.py:494-501`): `model_dump(mode="json", exclude_defaults=False)`
(which carries `schema_version`) with `artifact_to_dict` per artifact, which `save_raw` then dumps with `dump_raw`, so
the output bytes do not change and only the expected-bytes comparison is added. For a file that does not load,
`expected_bytes` is the bytes hashed for the report; a new file keeps `save_manifest`'s create path.

Fallout in delivered tests and docs: every `init --force` over a non-empty fixture needs `--accept-loss` or an emptied
fixture, in `tests/test_init_backups.py`, `tests/test_edit.py:127`, `tests/test_dogfood_mlp_regressions.py:144/154/164`,
`tests/test_dogfood_regressions.py:90`, and `tests/test_cli_writer_admission.py`'s `make_exp` fixtures.
`tests/test_edit.py:104` (`test_manifests_without_the_field_still_load_and_are_written_without_it`) ignores its exit
code, so it must pass `--accept-loss` and assert the acknowledged write; `tests/test_edit.py:133`
(`test_init_force_warns_when_regeneration_drops_volatile_flags`) is a separate test and needs the same flag. Line 189 of
`tests/test_cli.py` has an empty loss report and passes; line 206 fails at extraction. `WRITERS`, `writer_argv` and
`writer_exp` gain `rescan` and need a 0.5 TensorBoard fixture that forces a write; the unparseable-file test and
exact-text loss assertions change with the flag, and `test_init_force_holds_the_lock_across_backup_and_save`
(`tests/test_cli_writer_admission.py:1287-1309`) must patch `cli.save_raw`, not `cli.save_manifest`. Both historical
projections in `tests/test_experimental_cli_parser_contract.py:292` and `294` need `rescan` and compare ordered lists.
The README "Backups from `init --force`" prose and a new section in `docs/adapters.md` must name `--accept-loss`. On the
delivered parser, `--a` is ambiguous between `--adapter` and `--accept-loss`; `--ac` and `--ad` resolve uniquely.

### 7.2 Fixed texts, streams and precedence

Every rescan-specific refusal is one fixed, value-free line ending `; nothing was written`
(`tb/adapter.py:140-154`). All rescan text goes to stdout; stderr stays empty, and `--json` prints
only the document. The include-capability refusal maps here too, so no adapter name, path or adapter text is echoed.
The table groups texts for reading; it is not precedence, which the numbered order below fixes.
```text
RESCAN_MISSING_MANIFEST: ERROR: no manifest was found to rescan; nothing was written
RESCAN_SIZE: ERROR: the manifest exceeds the size limit; nothing was written
RESCAN_LOAD_FAILED: ERROR: the manifest could not be loaded; nothing was written
RESCAN_ADAPTER_UNKNOWN: ERROR: the adapter is not installed; nothing was written
RESCAN_ADAPTER_INFERENCE: ERROR: cannot infer a merge-capable adapter for this manifest; nothing was written
RESCAN_NOT_MERGEABLE: ERROR: the adapter has no result-merge capability; nothing was written
RESCAN_SCHEMA_MISMATCH: ERROR: the manifest and adapter schemas for these flags differ; nothing was written
RESCAN_UNSUPPORTED_ARTIFACT: ERROR: the manifest records an artifact this version cannot merge; nothing was written
RESCAN_NONCANONICAL_PATH: ERROR: an artifact path is not a canonical relative path; nothing was written
RESCAN_INVALID_TAGS: ERROR: invalid --tags pattern; nothing was written
RESCAN_ALREADY_CAPPED: ERROR: the manifest already exceeds the result or tag limit; nothing was written
RESCAN_SCAN_LIMIT: ERROR: the folder exceeds the scan limit; nothing was written
RESCAN_EXTRACT_FAILED: ERROR: the adapter could not produce the requested results; nothing was written
RESCAN_DUPLICATE_PATH: ERROR: two artifacts record the same path; nothing was written
RESCAN_DUPLICATE_KEY: ERROR: two results record the same observation; nothing was written
RESCAN_ID_COLLISION: ERROR: a newly observed entry would reuse an existing id; nothing was written
RESCAN_TYPE_CONFLICT: ERROR: a recorded artifact changed type on disk; nothing was written
RESCAN_CHANGED_DIGEST: ERROR: an artifact changed and one of its results was not compared; nothing was written
RESCAN_CONFLICT: ERROR: a recorded value no longer matches the folder; nothing was written
RESCAN_CITED_PRUNE: ERROR: a result that is no longer observed is cited; nothing was written
RESCAN_MERGED_INVALID: ERROR: the merged manifest is not valid; nothing was written
RESCAN_CAP: ERROR: the merged manifest would exceed the result or tag limit; nothing was written
RESCAN_STAGED_SIZE: ERROR: the merged manifest text would exceed the size limit; nothing was written
RESCAN_BACKUP_FAILED: ERROR: could not back up the existing manifest; nothing was written
```

Discovery can raise `ScanLimitError` (`checks/files.py:35`) directly, which maps to `RESCAN_SCAN_LIMIT`. Every other
failure of discovery, of the preflight or post-discovery checks or of extraction maps to `RESCAN_EXTRACT_FAILED`,
including an `lstat` error other than `ENOENT` (`OSError` or `UnicodeError`), the `AdapterError` the TensorBoard adapter
raises after converting its own scan-limit failure (`tb/adapter.py:204-210`), and an include-capability refusal; rescan
does not parse adapter text. `InvalidTagPattern` maps to `RESCAN_INVALID_TAGS`, compiled before discovery. A tag budget
that surfaces alone arrives as the bare `TagPatternTooExpensive` (`tag_filter.py:39`) re-raised by `_State.raise_first`
(`tb/adapter.py:697-721`), not `AdapterError`, so `cmd_rescan` catches it separately and maps it to
`RESCAN_EXTRACT_FAILED`; when extraction also records a profile failure, the profile text wins, because the adapter ranks
`_PROFILE` above `_EXPENSIVE` (`tb/adapter.py:182-187`). A `ValidationError` maps to `RESCAN_MERGED_INVALID`; one code
wins, the first condition below is the only line printed, matching 2.1:

1. admission: `BUSY` or `LOCK_UNAVAILABLE`, before load;
2. `MISSING_MANIFEST`, then the pre-load `SIZE`, then `LOAD_FAILED`;
3. adapter: `ADAPTER_UNKNOWN`, `ADAPTER_INFERENCE`, `NOT_MERGEABLE`;
4. `SCHEMA_MISMATCH`, `UNSUPPORTED_ARTIFACT` (recorded fields), `NONCANONICAL_PATH`, `UNSUPPORTED_ARTIFACT` (recorded
   path), `EXTRACT_FAILED` (recorded-path `lstat` error), `INVALID_TAGS`, `ALREADY_CAPPED`;
5. discovery, the discovered-spelling check, the post-discovery re-`lstat`, or extraction: `SCAN_LIMIT`,
   `NONCANONICAL_PATH`, `EXTRACT_FAILED`;
6. document build: `TYPE_CONFLICT`, `DUPLICATE_PATH`, `DUPLICATE_KEY`, `ID_COLLISION`, `CHANGED_DIGEST`, `CONFLICT`,
   `CITED_PRUNE`;
7. `MERGED_INVALID`;
8. post-prune `CAP`;
9. `STAGED_SIZE`;
10. execution: stale bytes (no `RESCAN_*` key; `code` is `null`), `BACKUP_FAILED`, `WRITE_FAILED`.

Within an item, listed order is precedence. `ALREADY_CAPPED` needs only the loaded manifest, so it precedes discovery;
the post-prune `CAP` follows `CITED_PRUNE` because the merged count depends on which results are pruned. The
stale-bytes sentence is the delivered `Manifest changed since it was loaded. Review the current manifest and retry.`
(`manifest.py:567`) followed by `Nothing was written.` as `_edit_error` prints it; `BUSY_TEXT` and
`LOCK_UNAVAILABLE_TEXT` keep their delivered bytes (`cli.py:154-165`). The one exception to the one-line rule is
`RESCAN_WRITE_FAILED`, which runs after the backup exists and names both paths in the delivered two-line form
(`cli.py:1522-1524`); `RESCAN_BACKUP_FAILED` stays one line.

### 7.3 Caps

| Bound | Limit and source |
| --- | --- |
| manifest file, pre-load | 64 MiB by `stat` before load |
| staged text | 64 MiB of staged UTF-8 text before any write |
| artifacts, folders, depth | 1,000,000 files, 10,000 folders, 64 deep (`checks/files.py:30-32`) |
| merged result total | 10,000, including locator-less results; eligible TensorBoard entries 10,000 (`checks/__init__.py:60`) and the extract budget (`tb/adapter.py:126`) |
| tag bytes after merge | 16 MiB (`checks/__init__.py:61`) |
| per-file reads | 128 MiB event file (`checks/files.py:282`), 50 MiB other structured reads (`locator_profiles.py:15`) |
| extraction text and histogram-JSON bytes | 16 MiB each (`tb/adapter.py:128`, `130`); string bytes share the text budget |
| when each is checked | build, validation, cap, staged text, snapshot pre-check, backup (2.1); exceeding one refuses |

The citation index in 8 is a complexity bound, not a cap: it bounds work, not accepted content, and never refuses.

## 8. Per-module admission checklist

| Module | Change | Reason |
| --- | --- | --- |
| `src/runevidence/rescan.py` (new) | `_rescan_key`, the surface checks, the decision tree, classify/compare, plan build, report and JSON | one testable core, no I/O |
| `src/runevidence/cli.py` | `cmd_rescan` and parser, `rescan` appended last in the subparser block; reuse `_writer_lock`, `_edit_error`, `save_raw` and the backup generation factored out of `_backup_existing`; filter the loaded manifest path and backup generations from discovery; load through rescan's own one-line refusals, not `_load_or_report`; `init` gains `--accept-loss` only | no duplicate lock, backup or write path; value-free load refusal |
| `src/runevidence/cli.py` (`init --force` write) | replace the `save_manifest` call at `cli.py:1510-1524` with one `save_raw` call carrying the exact bytes the loss report described; `test_init_force_holds_the_lock_across_backup_and_save` (`tests/test_cli_writer_admission.py:1287-1309`) patches `cli.save_raw`, not `cli.save_manifest` | the acknowledgement is bound to the snapshot it names; `save_manifest` never compares, and the lock must be held across the new call |
| `src/runevidence/adapters/base.py` | `supports_rescan_merge = False`; `schema_for_flags` returning `None` | explicit, defaulted capability |
| TensorBoard adapter | both members; one `schema_for_flags` shared with `extract` | first merge-capable adapter; one version rule, not two |
| `src/runevidence/authoring.py` | `build_citation_index(raw)`: one pass over results, evidence and relationships, returning `{target: [bare id or relationship:<index>]}`; `cited_by(index, target)` reads it | one pass per merge, not one scan per stale result |
| `checks/*`, `manifest.py` | no change; reuse `_tensorboard_cap`, `check_graph`, `load_raw`, `save_raw`, `dump_raw` | no new code or finding |
| `tests/test_rescan*.py` (new), `tests/test_init_backups.py` | section 9; `--accept-loss` cases | behavior, refusal and replacement coverage |

`ROUTES` pins registration order: `rescan` appends last and the tuple and count move from 39 to 40. Every live pin
moves: `tests/test_experimental_cli_parser_contract.py` (`ROUTES`, its count, both historical projections, the
recomputed CLI LF/CRLF pair with the previous 39-route pair in a new `HISTORICAL_39_ROUTE_CLI_HASH`, and `READER_HASH`),
whose `source()` historical union (`:251-255`) gains `HISTORICAL_39_ROUTE_CLI_HASH` so the superseded pair is never accepted
as current; `tests/test_experimental_staged_reader.py:495-501` (`current_public` and its 39 count), the file hashed by `READER_HASH` as the parser contract defines it (`:225`);
`tests/test_experimental_versioned_manifest.py:354-360`'s `current_public` set and count,
`tests/test_cli_writer_admission.py`'s `len(sub.choices)`, `WRITERS` and writer classification, and
`tests/test_cli_adapter_tags.py`'s four changing assertions (`871-881`): `rescan` is last, `adapter-tags` second last,
both counts 40. Its `ROUTES.count("adapter-tags") == 1` and set-equality assertions do not change.

A real `rescan` is a writer: it joins `WRITERS` with `writer_argv`/`writer_exp` over a 0.5 TensorBoard fixture that forces a
write. `--dry-run` is pinned by `dry_run_argv` (`:1231-1239`) and both parametrized tests,
`test_dry_run_succeeds_under_a_held_writer_lock_without_fsync` (`:1242-1260`) and `test_import_failure_does_not_block_a_dry_run`
(`:1263-1275`): `dry_run_argv`, `writer_exp` and both `@pytest.mark.parametrize` tuples (`:1242`, `:1263`) gain `rescan`, and
each test asserts the delivered `Dry run: nothing was written.` line that `rescan --dry-run` prints. `init --accept-loss`
recomputes `CLI_HASH` and the flag surface, and `init` gains no `--json`. The `cli.py` docstring and parser description
(`cli.py:15`, `cli.py:2977`) name `rescan`; the README route row, the flag reference, `docs/tensorboard-guide.md`,
`docs/adapters.md` and the docs-contract tests (`tests/test_docs_contract.py:111`, `137`) follow.

## 9. Verification plan

1. Core merge: a second event file adds an artifact and its results; an appended `(tag, step)` adds occurrence 1 and
   leaves occurrence 0 unchanged; growth updates the digest; each exits 0 and `validate` passes.
2. Inserted event before an occurrence: `changed_conflict`, exit 2, bytes identical, no backup; with
   `--accept-values` the value is written, the digest updated, and `wrote: true`.
3. Tag removed: `stale` kept, digest updated, exit 0, `validate` reports it. Cited removal: `stale`, listed in
   `refused_cited`, exit 0, and `--prune-stale` exits 2 with no write; uncited with the flag, `pruned` and exit 0.
4. Rename then move: `not_found`, results `orphaned`, new added, exit 0, and `--prune-stale` removes nothing orphaned.
   Two files sharing a tag and step: both results present, the bare name preserved.
5. Schema mismatch, and a manifest mixing csv-cell with tensorboard runs: the first refuses, exit 2, discovery never
   called (patch `discover` to fail), no backup; the second keeps csv-cell `authored_preserved`.
6. Narrow `--tags`: out-of-scope preserved, `stale` empty, exit 0; a 0.8 manifest with `--include-images` alone keeps its schema and
   reports audio as `out_of_scope`. An over-expensive pattern alone refuses `RESCAN_EXTRACT_FAILED`; when extraction also hits a
   profile failure, the adapter's profile text wins. An invalid pattern refuses `RESCAN_INVALID_TAGS` before discovery.
7. `--dry-run`: full report, the delivered `Dry run: nothing was written.` line, no write, no backup, no lock.
8. Stale bytes: mutate between load and save, exit 2, old bytes intact; a mutation after the pre-check leaves the
   backup in place and the manifest unchanged. Busy and unavailable locks: delivered texts, exit 2, on stdout.
9. Caps: patch `TENSORBOARD_MAX_ENTRIES` to 2 and merge to 3, refusing `RESCAN_CAP`; merge past the staged-text limit,
   refusing `RESCAN_STAGED_SIZE` with old bytes intact; stub `stat` above 64 MiB and refuse `RESCAN_SIZE`.
10. Backup order: a refusal, a dry run, a failed `validate_manifest` and an over-cap or over-size document create no
    backup; a failed write leaves the manifest unchanged, a retry reuses that backup, and a second rescan prints the
    no-op text and leaves the file byte-identical.
11. `init --force`: a non-empty 0.1 manifest refuses without `--accept-loss` and creates no backup, and writes with it,
    reporting removed artifacts; an empty 0.1 proceeds; an unparseable file needs the flag. A byte change before the
    `save_raw` save exits 2; `tests/test_edit.py:104` gains the flag, and `:133` in
    `test_init_force_warns_when_regeneration_drops_volatile_flags` gains it separately.
12. Digest conflict: change bytes a string-pointer or out-of-scope result names; `RESCAN_CHANGED_DIGEST`, exit 2,
    `validate` reports `hash-mismatch`. With `--accept-digest`: digest updated, exit 0, the result in `outside`.
13. Recorded path type: a directory, symlink, FIFO or socket already at `logs/events.out.tfevents.1` refuses
    `RESCAN_UNSUPPORTED_ARTIFACT` at preflight, with `discover` patched to fail and no backup, and never reports a type
    change. When it appears only after discovery, the re-`lstat` removes it, a dry run reports `changed_type_conflict`,
    exit 2, no write, no claim about a target, and extraction never opens it (patch the adapter read to fail). With an
    empty discovery an absent recorded file stays `not_found`, a recorded regular file in an ignored directory is
    `authored_preserved` (`excluded-path`), and an `lstat` raising `EACCES` or `UnicodeError` refuses `RESCAN_EXTRACT_FAILED`.
14. Refused surface: a manifest recording a directory artifact, a `volatile` artifact, an artifact at the loaded manifest path, an
    artifact at `runevidence.json`, or an artifact at `runevidence.json.bak.2` refuses `RESCAN_UNSUPPORTED_ARTIFACT`, exit 2,
    with `discover` patched to fail, and no backup. A manifest loaded from `evidence.json` that records `runevidence.json` is
    refused by `is_own_file`; one recording `evidence.json` itself is refused as the loaded path. A manifest `init` wrote
    from an in-root file symlink is refused `RESCAN_UNSUPPORTED_ARTIFACT` at preflight, never `RESCAN_TYPE_CONFLICT` or
    silently dropped.
15. Refused spelling: a path that is absolute, starts `./`, holds `a/./b` or `a/../b`, contains a backslash, holds an
    empty component (`a//b`), ends with `/`, contains U+0000, or fails the `_rescan_key` round trip refuses
    `RESCAN_NONCANONICAL_PATH`, exit 2, before discovery; the canonical spelling loads and merges. The round-trip case is
    a unit test of `_rescan_key`, not a manifest fixture: no ordinary filename reaches it alone.
16. Path key: `./logs/x` and `logs/x` match, separators normalize on Windows alone, and `logs/X` stays a different file
    on POSIX. Record `logs/X`, leave only `logs/x`: `logs/X` is `not_found`, its results `orphaned`, `logs/x` added, no
    digest across the pair; two artifacts with one key refuse `RESCAN_DUPLICATE_PATH`.
17. JSON: one document, no prose, `allow_nan=False`, NaN/Infinity as strings, every array element with `kind` and `id`,
    every count equal to its array length, `metrics.bytes_updated` and `metrics.accepted_values` outside `counts`,
    subset arrays naming stale ids.
18. Own files and excluded paths: load `evidence.json` beside an event file; discovery drops the loaded manifest and
    `runevidence.json.bak.2`, so neither becomes a new artifact. A recorded artifact in an ignored directory is
    `authored_preserved` (`excluded-path`), its results preserved, never `not_found` and never pruned, exit 0.
19. Capability: a class with `supports_rescan_merge = True` and an inherited `schema_for_flags` returning `None`, and a
    class with a real `schema_for_flags` and the flag false, each refuse `RESCAN_NOT_MERGEABLE` separately.
20. Discovered spelling: immediately after discovery and before extraction (patch `extract` to fail), a POSIX
    `logs/notes\v1.txt` and an event file whose name holds a backslash or is not valid UTF-8 refuse
    `RESCAN_NONCANONICAL_PATH`, not `RESCAN_EXTRACT_FAILED`, exit 2, no write, no backup, before any key comparison, id or guard.
21. Vanishing path: discovery lists `logs/events.out.tfevents.2`, removed before the re-`lstat`: the path is dropped from
    extraction, its recorded artifact is `not_found`, its results `orphaned`, exit 0, never `RESCAN_EXTRACT_FAILED`.

## 10. Decisions requested

1. **Targeted value acceptance.** Recommended: global `--accept-values` for v1, with every replaced id reported;
   alternative `--accept-value ID`, safer but a second surface.
2. **Exit code for kept stale results.** Recommended: `0`, with `validate` as the checker; `1` would make a designed
   outcome look like a failed merge and collide with findings.
3. **Manifest size cap.** Recommended: 64 MiB, by `stat` before load and again on the staged text.
4. **Adapter inference.** Recommended: infer `tensorboard` when at least one structured locator is a `tensorboard*`
   kind and the adapter is installed and merge-capable; foreign kinds do not block.
5. **Pinned init texts.** Recommended: leave the delivered refusals alone, since `test_init_backups.py:443-446` and
   `test_migrate_0_5.py:36-40` pin them; mention `rescan` in the guide.

## 11. Non-goals

- No new schema version, locator kind, value kind or finding code; no migration and no repair of an invalid manifest.
- No adoption of renamed or moved files, and no rewrite of artifact paths, not even to canonicalize one.
- No removal of a run or artifact; only an uncited stale result can be pruned, and an orphaned result never is.
- No support for directory or volatile artifacts and no self-tracking: preflight refuses a directory, volatile,
  own-file (the default manifest name and every backup name) or non-canonical artifact, and refuses the loaded manifest
  path wherever it is named; discovery additionally drops it. A recorded regular file that discovery does not yield is
  preserved as `authored_preserved` (`excluded-path`), never dropped.
- No merge unless both capability members are present and `schema_for_flags` returns a version; no new reader, second
  parse or extra verification; no change to `init` without `--force`, `rehash`, `add` or a checker; no `init --json`.
- No kind-coverage preflight, no workspace-wide merge, and no `--volatile`, `--all`, `--name` or `--id` on `rescan`;
  an unselected kind is `out_of_scope`.
