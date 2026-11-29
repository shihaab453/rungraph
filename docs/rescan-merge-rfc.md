# Rescan and merge: accepting new observations without losing authored evidence

Status: DESIGN PROPOSAL. Nothing is implemented.

## 0. Changes in this version

v7.10 refines v7.9. Parity is one exact rule: with `k` the first candidate on `_unique`'s chain that is free in at
least one of the two used sets, the allocated ids agree exactly when `k` is free in both, and otherwise diverge at `k`,
where the route in which `k` is free stops and the other continues; the `foo`/`foo-2`/`foo~` counterexample gives `foo-3`
on rescan and `foo-2` on a fresh `init`, with `foo-3` the first candidate free in both and the differing `foo-2` before
it (4.1). The fixed-id example holds only while that chain agrees, since an evidence or `not_found` id on a candidate
shifts one side (4.1). The held-candidate list is illustrative and gains out-of-scope ids, preserved authored ids
(hand-added runs, csv-file results, results on non-event files, excluded-path artifacts) and orphaned ids, plus a run id
whose event files are gone and a preserved artifact id (4.1). A custom-id result that freed an adapter-shaped id and is
later deleted or re-pointed makes that observation new, so its fixed id names the artifact that took the base and every
run refuses `RESCAN_ID_COLLISION`, with removal of that artifact or a result re-added at the key as the remedies (4.1).
Rescan's used set also holds each slug pass 2 allocated earlier, cited with `init`'s slug allocation, and direction (b)
covers a matched event artifact added by `add` (4.1). The 6.3 error rule names the first line for both first-line-only
texts, `RESCAN_BACKUP_FAILED` reports `backup: null`, and the example digests are elided (6.3); the literal id in test 25
is illustrative (9). `tb/adapter.py` abbreviates `packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py`
and `tb/tests/` that package's tests. No schema, locator kind or value changes; anchors are verified against `main` at
`9ca95e6`.

v7.9 refines v7.8. Fixed hashed ids come from `_run_id`, `_artifact_id` and `_result_id`; `_unique` applies only to
newly allocated non-event slugs; and rescan and `init` give the same suffix only while their used sets agree along
`_unique`'s candidate chain, which they need not, in either direction (4.1). Parity is stated as that chain rule, with
the `foo`/`foo-2`/`foo~` and custom-id examples and with the case where sorting hands the base to a new path and the
suffix to a matched artifact (4.1). Idempotence holds for every run with the same flag set, and every illustrative id in
6.3 carries sixteen hex digits. Slug examples pair each name with the base its path produces: `foo~` has base `foo`,
`logs/notes.txt` has base `logs-notes.txt` (4.1, 9). The hand-edited-locator escape is an authored edit that restores
the id's locator, which is always available, while removal refuses when a claim or relationship cites the result (4.1).
Tests 24 and 26 include a companion event file or pass `--adapter tensorboard`, because inference refuses a manifest
with no `tensorboard*` locator, and test 25 covers the custom-id direction (9). The stale-bytes refusal puts the
delivered sentence alone in `error`, because `ok: false` and exit 2 carry the appended `Nothing was written.` line
(6.3, 7.2). No schema, locator kind or value changes; anchors are verified against `main` at `9ca95e6`.

v7.8 refines v7.7. Anchors are corrected: `_unique` is at `tb/adapter.py:1209-1214`, `save_raw`'s body ends at
`manifest.py:578`, and test 23 says a 3.13+ resolve result does not match the loaded manifest (2.1, 4.1, 9). The
verification plan adds the slug path, a caller-chosen id equal to a new fixed id, and the suffix shifted by a
`not_found` slug (9). `_edit_error` is reused only for the stale-bytes refusal and `RESCAN_WRITE_FAILED` keeps its own
two-line form (2.1, 7.2); the TensorBoard adapter's new capability members are future additions beside its existing
flags, not present today (6.1); the v7.6 three-pass description is marked superseded (below). No schema, locator kind
or value changes; anchors are verified against `main` at `9ca95e6`.

v7.7 refines v7.6. Pass 1 reserves only the fixed hashed ids of entries selected to append, so a matched run,
artifact or result keeps its manifest id without being reserved again, and `RESCAN_ID_COLLISION` fires only when a
new fixed id names an existing manifest entry (4.1). The slug pass reserves each id as `_unique` allocates it, in
sorted discovery order, the order `init` uses, so there is no third pass and the allocation order is `init`'s (4.1).
`save_raw` raises `OSError` and a real write failure can be a subclass such as `PermissionError`; only the
stale-bytes comparison carries the delivered sentence, so that sentence remains the discriminator, and a failing
staged cleanup in `save_raw`'s `finally` can report `RESCAN_WRITE_FAILED` instead of stale bytes with the manifest
unchanged (2.1, 7.2). A repeated fixed id inside one extraction is caught there as `RESCAN_EXTRACT_FAILED`, so
pass 1's repeat clause is unreachable, and test 23 records that on Python 3.13 and later a non-strict resolve may
return a path that does not match the loaded manifest while the post-discovery `lstat` still decides (4.1, 9). No
schema, locator kind or value changes; the anchors of v7.6 still hold.

v7.6 refines v7.5. Identity is fixed as the three passes the adapter's extraction already uses: reserve every
fixed hashed id, allocate the non-event slugs against the manifest's used set plus those reservations, then reserve the
slugs (4.1; this three-pass description is superseded by v7.7's two-pass rule, because pass 2 both allocates and
reserves). `save_raw` raises one plain `OSError` for stale bytes and for a real write failure, so `cmd_rescan`
separates them by the delivered stale-bytes sentence, and `manifest.py` does not change (2.1). Test 23 skips where
`os.symlink` is unavailable or privileged, such as Windows CI, and its recorded variant patches `discover` so the loop
path reaches both the exclusion comparison and the post-discovery `lstat` (9). A non-regular kind is unreported only
while it is already non-regular at discovery, the adapter's used set also accumulates its earlier non-event slugs, and
a detail line is one per entry rather than one per count (4.2, 4.1, 6.3, 9). The resolve-failure note names an embedded
U+0000 for `ValueError` and a lone surrogate for the UTF-8 spelling check, the loaded manifest's own `_real` is never
`None` in practice, and artifact-before-result order can differ from `init` for a filename shaped like a result id,
with the same safe refusal (3, 4.1). No schema, locator kind or value changes.

## 1. Problem and scope

A resumed TensorBoard run adds observations to a folder that already has an authored manifest, and no delivered
command can absorb them. `init --force` regenerates from adapter output (`src/runevidence/cli.py:1464-1489`), backs the
old file up (`cli.py:2775-2813`) and reports the loss afterwards (`cli.py:2895-2927`). `rehash` re-records bytes only;
it refuses an artifact read through a structured locator (`edit.py:250-261`), and `--refresh-locators` refuses a
changed value (`edit.py:462-463`, `545-555`). `add` tracks new files without reading them and refuses a tracked file
(`edit.py:657-753`).

The route that adds observations destroys authored work; the route that preserves it cannot add observations. In scope:
one bounded merge over a manifest whose recorded artifacts are canonical relative file paths with no volatile flag;
TensorBoard first; existing schemas; all-or-nothing writes. Out of scope: renamed files, directory and volatile
artifacts, invalid manifests, migration, workspaces and other adapters.

## 2. Merge model and value matrix

The three surface classes are **observed**, re-derived from bytes (`sha256`, `size_bytes`, every field of a new
entry); **established**, fixed at creation (`artifact.path`, result `id`, their references); and **authored**, written
through `result`, `run`, `artifact`, `evidence` or `relationship` (`authoring.py:101-152`, `262-371`). The merge writes
only observed fields, adds entries only for observations with no key, and preserves every other field verbatim.

### 2.1 The default write set

1. Append runs, artifacts and results the extraction produces and the manifest does not already key.
2. Replace `sha256` and `size_bytes` on a rediscovered same-type **file** artifact when the observed digest or size
   differs, but only when every result whose `artifact_id` names it was examined: its artifact is a parsed event file,
   its locator kind is enabled and its tag is selected. A matched, differing or stale result was examined; an
   `out_of_scope`, `authored_preserved` or `orphaned` result was not. Otherwise the plan refuses
   `changed_digest_conflict`: nothing written, exit 2, and `--accept-digest` accepts the unverified bytes. With no
   results, the digest may be updated. `rehash` will not refresh such bytes without re-verifying each value
   (`edit.py:250-261`, `545-555`), and `validate` reports `hash-mismatch` (`checks/files.py:1298-1330`).
3. Change nothing else, and keep the existing entries and their field order.

`--accept-values` adds a fourth write: replace `value` on an examined result whose key matched and whose recorded value
differs. `--prune-stale` adds a fifth: remove an uncited stale result. `--accept-digest` accepts the unverified bytes of
a `changed_digest_conflict` by writing the observed `sha256` and `size_bytes`.

