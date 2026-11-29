# `adapter-tags`: a bounded read-only scalar tag inventory (design RFC v5)

Status: **DESIGN PROPOSAL. NOTHING IMPLEMENTED AND NOTHING AUTHORIZED BY THIS DOCUMENT.**

One new read-only route lists the distinct supported scalar tags in a TensorBoard folder with their entry counts and a
literal `init --tags` pattern for each; it reads event files, prints one document, and writes nothing.

## 0. Changes in this version

v0.5 revisions:

- Discovery ranks 3 and 4 are counted over every event path seen, not over the retained set, so recording the first of
  the two cannot hide the other; a folder over both thresholds reports rank 3 in either `os.scandir` order (3.1, 3.4, 7).
- The envelope rule is stated in the right direction: rows require at least one event file, while an empty row set may
  still carry event files (6.2).
- The read-state table gains a post-read identity row, an unavailable post-read stat is distinguished from a failed one,
  and each read is sized to stop at the cap plus one byte (3.2, 3.6).
- Code anchors are corrected for the point rule, `_classify`, the adapter import block, the read-state block,
  `_migrate_main`, the BrokenPipeError handler, the `_main` dispatch, the writer-lock decorator, and the parser-contract
  reader tuple; the docs-contract reference names the test file (3.3, 6.4, 6.5, 8).

The shape is unchanged from v0.4: one read-only route, one adapter method, no filter, summary, manifest, or write. Each
correction above is a contract or arithmetic fix inside that shape, and no rejection theme is reopened.

## 1. Problem and scope

`init` already reports a bounded diagnostic when a default scalar scan exceeds its budget: up to 20 tags by entry count,
each JSON-escaped, documented as "a bounded diagnostic, not a complete inventory of every tag or kind"
(`docs/tensorboard-guide.md:96-99`; implementation at `adapter.py:937-953`). It appears only after a failure and leaves a
user to hit the 10,000-result refusal or read binary event files. This route answers that question and bounds every
stage: one route, one adapter, one kind, one directory, no partial listing.

## 2. Output document

```
runevidence adapter-tags PATH --adapter NAME [--json]
```

