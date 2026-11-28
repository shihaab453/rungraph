# `adapter-tags`: a bounded read-only scalar tag inventory (design RFC v3)

Status: **DESIGN PROPOSAL. NOTHING IMPLEMENTED AND NOTHING AUTHORIZED BY THIS DOCUMENT.**

One new read-only route lists the distinct supported scalar tags in a TensorBoard folder with their entry counts and a
literal `init --tags` pattern for each; it reads event files, prints one document, and writes nothing.

## 0. Changes in this version

v0.3 revisions:

- Discovery memory is bounded per directory: one private walk generator serves the unchanged `iter_files` and a new
  `iter_scan_files`, which counts every entry with no per-directory list (3.1, 3.6).
- Retained event paths gain a 16 MiB byte cap and the code `EVENT_PATH_LIMIT`, so the set grows from 19 to 20 with none
  removed; one total order with named tie-breaks replaces the precedence list (3.5, 7).
- The summary is deleted everywhere; the envelope shrinks to `status`, `rows`, `event_files`, or `status` and `code`; core
  derives every total; the four `selectable_*` and `selected_*` fields are gone (2, 6).
- Limits are restated honestly: an init-parity column narrowed to the three caps that can refuse an accepted folder, the
  density arithmetic and 256-pattern replay limit (3.5, 5). A pattern is null above 1,024 code points or on U+0000 (4).
  An over-cap file refuses from metadata without reading; each returned size is added to the invocation-wide `read_so_far`
  (3.2). Two assertions are added: core never imports `runevidence_tensorboard`, and `iter_files` is unchanged (9).

| Rejection theme | Design element that removes it |
| --- | --- |
| Discovery materialised and sorted a whole tree | `iter_scan_files` streams `os.scandir` with no list and no sort, so per-directory memory is O(1); only event paths are retained, at most 1,024 and 16 MiB (`files.py:97-156`). |
| Unbounded filter cache, per-tag decisions, skipped-tag accounting | No filter input and no skipping. One dict keyed by raw tag bytes, capped at 10,000 rows and 16 MiB; an empty, invalid-UTF-8, or over-long tag refuses. |
| Old-core packaging claim the metadata does not support | The claim is dropped. The adapter stays at 0.1.1 with `runevidence>=0.1.1,<0.2.0`; the refusal is a defensive guard (6.4). |
| Summary counts and an incomplete error contract | No summary anywhere; a closed 20-code set, one total order with named tie-breaks, one fixed text per code, defined stdout and stderr (2, 7). |
| Pattern input transport (`--match`) | Removed. No pattern is parsed from user input; patterns are derived from validated tags. |

## 1. Problem and scope

`init` already reports a bounded diagnostic when a default scalar scan exceeds its budget: up to 20 tags by entry count,
each JSON-escaped, documented as "a bounded diagnostic, not a complete inventory of every tag or kind"
(`docs/tensorboard-guide.md:96-99`; implementation at `adapter.py:937-953`). It appears only after a failure and leaves a
user to hit the 10,000-result refusal or read binary event files. This route answers that question and bounds every
stage: one route, one adapter, one kind, one directory, and no partial listing.

## 2. Output document

```
runevidence adapter-tags PATH --adapter NAME [--json]
```

`PATH` is required and must be a directory. `--adapter` is required and has no default, unlike `init`'s `generic` default
(`src/runevidence/cli.py:3255`). `runevidence adapters` lists names (`cli.py:2941-2964`).