Reading completes first: discovery, own-file exclusion, the discovered-spelling check, the post-discovery `lstat` and
classification of every recorded path, and extraction (3). The document is then built at the JSON level: `load_raw`
re-parses the snapshot (`manifest.py:539-542`), new entries are appended in writer shape (`artifact_to_dict`,
`manifest.py:468-492`, honoring the presence rules of `model_dump`, `models.py:497-521`). From there exactly one
sequence runs, in the order 7.2 lists the codes:

1. build the document: classify every artifact and result (2.3), attach digests, apply `--accept-values` and
   `--prune-stale`, and compute the report;
2. `validate_manifest` the merged document (`RESCAN_MERGED_INVALID`);
3. check the caps on it (`RESCAN_CAP`, 7.3);
4. stage the text with `dump_raw` and measure its UTF-8 bytes (`RESCAN_STAGED_SIZE`);
5. compare the manifest's current bytes with `loaded.source_bytes` (stale bytes);
6. write the backup (`RESCAN_BACKUP_FAILED`);
7. call `save_raw`, which stages again and repeats the byte comparison immediately before `os.replace`
   (`manifest.py:544-578`) (stale bytes);
8. replace the file (`RESCAN_WRITE_FAILED`).

Steps 7 and 8 both arrive as `OSError`. `save_raw` raises that for the stale-bytes comparison and for a real write
failure, and a real failure can be a subclass such as `PermissionError` from `os.replace` or from the `chmod`/`stat`
pair that precedes it. The stale-bytes comparison is the only failure raised as a plain `OSError` carrying the
delivered sentence (`manifest.py:566-567`), so `cmd_rescan` catches `OSError` and compares `str(exc)` with that
sentence: a match is the stale-bytes refusal, with `code: null` and exit 2, and anything else is
`RESCAN_WRITE_FAILED`.

One cleanup failure reads the same way. `save_raw`'s `finally` unlinks the staged temporary file and re-raises a
cleanup `OSError` only when the replacement was not committed (`manifest.py:570-578`); if the stale-bytes check
already raised and that `unlink` then fails, the cleanup error replaces the stale-bytes sentence, so the run
reports `RESCAN_WRITE_FAILED` rather than stale bytes. The manifest is unchanged either way, and the backup written
at step 6 remains. No new exception type is added, and `manifest.py` does not change.

A refused plan and a dry run create no backup: the backup is written only after the document validates and its text
fits, immediately before the write, with the generation rule of `_backup_existing` (`cli.py:2775-2813`): the first
backup is `runevidence.json.bak` (generation 1), then `.bak.2`, `.bak.3`, and so on (`models.py:99-109`), reusing the
newest generation only when it holds the current bytes as a regular non-alias file. The report's `backup` names the
generation this invocation created or reused and is `null` when none was made. A stale-bytes refusal at step 7 happens
after the backup exists, so it may leave the backup in place; steps 1 to 5 never do.

### 2.2 Value matrix

| Surface | Class | Winner | Reported as |
| --- | --- | --- | --- |
| `project.id/name`, `run.id`, `artifact.id`, `result.id` | established | manifest | never merged |
| `project.description/tags/metadata`, `run.name/started_at/params/metadata/conditions` | authored | manifest | preserved |
| `artifact.path` | established | manifest | match key, never rewritten; one canonical spelling is enforced on recorded paths at preflight and on every discovered path after discovery (3) |
| `artifact.sha256`, `size_bytes` | observed | folder, for a recorded file, when every result was examined | `metrics.bytes_updated`, else `changed_digest_conflict` |
| `artifact.kind/dataset_id/metadata/run_id` | authored | manifest | preserved |
| `result.name` | authored | manifest | preserved; not identity |
| `result.locator/artifact_id/run_id` | established | manifest | part of the key |
| `result.value` | authored and observed | conflict | `changed_conflict` unless `--accept-values` |
| `evidence`, `relationships`, `conditions` | authored | manifest | preserved verbatim |

A matched result keeps its recorded `name` (`tb/tests/test_tensorboard_adapter.py:1207-1224`), and a matched artifact
keeps its manifest `id`: `add` derives a slug id (`edit.py:730`), the adapter hashes the path of an event artifact
(`tb/adapter.py:760-761`) and slugs a non-event one (4.1).
Equality at a matched key uses the exact decoded JSON kind and value, so `5` (int) and `5.0` (float) differ. The only
rule borrowed from `values_match` is its NaN branch, where NaN equals NaN (`checks/results.py:138-144`); its `isclose`
tolerance is never used. Only `results[*].value` may hold the legacy token (`manifest.py:254-283`).

### 2.3 One decision tree, ten classes

No `stale` field and no schema change. This tree is the only precedence: every artifact and result gets exactly one
class, computed and reported, never stored. A result is **examined** only when its artifact is an event file the adapter
parsed (`_tensorboard_path_matches` and the extraction event set), its locator kind is enabled, and its tag is selected
by `--tags`. Every other result is unexamined.

Artifact class, first match wins. Preflight `lstat` is refuse-only (3, step 4): it refuses a recorded non-regular file
and maps an `lstat` error to `RESCAN_EXTRACT_FAILED`, but never decides existence or type. Immediately after discovery,
every recorded and every discovered path is `lstat`ed again, and that state is authoritative. Over the union of recorded
artifacts and discovered files:

(a) a recorded path `lstat`s `ENOENT` at the post-discovery check, a file that vanished after preflight or a case
    variant absent on a case-sensitive filesystem: `not_found` (4.1); a discovered path that vanishes is dropped from
    the extraction set.
(b) a recorded path is non-regular at the post-discovery check, whatever preflight saw: `changed_type_conflict`, no
    claim about a symlink or junction target, never read, dropped from the extraction set. An unrecorded path that is
    non-regular there is neither a conflict nor an addition: it leaves the extraction set and is reported in `skipped`
    with reason `not-a-regular-file`, outside the ten classes. At discovery that path can only be a file symlink, because
    the walker yields only `is_file(follow_symlinks=True)` entries; a path swapped to any non-regular kind before the
    re-check reports the same way, and a FIFO, socket, dangling link or directory that is already non-regular at
    discovery is never discovered at all (3, 4.2).
(c) a regular recorded file discovery did not yield and the path still exists: it sits under an ignored directory
    component, its containing directory link resolved outside the root and was pruned, its directory's `scandir` or
    `resolve` failed, it lies under a parent the process can traverse but not list (execute-only), or it is a spelling
    the walker cannot list separately (a case variant on a case-insensitive filesystem, or a second spelling through a
    directory link the walk stopped at because its resolved path repeated an ancestor on the current branch,
    `checks/files.py:147-152`): `authored_preserved` (`excluded-path`), never pruned, no digest comparison. Absence is
    decided first, so a recorded file under an ignored directory that no longer exists is `not_found` (a). A regular file
    that discovery did not yield, where none of these explains it, appeared during the walk, so it refuses
    `RESCAN_EXTRACT_FAILED`.
(d) rediscovered with a different digest or size and any result on it not examined: `changed_digest_conflict`.
(e) a discovered regular path with no recorded artifact: `added`.
(f) otherwise: `unchanged`, counted in `metrics.bytes_updated` when a digest or size is written.

An `lstat` raising `OSError` or `UnicodeError` other than `ENOENT` refuses `RESCAN_EXTRACT_FAILED` at both points.

Result class, first match wins, after the artifact class:

(a) artifact `not_found`: `orphaned`.
(b) artifact `changed_type_conflict` or `authored_preserved`: `authored_preserved`, with the artifact's reason
    (`type-conflict` or `excluded-path`), never pruned.
(c) locator null, a locator string, a foreign locator kind, or an `artifact_id` the manifest does not hold: `authored_preserved`.
(d) the artifact is not an event file the adapter parsed: `authored_preserved` (reason `not-event-file`), never stale, never pruned.
(e) kind not enabled or tag not selected: `out_of_scope`.
(f) key matched and equal: `unchanged`. (g) key matched and different: `changed_conflict`.
(h) key absent and examined: `stale`; kept, or removed when `--prune-stale` is set and it is uncited, and cited when a
    claim or relationship names it.

An appended run is `added`, and so is a produced observation with no recorded result key. The ten primary classes are
`added`, `unchanged`, `changed_digest_conflict`, `changed_type_conflict`, `changed_conflict`, `not_found`, `orphaned`,
`out_of_scope`, `authored_preserved` and `stale`. `skipped` is a report list and count, not a class: it holds the
unrecorded non-regular paths removed from the extraction set, a file symlink at discovery or a path that later swaps to
any non-regular kind (3). `refused_cited` is the cited subset of `stale`; `pruned` is its
removed subset, disjoint from the kept results. Neither is a class, and neither enters `counts`; the `stale` array lists
every stale result once with `"pruned": true` when removed.

## 3. Reader and re-extract profile

`rescan` uses the delivered reading surface (`cli.py:1464`, `cli.py:1482-1488`):

```text
adapter.discover(root),  then  drop own files: loaded manifest path, backup generations, resolved-equal paths,
    is_own_file (a candidate `_real` cannot resolve stays),  then  check every remaining discovered spelling,
    then  re-lstat every recorded path and every discovered path,
    then  adapter.extract(root, discovery, project_id=..., project_name=..., tag_filter=..., include_*=...)
```