`PATH` is required and must be a directory. `--adapter` is required and has no default, unlike `init`'s `generic` default
(`src/runevidence/cli.py:3255`). `runevidence adapters` lists names (`cli.py:2941-2964`). A row carries `tag` (the exact
decoded tag, no normalisation), `kind` (`"scalar"`, the only admitted kind), `count` (supported scalar entries, where a
repeated step and a duplicate event file each add one), and `pattern` (a literal `--tags` pattern with `\`, `*`, and `?`
escaped and every other code point literal; null above 1,024 code points or when the tag contains U+0000; section 4).

Rows sort by exact tag in code-point order. JSON is authoritative:

```json
{"format": "runevidence-adapter-tags-v1", "version": "0.1", "adapter": "tensorboard",
 "rows": [{"tag": "eval/acc", "kind": "scalar", "count": 3, "pattern": "eval/acc"},
          {"tag": "loss*", "kind": "scalar", "count": 1, "pattern": "loss\\*"}],
 "totals": {"tags": 2, "entries": 4, "tag_bytes": 13, "event_files": 1}, "exit_code": 0}
```

`tags` is `len(rows)`, `entries` is the sum of `count`, and `tag_bytes` is the sum of distinct tag UTF-8 lengths, all
derived by core from the adapter's rows and therefore unable to disagree with them (6.2). `event_files` is the one total
the adapter supplies, the number of event files a successful scan saw; core validates it against the rows rather than
recomputing it. The success document has no `ok` field. Text mode writes one row per line to stdout: the JSON-escaped
tag and the count with one space, for example `"eval/acc" 3`, using `json.dumps(tag, ensure_ascii=True)`; there is no
header or pattern column. Zero rows prints one fixed line, `no scalar tags were found`, and `"rows": []` in JSON, for no
event files and for event files with no supported scalars alike; both exit 0. A folder with no non-own files is the
separate `NO_FILES` refusal. Streams are fixed: JSON success and JSON refusal each write one document to stdout, so a
refusal is visible there; a text refusal writes one line, `ERROR: <text>`, to stderr and leaves stdout empty. Success
documents carry `format`, `version`, `adapter`, `rows`, `totals`, `exit_code`; error documents carry the same `format` and
`version`, `ok: false`, `code`, `error`, and `exit_code`. No value, locator, result, or manifest is produced.

## 3. Reader profile

### 3.1 Discovery

`TensorboardAdapter.discover` builds `sorted(...)` over every non-own file (`adapter.py:196-202`); the route never calls
it. The delivered walker, `iter_files(root, folder=None)` (`files.py:97-156`), sorts and materialises one directory before
yielding `sorted(os.scandir(current))` plus `dirs` and `files` lists (`files.py:122-126`), about 704 B per regular-file
entry, near 671 MiB for 1M files in one directory. It builds the whole entry list before classifying anything and counts
only regular files afterwards (`files.py:121-151`): links, FIFOs and ignored directories are still listed but escape that
count, so a 10M-entry directory is listed in full and only its non-regular entries go uncounted.

One private generator, `_iter_files_walk(root, folder, *, sort, max_entries)`, serves two callers:

- `iter_files(root, folder=None)` delegates with `sort=True, max_entries=None` and keeps its delivered behaviour exactly:
  sorted per directory, regular files only, files before subdirectories (`files.py:148-154`), `MAX_SCAN_FILES` counted
  after the split, three `ScanLimitError` messages unchanged (`files.py:114-120` and `:151`). Every caller sees identical
  output: the generic adapter (`generic.py:50`), the file checker (`files.py:624`), edit planning (`edit.py:703`).
- `iter_scan_files(root, *, max_entries)` delegates with `sort=False, max_entries=N`. It counts every entry yielded by
  `os.scandir` against `max_entries` before classifying it, raising `ScanLimitError` past the cap: regular files,
  directories, links, FIFOs, sockets, ignored directories, and containment rejects all count, and `IGNORED_DIRS` contents
  are not descended into but the ignored entry itself counts. `max_entries` replaces the regular-file counter. An
  unreadable directory is skipped exactly as `iter_files` skips it (`files.py:121-124`), so nothing under it is counted.

Because `sort=False` keeps the iterator open instead of building and sorting a list, a directory of any size costs O(1)
memory, and the walk holds O(depth) open iterators, at most 65 for depths 0 to 64. The inventory uses
`iter_scan_files(root, max_entries=files.MAX_SCAN_FILES)` and never `iter_files`.

A discovery failure never decides the outcome by arriving first. Four conditions carry fixed ranks, and the route keeps
the first occurrence of each: `SCAN_LIMIT` (1, the walk raised `ScanLimitError` at the entry, folder, or depth cap),
`PATH_UNREPRESENTABLE` (2, `path.encode("utf-8")` raised, `adapter.py:543-554`, text `adapter.py:171`),
`TOO_MANY_EVENT_FILES` (3, more than 1,024 event paths seen), and `EVENT_PATH_LIMIT` (4, the encoded lengths of the event
paths seen sum to more than 16 MiB). Two counters, `seen_event_paths` and `seen_event_bytes`, run over every event path
the walk yields: one that encoded in step 1 is counted, and one that did not already carries rank 2, which outranks both.

For each yielded path, in walk order:

1. `encoded = path.encode("utf-8")`. A `UnicodeEncodeError` records rank 2 and the walk continues; bytes are kept only
   for the paths that encode.
2. If `is_own_file(path)` is false, set a non-own-file flag, mirroring the filter in `discover` (`adapter.py:199`); event
   files set it too, and the manifest entry can never be an event file.
3. If the basename contains `.tfevents` case-insensitively, using the checker's predicate (`checks/results.py:103-105`,
   imported at `adapter.py:62`), increment `seen_event_paths` and add `len(encoded)` to `seen_event_bytes`, saturating
   that sum at 16 MiB + 1. Record rank 3 when `seen_event_paths > 1,024`, rank 4 when `seen_event_bytes > 16 MiB`, both
   on one path when both trip. Recording never stops either counter, and a path is retained only while neither rank is
   recorded, so retention stops at the first of the two and no candidate is briefly held past the byte cap.
4. Records do not stop the walk. Ranks 2 to 4 are sticky, so a later entry cannot displace them, retention stopping at the
   first of ranks 3 and 4 never decides either, and a folder over both thresholds reports rank 3 in either order. Only
   rank 1 ends the walk, because the generator raises and the route cannot continue; rank 1 outranks the others anyway.

After the walk the lowest recorded rank is reported; a recorded rank 3 or 4 ends the route here, because the retained
list is partial by construction and is never read. Only when no rank was recorded are the two remaining checks made, in
order: a false non-own-file flag returns `NO_FILES`, then a backslash in any retained event path on a non-Windows host
returns `EVENT_PATH_BACKSLASH`, the delivered POSIX refusal (`adapter.py:543-554`). Both are decided before the first
open, so no read can mask them. A folder with non-own files but no event files is not `NO_FILES`: `init` writes a manifest
with artifacts and zero results there, and the route returns zero rows with `event_files: 0`. The retained bytes are
sorted (UTF-8 byte order is code-point order), decoded, and passed to `_refuse_paths(event_paths, event_paths)`: a
backslash is a literal filename byte, and `_parts_for` normalises it to `/` (`files.py:208-216`, `files.py:274-293`).

### 3.2 Pre-read and read

The delivered TensorBoard read always hashes and reads to EOF. `_read_tensorboard_snapshot` allocates only inside the cap
(`files.py:1443-1446`), hashes while streaming (`files.py:1456`), and for an over-cap file keeps no buffer yet still reads
to EOF before refusing (`files.py:1447-1466`, `files.py:1475-1499`). Add one non-hashing helper to
`src/runevidence/checks/files.py`: `_read_scan_parts(root, parts, *, cap, total_cap, read_so_far)`, returning
`(state, data, size)`, opening through `_open_protected` (`files.py:484-534`), so containment is the descriptor walk
alone. `size` is always the number of bytes the helper actually read.

The helper has its own read-state table. It does not promise state-for-state parity with the delivered reader: the
route's cap, its budget, and its refusal to read past `cap + 1` make the two different by construction.

| Observation, in check order | State | Code | `size` |
| --- | --- | --- | --- |
| `parts is None`, or a non-`ok` open state | `refused-path`, or its delivered name | `EVENT_PROFILE` | 0 |
| `os.fstat` not regular, or identity differs from the pre-open `lstat` (`files.py:1379-1385`) | `changed` | `EVENT_PROFILE` | 0 |
| `st_size > cap` | `over-cap` | `FILE_OVER_CAP` | 0 |
| `read_so_far + st_size > total_cap` | `over-total` | `TOTAL_READ_OVER_CAP` | 0 |
| `os.read` raises before `total > cap` | `unreadable` | `EVENT_PROFILE` | `total` |
| `total > cap` | `over-cap` | `FILE_OVER_CAP` | `total` |
| `read_so_far + total > total_cap` before a chunk | `over-total` | `TOTAL_READ_OVER_CAP` | `total` |
| post-read stat has a different `(st_dev, st_ino)` (`files.py:544-552`) | `changed` | `EVENT_PROFILE` | `total` |
| post-read stat raises, leaf missing | `changed` | `EVENT_PROFILE` | `total` |
| post-read stat raises any other `OSError` | `unreadable` | `EVENT_PROFILE` | `total` |
| post-read stat returns `None` (no parent descriptor) | identity check skipped; later rows decide | none | `total` |
| `total != st_size`, at or below the cap | `changed` | `EVENT_PROFILE` | `total` |
| otherwise | `ok` | none | `total` |

Per file the two metadata refusals come first and in that order, `FILE_OVER_CAP` before `TOTAL_READ_OVER_CAP`, each with
`size = 0`, zero bytes read. The caller adds the returned size to the invocation-wide `read_so_far` for `ok`, `over-cap`,
`changed`, `over-total`, and `unreadable`; a metadata-only refusal adds 0 by definition. One buffer is sized from the
`fstat` and extended only as bytes arrive, never above `cap + 1`, and reads stop at EOF or at `cap + 1` bytes. Each
`os.read` asks for `min(_READ_CHUNK, cap + 1 - total)` (`files.py:185`), so a read ends at `cap + 1` at the latest and
never overshoots it by a chunk. The budget is checked before every chunk, so growth mid-read is caught during the read:
the helper returns `over-total` with the bytes it actually read and the caller adds that true count. A chunk is at most
1 MiB, so the budget stop can fall up to one chunk past the budget, bounding the invocation at 512 MiB plus 1 MiB; the
route then reads nothing further.

A `None` post-read stat is not a failure. `_post_read_stat` returns `None` whenever `parent_fd` or `leaf` is absent, which
is the path fallback on a host without `dir_fd` support (`files.py:443-448`, `files.py:548-552`), the normal case on
Windows. Treating `None` as `changed` would refuse every folder there, so the identity comparison is skipped and the size
comparison still decides. A missing leaf errno is a real change; any other `OSError` is unreadable.

The helper never reads past `cap + 1`, so a later `EIO` deeper in a grown file is never observed, unlike the delivered
reader, which hashes to EOF; the route makes no digest, artifact, or full-read claim. Descriptors close in a `finally`
through `_close_protected` (`files.py:537-541`), including every early return, and the helper retains no value. Without
descriptor support it inherits the delivered weaker guarantee (`files.py:443-448`): a parent swap is not detectable.

### 3.3 Scan and retention

The entry point is `iter_supported_scalars(data)` (`tensorboard_events.py:802-821`), a lazy generator over
`_iter_winning_values` (`tensorboard_events.py:732-737`). It yields every supported scalar in file order with exact tag
bytes and the step (`ScalarRecord`, `tensorboard_events.py:165-178`), builds no result, and takes no budget. The route
calls it with the file bytes, so `_Budget` (`adapter.py:439-470`), built in `_State` (`adapter.py:499-540`) and charged
only inside `_read_event_file` (`adapter.py:772`), is never reached and the 10,000-result budget is not enforced.

For each record, in this order:

1. Validate the tag: 1 to 4,096 bytes, then decode as UTF-8. An empty, invalid-UTF-8, or over-long tag records
   `TAG_UNREPRESENTABLE` and the scan continues. `_decoded_tag` (`adapter.py:968-1019`) supplies the byte rule. There is
   no separate point check: a valid UTF-8 tag has at most as many code points as bytes, so the byte rule subsumes the
   field's `max_length=MAX_TENSORBOARD_TAG` point rule (`models.py:831-834`), which is never binding. The check at
   `models.py:871` is that same byte rule again, not another point rule.
2. Increment `entries`, including for a tag that step 1 refused.
3. Add `len(record.tag)` to `scanned_tag_bytes`: that is the raw tag's UTF-8 byte length, the quantity `init` charges at
   `adapter.py:772`, and never the code-point length of a decoded `str`.
4. Check `entries > 2,000,000` before `scanned_tag_bytes > 64 MiB`; either stops the scan at once.
5. For a valid new tag, check `len(rows) + 1 > 10,000` before `retained_bytes + len(record.tag) > 16 MiB`; either stops
   the scan at once, and the retained byte budget counts raw tag bytes, `len(record.tag)`, not decoded string length. A
   retained cap is never deferred to the end of the scan.
6. For a valid tag, increment the dict entry for the raw bytes, or insert it.

Values unpack while classifying (`tensorboard_events.py:749-792`) and are not stored. Duplicate event files, including
two paths to one inode through an in-root link, count twice, as at `init`.

### 3.4 Failure policy

Discovery is ranked, not ordered: the ranks of 3.1 are recorded at first occurrence, the walk continues past ranks 2 to 4,
and the lowest recorded rank is reported. Ranks 3 and 4 come from counters over every event path seen, so retention,
which stops at the first of the two, cannot choose between them: a folder over both carries rank 3 in either order. Only
rank 1 stops the walk early, and since it is rank 1, stopping cannot hide a higher-priority code, so any `os.scandir`
order yields the same code.

Two content ranks survive for reads (`adapter.py:173-179`): `_PROFILE = 1`, shared by an over-cap file and a profile
refusal (`adapter.py:619-641`), and `_TAG = 2`; there is no id, name, expensive-pattern, or budget rank. A profile failure,
or an over-cap read, refuses at the file that produced it: the read returns a profile or over-cap state before any of that
file's records are parsed, and no later file is read. Reads are sorted, so it is the failure `_State.raise_first`
(`adapter.py:536-540`) would have selected. A tag failure is recorded and the scan continues, so a later profile failure
outranks it. A scan cap stops the scan immediately and is reported unless a profile or tag failure was already observed.
No cap is reported after a completed scan: a cap that does not bind is not a failure.

`ADAPTER_INCOMPATIBLE` sits outside both systems. It is terminal whenever it occurs, and it outranks every code already
observed, because a helper that breaks its own contract invalidates any conclusion drawn from the content read so far.
Rendering starts only after envelope validation, so no header or partial row set escapes.

### 3.5 Caps

Every cap refuses the whole listing; fixed texts are in section 7, and the parity column marks `init`'s own checks.

| Stage | Cap | Value | Code | `init` parity | Why this number |
| --- | --- | --- | --- | --- | --- |
| Discovery | entries, depth, folders | 1,000,000 / 64 / 10,000 | `SCAN_LIMIT` | Partly: depth and folders are the walker's, the entry count is route-only | Reuses `MAX_SCAN_FILES` as an entry count so no directory of any entry type makes the walk unbounded (`files.py:30-32`). |
| Discovery | event paths seen | 1,024 | `TOO_MANY_EVENT_FILES` | No | Every `.tfevents` path the walk yields, retained or not. `init` has no event-file bound, only per-file and per-manifest budgets (`adapter.py:125-126`), so there is no number to match. |
| Discovery | event-path bytes seen | 16 MiB | `EVENT_PATH_LIMIT` | No | Sum of encoded lengths over every event path seen, saturating at 16 MiB + 1, so the rank cannot depend on retention. The refusal text keeps the name "retained path limit". A Windows path can be tens of KiB because a component is 255 UTF-16 units at depth 64. |
| Pre-read | file size | 128 MiB | `FILE_OVER_CAP` | Yes | `files.TENSORBOARD_MAX_FILE_BYTES` (`files.py:191`), the cap `init` applies at `adapter.py:631-633`; not `locator_profiles.MAX_FILE_BYTES`, which is 50 MiB. |
| Scan | total read | 512 MiB | `TOTAL_READ_OVER_CAP` | No | Four times the per-file cap. `init` has no total cap. Declared work bound. |
| Scan | entries | 2,000,000 | `ENTRY_LIMIT` | No | 200 times `adapter.MAX_RESULTS` (`adapter.py:125`). A work bound, not a density consequence: a one-byte-tag `simple_value` entry costs about 10 bytes because `Summary.value` repeats, so 512 MiB admits about 53.6M entries. |
| Scan | tag bytes | 64 MiB | `TAG_BYTE_SCAN_LIMIT` | No | Four times `adapter.MAX_TAG_BYTES` (`adapter.py:126`). Bounds long-tag decode work. |
| Retained | distinct rows | 10,000 | `ROW_LIMIT` | Same constant, wider scope | Exactly `adapter.MAX_RESULTS`; more distinct tags than one `init` can select. |
| Retained | distinct tag bytes | 16 MiB | `RETAINED_BYTE_LIMIT` | Same constant, wider scope | Exactly `adapter.MAX_TAG_BYTES`; not `tag_filter.MAX_TAG_BYTES = 4096` (`tag_filter.py:20`), which bounds one tag. |

Four caps can refuse a folder that unfiltered `init` accepts: event files, event-path bytes, total read, and the discovery
entry cap. The entry cap is route-only for a reason of counting, not value: `iter_scan_files` counts every entry, while
`iter_files` counts regular files, so a directory holding 1,000,001 links, FIFOs, or ignored entries and one regular file
passes `init` and refuses here. The per-file 128 MiB size check, depth, and folders are `init`'s own.
Entries, tag bytes, rows, and retained bytes cannot add to the list: `init` charges one result and the tag bytes on every
entry, so 10,001 distinct rows or 16 MiB plus one byte of distinct tag bytes already exceeds its budget, and 2,000,000
entries or 64 MiB scanned bytes exceeds it sooner.

### 3.6 Memory and work

| Item | Bound |
| --- | --- |
| Walker | O(depth) open `os.scandir` iterators, at most 65 for depths 0 to 64, and O(1) memory per directory; no list and no sort key array |
| Retained event paths | At most 16 MiB of encoded path bytes by cap, plus about 42 KiB of object and list overhead for 1,024 paths |
| Retained tags | At most 16 MiB, because keys are raw UTF-8 bytes, not `str` objects, which can take four bytes per code point and would multiply the budget by up to four |
| Per-row Python overhead | 33 B key header + 24 B dict entry + 2 B index + up to 28 B count, about 87 B, 0.83 MiB total |
| Sort | About 78 KiB for 10,000 pointers, plus Timsort scratch of at most 40 KiB, after the last file buffer is closed |
| Envelope rows | About 0.8 MB for 10,000 `[tag_bytes, count]` pairs; the tag bytes are the same objects as the keys. Text and JSON emit one row at a time, so no full document is retained. |
| One file buffer | At most 128 MiB plus one byte, sized from the fstat and extended only as bytes arrive, one file at a time, in `min(_READ_CHUNK, cap + 1 - total)` reads of at most 1 MiB (`files.py:185`) |
| Parser transient | Three live tag objects of up to 16 MiB each: the previous record's tag still held while the next record is fetched, the new tag slice up to `MAX_SUMMARY_BYTES` (`tensorboard_events.py:57`, checked at `:725`), and the `_tag_bytes` copy to `bytes` (`tensorboard_events.py:795-799`). About 48 MiB. |
| Peak | About 211 MiB upper bound: 34 MiB retained + 128 MiB buffer + 1 MiB chunk + 48 MiB parser transient. A probe with two 15 MiB tags held about 45 MiB, consistent with three live copies, so this is an upper bound, not an exact figure. |

The path figure is a byte cap, not a per-path ceiling: 16,639 B is 65 x 255 + 64 for depth 64, a component-sum bound and
not `PATH_MAX`, and on Windows a component is 255 UTF-16 units, so 1,024 long paths would exceed 16 MiB. The byte cap is
what binds; the file count is a separate bound.

## 4. Identity and ordering

A tag's identity is its exact byte sequence, which is its exact `str` after UTF-8 decoding, because that decoding is
injective; there is no normalisation, case folding, trimming, or truncation. `count` counts entries, not steps or results,
so a repeated step, a repeated occurrence, and a second event file each add one.

Rows sort by exact tag in code-point order; sorting the retained bytes gives that order, and event paths use it for
precedence. A pattern escapes every `\`, `*`, and `?` and emits every other code point literally. It is null in two
cases: the tag exceeds 1,024 code points, or it contains U+0000. The first is the parser's budget, one unit per decoded
code point (`tag_filter.py:75-107`), so no exact literal for a 1,025-point tag compiles (`MAX_PATTERN_POINTS`,
`tag_filter.py:19`). The second is transport: argv cannot carry a NUL, so a literal pattern containing that tag can never
reach `init --tags`; the row still appears with its count and a null pattern. A literal-only pattern compiles to one
segment with no wildcards and matches only equal strings (`tag_filter.py:142-146`), so every non-null row matches. The
per-tag byte bound is `tag_filter.MAX_TAG_BYTES = 4096` (`tag_filter.py:20`), unrelated to the 16 MiB manifest budget.

## 5. Checker and consumers

The checker is unchanged: no finding code, severity, schema version, locator kind, data field, or manifest, and
`validate`, `inspect`, `db-*`, and the workspace CLI cannot observe the route. The route does not predict an `init`
outcome: a successful listing does not promise that replaying its patterns selects the same entries within budget.
`tag_filter.MAX_PATTERNS = 256` (`tag_filter.py:21`) means more than 256 non-null patterns cannot be replayed in one
`init --tags` call, so the route helps form patterns and does not promise one-call replay.

## 6. Adapter and CLI

### 6.1 Adapter method

TensorBoard adds a private `_tag_inventory(root)`, not declared on `Adapter` (`src/runevidence/adapters/base.py:63-77`).
It returns only builtins:

```
{"status": "ok", "rows": [[b"eval/acc", 3], [b"loss*", 1]], "event_files": 1}
{"status": "refused", "code": "TOO_MANY_EVENT_FILES"}
```

Rows are `[tag_bytes, count]` pairs in any order; core sorts. The adapter returns no totals, no booleans, no summary, and
no text, because core owns all public text: it sends only the `event_files` count, which core validates. The only refusal
it returns for its own state is `ADAPTER_INCOMPATIBLE`; every other refused code reports a cap or content failure found
during the walk or scan.

### 6.2 Envelope validation

Core validates before rendering, in this order:

1. The value is a dict whose `status` is a string in `{"ok", "refused"}`.
2. For `refused`: `code` is a string in the adapter set of section 7. The refusal is returned.
3. For `ok`: `rows` is a list, and `len(rows) > 10_000` is rejected here, before any row is examined, so a malformed
   row can never make core do 10,001 units of work.
4. `event_files` is an int (not a bool) with `0 <= event_files <= 1_024`, and at least 1 when `rows` is non-empty.
5. Each row is a list or tuple of exactly two items: the tag is `bytes`, 1 to 4,096 bytes, decoding as UTF-8; the count
   is an int (not a bool) from 1 to 2,000,000; the running sum of counts is at most 2,000,000; tags are distinct.
6. The sum of distinct tag byte lengths is at most 16 MiB. An over-cap envelope is `INVALID_ADAPTER_RESULT`, never a cap
   refusal, because a violating envelope is malformed.

Anything else is `INVALID_ADAPTER_RESULT`, as is any exception the adapter method raises outside the errors core maps to
codes; core never prints a traceback. Core derives `tags`, `entries`, and `tag_bytes` from the rows, so those totals cannot
disagree with them. `event_files` is adapter-provided, and core checks only that it is at least 1 whenever `rows` is
non-empty; it never recomputes the count from the rows. An empty row set is legal with any `event_files` from 0 to 1,024:
one event file with no supported scalars yields `rows: []` with `event_files: 1` and exit 0, and a folder with no event
files yields `rows: []` with `event_files: 0`. What is forbidden is the inverse, `rows` non-empty with
`event_files == 0`, which would claim scalars from no event file at all.

### 6.3 Feature detection and imports

The route resolves the adapter with `get_adapter` (`src/runevidence/adapters/__init__.py:41-45`), then requires
`getattr(adapter, "_tag_inventory", None)` to be callable and `inspect.signature(method).bind(root)` to succeed with no
required keyword-only parameter left. Only then is the method called; a missing method or failed bind returns
`ADAPTER_UNSUPPORTED` before a walk, following the style of the `extract` check (`cli.py:1008-1020`). A `TypeError` or
`ValueError` from `inspect.signature` or its `bind`, as for a builtin or C callable, is caught the same way and returns
`ADAPTER_UNSUPPORTED` before the walk. The adapter imports the helper inside `_tag_inventory`, not at module import.
No core module imports `runevidence_tensorboard`; core reaches adapters only through the entry-point registry
(`adapters/__init__.py:27-38`).

### 6.4 Compatibility

The adapter declares `runevidence>=0.1.1,<0.2.0` (`packages/runevidence-tensorboard/pyproject.toml:24`) and version 0.1.1
(`:7`). No version, floor, or release change is part of this design. That floor admits a core without the new helpers,
and the adapter already imports core internals at module import (`adapter.py:49-122`), so the design makes no older-core
promise.

Inside `_tag_inventory`, before the walk, the adapter imports `iter_scan_files` and `_read_scan_parts` from
`runevidence.checks.files` and requires each to be `callable()` and each `inspect.signature(...).bind(...)` to succeed
with the arguments the method will use. `ImportError`, `AttributeError`, `TypeError`, and `ValueError` are caught around
both the import and the calls, and any failure returns a refused envelope with `code: "ADAPTER_INCOMPATIBLE"`. Core maps
that code to the fixed text, validates the envelope, and exits 2, so no traceback escapes. The same guard wraps every
later helper call, so a `TypeError` or `ValueError` raised mid-walk or mid-read is terminal and outranks a failure already
recorded. The catch is deliberately broad: a `TypeError` inside the helper refuses rather than guessing. This is a
defensive guard, not a supported pairing: with released pairs the helpers and the route ship together, so it is reachable
only with a future or patched core. An older core rejects the command as an unknown subcommand before any adapter is
reached, and an adapter with no `_tag_inventory` remains `ADAPTER_UNSUPPORTED` (6.3); neither pairing walks.

### 6.5 CLI entry points

- `sub.add_parser("adapter-tags", ...)` with `p.set_defaults(func=cmd_adapter_tags)`, appended last in the subparser
  block, after the current last subcommand `adapters` (`src/runevidence/cli.py:3444`), so `ROUTES` is extended at the end.
- `--json` is read from raw argv by `_adapter_tags_main(raw)`, mirroring `_migrate_main` (`cli.py:3485-3505`): build the
  parser, parse under `redirect_stderr`, and on a non-zero `SystemExit` emit exactly the `INVALID_ARGUMENTS` document or
  text. Diagnostics are discarded, `--json` is honoured even after the bad token, and `--help` keeps stdout and exit 0.
  One deliberate difference from `_migrate_main`: its text refusals go to stdout, while a text refusal here goes to
  stderr and leaves stdout empty, so a failed run can never be mistaken for a success document.
- `_main` dispatches on `raw[0] == "adapter-tags"` beside the special commands (`cli.py:3568-3573`). `cmd_adapter_tags`
  never enters `cmd_init`, `_init_under_lock`, or `_writer_lock` (`cli.py:213-214`), never loads a manifest, and never opens
  a file for writing; `main` keeps its `BrokenPipeError` handling (`cli.py:3550-3559`).

A new module, `src/runevidence/adapter_tags.py`, validates the envelope, derives totals, sorts and renders rows, and derives
patterns, importing only the tag-pattern constants and the adapter registry.

## 7. Migration, refusals, and fixed texts

There is no migration: the route reads no manifest, writes none, and changes no schema. Every refusal exits 2 with a text
ending in `; nothing was written`; success exits 0, including zero rows for a folder that holds non-own files but no event
files. The five core-only codes are `INVALID_ARGUMENTS`, `NOT_A_DIRECTORY`, `UNKNOWN_ADAPTER`, `ADAPTER_UNSUPPORTED` and
`INVALID_ADAPTER_RESULT`. The fifteen adapter-returnable codes are `ADAPTER_INCOMPATIBLE`, `SCAN_LIMIT`,
`PATH_UNREPRESENTABLE`, `TOO_MANY_EVENT_FILES`, `EVENT_PATH_LIMIT`, `NO_FILES`, `EVENT_PATH_BACKSLASH`, `FILE_OVER_CAP`,
`EVENT_PROFILE`, `TAG_UNREPRESENTABLE`, `TOTAL_READ_OVER_CAP`, `ENTRY_LIMIT`, `TAG_BYTE_SCAN_LIMIT`, `ROW_LIMIT`,
`RETAINED_BYTE_LIMIT`.

| Condition | Code | Exit | Fixed text |
| --- | --- | --- | --- |
| Grammar or missing/extra argument | `INVALID_ARGUMENTS` | 2 | `the arguments are not valid; nothing was written` |
| `PATH` is not a directory | `NOT_A_DIRECTORY` | 2 | `the path is not a folder; nothing was written` |
| `--adapter` is not installed | `UNKNOWN_ADAPTER` | 2 | `the adapter is not installed; nothing was written` |
| No `_tag_inventory` or wrong signature | `ADAPTER_UNSUPPORTED` | 2 | `the adapter does not support tag inventory; nothing was written` |
| Adapter cannot import or bind the core helpers | `ADAPTER_INCOMPATIBLE` | 2 | `the adapter and core versions are incompatible; nothing was written` |
| Walker depth, folder, or entry cap | `SCAN_LIMIT` | 2 | `the folder tree exceeds the 64-depth, 10000-folder or 1000000-entry scan limit; nothing was written` |
| A yielded path is not UTF-8 encodable | `PATH_UNREPRESENTABLE` | 2 | `a path is not valid UTF-8; nothing was written` |
| More than 1,024 event paths seen | `TOO_MANY_EVENT_FILES` | 2 | `more than 1,024 event files were found; nothing was written` |
| Seen event-path bytes over 16 MiB | `EVENT_PATH_LIMIT` | 2 | `the event paths exceed the 16 MiB retained path limit; nothing was written` |
| No non-own files at all | `NO_FILES` | 2 | `no files to record: the folder is empty or holds only the manifest; nothing was written` |
| Backslash in an event path on POSIX | `EVENT_PATH_BACKSLASH` | 2 | `an event path contains a backslash; nothing was written` |
| File over 128 MiB at the descriptor | `FILE_OVER_CAP` | 2 | `the event file exceeds the 128 MiB TensorBoard limit; nothing was written` |
| Open, profile, framing, or race refusal | `EVENT_PROFILE` | 2 | `the event file does not satisfy the strict TensorBoard profile; nothing was written` |
| Empty, invalid-UTF-8, or over-4,096-byte tag | `TAG_UNREPRESENTABLE` | 2 | `a scalar tag cannot be represented in schema 0.5; nothing was written` |
| Total read would exceed 512 MiB | `TOTAL_READ_OVER_CAP` | 2 | `the event files exceed the 512 MiB total read limit; nothing was written` |
| More than 2,000,000 entries | `ENTRY_LIMIT` | 2 | `the scalar scan exceeds the 2,000,000-entry limit; nothing was written` |
| More than 64 MiB of tag bytes | `TAG_BYTE_SCAN_LIMIT` | 2 | `the scalar scan exceeds the 64 MiB tag-byte limit; nothing was written` |
| A 10,001st distinct tag | `ROW_LIMIT` | 2 | `the scalar inventory exceeds the 10,000-tag limit; nothing was written` |
| Retained tags would exceed 16 MiB | `RETAINED_BYTE_LIMIT` | 2 | `the scalar inventory exceeds the 16 MiB distinct tag-byte limit; nothing was written` |
| Malformed or missing adapter envelope | `INVALID_ADAPTER_RESULT` | 2 | `the adapter did not return a valid tag inventory; nothing was written` |

The `SCAN_LIMIT` text is formatted at import from the three `files.MAX_SCAN_*` constants (`files.py:30-32`), and a test
asserts the emitted sentence equals the formatted one. The third number is `MAX_SCAN_FILES` reused as the entry cap, and
the noun is `entry` because `iter_scan_files` counts every entry. The `TOTAL_READ_OVER_CAP` text names the 512 MiB budget,
not the exact stopping point: the last chunk may end up to 1 MiB past it (3.2). The `EVENT_PATH_LIMIT` text likewise keeps
the name "retained path limit" for a counter that sums every event path seen (3.1). Five sentences are byte-identical to
the delivered constants at `adapter.py:131-137` and `adapter.py:170-171` (profile, over-cap, tag, backslash, surrogate);
the `NO_FILES` sentence keeps the delivered first clause and drops the guidance, so it is not byte-identical.

The total order, highest first, with every tie-break named:

1. `INVALID_ARGUMENTS` from the grammar. Nothing is resolved before it, so nothing can tie with it.
2. `ADAPTER_INCOMPATIBLE` whenever it occurs, pre-walk, mid-walk, or mid-read. A broken helper contract invalidates any
   content conclusion, so it is terminal and outranks everything already observed: the route stops at once and discards
   the recorded failure. The three checks that cannot tie with it run before the first helper call, in this order:
   `NOT_A_DIRECTORY`, then `UNKNOWN_ADAPTER`, then `ADAPTER_UNSUPPORTED`.
3. Discovery, by rank and not by arrival: `SCAN_LIMIT` (1), `PATH_UNREPRESENTABLE` (2), `TOO_MANY_EVENT_FILES` (3, more
   than 1,024 event paths seen), `EVENT_PATH_LIMIT` (4, more than 16 MiB of seen event-path bytes). The first occurrence
   of each rank is recorded; the walk continues after 2 to 4 and stops at 1; the lowest recorded rank is reported, and
   ranks 3 and 4 never depend on retention, so a folder over both reports 3 in either `os.scandir` order.
4. After the walk, only when no discovery rank was recorded: `NO_FILES`, then `EVENT_PATH_BACKSLASH`.
5. Reads, in sorted event-path order. For one file, `FILE_OVER_CAP` from the fstat precedes `TOTAL_READ_OVER_CAP`, which
   precedes any classification of bytes. Per record: validate the tag (`TAG_UNREPRESENTABLE` is recorded, the scan
   continues), increment entries, add scanned tag bytes, check `ENTRY_LIMIT` before `TAG_BYTE_SCAN_LIMIT`, then for a
   valid new tag check `ROW_LIMIT` before `RETAINED_BYTE_LIMIT`.
6. A profile failure, including `FILE_OVER_CAP`, refuses at the file that produced it, before any of that file's records
   are parsed; a recorded tag failure does not abort. A scan cap, `ROW_LIMIT` and `RETAINED_BYTE_LIMIT` included, stops
   the scan immediately and never reads a further file. On any stop the order is the recorded profile failure, else the
   recorded tag failure, else the cap that stopped the scan. A cap is reported when it binds, or not at all; there is no
   completed-scan path.
7. `INVALID_ADAPTER_RESULT` only when nothing else failed and the envelope is invalid.

These are rules, not cases: entry cap rank first; `ENTRY_LIMIT` before `TAG_BYTE_SCAN_LIMIT`; `ROW_LIMIT` before
`RETAINED_BYTE_LIMIT`; `FILE_OVER_CAP` before `TOTAL_READ_OVER_CAP`; profile before tag; an observed failure before a
cap; `ADAPTER_INCOMPATIBLE` before everything observed. A cap refusal prints its one fixed text and nothing else: no
summary header, no rows, no elision line, in either mode.

## 8. Per-module admission checklist

| File | Change | Why admitted |
| --- | --- | --- |
| `src/runevidence/checks/files.py` | One private walk generator, `iter_files` delegating, `iter_scan_files`, `_read_scan_parts` | The walk and the protected read live in one module |
| `src/runevidence/adapter_tags.py` (new) | Envelope validation, totals, sort, patterns, streams, driver | Read-only policy stays out of the writer-bearing CLI |
| `src/runevidence/cli.py` | Subparser appended last, after `adapters`, `cmd_adapter_tags`, `_adapter_tags_main`, dispatch | One public route; no lock, load, or write |
| `packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py` | `_tag_inventory`, caps, compatibility guard, envelope | Profile knowledge stays in the optional package |
| `packages/runevidence-tensorboard/tests/test_tensorboard_adapter.py` | Inventory, incompatible-pair, and constant/text equality tests | No version or floor literal changes |
| `tests/test_cli_adapter_tags.py` (new) | Route, streams, caps, total order, envelope, race cases, `iter_files` unchanged, core-import assertion | One focused module |
| `tests/test_experimental_cli_parser_contract.py` | Move the current CLI pair to a new historical constant, refresh `CLI_HASH` and `READER_HASH`, add the pair to both exclusion checks and the historical union, extend `ROUTES` (line 217) and the count (line 275), extend both route projections (lines 280, 282) | The route and the pinned reader test both change; 38 to 39 |
| `tests/test_experimental_staged_reader.py`, `tests/test_experimental_versioned_manifest.py` | Add the route, 38 to 39 (line 500 and line 359) | Both public route-set pins |
| `tests/test_cli_writer_admission.py` | `len(sub.choices)` 38 to 39 (line 1526) | Subcommand count pin |
| `tests/test_docs_contract.py` | Add one assertion that the guide names the route; the README route-name and flag-name tests are this file at `:111-119` and `:133-150` | Docs cannot lag the route or its options |
| `README.md`, `docs/adapters.md`, `docs/tensorboard-guide.md` | Route row beside `adapters` (line 370); TensorBoard section (lines 364-429); quick reference and caps (lines 11-25, 96-99) | Names the route, its options, caps, and streams |

No other file is admitted. The count 38 lives in four places plus the tuple: `ROUTES` and its assertion
(`tests/test_experimental_cli_parser_contract.py:217`, `:275`), the two route sets (staged reader `:500`, versioned
manifest `:359`), and `len(sub.choices)` (`tests/test_cli_writer_admission.py:1526`); all five move to 39, with
`adapter-tags` appended last because `ROUTES` pins registration order. The current `CLI_HASH` pair joins the historical
union (`:240-243`) and both exclusion checks (`:240-244`, `:288-291`); the current `READER_HASH` joins
`HISTORICAL_READER_HASHES` (`:172-196`), and both route projections (`:280`, `:282`) gain `adapter-tags`.

## 9. Verification plan

1. **Rows, counts, and empty input.** Two event files, overlapping tags, a repeated step, and a tag only in the second:
   assert exact tags, counts, `kind`, derived totals, and order. A no-non-own-file directory refuses `NO_FILES`; a
   non-event-only directory exits 0 with `rows: []`, `event_files: 0`, and the text line. Build with
   `tests/tensorboard_builder.py:253` and `:257`.
2. **Patterns and nulls.** For every non-null row, `TagFilter([pattern]).matches(tag)` is true and a different tag does
   not match. Cover `\`, `*`, `?`, a newline, a 4-byte code point, 1,024 and 1,025 code points (pattern then null), and a
   NUL tag whose row carries a null pattern and a count.
3. **Discovery bounds and order.** Patch each cap small: depth, folders, and entries return `SCAN_LIMIT` with text
   formatted from the three `files.MAX_SCAN_*` constants (`files.py:30-32`). The entry cap counts files, directories,
   dangling links, FIFOs, ignored directory entries, and containment rejects; a 1,025th event file refuses, and a patched
   path byte cap refuses with `EVENT_PATH_LIMIT`. A surrogate filename returns `PATH_UNREPRESENTABLE`; a backslash event
   filename returns `EVENT_PATH_BACKSLASH`. A corrupt early event file plus a late surrogate returns the surrogate text
   with a read sentinel proving no open. A surrogate plus a later event-count overflow returns `PATH_UNREPRESENTABLE` in
   both `scandir` orders.
4. **`iter_files` unchanged.** On a fixture tree with nested directories, an unreadable directory, an in-root link, an
   outside link, an ignored directory, a dangling link, and a FIFO, assert the exact `iter_files` path list and order
   against a pre-refactor recording, and assert `iter_scan_files` visits the same regular files, skips the unreadable
   directory silently, and counts every entry.
5. **File and race edges.** 1,024 tiny event files succeed and 1,025 refuse with empty stdout. With a small per-file cap:
   a file at the cap parses; cap plus one refuses; a file that grows past the per-file cap during the read refuses
   `FILE_OVER_CAP`; a file that shrinks reports `changed`; an fstat over the cap refuses without a read, proven by a read
   sentinel, and returns size 0. With a small total cap, two files refuse before the second read, a per-file over-cap
   there reports `FILE_OVER_CAP` first, and a file that grows past the remaining budget mid-read refuses
   `TOTAL_READ_OVER_CAP` with the bytes actually read. `read_so_far` sums the returned sizes for `ok`, over-cap,
   `changed`, over-total, and unreadable, and stays put on a metadata-only refusal.
6. **Streams, no partial output, and no writes.** A text refusal leaves stdout empty and writes one `ERROR: ` line to
   stderr; a JSON refusal writes one parseable document with no partial rows; a failure in the last file behaves
   identically. AST assertions forbid write calls in `adapter_tags.py` and `cmd_adapter_tags` (`open` write mode,
   `Path.write_*`, `os.remove`, `os.replace`, `save_manifest`, `save_raw`), plus a sentinel
   (`test_experimental_staged_reader.py:116-130`).
7. **JSON errors, totals, and the envelope.** Every code returns `ok: false`, that code, the exact text, and exit 2,
   including `ADAPTER_INCOMPATIBLE` and `NO_FILES`; cover `--bogus --json`, missing `PATH`, missing `--adapter`, a file
   `PATH`, and an unknown adapter. Envelope cases: wrong status, an unknown code, `rows` not a list, a 3-item row, a `str`
   tag, over-4,096 bytes, invalid UTF-8, a bool count, a zero count, a count over 2,000,000, a sum of counts over
   2,000,000, `event_files` 0 with rows, a duplicate tag, 10,001 rows whose first row is malformed, and a 16 MiB plus one
   byte set; each is `INVALID_ADAPTER_RESULT`, and the 10,001-row case must fail on the count before reading a row. A
   grep scoped to `adapter_tags.py` and `cmd_adapter_tags` finds no `selectable_`, `selected_`, or `summary` identifier;
   `adapter.py` keeps its `tag_summary` and `TAG_SUMMARY_LIMIT`, which this route never uses.
8. **Total order ties and order independence.** Fixtures that trip both sides assert each tie-break: `SCAN_LIMIT` against
   a surrogate entry, `TOO_MANY_EVENT_FILES` against `EVENT_PATH_LIMIT`, `ENTRY_LIMIT` against `TAG_BYTE_SCAN_LIMIT`,
   `ROW_LIMIT` against `RETAINED_BYTE_LIMIT`, an earlier tag failure against a later profile failure, an observed failure
   against a scan cap, and `FILE_OVER_CAP` against `TOTAL_READ_OVER_CAP` for one file. A fixture that exceeds both
   discovery thresholds, with the count cap reached first or last, reports `TOO_MANY_EVENT_FILES` (rank 3) in both
   `scandir` orders, so retention stopping at rank 4 cannot hide rank 3. The same discovery fixture walked twice with
   opposite `os.scandir` order (a patched iterator) reports the same code; a `TypeError` from `_read_scan_parts` after a
   recorded tag failure returns `ADAPTER_INCOMPATIBLE`.
9. **Compatibility, pins, and docs.** Remove `_tag_inventory`: `ADAPTER_UNSUPPORTED`, exit 2, no walk; a builtin method
   where `inspect.signature` raises refuses identically. Simulate a core without `iter_scan_files` or `_read_scan_parts`:
   `ADAPTER_INCOMPATIBLE`, its text, exit 2, no traceback, adapter still imports. Add a test that no module under
   `src/runevidence` imports `runevidence_tensorboard`; the existing tool-library test (`tests/test_adapters.py:353-359`)
   matches only the bare `tensorboard`. Guard the constant/text assertions with `pytest.importorskip`, then run the
   parser contract, both route sets, the subcommand count, the docs contract, and `runevidence adapters`.

## 10. Decisions requested

One decision is requested: **admit `adapter-tags` as a new public read-only CLI route.** It adds one route, two options,
one JSON identifier, and 20 error codes, and changes no schema, locator, result, writer, budget, lock, cache, storage,
package version, or dependency floor.

## 11. Non-goals

- Non-scalar kinds: strings, histograms, images, audio, tensors, TF2 media and histograms.
- `--match` or any filter input, and filtered inventory generally; per-step or per-occurrence selection; sampling,
  truncation, pagination, summaries, or partial listing; tag-to-result creation; `--tags` editing; `init`.
- Refresh, rehash, migration, any manifest read or write, and any schema, locator, result, budget, lock, storage, or
  `Adapter` API change; SQLite, the workspace CLI, or any derived cache.