A row carries `tag` (the exact decoded tag, no normalisation), `kind` (`"scalar"`, the only admitted kind), `count`
(supported scalar entries, where a repeated step and a duplicate event file each add one), and `pattern` (a literal
`--tags` pattern with `\`, `*`, and `?` escaped and every other code point literal; null above 1,024 code points or when
the tag contains U+0000; section 4).

Rows sort by exact tag in code-point order. JSON is authoritative:

```json
{"format": "runevidence-adapter-tags-v1", "version": "0.1", "adapter": "tensorboard",
 "rows": [{"tag": "eval/acc", "kind": "scalar", "count": 3, "pattern": "eval/acc"},
          {"tag": "loss*", "kind": "scalar", "count": 1, "pattern": "loss\\*"}],
 "totals": {"tags": 2, "entries": 4, "tag_bytes": 13, "event_files": 1}, "exit_code": 0}
```

`tags` is `len(rows)`, `entries` is the sum of `count`, and `tag_bytes` is the sum of distinct tag UTF-8 lengths, all
derived by core from the adapter's rows (6.2). `event_files` is the number of event files retained by a successful scan;
the success document has no `ok` field. Text mode writes one row per line to stdout: the JSON-escaped tag and the count
with one space, for example `"eval/acc" 3`, using `json.dumps(tag, ensure_ascii=True)`; there is no header or pattern
column. Zero rows prints one fixed line, `no scalar tags were found`, and `"rows": []` in JSON, for no event files and
for event files with no supported scalars alike; both exit 0. A folder with no non-own files is the separate `NO_FILES`
refusal. Streams are fixed: JSON success and JSON refusal each write one document to stdout, so a refusal is visible
there; a text refusal writes one line, `ERROR: <text>`, to stderr and leaves stdout empty. Success documents carry
`format`, `version`, `adapter`, `rows`, `totals`, `exit_code`; error documents carry the same `format` and `version`,
`ok: false`, `code`, `error`, and `exit_code`. The value-to-locator matrix does not apply: no value, locator, result, or
manifest is produced.

## 3. Reader profile

### 3.1 Discovery

`TensorboardAdapter.discover` builds `sorted(...)` over every non-own file (`adapter.py:196-202`); the route never calls
it. The delivered walker, `iter_files` (`files.py:97-156`), sorts and materialises one directory before yielding:
`sorted(os.scandir(current))` plus `dirs` and `files` lists (`files.py:122-126`), measured at about 704 B per regular-file
entry, near 671 MiB for 1M files in one directory. It counts only regular files, after the listing, so dangling links,
FIFOs, ignored directories and a 10M-entry directory are never counted (`files.py:148-151`).

One private generator, `_iter_files_walk(root, folder, *, sort, max_entries)`, serves two callers:

- `iter_files(path, folder=None)` delegates with `sort=True, max_entries=None` and keeps its delivered behaviour exactly:
  sorted per directory, regular files only, files before subdirectories (`files.py:148-154`), `MAX_SCAN_FILES` counted
  after the split, and the three `ScanLimitError` messages unchanged (`files.py:114-120`). Every caller sees identical
  output: the generic adapter (`generic.py:50`), the file checker (`files.py:624`), and edit planning (`edit.py:703`);
  `init` passes nothing new.
- `iter_scan_files(root, *, max_entries)` delegates with `sort=False, max_entries=N`. It counts every entry yielded by
  `os.scandir` against `max_entries` before classifying it, raising `ScanLimitError` past the cap: regular files,
  directories, links, FIFOs, sockets, ignored directories, and containment rejects all count, and `IGNORED_DIRS` contents
  are not descended into but the ignored entry itself counts. `max_entries` replaces the regular-file counter.

Because `sort=False` keeps the iterator open instead of building and sorting a list, a directory of any size costs O(1)
memory, and the walk holds O(depth) open iterators, at most 64. The inventory uses
`iter_scan_files(root, max_entries=files.MAX_SCAN_FILES)` and never `iter_files`.

For each yielded path, in walk order:

1. `encoded = path.encode("utf-8")`. A `UnicodeEncodeError` returns `PATH_UNREPRESENTABLE`, the condition and text of
   `_refuse_paths` (`adapter.py:543-554`, text at `adapter.py:171`). The encoded bytes are kept.
2. If `is_own_file(path)` is false, set a non-own-file flag, mirroring the filter in `discover` (`adapter.py:199`);
   event files set it too, and the manifest entry can never be an event file.
3. If the basename contains `.tfevents` case-insensitively, using the checker's predicate (`checks/results.py:102-105`,
   imported at `adapter.py:62`), retain the encoded path and add its length to a running byte total.
4. On the 1,025th retained event path, return `TOO_MANY_EVENT_FILES`.
5. If the running path-byte total would exceed 16 MiB, return `EVENT_PATH_LIMIT`; the count is checked before the bytes,
   so a step that would trip both reports the count.

After the walk, a false non-own-file flag returns `NO_FILES`, then a backslash in any retained event path on a non-Windows
host returns `EVENT_PATH_BACKSLASH`, the delivered POSIX refusal (`adapter.py:543-554`). Both are checked before the first
open, so no read can mask them. A folder with non-own files but no event files is not `NO_FILES`: `init` writes a
manifest with artifacts and zero results there, and the route returns zero rows with `event_files: 0`. The retained bytes
are sorted (UTF-8 byte order is code-point order), decoded, and passed to `_refuse_paths(event_paths, event_paths)`: a
backslash is a literal filename byte, and `_parts_for` normalises it to `/` (`files.py:208-216`, `files.py:274-293`).

### 3.2 Pre-read and read

The delivered TensorBoard read always hashes and reads to EOF. `_read_tensorboard_snapshot` allocates only inside the cap
(`files.py:1443-1446`), hashes while streaming (`files.py:1456`), and for an over-cap file keeps no buffer yet still reads
to EOF before refusing (`files.py:1447-1466`, `files.py:1475-1498`). Add one non-hashing helper to
`src/runevidence/checks/files.py`: `_read_scan_parts(root, parts, *, cap, total_cap, read_so_far)`, returning
`(state, data, size)`. It opens through `_open_protected` (`files.py:484-533`), so containment is the descriptor walk
alone. Then:

1. `parts is None` returns `refused-path`; a non-`ok` open state is returned unchanged with its delivered name
   (`files.py:1375`). Otherwise `os.fstat(fd)` must be regular with the same `(st_dev, st_ino)` as the pre-open `lstat`,
   else `changed` (`files.py:1379-1385`).
2. If `st_size > cap`, return `("over-cap", None, st_size)` from descriptor metadata without reading a byte. This is a
   deliberate divergence from the delivered reader, which stream-hashes the whole file before reporting over-cap
   (`files.py:1427-1499`), and the route makes no digest claim; a file that shrinks below the cap still reports over-cap.
3. Otherwise the same fstat size is checked against a 512 MiB budget that spans the invocation, not one file: crossing it
   returns `over-total` before the read and adds nothing to `read_so_far`. For `ok`, `over-cap`, and `changed` the caller
   adds the returned size, the bytes read, to `read_so_far`. One buffer is sized from the fstat and extended only as bytes
   arrive, never above `cap + 1`; reads stop at EOF or at `cap + 1` bytes. `total > cap` is `over-cap`; `total != st_size`
   is `changed`; otherwise `ok`. This mirrors the delivered state machine for an at-or-below-cap fstat exactly, while
   never reading past `cap + 1`.
4. The leaf is re-stat'ed by `_post_read_stat` (`files.py:548-552`) and identities compared (`files.py:1468-1473`); a
   missing post-stat is `changed`, any other `OSError` is `unreadable`. Descriptors close in a `finally` through
   `_close_protected` (`files.py:534-540`), including every early return. The helper retains no value and reads at most
   the cap plus one byte, so only tag bytes and counts survive. On hosts without descriptor support it inherits the
   delivered weaker guarantee (`files.py:443-448`): a parent swap is not detectable.

### 3.3 Scan and retention

The entry point is `iter_supported_scalars(data)` (`tensorboard_events.py:802-821`), a lazy generator over
`_iter_winning_values` (`tensorboard_events.py:732-737`). It yields every supported scalar in file order with exact tag
bytes and the step (`ScalarRecord`, `tensorboard_events.py:165-178`), builds no result, and takes no budget. The route
calls it with the file bytes, so `_Budget` (`adapter.py:440-471`), built in `_State` (`adapter.py:499-540`) and charged
only inside `_read_event_file` (`adapter.py:772`), is never reached and the 10,000-result budget is not enforced.

For each record, in this order:

1. Validate the tag: 1 to 4,096 bytes, decode as UTF-8, then 1 to 4,096 code points. An empty, invalid-UTF-8, or
   over-long tag records `TAG_UNREPRESENTABLE` and the scan continues. `_decoded_tag` (`adapter.py:968-1017`) supplies
   the byte rule; `models.MAX_TENSORBOARD_TAG` supplies the point rule (`models.py:73`, `models.py:832-838`,
   `models.py:859-875`). Both bind: 4,096 four-byte points are 16,384 bytes.
2. Increment `entries`, including for a tag that step 1 refused.
3. Add `len(record.tag)` to `scanned_tag_bytes`, the UTF-8 length `init` charges at `adapter.py:772`.
4. Check `entries > 2,000,000` before `scanned_tag_bytes > 64 MiB`; either stops the scan.
5. For a new tag, check `len(rows) + 1 > 10,000` before `retained_bytes + len(tag) > 16 MiB`; either stops the scan.
6. Increment the dict entry for the raw bytes, or insert it.

Values unpack while classifying (`tensorboard_events.py:750-794`) and are not stored. Duplicate event files, including
two paths to one inode through an in-root link, count twice, as at `init`.

### 3.4 Failure policy

Only two content ranks survive (`adapter.py:173-179`): `_PROFILE = 1`, shared by an over-cap file and a profile refusal
(`adapter.py:619-641`), and `_TAG = 2`; there is no id, name, expensive-pattern, or budget rank. A profile failure ends
the scan at the end of that file and no later file is read; reads are sorted, so it is the failure `_State.raise_first`
(`adapter.py:536-540`) would have selected. A tag failure is recorded and the scan continues, so a later profile failure
outranks it. A scan cap stops the scan immediately, and an observed profile or tag failure is reported instead, since
both outrank every cap. Rendering starts only after envelope validation, so no header or partial row set escapes.

### 3.5 Caps

Every cap refuses the whole listing; fixed texts are in section 7, and the parity column marks `init`'s own checks.

| Stage | Cap | Value | Code | `init` parity | Why this number |
| --- | --- | --- | --- | --- | --- |
| Discovery | entries, depth, folders | 1,000,000 / 64 / 10,000 | `SCAN_LIMIT` | Partly: depth and folders are the walker's, the entry count is route-only | Reuses `MAX_SCAN_FILES` as an entry count so no directory of any entry type makes the walk unbounded (`files.py:30-32`). |
| Discovery | event files | 1,024 | `TOO_MANY_EVENT_FILES` | No | `init` has no event-file bound, only per-file and per-manifest budgets (`adapter.py:125-126`), so there is no number to match. |
| Discovery | retained event-path bytes | 16 MiB | `EVENT_PATH_LIMIT` | No | Sum of encoded path lengths, one tag budget. A Windows path can be tens of KiB because a component is 255 UTF-16 units at depth 64. |
| Pre-read | file size | 128 MiB | `FILE_OVER_CAP` | Yes | `files.TENSORBOARD_MAX_FILE_BYTES` (`files.py:191`), the cap `init` applies at `adapter.py:631-633`; not `locator_profiles.MAX_FILE_BYTES`, which is 50 MiB. |
| Scan | total read | 512 MiB | `TOTAL_READ_OVER_CAP` | No | Four times the per-file cap. `init` has no total cap. Declared work bound. |
| Scan | entries | 2,000,000 | `ENTRY_LIMIT` | No | 200 times `adapter.MAX_RESULTS` (`adapter.py:125`). A work bound, not a density consequence: a one-byte-tag `simple_value` entry costs about 10 bytes because `Summary.value` repeats, so 512 MiB admits about 53.6M entries. |
| Scan | tag bytes | 64 MiB | `TAG_BYTE_SCAN_LIMIT` | No | Four times `adapter.MAX_TAG_BYTES` (`adapter.py:126`). Bounds long-tag decode work. |
| Retained | distinct rows | 10,000 | `ROW_LIMIT` | Same constant, wider scope | Exactly `adapter.MAX_RESULTS`; more distinct tags than one `init` can select. |
| Retained | distinct tag bytes | 16 MiB | `RETAINED_BYTE_LIMIT` | Same constant, wider scope | Exactly `adapter.MAX_TAG_BYTES`; not `tag_filter.MAX_TAG_BYTES = 4096` (`tag_filter.py:20`), which bounds one tag. |

Only event files, retained path bytes, and total read can refuse a folder unfiltered `init` accepts; the per-file
128 MiB size check, depth, and folders are `init`'s own. Entries, tag bytes, rows, and retained bytes cannot: `init`
charges one result and the tag bytes on every entry, so 10,001 distinct rows or 16 MiB plus one byte of distinct tag
bytes already exceeds its 10,000-result or 16 MiB budget, and 2,000,000 entries or 64 MiB scanned bytes exceeds it sooner.

### 3.6 Memory and work

| Item | Bound |
| --- | --- |
| Walker | O(depth) open `os.scandir` iterators, at most 64, and O(1) memory per directory; no list and no sort key array |
| Retained event paths | At most 16 MiB of encoded path bytes by cap, plus about 42 KiB of object and list overhead for 1,024 paths |
| Retained tags | At most 16 MiB, because keys are raw UTF-8 bytes, not `str` objects |
| Per-row Python overhead | 33 B key header + 24 B dict entry + 2 B index + up to 28 B count, about 87 B, 0.83 MiB total |
| Sort | About 78 KiB for 10,000 pointers, plus Timsort scratch of at most 40 KiB, after the last file buffer is closed |
| Envelope rows | About 0.8 MB for 10,000 `[tag_bytes, count]` pairs; the tag bytes are the same objects as the keys |
| One file buffer | At most 128 MiB plus one byte, sized from the fstat and extended only as bytes arrive, one file at a time |
| Chunk | 1 MiB `_READ_CHUNK` (`files.py:185`) |
| Parser transient | A tag slice up to `MAX_SUMMARY_BYTES` (16 MiB, `tensorboard_events.py:57`, checked at `:725`) before the 4,096-byte rule, and `_tag_bytes` copies a bytearray slice to `bytes` (`tensorboard_events.py:795-799`): about 32 MiB while the copy exists |
| Peak | About 195 MiB upper bound: 34 MiB retained + 128 MiB buffer + 1 MiB chunk + 32 MiB parser transient. A single-slice estimate gives about 180 MiB; the copy is counted here, so this is an upper bound, not an exact figure |

The decoded `str` copies for `_refuse_paths` and rendering are not co-resident with the file buffer. Raw bytes keys make
the 16 MiB tag claim exact: a CPython `str` can take four bytes per code point when widths are mixed, which would
multiply the budget by up to four. Text and JSON emit one row at a time, so no full document is retained.

The path figure is a byte cap, not a per-path ceiling: 16,639 B is POSIX-only, and on Windows a component is 255 UTF-16
units, so 1,024 long paths would exceed 16 MiB. The byte cap bounds memory; the file count is a separate bound.

## 4. Identity and ordering

A tag's identity is its exact byte sequence, which is its exact `str` after UTF-8 decoding, because that decoding is
injective. There is no normalisation, case folding, trimming, or truncation. `count` counts entries, not steps or results,
so a repeated step, a repeated occurrence, and a second event file each add one; occurrences are not part of a row.

Rows sort by exact tag in code-point order; sorting the retained bytes gives that order, and event paths use it for
precedence. A pattern escapes every `\`, `*`, and `?` and emits every other code point literally. It is null in two
cases: the tag exceeds 1,024 code points, or it contains U+0000. The first is the parser's budget, one unit per decoded
code point (`tag_filter.py:75-107`), so no exact literal for a 1,025-point tag compiles (`MAX_PATTERN_POINTS`,
`tag_filter.py:19`). The second is transport: argv cannot carry a NUL, so a literal pattern containing that tag can
never reach `init --tags`; the row still appears with its count and a null pattern. A literal-only pattern compiles to
one segment with no wildcards and matches only equal strings (`tag_filter.py:142-146`), so every non-null row matches. The
per-tag byte bound is `tag_filter.MAX_TAG_BYTES = 4096` (`tag_filter.py:20`), unrelated to the 16 MiB manifest budget.

## 5. Checker and consumers

The checker is unchanged: no finding code, severity, schema version, locator kind, data field, or manifest, and
`validate`, `inspect`, `db-*`, and the workspace CLI cannot observe the route. The route does not predict an `init`
outcome: a successful listing does not promise that replaying its patterns selects the same entries within `init`'s
budget. `tag_filter.MAX_PATTERNS = 256` (`tag_filter.py:21`) means a list of more than 256 non-null patterns cannot be
replayed in one `init --tags` call, so the route helps form patterns and does not promise one-call replay.

## 6. Adapter and CLI

### 6.1 Adapter method

TensorBoard adds a private `_tag_inventory(root)`, not declared on `Adapter` (`src/runevidence/adapters/base.py:63-77`).
It returns only builtins:

```
{"status": "ok", "rows": [[b"eval/acc", 3], [b"loss*", 1]], "event_files": 1}
{"status": "refused", "code": "TOO_MANY_EVENT_FILES"}
```

Rows are `[tag_bytes, count]` pairs in any order; core sorts. The adapter returns no totals, no booleans, no summary, and
no text, because core owns all public text. The only refusal it returns for its own state is `ADAPTER_INCOMPATIBLE`;
every other refused code reports a cap or content failure found during the walk or scan.

### 6.2 Envelope validation

Core validates before rendering, in this order:

1. The value is a dict whose `status` is a string in `{"ok", "refused"}`.
2. For `refused`: `code` is a string in the adapter set of section 7. The refusal is returned.
3. For `ok`: `rows` is a list, and `event_files` is an int (not a bool) with `0 <= event_files <= 1_024`.
4. Each row is a list or tuple of exactly two items; the tag is `bytes`, 1 to 4,096 bytes, decodes as UTF-8, and is 1 to
   4,096 code points; the count is an int (not a bool) and at least 1; tags are distinct.
5. `len(rows) <= 10_000` and the sum of distinct tag byte lengths is at most 16 MiB. An over-cap envelope is
   `INVALID_ADAPTER_RESULT`, never a cap refusal, because a violating envelope is malformed.

Anything else is `INVALID_ADAPTER_RESULT`, as is any exception the adapter method raises outside the errors core maps to
codes; core never prints a traceback. Core derives `tags`, `entries`, and `tag_bytes` from the rows, so no total can
disagree with them.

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
and the adapter already imports core internals at module import (`adapter.py:50-124`), so the design makes no older-core
promise.

Inside `_tag_inventory`, before the walk, the adapter imports `iter_scan_files` and `_read_scan_parts` from
`runevidence.checks.files` and requires each to be `callable()` and each `inspect.signature(...).bind(...)` to succeed
with the arguments the method will use. `ImportError`, `AttributeError`, `TypeError`, and `ValueError` are caught around
both the import and the calls, and any failure returns a refused envelope with `code: "ADAPTER_INCOMPATIBLE"`. Core maps
that code to the fixed text, validates the envelope, and exits 2, so no traceback escapes. The catch is deliberately
broad: a `TypeError` inside the helper reports `ADAPTER_INCOMPATIBLE`, which refuses rather than guessing. This is a
defensive guard, not a supported pairing: with released pairs the helpers and the route ship together, so it is reachable
only with a future or patched core. An older core rejects the command as an unknown subcommand before any adapter is
reached, and an adapter with no `_tag_inventory` remains `ADAPTER_UNSUPPORTED` (6.3); neither pairing walks.

### 6.5 CLI entry points

- `sub.add_parser("adapter-tags", ...)` with `p.set_defaults(func=cmd_adapter_tags)`, appended last in the subparser
  block, after the current last subcommand `adapters` (`src/runevidence/cli.py:3444`), so `ROUTES` is extended at the end.
- `--json` is read from raw argv by `_adapter_tags_main(raw)`, mirroring `_migrate_main` (`cli.py:3485-3504`): build the
  parser, parse under `redirect_stderr`, and on a non-zero `SystemExit` emit exactly the `INVALID_ARGUMENTS` document or
  text. Diagnostics are discarded, so usage errors never print an argparse line, and `--json` is honoured even after the
  bad token; `--help` keeps stdout and exit 0.
- `_main` dispatches on `raw[0] == "adapter-tags"` beside the special commands (`cli.py:3572-3573`). `cmd_adapter_tags`
  never enters `cmd_init`, `_init_under_lock`, or `_writer_lock` (`cli.py:213`), never loads a manifest, and never opens a
  file for writing; `main` keeps its `BrokenPipeError` handling (`cli.py:3549-3559`).

A new module, `src/runevidence/adapter_tags.py`, validates the envelope, derives totals, sorts and renders rows, and derives
patterns, importing only the tag-pattern constants and the adapter registry.

## 7. Migration, refusals, and fixed texts

There is no migration: the route reads no manifest, writes none, and changes no schema. Every refusal exits 2 with a text
ending in `; nothing was written`; success exits 0, including zero rows for files but no event files. The five core-only
codes are `INVALID_ARGUMENTS`, `NOT_A_DIRECTORY`, `UNKNOWN_ADAPTER`, `ADAPTER_UNSUPPORTED` and `INVALID_ADAPTER_RESULT`.
The fifteen adapter-returnable codes are `ADAPTER_INCOMPATIBLE`, `SCAN_LIMIT`, `PATH_UNREPRESENTABLE`,
`TOO_MANY_EVENT_FILES`, `EVENT_PATH_LIMIT`, `NO_FILES`, `EVENT_PATH_BACKSLASH`, `FILE_OVER_CAP`, `EVENT_PROFILE`,
`TAG_UNREPRESENTABLE`, `TOTAL_READ_OVER_CAP`, `ENTRY_LIMIT`, `TAG_BYTE_SCAN_LIMIT`, `ROW_LIMIT`, `RETAINED_BYTE_LIMIT`.

| Condition | Code | Exit | Fixed text |
| --- | --- | --- | --- |
| Grammar or missing/extra argument | `INVALID_ARGUMENTS` | 2 | `the arguments are not valid; nothing was written` |
| `PATH` is not a directory | `NOT_A_DIRECTORY` | 2 | `the path is not a folder; nothing was written` |
| `--adapter` is not installed | `UNKNOWN_ADAPTER` | 2 | `the adapter is not installed; nothing was written` |
| No `_tag_inventory` or wrong signature | `ADAPTER_UNSUPPORTED` | 2 | `the adapter does not support tag inventory; nothing was written` |
| Adapter cannot import or bind the core helpers | `ADAPTER_INCOMPATIBLE` | 2 | `the adapter and core versions are incompatible; nothing was written` |
| Walker depth, folder, or entry cap | `SCAN_LIMIT` | 2 | `the folder tree exceeds the 64-depth, 10000-folder or 1000000-entry scan limit; nothing was written` |
| A yielded path is not UTF-8 encodable | `PATH_UNREPRESENTABLE` | 2 | `a path is not valid UTF-8; nothing was written` |
| More than 1,024 event files | `TOO_MANY_EVENT_FILES` | 2 | `more than 1,024 event files were found; nothing was written` |
| Retained event paths over 16 MiB | `EVENT_PATH_LIMIT` | 2 | `the event paths exceed the 16 MiB retained path limit; nothing was written` |
| No non-own files at all | `NO_FILES` | 2 | `no files to record: the folder is empty or holds only the manifest; nothing was written` |
| Backslash in an event path on POSIX | `EVENT_PATH_BACKSLASH` | 2 | `an event path contains a backslash; nothing was written` |
| File over 128 MiB at the descriptor | `FILE_OVER_CAP` | 2 | `the event file exceeds the 128 MiB TensorBoard limit; nothing was written` |
| Open, profile, framing, or race refusal | `EVENT_PROFILE` | 2 | `the event file does not satisfy the strict TensorBoard profile; nothing was written` |
| Empty, invalid-UTF-8, or over-4,096 tag | `TAG_UNREPRESENTABLE` | 2 | `a scalar tag cannot be represented in schema 0.5; nothing was written` |
| Total read would exceed 512 MiB | `TOTAL_READ_OVER_CAP` | 2 | `the event files exceed the 512 MiB total read limit; nothing was written` |
| More than 2,000,000 entries | `ENTRY_LIMIT` | 2 | `the scalar scan exceeds the 2,000,000-entry limit; nothing was written` |
| More than 64 MiB of tag bytes | `TAG_BYTE_SCAN_LIMIT` | 2 | `the scalar scan exceeds the 64 MiB tag-byte limit; nothing was written` |
| A 10,001st distinct tag | `ROW_LIMIT` | 2 | `the scalar inventory exceeds the 10,000-tag limit; nothing was written` |
| Retained tags would exceed 16 MiB | `RETAINED_BYTE_LIMIT` | 2 | `the scalar inventory exceeds the 16 MiB distinct tag-byte limit; nothing was written` |
| Malformed or missing adapter envelope | `INVALID_ADAPTER_RESULT` | 2 | `the adapter did not return a valid tag inventory; nothing was written` |

The `SCAN_LIMIT` text is formatted at import from the three `files.MAX_SCAN_*` constants (`files.py:30-32`), and a test
asserts the emitted sentence equals the formatted one. The third number is `MAX_SCAN_FILES` reused as the entry cap, and
the noun is `entry` because `iter_scan_files` counts every entry. Four sentences are byte-identical to the delivered
constants at `adapter.py:131-136` and `adapter.py:170-171` (profile, over-cap, backslash, surrogate); the `NO_FILES`
sentence keeps the delivered first clause and drops the guidance, so it is not byte-identical.

The total order, highest first, with every tie-break named:

1. `INVALID_ARGUMENTS` from the grammar.
2. Before any walk, in this exact order: `NOT_A_DIRECTORY`, `UNKNOWN_ADAPTER`, `ADAPTER_UNSUPPORTED`,
   `ADAPTER_INCOMPATIBLE`. The path check precedes adapter resolution, and the guard runs before the first read.
3. Discovery, per entry: the entry cap first, then `PATH_UNREPRESENTABLE`, then `TOO_MANY_EVENT_FILES` before
   `EVENT_PATH_LIMIT`. The entry count increments before classification, and the event-file count before path bytes.
4. After the walk: `NO_FILES`, then `EVENT_PATH_BACKSLASH`.
5. Reads, in sorted event-path order. Per record: validate the tag (`TAG_UNREPRESENTABLE` is recorded, the scan
   continues), then increment entries, then add scanned tag bytes, then check `ENTRY_LIMIT` before
   `TAG_BYTE_SCAN_LIMIT`, then before inserting a new tag check `ROW_LIMIT` before `RETAINED_BYTE_LIMIT`.
6. A recorded profile or over-cap failure aborts at the end of the file that produced it; a recorded tag failure does not
   abort. A scan cap stops the scan immediately and never reads a further file. On any stop the order is the recorded
   profile failure, else the recorded tag failure, else the cap. After a complete scan it is the profile failure, else
   the tag failure, else the retained cap, else success.
7. `INVALID_ADAPTER_RESULT` only when nothing else failed and the envelope is invalid.

These are rules, not cases: entry cap first; `ENTRY_LIMIT` before `TAG_BYTE_SCAN_LIMIT`; `ROW_LIMIT` before
`RETAINED_BYTE_LIMIT`; profile before tag; an observed failure before a cap. A cap refusal prints its one fixed text and
nothing else: no summary header, no rows, no elision line, in either mode.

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
| `tests/test_docs_contract.py` | Add one assertion that the guide names the route; README satisfies lines 111-119, 133-150 | Docs cannot lag the route or its options |
| `README.md` | Route row beside `adapters` (line 370) | Names the route and both options |
| `docs/adapters.md` | TensorBoard section (lines 364-429) | Caps, streams, no-manifest behaviour |
| `docs/tensorboard-guide.md` | Quick reference and caps (lines 11-25, 96-99) | Connects the at-the-limit diagnostic to the route |

No other file is admitted. The count 38 lives in four places plus the tuple: `ROUTES` and its assertion
(`tests/test_experimental_cli_parser_contract.py:217`, `:275`), the two route sets (staged reader `:500`,
versioned manifest `:359`), and `len(sub.choices)` (`tests/test_cli_writer_admission.py:1526`); all five move to 39,
and `adapter-tags` is appended last because `ROUTES` pins registration order. The current `CLI_HASH` pair joins the
historical union (`:240-243`) and both exclusion checks (`:230-238`, `:287-291`); the current `READER_HASH` joins
`HISTORICAL_READER_HASHES` (`:172-195`), and both route projections (`:280`, `:282`) gain `adapter-tags`.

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
   with a read sentinel proving no open.
4. **`iter_files` unchanged.** On a fixture tree with nested directories, an in-root link, an outside link, an ignored
   directory, a dangling link, and a FIFO, assert the exact `iter_files` path list and order against a pre-refactor
   recording, and assert `iter_scan_files` visits the same regular files and counts every entry.
5. **File and race edges.** 1,024 tiny event files succeed and 1,025 refuse with empty stdout. With a small per-file cap:
   a file at the cap parses; cap plus one refuses; a file that grows past the cap during the read refuses over-cap; a file
   that shrinks reports `changed`; an fstat over the cap refuses without a read, proven by a read sentinel. With a small
   total cap, two files refuse before the second read, and a per-file over-cap there reports `FILE_OVER_CAP` first.
   `read_so_far` sums the returned sizes for `ok`, over-cap, and `changed`, and stays put on over-total.
6. **Streams, no partial output, and no writes.** A text refusal leaves stdout empty and writes one `ERROR: ` line to
   stderr; a JSON refusal writes one parseable document with no partial rows; a failure in the last file behaves
   identically. AST assertions forbid write calls in `adapter_tags.py` and `cmd_adapter_tags` (`open` write mode,
   `Path.write_*`, `os.remove`, `os.replace`, `save_manifest`, `save_raw`), plus a sentinel
   (`test_experimental_staged_reader.py:116-130`).
7. **JSON errors, totals, and the envelope.** Every code returns `ok: false`, that code, the exact text, and exit 2,
   including `ADAPTER_INCOMPATIBLE` and `NO_FILES`; cover `--bogus --json`, missing `PATH`, missing `--adapter`, a file
   `PATH`, and an unknown adapter. Envelope cases: wrong status, an unknown code, `rows` not a list, a 3-item row, a `str`
   tag, over-4,096 bytes, over-4,096 points, invalid UTF-8, a bool count, a zero count, a duplicate tag, 10,001 rows, and
   a 16 MiB plus one byte set; each is `INVALID_ADAPTER_RESULT`. A grep confirms no `selectable_`, `selected_`, or
   `summary` identifier remains.
8. **Total order ties.** Each tie-break is asserted with a fixture that trips both sides: entry cap against a surrogate
   entry, event count against path bytes, `ENTRY_LIMIT` against `TAG_BYTE_SCAN_LIMIT`, `ROW_LIMIT` against
   `RETAINED_BYTE_LIMIT`, a profile failure against a later tag failure, an observed failure against a scan cap.
9. **Compatibility, pins, and docs.** Remove `_tag_inventory`: `ADAPTER_UNSUPPORTED`, exit 2, no walk; a builtin method
   where `inspect.signature` raises refuses identically. Simulate a core without `iter_scan_files` or `_read_scan_parts`:
   `ADAPTER_INCOMPATIBLE`, its text, exit 2, no traceback, adapter still imports. Add a test that no module under
   `src/runevidence` imports `runevidence_tensorboard`; the existing tool-library test (`tests/test_adapters.py:353-359`)
   matches only the bare `tensorboard`. Put the constant/text equality assertions in the package tests or guard them with
   `pytest.importorskip`, then run the parser contract, both route sets, the subcommand count, the docs contract, and
   `runevidence adapters`.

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