Exclusion precedes the spelling check, so a custom-named manifest or a backup generation is dropped before it could be
refused as non-canonical. `extract` is never called on an empty extraction set: the delivered `extract` raises
`AdapterError` when discovery holds no paths (`tb/adapter.py:229-234`).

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
   the default `runevidence.json` name and every backup name at the root. The recorded-path comparison uses `_real` too,
   so a path it cannot resolve has no own-path match and the `lstat` below decides it; the loaded manifest's own
   `_real` is never `None` in practice, because that path was `stat`ed and loaded, so only a recorded candidate can
   lose its key. Refuse `RESCAN_NONCANONICAL_PATH` unless every recorded `artifact.path` is a canonical relative path:
   `/`-separated, without backslash or U+0000, with no empty component (`a//b`), trailing `/`, leading `./`, `.`/`..`
   component, or drive or absolute prefix, valid UTF-8 (no lone surrogates), and satisfying `_rescan_key(path) == path`;
   nothing is rewritten for the caller. Then `lstat` every recorded path, for refusal only: a symlink, directory, FIFO,
   socket or other non-regular file refuses `RESCAN_UNSUPPORTED_ARTIFACT` (an `init`-recorded file symlink must not
   become a false type change), and any `OSError` or `UnicodeError` refuses `RESCAN_EXTRACT_FAILED`; `ENOENT` is not a
   refusal and decides nothing (2.3).
5. **Tags**: compile every `--tags` pattern with `TagFilter`; an `InvalidTagPattern` refuses `RESCAN_INVALID_TAGS`
   before discovery (`cli.py:1458-1462`).
6. **Existing caps**: refuse if the manifest already exceeds a cap in 7.3.

Reading inherits every delivered bound (7.3). `discover` materializes a sorted list, so memory is O(files); extraction
reads event files through the delivered protected snapshot. A non-event file's digest and size come from separate stats,
so a mid-scan change can mix moments.

**Discovery and own files.** `discover` yields the sorted in-root regular-file list, where a file symlink counts as a
regular file. Own-file exclusion then drops four things before any further check: the loaded manifest path as it was
loaded, every backup generation name at the root (`backup_generation`, `models.py:103-109`), every candidate whose
resolved path equals the resolved loaded manifest, and every candidate `is_own_file` accepts (`models.py:111-115`), the
default `runevidence.json` and every root backup name. `is_own_file` is repeated here rather than trusted from
`discover`: the delivered adapter filters it (`tb/adapter.py:207`), but exclusion must also hold for an adapter that does
not, and a custom-named manifest is dropped by the loaded-path rule, not by `is_own_file`.

Resolution is only a comparison key, so it runs through the delivered `_real` helper (`checks/files.py:51-59`), the same
one `_within` uses: it catches `OSError`, `ValueError` and `RuntimeError`, returns `None` when the physical path cannot
be known, and `normcase`s the result, so it folds case on Windows alone. On Python 3.10 to 3.12, `Path.resolve()` raises
`RuntimeError` for a symlink loop rather than `OSError`, and a non-strict resolve does not raise for a missing path, so
the only failures are a loop and a spelling `resolve` cannot encode, an embedded U+0000, which raises `ValueError`; a
lone surrogate in a name that exists is carried through `os.fsencode`'s surrogateescape and resolves, so the UTF-8
spelling check refuses it rather than `_real`. `None` means there is no comparison key: the candidate stays in the
extraction set and the post-discovery `lstat`, which does not follow the final link, decides it (2.3). An `lstat`
`ENOENT` drops it; anything else non-regular is `skipped` when unrecorded and `changed_type_conflict` when recorded.
Nothing in own-file exclusion refuses.

**Spelling, then state.** Check every remaining discovered spelling with the step-4 rule; a non-canonical name,
including a POSIX backslash or one not valid UTF-8, refuses `RESCAN_NONCANONICAL_PATH` before `extract` and before the
adapter's `_refuse_paths` guard (`tb/adapter.py:730-741`) can turn the same name into `RESCAN_EXTRACT_FAILED`. Then
`lstat` every recorded path and every discovered path, and classify from that state (2.3): `ENOENT` drops a path and its
recorded artifact is `not_found`; a non-regular path is dropped, a recorded one becomes `changed_type_conflict` and an
unrecorded one is `skipped` (a file symlink at discovery, or any non-regular kind it swaps to before the re-check);
another error refuses `RESCAN_EXTRACT_FAILED`; regular recorded paths classify normally, including one that was `ENOENT`
at preflight; the rest of the discovered regular paths are read. An empty extraction set still classifies, so it writes
nothing but is never a silent no-op.

`--tags` selects what extraction produces, so it must not mean "everything else was removed": a result whose tag or
kind the flags do not select is `out_of_scope`, preserved and counted, not `stale`. A 0.8 image manifest rescanned
with `--include-images` alone keeps its schema and reports its audio results as `out_of_scope`.

## 4. Identity and ordering

### 4.1 The path key

Every recorded `artifact.path` is canonical before the merge starts (3, step 4), so one spelling names one file entry.
Both sides of a match go through `_rescan_key(path)`, a new helper in `rescan.py`: it strips a leading `./`, folds `\`
to `/` on Windows alone, and never folds case (on POSIX a backslash is an ordinary name byte). It is not
`_key(_on_disk(root, artifact))`: `_on_disk` runs `_norm`, which folds backslashes on every platform
(`edit.py:132-141`), and `_key` case-folds through `normcase` (`edit.py:144-147`).

Recorded and extracted paths key through `_rescan_key`, so a matched artifact's results align on one spelling, and key
equality is exact spelling identity: digest attachment needs no second rule, and no inode is consulted. The delivered
walker follows an in-root directory link (`checks/files.py:115-117`, `222-232`), so two spellings can name one inode; it
stops only at a resolved directory that repeats an ancestor on the current branch (`checks/files.py:147-152`), which cuts
a cycle but not a second branch to one inode, and rescan never deduplicates by inode. On a case-sensitive filesystem,
when only a case variant exists on disk, the recorded spelling is `not_found` with `orphaned` results; on a
case-insensitive filesystem the variant is a regular file discovery did not yield, so it is `authored_preserved`
(`excluded-path`). Either way the disk spelling is added with its own id, no digest crosses the pair, and a later rescan
keeps the old spelling out of the match.

The same rule covers every discovered path after own files are dropped (3) and before identity: a non-canonical spelling
cannot equal a canonical recorded path, so it could only be added, and it refuses `RESCAN_NONCANONICAL_PATH` before
extraction or any write, so a run never writes a manifest its next run refuses. A POSIX backslash name and a name that is
not valid UTF-8 are the reachable cases, and either check precedes the adapter's own guard.

Two recorded artifacts with one key refuse `RESCAN_DUPLICATE_PATH`; two results with one observation key refuse
`RESCAN_DUPLICATE_KEY`. The recorded `artifact.path` is never rewritten. The observation key is
`(_rescan_key(artifact.path), locator.kind, locator.tag, locator.step, locator.occurrence, getattr(locator, "element",
0))`, with the matched artifact's recorded path on both sides. The result `id` is not part of it: `result add` accepts a
caller-chosen id (`authoring.py:82-98`) and an id embeds the run id and adapter artifact id (`tb/adapter.py:764-788`).

Runs match by `run.id`; a hand-added run for a discovered folder stays separate, and its name collision is a note. A new
result takes the adapter's id, but its `artifact_id` and `run_id` are the matched artifact's manifest values. A new
artifact path may add the adapter run; a matched path does not, except when it records no `run_id`. An artifact for a
discovered event file takes the adapter's hashed id (`tb/adapter.py:756-788`). Extraction also emits an artifact for
every non-event regular file, with `_unique(valid_slug(rel), used)` (`tb/adapter.py:427-434`, `1209-1214`), derived
against the adapter's extraction-local `used` set, which starts as `{project_id}` and holds this extraction's run,
event artifact and result ids (`tb/adapter.py:282-304`); `_unique` adds each candidate it allocates
(`tb/adapter.py:1213`), so that set also holds every non-event slug it has already returned. Rescan re-derives such an
id against the manifest's used set with `add`'s rule (`edit.py:678-684`, `730`), the ids the loaded manifest already
holds: its project, run, artifact, result and evidence ids. The two sets answer different
questions: the adapter's is "free in this extraction", the manifest's is "free in the manifest being written". Rescan
allocates in two passes, both before any append, so a slug can never take a fixed id:

1. Reserve the fixed hashed id of every entry selected to be appended, and only those: each appended run id, each
   appended event artifact id and each appended result id (`tb/adapter.py:286-304`). A matched run, artifact or
   result already holds its id in the manifest, keeps it, and is not reserved again. Reserving a matched id and
   then testing it against the manifest would name its own existing entry and make every ordinary rescan refuse
   with `RESCAN_ID_COLLISION`. A new fixed id that names an existing manifest entry refuses `RESCAN_ID_COLLISION`; a
   matched entry's own id is not a collision. A repeated fixed id inside one extraction never reaches this pass:
   extraction records it against its own `used` set (`_record_reservation`, `tb/adapter.py:1092-1096`), and
   `_State.raise_first` (`tb/adapter.py:717-721`) turns the recorded collision into `RESCAN_EXTRACT_FAILED`, so
   the repeat clause is unreachable.
2. Allocate each appended non-event artifact's slug id in sorted discovery order, the order `discover` returns and
   `init` allocates, against the manifest's used set plus every pass-1 reservation, with
   `_unique(valid_slug(rel), used)`. `_unique` adds each candidate to the set as it allocates it
   (`tb/adapter.py:1209-1214`), so a later slug never reuses an earlier one and no separate reservation pass
   exists. Every candidate the two routes share is already in the set, so `_unique` suffixes past it in both; the two
   sets need not agree, and the next paragraph fixes exactly where they differ.

Fixed hashed ids come from `_run_id`, `_artifact_id` and `_result_id`, which derive them from the run, the artifact
path or the observation key (`tb/adapter.py:756-788`); a matched entry keeps its manifest id; and `_unique` applies
only to newly allocated non-event slugs. A second rescan with the same flag set over the merged document reproduces
every id the first one wrote. Rescan and `init` give the same suffix by one candidate-chain rule: `_unique` returns the
first candidate its own set does not hold, walking `base`, `base-2`, `base-3` and so on (`tb/adapter.py:1209-1214`), so
each route stops at the first candidate free in its own set. Rescan's set is the loaded manifest's ids, its project,
run, artifact, result and evidence ids, plus the pass-1 reservations and each slug pass 2 has already allocated
(`tb/adapter.py:1209-1214`); `init`'s is the extraction's, the project id and its own run, event artifact and result
ids plus each slug it allocated earlier in the same pass (`tb/adapter.py:282-304`, and the slug allocation at
`tb/adapter.py:427-434`). The sets differ in both directions, for example:

(a) The manifest holds a candidate a fresh extraction lacks: an evidence id, which `extract` never emits; the id of an
    artifact that is now `not_found`, whose file is gone; the slug of an existing non-event artifact; the id of a stale
    result, whose key is no longer observed; the custom id of a matched result, which no extraction allocates; the id of
    an `out_of_scope` result, which these flags did not select; the id of a preserved authored entry, such as a
    hand-added run, a csv-file result, a result on a non-event file, or an artifact preserved as `authored_preserved` on
    an excluded path; the id of an `orphaned` result, whose artifact is gone; and the run id of a folder whose event
    files are gone.
(b) A fresh extraction reserves an adapter-shaped id the manifest lacks: a matched entry whose manifest id is a
    caller-chosen custom id leaves that id free, so extraction reserves it for its own result and rescan does not; and
    a matched event artifact originally added by `add` keeps a slug id and leaves its adapter-shaped id free, so
    extraction reserves that id for its own event artifact.

Let `k` be the first candidate on `_unique`'s chain that is free in at least one of the two used sets. The two
allocated ids agree exactly when `k` is free in both sets; otherwise they diverge at `k`: the route where `k` is free
stops there, and the other continues. With a manifest that holds `foo` and a folder that still holds `foo`, a new root
file named `foo~`, whose `valid_slug` base is also `foo` (`adapters/generic.py:33-41`), takes `foo-2` on rescan and on a
fresh `init`, because both sets hold `foo` and `k` is `foo-2`, free in both. With `foo` held only by the manifest, as a
`not_found` artifact or a stale result id, rescan still gives `foo~` `foo-2`, and a fresh `init` over the same folder
gives it `foo`: `k` is `foo`, free in `init` alone. When both sets hold `foo` and only the manifest also holds `foo-2`,
rescan gives `foo~` `foo-3` and a fresh `init` gives it `foo-2`: `k` is `foo-2`, free in `init` alone, so the two diverge
there, and `foo-3` is the first candidate free in both sets, with the differing `foo-2` before it. The custom-id
direction mirrors that: an observation's adapter-shaped id is `tb-res-1f2e3d4c5b6a7089`, and its matched manifest
result was authored with the custom id `loss-custom`; a new root file named `tb-res-1f2e3d4c5b6a7089` takes that base on
rescan, because the manifest holds `loss-custom` and not the adapter id, while a fresh `init` reserves the adapter id for
its own result before it allocates any slug and gives the file `tb-res-1f2e3d4c5b6a7089-2`. Order can move the suffix
too: a matched artifact `logs-notes.txt` keeps that id, and a new `logs notes.txt`, which shares the base
`logs-notes.txt` and sorts before it, takes `logs-notes.txt-2` on rescan, while a fresh `init` allocates
`logs notes.txt` first and gives the suffix to the artifact it emits for `logs/notes.txt`, which sorts after it, so the
two swap. Listing order still differs from `init` in the artifact-before-result case below (4.3).

Only a new fixed id can trigger `RESCAN_ID_COLLISION`, and only when it names an existing manifest entry. The slug
allocation never collides, because `_unique` suffixes until a candidate is free. A new non-event artifact carries no
results, as `add` leaves it. The merged document lists artifacts before results (4.3), which can put a non-event entry
ahead of a result with a similar id, but the two passes run before any append and do not depend on that order: a
non-event file whose name is shaped like a result id, such as `tb-res-0a1b2c3d4e5f6a7b`, takes the `-2` suffix when
that id is already in the used set, as a pass-1 reservation when the result is appended or as its manifest id when a
matched result holds it, exactly as `init` allocates it only while the candidate chain agrees, since an evidence or
`not_found` id on a candidate shifts one side; where the fixed id instead names a different manifest entry, the run
refuses `RESCAN_ID_COLLISION` instead of writing a duplicate. A hand-edited result can make that refusal permanent: if
it keeps an id that no longer matches its locator, a new observation at the old key hashes to that same id, which names
the existing entry, so every rescan refuses `RESCAN_ID_COLLISION`; the refused plan is safe (nothing is written), and
the fix is an authored result edit that restores the locator the id was derived from, so the new observation matches
that entry instead of colliding with it. The custom-id route has the mirror trap: if a result that freed an
adapter-shaped id is later deleted, or edited to a new locator, the observation at the adapter's key becomes new, and
its fixed id names the artifact that took the base, so every later run refuses `RESCAN_ID_COLLISION`; the remedies are
`artifact remove` of that artifact, or re-adding a result at that key so the observation matches again. A result edit
that restores a locator is always available, where removal is not: `remove_result` refuses while a claim or relationship
cites the result (`authoring.py:319-322`), so the citation must be edited first. Table 4.2 gives no automatic remedy.
The tree in 2.3 classifies by artifact first, so a result whose artifact is `not_found` is `orphaned` whatever its
locator kind; a csv-cell result on a TensorBoard rescan is `authored_preserved` only while its artifact is present, and
`orphaned` and never pruned once it is missing.

### 4.2 Worked conflict matrix

| Case | Classification | Default | Opt-in | Exit |
| --- | --- | --- | --- | --- |
| Resumed run writes a second event file in the same folder | same run, new path, all new keys | added, old results unchanged | none | 0 |
| Same event file grew (new tags or steps) | every result examined, digest differs | added + `bytes_updated` | none | 0 |
| Bytes changed under an unexamined result | digest cannot be rewritten safely | `changed_digest_conflict`, no write | `--accept-digest` | 2, then 0 |
| Value changed at an existing key | key matches, value differs | `changed_conflict`, no write | `--accept-values` | 2, then 0 |
| Event inserted or deleted before an occurrence | key names another record or vanishes; locators are positional (`edit.py:570-574`) | `changed_conflict` or `stale` | `--accept-values` or `--prune-stale` | 2 or 0 |
| A tag or step disappeared | key absent, result examined | `stale`, kept, reported | `--prune-stale` | 0, or 2 if cited |
| A removed result is cited | key absent, cited | `stale`, listed in `refused_cited`, kept | none; prune refuses | 2 with `--prune-stale` |
| A recorded result sits on a non-event file, or its tag or kind is not selected | not compared | `authored_preserved` or `out_of_scope`, kept | none | 0 |
| File renamed or moved | old path not rediscovered | old artifact `not_found`, results `orphaned`, new added (new run on move) | none | 0 |
| `logs/X` is recorded and only `logs/x` is on disk | case variant, never a match | `logs/X` `not_found` (case-sensitive filesystem) or `authored_preserved` (case-insensitive disk), its results `orphaned` or preserved, `logs/x` added, no digest carried over | none | 0 |
| A directory, symlink, FIFO or socket sits at a recorded file's path | recorded non-regular at preflight; the path changed after preflight | `RESCAN_UNSUPPORTED_ARTIFACT` before discovery; `changed_type_conflict` if it appears after preflight | none on disk; `artifact remove --with-results` when no claim cites its results | 2 |
| A discovered file vanishes before the re-check | `lstat` `ENOENT` after discovery | dropped from extraction; its recorded artifact, if any, `not_found` | none | 0 |
| An unrecorded in-root symlink to a regular file is discovered | not a recorded artifact | dropped from extraction, reported in `skipped` (`not-a-regular-file`), nothing added; a FIFO, socket, dangling link or directory that is already non-regular at discovery is never discovered or reported, while one swapped in before the re-check is reported in `skipped` | none | 0 |
| A recorded regular file still exists but discovery did not yield it | ignored directory, pruned out-of-root link, failed `scandir` or `resolve`, execute-only parent, or an alias spelling | `authored_preserved` (`excluded-path`), kept | none | 0; `RESCAN_EXTRACT_FAILED` when no such reason exists |
| A recorded artifact is the loaded manifest, an own-file name, a backup generation, a directory or a volatile file, or its path is not canonical | refused surface | refuse before discovery | none; `artifact remove --with-results` when results reference it and nothing cites them; `rehash` only for bytes | 2 |

`init --force --accept-loss` is not a route here: `init` still refuses a 0.5 to 0.11 manifest (7.1). The escape hatch is
an authored `artifact remove`, which needs `--with-results` when results reference the artifact and still refuses while
a claim or relationship cites one, or `rehash` and `--refresh-locators` for changed bytes or locators. Neither remedies
a directory, volatile, own-file or non-canonical artifact.

### 4.3 Ordering

New entries are appended deterministically: runs by id, artifacts by `_rescan_key(path)`, results by
`(_rescan_key(artifact path), locator.kind, tag, step, occurrence, element)`; discovery order cannot affect output, as
the adapter already guarantees (`tb/tests/test_tensorboard_adapter.py:1191-1204`), and existing entries stay in place.
Runs are listed before artifacts, and artifacts before results, in `added` and in the text detail lines; an appended run
is one `added` entry with kind `run`.

## 5. Checker and consumers

No checker change is proposed: `validate` keeps its meaning, reporting stale results as the existing `locator-mismatch`
and `result-value-mismatch` (`checks/results.py:525-575`), a kept digest as `hash-mismatch`
(`checks/files.py:1298-1330`), and missing artifacts as missing files. `check_graph` is reused as `rehash` uses it
(`checks/graph.py:133-145`, `407-446`; `edit.py:412-416`); `inspect`, `report`, `db_export`, the workspace reader, `add`,
`rehash` and `--refresh-locators` are unchanged. The gate is structural: `validate_manifest` accepts the merged document,
not that every kept value still matches the folder; `validate` is that authority.

## 6. Adapter and CLI

### 6.1 Capability

`Adapter` gains two optional protocol members with defaults, `supports_rescan_merge: ClassVar[bool] = False` and
`schema_for_flags(self, **flags) -> Optional[str]` returning `None`, beside the `ClassVar` precedent
(`src/runevidence/adapters/base.py:68-69`) and the optional summary protocol (`base.py:79-93`).

The gate is an AND: the flag is true **and** `schema_for_flags(**flags)` returns a non-None version. A class with the
flag but an inherited `None`, or a method returning a version with the flag false, is not merge-capable and refuses
`RESCAN_NOT_MERGEABLE`; the two failures are tested separately. The TensorBoard adapter would set both beside its
existing capability flags (`tb/adapter.py:190-199`), and its `schema_for_flags` returns the version its flag ladder
already selects (`tb/adapter.py:237-263`), which `extract` calls too.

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
report. `--adapter` defaults to inference from one `tensorboard*` structured locator plus an installed merge-capable
adapter, and foreign kinds do not block.

### 6.3 Output and exit codes

```text
Rescanned /lab/runs with tensorboard (schema 0.5)
  3 added, 4 unchanged, 1 changed, 1 digest conflict, 0 type conflicts, 1 stale (0 pruned, 1 cited),
  1 out of scope, 1 orphaned, 1 authored-preserved, 1 not found, 1 skipped
  + run tb-run-7c1d2e3f4a5b6071 (logs-2)
  + tb-art-9f8e7d6c5b4a3021 logs-2/events.out.tfevents.1
  + tb-res-0a1b2c3d4e5f6071 loss @ 5 (logs-2/events.out.tfevents.1)
  ! tb-res-4d5e6f708192a3b4 val_loss @ 3: recorded 0.5, observed 0.42 (accepted)
  artifact logs/events.out.tfevents.2: sha256 1a2b... -> 3c4d..., 4096 -> 8192 bytes
    (digest accepted; 1 result was not compared)
  ~ tb-res-77889900aabbccdd acc @ 1: no longer observed (cited by claim-baseline)
  = tb-res-3333333344445555 val_acc @ 2: tag not selected (preserved)
  o tb-res-6a7b8c9d0e1f2031 loss @ 1: artifact no longer in the folder (kept)
  = tb-res-5555555566667777 acc @ 1: not an event result (preserved)
  ? tb-art-6f7a8b9c0d1e2f30 logs/events.out.tfevents.1: no longer in the folder (kept)
  - logs/linked-events: not a regular file (skipped)
Re-read these claims; they rest on what changed: claim-baseline
Wrote /lab/runs/runevidence.json
Next: runevidence validate /lab/runs
```

Detail lines may name ids, paths and recorded and observed values. Guidance, meaning advice about what to do next,
appears only on the `Next:` line and in the user guide (`cli.py:1976`). A dry run prints the same report, then the
delivered `Dry run: nothing was written.` line (`cli.py:1969`) in place of `Wrote` and `Next:`.

`--json` prints one document and no prose. Each of the ten classes carries a count and an array, and `skipped` carries a
count and a list outside the ten classes; every count in `counts` equals its array length. Every class and metric array
element carries `kind` and `id`, and a `skipped` element carries `path` and `reason`. `metrics.bytes_updated` is every
digest write, including an accepted `changed_digest_conflict`, and `metrics.accepted_values` is every replaced value;
both are metrics with their own arrays, so summing the classes never double-counts a write. `refused_cited` and `pruned`
repeat stale ids as subset views and are not counts. `cited_by` uses bare ids, with a relationship citation written
`relationship:<index>`. Non-finite numbers (`NaN`, `Infinity`, `-Infinity`) are encoded as strings and dumped with
`allow_nan=False`, with digests elided to their first four hex digits in this example:

```json
{"format": "runevidence-rescan-v1", "version": "0.1", "ok": true, "exit_code": 0, "dry_run": false,
 "manifest": "runevidence.json", "adapter": "tensorboard", "schema_version": "0.5", "wrote": true,
 "backup": "runevidence.json.bak.3",
 "counts": {"added": 3, "unchanged": 4, "changed_conflict": 1, "changed_digest_conflict": 1,
            "changed_type_conflict": 0, "stale": 1, "out_of_scope": 1, "orphaned": 1, "authored_preserved": 1,
            "not_found": 1, "skipped": 1},
 "added": [{"kind": "run", "id": "tb-run-7c1d2e3f4a5b6071", "name": "logs-2"},
           {"kind": "artifact", "id": "tb-art-9f8e7d6c5b4a3021", "path": "logs-2/events.out.tfevents.1"},
           {"kind": "result", "id": "tb-res-0a1b2c3d4e5f6071", "name": "loss @ 5"}],
 "unchanged": [{"kind": "result", "id": "tb-res-1111111122223333"},
               {"kind": "result", "id": "tb-res-2222222233334444"},
               {"kind": "artifact", "id": "tb-art-2b3c4d5e6f708192"},
               {"kind": "artifact", "id": "tb-art-5e6f7a8b9c0d1e2f"}],
 "changed_conflict": [{"kind": "result", "id": "tb-res-4d5e6f708192a3b4", "recorded": 0.5,
                       "observed": 0.42, "accepted": true}],
 "changed_digest_conflict": [{"kind": "artifact", "id": "tb-art-44f0a1b2c3d4e5f6",
                              "outside": ["tb-res-3333333344445555"], "accepted": true}],
 "changed_type_conflict": [], "pruned": [], "stale": [{"kind": "result", "id": "tb-res-77889900aabbccdd",
   "cited_by": ["claim-baseline"], "pruned": false}],
 "refused_cited": [{"kind": "result", "id": "tb-res-77889900aabbccdd", "cited_by": ["claim-baseline"]}],
 "out_of_scope": [{"kind": "result", "id": "tb-res-3333333344445555", "reason": "tag-not-selected"}],
 "orphaned": [{"kind": "result", "id": "tb-res-6a7b8c9d0e1f2031"}],
 "not_found": [{"kind": "artifact", "id": "tb-art-6f7a8b9c0d1e2f30"}],
 "authored_preserved": [{"kind": "result", "id": "tb-res-5555555566667777", "reason": "not-event-file"}],
 "skipped": [{"path": "logs/linked-events", "reason": "not-a-regular-file"}],
 "metrics": {"bytes_updated": [{"kind": "artifact", "id": "tb-art-44f0a1b2c3d4e5f6",
                                "sha256": ["1a2b...", "3c4d..."], "size_bytes": [4096, 8192]}],
             "accepted_values": [{"kind": "result", "id": "tb-res-4d5e6f708192a3b4",
                                  "recorded": 0.5, "observed": 0.42}]},
 "claims_at_risk": ["claim-baseline"], "notes": []}
```

The error document is the same envelope with `ok: false`, `wrote: false`, `backup` naming the generation this
invocation created or reused or `null` when none was made (the step-5 comparison, `RESCAN_BACKUP_FAILED`, whose backup
did not complete, and every pre-backup refusal report `null`; the step-7 stale-bytes refusal, whose comparison runs
inside `save_raw`, `manifest.py:566-567`, and `RESCAN_WRITE_FAILED` both run after the backup and name it), `code` set
to the 7.2 `RESCAN_*` key, to `BUSY` or `LOCK_UNAVAILABLE` for an admission refusal, or to `null` for the delivered
stale-bytes refusal, and arrays computed so far. `error` is the printed sentence after its label, after `ERROR: ` for a
`RESCAN_*` line and after `ERROR (BUSY): ` or `ERROR (LOCK_UNAVAILABLE): ` for an admission refusal, which keeps its
delivered labeled text on stdout but is not a `RESCAN_*` line, so `BUSY` carries `another RunEvidence writer is
updating the manifest. Nothing was written.` `RESCAN_WRITE_FAILED` is the only two-line `RESCAN_*` text, and `error`
carries only its first line, after `ERROR: `, dropping the second sentence because `backup` already names the
generation. The stale-bytes refusal is the other first-line-only case: `error` is the delivered `Manifest changed since
it was loaded. Review the current manifest and retry.` alone, without the `Nothing was written.` line that `_edit_error`
appends, because `ok: false` and exit 2 already carry it. A type conflict under `--dry-run` is reported this way:
`ok: false`, `code` `RESCAN_TYPE_CONFLICT`, the computed `changed_type_conflict` array, exit 2.

Exit codes reuse the delivered constants (`src/runevidence/checks/__init__.py:46-48`): `0` when the merge wrote, when a
dry run validated, or when nothing needed writing; `2` for a refusal, an unaccepted value or digest conflict, a type
conflict, or an I/O or validation error. A real run with stale or orphaned results but no conflict exits `0`. A no-op
prints the text below, exits 0, reports `backup: null`, creates no backup and never calls `save_raw`:

```text
Rescanned /lab/runs with tensorboard (schema 0.5)
  Nothing to merge: 0 added, 337 unchanged, 0 changed, 0 digest conflicts, 0 type conflicts, 1 stale (0 pruned, 0 cited), 1 out of scope, 1 orphaned, 1 authored-preserved, 1 not found, 1 skipped
  ~ tb-res-77889900aabbccdd acc @ 1: no longer observed
  = tb-res-3333333344445555 val_acc @ 2: tag not selected (preserved)
  o tb-res-6a7b8c9d0e1f2031 loss @ 1: artifact no longer in the folder (kept)
  = tb-res-5555555566667777 acc @ 1: not an event result (preserved)
  ? tb-art-6f7a8b9c0d1e2f30 logs/events.out.tfevents.1: no longer in the folder (kept)
  - logs/linked-events: not a regular file (skipped)
The manifest is unchanged and no backup was made
Next: runevidence validate /lab/runs
```

One rule covers both summaries, the real run above and this no-op, and fixes the count and detail order together.
`added`, `unchanged`, `changed`, digest conflicts and type conflicts always appear; `stale`, `out_of_scope`, `orphaned`,
`authored_preserved`, `not_found` and `skipped` follow, each only when nonzero, in that order. Every nonzero conditional
count prints one detail line per entry, and the lines follow the same order as the counts, so no group's detail precedes
a group counted before it. No elision exists in v1: a nonzero conditional count with no line is a defect, not a marker,
so the no-op above lists all six of its conditional groups. `unchanged` prints no detail line. Within `added` the order is
runs, then artifacts, then results (4.3). `changed_type_conflict` is always `0` in a successful report because a recorded
path that is non-regular refuses `RESCAN_TYPE_CONFLICT` before anything is written, so only an error document, such as
the dry-run case above, carries a nonzero array.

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
(`manifest.py:544-578`); the check narrows but does not eliminate the race with an uncooperative writer. The payload is
serialized exactly as `dump_manifest` does (`manifest.py:494-501`): `model_dump(mode="json", exclude_defaults=False)`
(which carries `schema_version`) with `artifact_to_dict` per artifact, then `dump_raw`, so the output bytes do not
change and only the expected-bytes comparison is added. For a file that does not load, `expected_bytes` is the bytes
hashed for the report; a new file keeps `save_manifest`'s create path.

Fallout in delivered tests and docs: every `init --force` over a non-empty fixture needs `--accept-loss` or an emptied
fixture (`tests/test_init_backups.py`, `tests/test_edit.py:127`, `tests/test_dogfood_mlp_regressions.py:144/154/164`,
`tests/test_dogfood_regressions.py:90`, and the `make_exp` fixtures in `tests/test_cli_writer_admission.py`).
`tests/test_edit.py:104` ignores its exit code, so it must pass the flag and assert the acknowledged write, and `:133`
needs it separately. Line 189 of `tests/test_cli.py` has an empty loss report and passes; line 206 fails at extraction.
`WRITERS`, `writer_argv` and `writer_exp` gain `rescan` over a 0.5 TensorBoard fixture that forces a write, and the
unparseable-file and exact-text loss assertions change; `test_init_force_holds_the_lock_across_backup_and_save`
(`tests/test_cli_writer_admission.py:1287-1309`) patches `cli.save_raw`. Both historical projections in
`tests/test_experimental_cli_parser_contract.py:292` and `:294` need `rescan`. The README "Backups from `init --force`"
prose and `docs/adapters.md` must name `--accept-loss`. The delivered parser has no `--accept-loss`, so this slice
introduces the collision: on `init`, `--a` is ambiguous between `--adapter` and `--accept-loss`, while `--ac` and `--ad`
resolve uniquely; on `rescan`, `--accept-values` and `--accept-digest` make `--a` and `--ac` ambiguous too.

### 7.2 Fixed texts, streams and precedence

Every rescan-specific refusal is one fixed, value-free line in rescan's own style, each ending `; nothing was written`,
the same shape as the adapter's fixed messages (`tb/adapter.py:139-151`); rescan never echoes adapter text. All rescan
text goes to stdout; stderr stays empty, and `--json` prints only the document. The include-capability refusal maps
here too, so no adapter name, path or adapter text is echoed. The table groups texts for reading; it is not precedence,
which the numbered order below fixes.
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
RESCAN_WRITE_FAILED (two lines, the only exception):
    ERROR: could not write <manifest>: <reason>
    <manifest> was not replaced. Its previous contents are also saved in <backup>.
```

Discovery can raise `ScanLimitError` (`checks/files.py:35`) directly, which maps to `RESCAN_SCAN_LIMIT`. The delivered
TensorBoard adapter instead catches it inside `discover` and raises `AdapterError` (`tb/adapter.py:204-210`), so
`RESCAN_SCAN_LIMIT` is unreachable for that adapter and its scan-limit failure maps to `RESCAN_EXTRACT_FAILED`; the key
stays for adapters that let `ScanLimitError` escape. Every other failure of discovery, the preflight or post-discovery
checks or extraction maps to `RESCAN_EXTRACT_FAILED`, including an `lstat` error other than `ENOENT` (`OSError` or
`UnicodeError`), an unexplained non-yield of a recorded regular file, and an include-capability refusal; rescan does not
parse adapter text. Own-file exclusion contributes no code: `_real` turning a `RuntimeError`, `OSError` or `ValueError`
into `None` is not a failure, and the candidate stays in the extraction set for the post-discovery `lstat` (3).
`InvalidTagPattern` maps to `RESCAN_INVALID_TAGS`, compiled before discovery. A tag budget that surfaces alone arrives as
the bare `TagPatternTooExpensive` (`tag_filter.py:39`)
re-raised by `_State.raise_first` (`tb/adapter.py:717-721`), not `AdapterError`, so `cmd_rescan` catches it separately and
maps it to `RESCAN_EXTRACT_FAILED`; when extraction also records a profile failure, the profile text wins, because the
adapter ranks `_PROFILE` above `_EXPENSIVE` (`tb/adapter.py:182-187`). A `ValidationError` maps to `RESCAN_MERGED_INVALID`;
one code wins, the first condition below is the only line printed, matching 2.1:

1. admission: `BUSY` or `LOCK_UNAVAILABLE` (the two literal `code` keys), before load;
2. `MISSING_MANIFEST`, then the pre-load `SIZE`, then `LOAD_FAILED`;
3. adapter: `ADAPTER_UNKNOWN`, `ADAPTER_INFERENCE`, `NOT_MERGEABLE`;
4. `SCHEMA_MISMATCH`, `UNSUPPORTED_ARTIFACT` (recorded fields), `NONCANONICAL_PATH` (recorded spelling),
   `UNSUPPORTED_ARTIFACT` (recorded non-regular path), `EXTRACT_FAILED` (recorded-path `lstat` error), `INVALID_TAGS`,
   `ALREADY_CAPPED`;
5. discovery and own-file exclusion (no code of its own), then the discovered-spelling check, then the post-discovery
   `lstat` and classification, then extraction: `SCAN_LIMIT`, `NONCANONICAL_PATH`, `EXTRACT_FAILED`;
6. document build: `TYPE_CONFLICT`, `DUPLICATE_PATH`, `DUPLICATE_KEY`, `ID_COLLISION`, `CHANGED_DIGEST`, `CONFLICT`,
   `CITED_PRUNE`;
7. `MERGED_INVALID`;
8. post-prune `CAP`;
9. `STAGED_SIZE`;
10. execution: stale bytes (no `RESCAN_*` key; `code` is `null`), `BACKUP_FAILED`, `WRITE_FAILED`.

Within an item, listed order is precedence. `ALREADY_CAPPED` needs only the loaded manifest, so it precedes discovery;
the post-prune `CAP` follows `CITED_PRUNE` because the merged count depends on which results are pruned. The
stale-bytes sentence is the delivered `Manifest changed since it was loaded. Review the current manifest and retry.`
(`manifest.py:567`) followed by `Nothing was written.` as `_edit_error` prints it; only this path reuses
`_edit_error` (`cli.py:1957-1963`), which prints `ERROR: ` and appends the `Nothing was written.` suffix. It can come
from the step-5 comparison or from the one inside `save_raw` (`manifest.py:566-567`), which runs after the backup was
written. Its JSON `error` is the delivered sentence alone, because the appended line is carried by `ok: false` and exit
2, as 6.3 defines. Every `save_raw` failure is an `OSError`, and only the stale-bytes comparison carries that sentence,
so the sentence is the discriminator between a stale-bytes refusal and `RESCAN_WRITE_FAILED`, including a subclass such
as `PermissionError` from the replace and a failing cleanup that replaces the sentence (2.1).
`BUSY_TEXT` and `LOCK_UNAVAILABLE_TEXT` keep their delivered bytes (`cli.py:154-165`). `RESCAN_WRITE_FAILED` does not
use `_edit_error`: it is not a refusal, it runs after the backup exists, and it prints its own two-line form
(`cli.py:1522-1524`, table above) naming both paths; its JSON `error` is the first line only, after `ERROR: `, and the
second sentence is carried by `backup`, which names the generation. `RESCAN_BACKUP_FAILED` stays one line.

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
| `src/runevidence/rescan.py` (new) | `_rescan_key`, the surface checks, own-file exclusion (four named inputs, no refusal when `_real` returns `None`), the post-discovery decision tree, classify/compare, plan build, report, `skipped` and JSON | one testable core, no I/O |
| `src/runevidence/cli.py` | `cmd_rescan` and parser, `rescan` appended last in the subparser block; reuse `_writer_lock`, `save_raw` and the backup generation factored out of `_backup_existing`, with `_edit_error` only for the stale-bytes refusal; filter the loaded manifest path, backup generations, resolved-equal paths and `is_own_file` from discovery before the spelling check, keeping any candidate `_real` cannot resolve; load through rescan's own one-line refusals, not `_load_or_report`; `init` gains `--accept-loss` only | no duplicate lock, backup or write path; value-free load refusal |
| `src/runevidence/cli.py` (`init --force` write) | replace the `save_manifest` call at `cli.py:1510-1524` with one `save_raw` call carrying the exact bytes the loss report described; `test_init_force_holds_the_lock_across_backup_and_save` (`tests/test_cli_writer_admission.py:1287-1309`) patches `cli.save_raw`, not `cli.save_manifest` | the acknowledgement is bound to the snapshot it names; `save_manifest` never compares, and the lock must be held across the new call |
| `src/runevidence/adapters/base.py` | `supports_rescan_merge = False`; `schema_for_flags` returning `None` | explicit, defaulted capability |
| TensorBoard adapter | both members; one `schema_for_flags` shared with `extract` | first merge-capable adapter; one version rule, not two |
| `src/runevidence/authoring.py` | `build_citation_index(raw)`: one pass over results, evidence and relationships, returning `{target: [bare id or relationship:<index>]}`; `cited_by(index, target)` reads it | one pass per merge, not one scan per stale result |
| `checks/*`, `manifest.py` | no change; reuse `_tensorboard_cap`, `check_graph`, `load_raw`, `save_raw`, `dump_raw` | no new code or finding |
| `tests/test_rescan*.py` (new), `tests/test_init_backups.py` | section 9; `--accept-loss` cases | behavior, refusal and replacement coverage |

`ROUTES` pins registration order: `rescan` appends last and the tuple and count move from 39 to 40. Every live pin
moves: `tests/test_experimental_cli_parser_contract.py` (`ROUTES`, its count, both historical projections, the
recomputed CLI LF/CRLF pair with the previous 39-route pair in a new `HISTORICAL_39_ROUTE_CLI_HASH`). Both historical
digest unions gain that set: the one inside `source()` (`:251-256`), so a superseded pair is never accepted as current,
and the constant test's second `CLI_HASH.isdisjoint` union (`:300-304`), which today stops at the 38-route set.
`READER_HASH` (`:225`) pins `tests/test_experimental_staged_reader.py`, whose `current_public` set and count (`:495-501`)
move to 40; the superseded 39-route reader digest is appended to `HISTORICAL_READER_HASHES` (`:180-206`) and
`PREVIOUS_READER_PIN` moves with it (`tests/test_cli_adapter_tags.py:41`). `tests/test_experimental_versioned_manifest.py`
`:354-360`'s `current_public` set and count, `tests/test_cli_writer_admission.py`'s `len(sub.choices)` (`:1526`),
`WRITERS` and writer classification, and `tests/test_cli_adapter_tags.py`'s four changing assertions (`871-881`) follow:
`rescan` is last, `adapter-tags` second last, both counts 40. Its `CLI_HASH.isdisjoint(HISTORICAL_38_ROUTE_CLI_HASH)`
(`:897`) becomes the 39-route set, and its `ROUTES.count("adapter-tags") == 1` and set-equality assertions do not change.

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
6. Narrow `--tags`: out-of-scope preserved, `stale` empty, exit 0; a 0.8 manifest with `--include-images` alone keeps
   its schema and reports audio as `out_of_scope`. An over-expensive pattern alone refuses `RESCAN_EXTRACT_FAILED`, the
   adapter's profile text wins when extraction also fails on the profile, and an invalid pattern refuses
   `RESCAN_INVALID_TAGS` before discovery.
7. `--dry-run`: full report, the delivered `Dry run: nothing was written.` line, no write, no backup, no lock.
8. Stale bytes: mutate between load and save, exit 2, old bytes intact; a mutation after the pre-check leaves the
   backup in place and the manifest unchanged. Busy and unavailable locks: delivered texts, exit 2, on stdout.
9. Caps: patch `TENSORBOARD_MAX_ENTRIES` to 2 and merge to 3, refusing `RESCAN_CAP`; merge past the staged-text limit,
   refusing `RESCAN_STAGED_SIZE` with old bytes intact; stub `stat` above 64 MiB and refuse `RESCAN_SIZE`.
10. Backup order: a refusal, a dry run, a failed `validate_manifest` and an over-cap or over-size document create no
    backup; a failed write leaves the manifest unchanged, a retry reuses that backup, and a second rescan prints the
    no-op text with one detail line per entry of every nonzero conditional count, in count order, and leaves the file
    byte-identical.
11. `init --force`: a non-empty 0.1 manifest refuses without `--accept-loss` and creates no backup, and writes with it,
    reporting removed artifacts; an empty 0.1 proceeds; an unparseable file needs the flag. A byte change before the
    `save_raw` save exits 2; `tests/test_edit.py:104` and `:133` gain the flag separately.
12. Digest conflict: change bytes a string-pointer or out-of-scope result names; `RESCAN_CHANGED_DIGEST`, exit 2,
    `validate` reports `hash-mismatch`. With `--accept-digest`: digest updated, exit 0, the result in `outside`.
13. Recorded path type: a directory, symlink, FIFO or socket already at `logs/events.out.tfevents.1` refuses
    `RESCAN_UNSUPPORTED_ARTIFACT` at preflight, with `discover` patched to fail and no backup, and never reports a type
    change. Appearing after preflight, it is dropped by the post-discovery re-`lstat`; a dry run reports
    `changed_type_conflict`, exit 2, no write, no claim about a target, and extraction never opens it (patch the read).
    A recorded path `ENOENT` at preflight is classified only after discovery: reappearing and discovered, it classifies
    normally; absent then, or deleted after preflight, it is `not_found`. With an empty discovery an absent recorded file
    is `not_found`, an ignored-directory file is `authored_preserved` (`excluded-path`), an `lstat` raising `EACCES` or
    `UnicodeError` refuses `RESCAN_EXTRACT_FAILED`; a regular file missed for no structural reason refuses the same.
14. Refused surface: a manifest recording a directory artifact, a `volatile` artifact, an artifact at the loaded
    manifest path, `runevidence.json`, or `runevidence.json.bak.2` refuses `RESCAN_UNSUPPORTED_ARTIFACT`, exit 2, with
    `discover` patched to fail and no backup. A manifest loaded from `evidence.json` that records `runevidence.json` is
    refused by `is_own_file`; one recording `evidence.json` itself is refused as the loaded path. A manifest `init` wrote
    from an in-root file symlink is refused at preflight, never `RESCAN_TYPE_CONFLICT` or silently dropped.
15. Refused spelling: a canonical-predicate unit test covers the step-4 rule directly (`_rescan_key` round trip,
    separator folding, lone surrogates), so no shape is re-tested through the CLI; one manifest fixture per refused
    shape (absolute, drive-qualified, `./`-leading, backslash, U+0000, `a//b`, trailing-`/`, `.`/`..`, non-UTF-8)
    refuses `RESCAN_NONCANONICAL_PATH`, exit 2, before discovery, and the canonical spelling loads and merges.
16. Path key: `./logs/x` and `logs/x` match, separators normalize on Windows alone, and `logs/X` stays a different file
    on a case-sensitive filesystem. Record `logs/X`, leave only `logs/x`: `logs/X` is `not_found`, its results
    `orphaned`, `logs/x` added, no digest across the pair; two artifacts with one key refuse `RESCAN_DUPLICATE_PATH`.
17. JSON: one document, no prose, `allow_nan=False`, NaN/Infinity as strings, every class array element with `kind` and
    `id`, every count equal to its array length, `counts.skipped` equal to the `skipped` list length, `skipped` outside
    the ten classes, the `metrics` arrays outside `counts`, subset arrays naming stale ids.
18. Own files and excluded paths: load `evidence.json` beside an event file; discovery drops the loaded manifest and
    `runevidence.json.bak.2`, so neither becomes a new artifact. On POSIX, a manifest named `evidence\v1.json` tests the
    order: own-file exclusion runs before the spelling check, so it is dropped and the run exits 0 instead of refusing
    `RESCAN_NONCANONICAL_PATH`. A recorded artifact in an ignored directory is `authored_preserved` (`excluded-path`),
    kept with its results, never pruned, exit 0; the same recording with the file deleted is `not_found`, per (a).
19. Capability: a class with `supports_rescan_merge = True` and an inherited `schema_for_flags` returning `None`, and a
    class with a real `schema_for_flags` and the flag false, each refuse `RESCAN_NOT_MERGEABLE` separately.
20. Discovered spelling: after own-file exclusion and before extraction (patch `extract` to fail), a POSIX
    `logs/notes\v1.txt` and an event file whose name holds a backslash refuse `RESCAN_NONCANONICAL_PATH`; a name that is
    not valid UTF-8, created as `os.fsdecode(b"logs/\xff.txt")`, refuses the same code by the spelling predicate, before
    the adapter's surrogate guard. Exit 2, no write, no backup, before any key comparison or id.
21. Vanishing path: discovery lists `logs/events.out.tfevents.2`, removed before the re-`lstat`: the path is dropped from
    extraction, its recorded artifact is `not_found`, its results `orphaned`, exit 0, never `RESCAN_EXTRACT_FAILED`.
22. Unrecorded non-regular discovery: an in-root symlink `logs/alias` to a regular event file, unrecorded, is dropped
    from the extraction set, never added and never a type conflict: exit 0, no new artifact, the text names it as
    skipped, and `--json` reports `counts.skipped: 1` with reason `not-a-regular-file`; a FIFO, socket, dangling link
    and subdirectory already in place at discovery are never in `discovery.files`, so the count stays 1 and none is
    reported.
23. Unresolvable own-file candidate: create a real self-loop `logs/loop` (`os.symlink("loop", "logs/loop")`) and patch
    `discover` to yield it, because the walker drops a loop (`is_file(follow_symlinks=True)` is false). The test skips
    where `os.symlink` is unavailable or needs a privilege the runner does not hold, which is the Windows CI case: a
    fixture calls `pytest.skip` when `os.symlink` is missing or attempts the link and catches `OSError` or
    `NotImplementedError`.
    On Python 3.10 to 3.12 `Path.resolve()` raises `RuntimeError` for that loop rather than `OSError`, and exclusion's
    `_real` catches it and returns `None`; the suite runs this on 3.10 and 3.12. With no comparison key the candidate
    stays, and the post-discovery `lstat` reports it as skipped: exit 0, `counts.skipped: 1`, no artifact added, never
    `RESCAN_EXTRACT_FAILED`. On Python 3.13 and later a non-strict resolve may return a path for the loop instead of
    raising, so `_real` returns that path, which does not match the loaded manifest, and the candidate stays in the
    extraction set for the same `lstat`. The recorded variant needs the file regular at preflight, so `logs/loop` starts
    as a regular file and is replaced by the self-loop after preflight; `discover` is patched there too, so the loop
    path reaches both the exclusion comparison, which has no matching key either way, `None` on Python 3.10 to 3.12
    and a result that does not match the loaded manifest on 3.13 and later, and the post-discovery `lstat`, which then
    reports `changed_type_conflict`, exit 2.
24. Slug allocation: a 0.5 manifest from `init` over a folder holding an event file and `notes.txt` records that
    file with id `notes.txt` (the event file supplies the `tensorboard*` locator inference needs, or the test passes
    `--adapter tensorboard`); add `logs notes.txt`, `logs-notes.txt` and `logs/notes.txt` and rescan. In sorted
    discovery order the three additions take `logs-notes.txt`, `logs-notes.txt-2` and `logs-notes.txt-3`; `notes.txt`
    is unchanged, exit 0, `validate` passes, and a second rescan with the same flags writes nothing and keeps every id.
25. Caller-chosen fixed id, in both directions. First, take the result id a separate `init` gives an event
    observation, then author a result with that id at a different locator (`result add --file`,
    `authoring.add_result`, `authoring.py:82`) so the observation's key is absent. Rescan reserves the fixed id for
    the new observation and finds it on the existing entry, refusing `RESCAN_ID_COLLISION`, exit 2, no write, no
    backup; the same id on a result matched at the observation's own key keeps the caller-chosen id and merges.
    Second, the custom-id direction: remove the adapter result at an observation's key and `result add` one at that
    same key with the custom id `loss-custom`, so the entry matches and its adapter-shaped id is free, then add a root
    file named exactly that adapter id. The literal id here is illustrative; take the real one from the fixture's
    removed result. Rescan gives that file the base, exit 0, while a fresh `init` over the same folder gives it the
    same id with the `-2` suffix, because extraction reserves the adapter id for its own result before any slug (4.1).
26. Shifted suffix beside `not_found`: record an event file and `logs/notes.txt`, delete `logs/notes.txt`, add root
    `logs-notes.txt`, and rescan (the event file supplies the `tensorboard*` locator, or the test passes `--adapter
    tensorboard`). The recorded artifact stays `not_found` with id `logs-notes.txt`; the new artifact takes
    `logs-notes.txt-2`, exit 0, and no digest crosses the pair. A fresh `init` over the same folder gives the new file
    the base, so the test pins the used-set difference in 4.1.

## 10. Decisions requested

1. **Targeted value acceptance.** Recommended: global `--accept-values` for v1, with every replaced id reported;
   `--accept-value ID` is safer but a second surface.
2. **Exit code for kept stale results.** Recommended: `0`, with `validate` as the checker; `1` would make a designed
   outcome look like a failed merge and collide with findings.
3. **Manifest size cap.** Recommended: 64 MiB, by `stat` before load and again on the staged text.
4. **Adapter inference.** Recommended: infer `tensorboard` when at least one structured locator is a `tensorboard*`
   kind and the adapter is installed and merge-capable; foreign kinds do not block.
5. **Pinned init texts.** Recommended: leave the delivered refusals alone, since `test_init_backups.py:443-446` and
   `test_migrate_0_5.py:36-40` pin them; mention `rescan` in the guide.

## 11. Non-goals

- No new schema version, locator kind, value kind or finding code; no migration and no repair of an invalid manifest.
- No adoption of renamed or moved files, and no rewrite of artifact paths, not even to canonicalize one. No removal of a
  run or artifact; only an uncited stale result can be pruned, and an orphaned result never is.
- No directory or volatile artifacts and no self-tracking: preflight refuses a directory, volatile, own-file or
  non-canonical artifact, and the loaded manifest path wherever it is named; discovery drops it too. A recorded regular
  file discovery legitimately does not yield (ignored directory, pruned out-of-root link, alias spelling) is
  `authored_preserved` (`excluded-path`); one that vanishes mid-walk, including under an ignored directory, is
  `not_found`, and one that appears mid-walk refuses rather than being merged unobserved.
- No merge unless both capability members are present and `schema_for_flags` returns a version; no new reader, second
  parse or extra verification; no change to `init` without `--force`, `rehash`, `add` or a checker; no `init --json`.
- No kind-coverage preflight, no workspace-wide merge, and no `--volatile`, `--all`, `--name` or `--id` on `rescan`;
  an unselected kind is `out_of_scope`.
