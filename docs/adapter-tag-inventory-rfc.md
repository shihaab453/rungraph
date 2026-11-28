# `adapter-tags`: a bounded read-only scalar tag inventory (design RFC v2)

Status: **DESIGN PROPOSAL. NOTHING IMPLEMENTED AND NOTHING AUTHORIZED BY THIS DOCUMENT.**

One new read-only route lists the distinct supported scalar tags in a TensorBoard folder with their entry counts
and a literal `init --tags` pattern for each; it reads event files, prints a document, and writes nothing at all.

## 0. Changes in this version

v0.2 revisions:

- Packaging stays at adapter 0.1.1 and `runevidence>=0.1.1,<0.2.0`; a mismatched pair gets `ADAPTER_INCOMPATIBLE` (6.3).
- Empty folders match `init`: `NO_FILES` when nothing non-own exists, zero rows when only non-event files do (2, 3.1, 7, 9).
- Retained memory counts event paths: about 33 MiB retained and 162 MiB peak (3.6).
- `selected_*` uses selectable rows with explicit `selectable_entries` and `selectable_tag_bytes` (2, 4, 9).
- Cap constants are module-qualified because two `MAX_TAG_BYTES` exist (3.5, 4).
- `SCAN_LIMIT` text is generated from the walker constants (7, 9).
- Text mode prints one fixed line for zero rows (2, 9).

- Adds `runevidence adapter-tags PATH --adapter NAME [--json]`. It requires no manifest.
- TensorBoard scalars are the first and only implementation, as a private, duck-typed adapter method rather than
  an `Adapter` base-class member, so `src/runevidence/adapters/base.py:63-77` is unchanged.
- There is no filter input and no `--match`; patterns are output only, so filtered inventory, the per-tag
  decision cache, pattern transport, and the shared `TagFilter` budget and cache leave this slice.
- One row per distinct scalar tag. JSON is authoritative; text prints only the JSON-escaped tag and count.
- Discovery streams the core walker, retains only event paths, and caps them at 1,024. The adapter's `discover`
  is not called; reading uses one additive protected-read helper that does not hash and refuses from descriptor
  metadata before allocating.
- Caps, texts, and precedence are closed in section 7. Packaging is unchanged by this design; a mismatched pair
  fails closed (6.3).

| Rejection theme | Design element that removes it |
| --- | --- |
| Discovery materialised and sorted a whole tree | `iter_files` is consumed as a generator; only event paths are retained, at most 1,024; `discover` is never called (`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:196-202`). |
| Unbounded filter cache and per-tag decisions | No filter input. One dict keyed by raw tag bytes, capped at 10,000 rows and 16 MiB. |
| Skipped-tag accounting with no byte bound | No skipping. An empty, invalid-UTF-8, or over-long scalar tag refuses the listing. |
| Old-core packaging claim the metadata does not support | The claim is dropped. The adapter stays at version 0.1.1 with `runevidence>=0.1.1,<0.2.0`, and an old core that lacks the helper gets `ADAPTER_INCOMPATIBLE`, not a traceback (6.3). |
| Incomplete error, precedence, and text contract | Closed 19-code set, an eight-stage order, one fixed text per code, each ending in `; nothing was written`. |
| Pattern input transport (`--match`) | Removed. No pattern is parsed from user input; patterns are derived from validated tags. |

## 1. Problem and scope

`init` already reports a bounded diagnostic when a default scalar scan exceeds its budget: up to 20 tags by entry
count, each JSON-escaped, documented as "a bounded diagnostic, not a complete inventory of every tag or kind"
(`docs/tensorboard-guide.md:96-99`; implementation at `adapter.py:934-953`). It appears only after a failure, gives
no exact patterns or selectable list, and leaves a user to hit the 10,000-result refusal or read binary event
files. This route answers that question and bounds every stage: one route, one adapter, one kind, one directory.

## 2. Output document

```
runevidence adapter-tags PATH --adapter NAME [--json]
```

`PATH` is required and must be a directory. `--adapter` is required and has no default, unlike `init`'s
`generic` default (`src/runevidence/cli.py:3255`). `runevidence adapters` lists names (`cli.py:2941-2964`).

| Field | Type | Meaning |
| --- | --- | --- |
| `tag` | string | Exact decoded tag, no normalisation. |
| `kind` | `"scalar"` | The only admitted kind. |
| `count` | integer | Supported scalar entries. Repeated steps and duplicate event files each add one. |
| `pattern` | string or null | Literal `--tags` pattern: `\`, `*`, `?` escaped, everything else literal. Null above 1,024 code points. |

Rows sort by exact tag in code-point order. JSON is authoritative:

```json
{"format": "runevidence-adapter-tags-v1", "version": "0.1", "adapter": "tensorboard",
 "rows": [{"tag": "eval/acc", "kind": "scalar", "count": 3, "pattern": "eval/acc"},
          {"tag": "loss*", "kind": "scalar", "count": 1, "pattern": "loss\\*"}],
 "totals": {"tags": 2, "entries": 4, "tag_bytes": 13, "event_files": 1,
            "selectable_entries": 4, "selectable_tag_bytes": 29,
            "selected_results_ok": true, "selected_tag_bytes_ok": true}, "exit_code": 0}
```

`tag_bytes` is the sum of distinct tag UTF-8 lengths and `entries` is the sum of `count`; both cover all rows. A
null pattern marks a tag above 1,024 code points. Both selection booleans use the same row set, the selectable
rows (those with a non-null pattern):

- `selectable_entries` is the sum of `count` over selectable rows; `selected_results_ok` is
  `selectable_entries <= adapter.MAX_RESULTS` (`adapter.py:125`).
- `selectable_tag_bytes` is the sum of `count * utf8_len(tag)` over selectable rows, the per-entry charge at
  `adapter.py:772`; `selected_tag_bytes_ok` is `selectable_tag_bytes <= adapter.MAX_TAG_BYTES` (`adapter.py:126`).
  Unselectable rows stay in `rows`, `entries`, and `tag_bytes`, but are charged to neither boolean.

Text mode prints, per row only, the JSON-escaped tag and count with one space, for example `"eval/acc" 3`; there
is no header, totals line, or pattern column. Zero rows prints exactly one fixed line, `no scalar tags were found`,
and `"rows": []` in JSON, for no event files and for event files with no supported scalars alike; both exit 0. A
folder with no non-own files is the separate `NO_FILES` refusal. Errors use a separate shape with `format`,
`version`, `ok: false`, `code`, `error`, and `exit_code`, plus `summary` only for cap refusals, at most 22 lines.

The value-to-locator matrix is not applicable: no value, locator, result, or manifest object is produced.

## 3. Reader profile

### 3.1 Discovery

`TensorboardAdapter.discover` builds `sorted(...)` over every non-own file (`adapter.py:196-202`); the route never
calls it. It consumes `iter_files(root)` (`src/runevidence/checks/files.py:97-156`), which walks lazily and yields
POSIX relative paths, bounded by `files.MAX_SCAN_DEPTH = 64`, `files.MAX_SCAN_DIRECTORIES = 10_000` and
`files.MAX_SCAN_FILES = 1_000_000` (`files.py:30-32`; enforcement at `files.py:114-120` and `files.py:148-151`).
Exceeding one raises `ScanLimitError`. Each directory listing is sorted and fully materialised before its files
are yielded (`files.py:122`), so that cost is bounded by one directory's entry count; the file cap is checked
after the listing and sort. Files precede subdirectories (`files.py:148-154`), so walk order is deterministic but
not globally sorted, and the route sorts its retained paths itself.

For each yielded path, in walk order:

1. `encoded = path.encode("utf-8")`. A `UnicodeEncodeError` returns `PATH_UNREPRESENTABLE`, the condition and
   text of `_refuse_paths` (`adapter.py:543-550`, text at `adapter.py:171`). The encoded bytes are kept.
2. If `is_own_file(path)` is false, set a non-own-file flag, mirroring the filter in `discover`
   (`adapter.py:197-198`) without retaining the path; event files set it too.
3. If the basename contains `.tfevents` case-insensitively, using the checker's predicate
   (`checks/results.py:103-105`, imported at `adapter.py:62`), retain the encoded path.
4. On the 1,025th retained event path, return `TOO_MANY_EVENT_FILES`.

After the walk, a false non-own-file flag returns `NO_FILES`. That is exactly the condition the delivered empty
refusal tests, `if not paths` on the non-own list (`adapter.py:221-226`), but the route refuses instead of writing
an empty manifest. A folder with non-own files but no event files is not `NO_FILES`: `init` writes a manifest with
artifacts and zero results there, and the route returns zero rows with `event_files: 0`.

The walk finishes, or refuses, before the first open, so a late surrogate cannot be masked by an earlier read.
The retained bytes are sorted (UTF-8 byte order is code-point order), decoded, and passed to
`_refuse_paths(event_paths, event_paths)` (`adapter.py:543-554`), keeping the delivered POSIX refusal: a backslash
is a literal filename byte, and `_parts_for` normalises it to `/` (`files.py:208-216`, `files.py:284`).

### 3.2 Pre-read and read

The delivered TensorBoard read always hashes and reads to EOF. `_read_tensorboard_snapshot` allocates only inside
the cap (`files.py:1443-1446`), hashes while streaming (`files.py:1454`), and for an over-cap file keeps no buffer
yet still reads to EOF before refusing (`files.py:1460-1466`, `files.py:1482-1493`). No non-hashing bounded read
exists. The at-the-limit diagnostic reads nothing: it is built from `_State.tag_counts`, a `Counter` filled during
the same pass (`adapter.py:513`, `adapter.py:769`), and `_budget_error` only orders it (`adapter.py:937-953`).

Add one helper to `src/runevidence/checks/files.py`: `_read_scan_parts(root, parts, *, cap, budget)`, returning
`(state, data, size)`. It opens through `_open_protected` (`files.py:484-534`), so containment is the descriptor
walk alone. Then:

1. `parts is None` returns `refused-path`; a non-`ok` open state is returned unchanged with its delivered name
   (`files.py:1334-1336`): `ok | over-cap | missing | unreadable | changed | symlinked-parent | refused-path |
   refused-alias | escapes-root`.
2. `os.fstat(fd)` must be regular with the same `(st_dev, st_ino)` as the pre-open `lstat`, else `changed`
   (`files.py:1379-1385`).
3. `st_size > cap` returns `("over-cap", None, st_size)` before allocating; `st_size > budget` returns
   `("over-total", None, st_size)` before allocating.
4. One `bytearray(st_size)` is read in `_READ_CHUNK` pieces, then one extra one-byte read. A short read or the
   extra byte means `changed`, matching the delivered race classification (`files.py:1475-1493`).
5. The leaf is re-stat'ed by `_post_read_stat` (`files.py:548-553`), identity compared (`files.py:1469-1473`), and `("ok", data, st_size)` returned.

It does not hash, retains no value, and reads at most the cap plus one byte; values are decoded per entry and
dropped, so only tag bytes and counts survive. On hosts without descriptor support it inherits the delivered
reader's weaker guarantee (`files.py:443-448`, `files.py:548-551`): a parent swap is not detectable.

### 3.3 Scan and retention

The entry point is `iter_supported_scalars(data)` (`tensorboard_events.py:802-821`), a lazy generator over
`_iter_winning_values` (`tensorboard_events.py:732-737`). It yields every supported scalar in file order with
exact tag bytes and the step (the `ScalarRecord` fields at `tensorboard_events.py:165-178`), builds no result, and
takes no budget argument. The route calls it with the file bytes, so `_Budget` (`adapter.py:440-471`), constructed
in `_State` (`adapter.py:510`) and charged only inside `_read_event_file` (`adapter.py:619`, `adapter.py:772`), is
never reached and the 10,000-result budget is not enforced.

For each record: `entries += 1` and `scanned_tag_bytes += len(record.tag)` (the UTF-8 length `init` charges at
`adapter.py:772`); validate with `_decoded_tag(record.tag)`, scalar branch (`adapter.py:968-1019`), whose returned
string is discarded; then increment the dict entry for the raw bytes, or insert it if both retained caps admit it.
`models.MAX_TENSORBOARD_TAG` enforces 4,096 code points and 4,096 UTF-8 bytes (`models.py:73`, `models.py:832-838`,
`models.py:859-875`). Values are unpacked while classifying (`tensorboard_events.py:758-792`) and not stored.
Duplicate event files, including two paths to one inode through an in-root link, count twice, as at `init`.
Retention stops at the first cap a new distinct tag would exceed, a 10,001st row or a distinct byte sum past
16 MiB; the scan still counts entries and scanned bytes afterwards, because scan caps and observed content
failures outrank retained caps. Insertion stops at the first overflow, so at most one retained cap is recorded.

### 3.4 Failure policy

Only two content ranks from the adapter's order are kept (`adapter.py:173-179`): `_PROFILE = 1` (an over-cap file
and a profile refusal share it, `adapter.py:634-640`) and `_TAG = 2`; there is no id, name, expensive-pattern, or
budget rank.

- A rank 1 failure aborts immediately. As the first in sorted event-path order it is exactly what
  `_State.raise_first` would select (`adapter.py:536-540`).
- A rank 2 failure is recorded and the scan continues, so a later rank 1 outranks it; the first rank 2 is
  reported if none appears.
- A scan cap stops the scan; an observed rank 1 or 2 is reported instead, since both outrank every cap; retained
  caps are evaluated only after a complete scan, so content and scan failures win.

Rendering starts only after the envelope is validated, so no header or partial row set escapes.

### 3.5 Caps

Every cap refuses the whole listing; nothing is truncated, sampled, or skipped. The fixed text for each code is
in section 7.

| Stage | Cap | Value | Code | Why this number |
| --- | --- | --- | --- | --- |
| Discovery | event files | 1,024 | `TOO_MANY_EVENT_FILES` | `init` has no event-file bound, only per-file and per-manifest budgets (`adapter.py:196-202`, `adapter.py:125-126`), so there is no number to match. A declared scope bound chosen so retained paths stay near the tag budget: 1,024 x 16,639 B ≈ 16.25 MiB at the 64-depth and 255-byte `NAME_MAX` ceiling. It is the only cap that can refuse a folder `init` accepts. |
| Pre-read | file size | 128 MiB | `FILE_OVER_CAP` | `files.TENSORBOARD_MAX_FILE_BYTES` (`files.py:191`), the cap `init` applies at `adapter.py:631-633`. It is not `locator_profiles.MAX_FILE_BYTES`, which is 50 MiB. |
| Scan | total read | 512 MiB | `TOTAL_READ_OVER_CAP` | Four times the per-file cap. `init` has no total cap. A scalar entry costs at least about 26 framing and payload bytes, so the tag or entry cap trips first; only payload-heavy files reach this. Declared work bound. |
| Scan | entries | 2,000,000 | `ENTRY_LIMIT` | 200 times `adapter.MAX_RESULTS` (`adapter.py:125`). 512 MiB admits about 20M entries at the densest framing, so this holds parse CPU to a tenth of the read worst case. Above it the result budget is already exceeded 200 times, so the refusal never hides a fitting answer. |
| Scan | tag bytes | 64 MiB | `TAG_BYTE_SCAN_LIMIT` | Four times `adapter.MAX_TAG_BYTES`, the 16 MiB per-manifest selected tag-byte budget (`adapter.py:126`). 2M entries of 4,096-byte tags would be 8 GB, so this bounds long-tag decode work. Above it the init budget is already exceeded four times. |
| Retained | distinct rows | 10,000 | `ROW_LIMIT` | Exactly `adapter.MAX_RESULTS` (`adapter.py:125`); more distinct tags cannot all be selected by one `init`. |
| Retained | distinct tag bytes | 16 MiB | `RETAINED_BYTE_LIMIT` | Exactly `adapter.MAX_TAG_BYTES` (`adapter.py:126`); the route holds one manifest tag budget. This is the per-manifest constant, not `tag_filter.MAX_TAG_BYTES = 4096` (`tag_filter.py:20`), which bounds one tag and is enforced by `models.MAX_TENSORBOARD_TAG` (`models.py:73`). |

### 3.6 Retained memory and work

| Item | Bound |
| --- | --- |
| Rows | 10,000 dict entries |
| Tag payload | At most 16 MiB, because keys are raw UTF-8 bytes, not `str` objects |
| Per-row Python overhead | 33 B key header + 24 B dict entry + 2 B index + up to 28 B count, ≈ 87 B, 0.83 MiB total |
| Retained event paths | 1,024 encoded paths of at most 16,639 B each = 16.25 MiB, plus ≈ 41 B list slot and bytes header each, 0.04 MiB; 16.29 MiB total |
| Retained total | ≈ 33 MiB = 16 MiB tags + 16.29 MiB paths + 0.83 MiB row overhead |
| One file buffer | at most 128 MiB, one file at a time, plus one 1 MiB chunk |
| One decoded tag string | at most 16 KiB; one serialized row at most 24 KiB |
| Peak process total | ≈ 162 MiB = 33 MiB retained + 128 MiB buffer + 1 MiB chunk + under 64 KiB transient |

The decoded `str` path copy for `_refuse_paths` is released before the first open, so it is not co-resident with
the file buffer. The 16 MiB tag payload and 16.29 MiB of paths are co-resident, and the peak above includes both.

Raw bytes keys make the 16 MiB claim exact: a CPython `str` can take four bytes per code point when widths are
mixed, which would multiply the budget by up to four. Rows decode only while sorted and rendered (UTF-8 byte order
is code-point order), and text and JSON emit one row at a time, so no full document is retained.

## 4. Identity and ordering

A tag's identity is its exact byte sequence, which is its exact `str` after UTF-8 decoding, because that decoding
is injective. There is no normalisation, case folding, trimming, or truncation; one differing byte means a
different row. `count` counts entries, not steps or results, so a repeated step, a repeated occurrence, and a
second event file each add one. Occurrences are not part of a row.

Rows sort by exact tag in code-point order; sorting the retained bytes gives that order, and event paths use the
same order for precedence. A pattern escapes every `\`, `*`, and `?` and emits every other code point literally.
The parser charges one unit per decoded code point, escaped or not (`tag_filter.py:74-105`), so a tag of at most
1,024 code points always compiles and a tag of 1,025 never does (`tag_filter.MAX_PATTERN_POINTS`,
`src/runevidence/tag_filter.py:19`); null is only that second case. A literal-only pattern compiles to one segment
with no wildcards and matches only equal strings (`tag_filter.py:145-149`), so for every non-null row
`TagFilter([pattern]).matches(tag)` is true and no other string matches. The per-tag byte bound is
`tag_filter.MAX_TAG_BYTES = 4096` (`tag_filter.py:20`), enforced through `models.MAX_TENSORBOARD_TAG`
(`models.py:73`); it is unrelated to the per-manifest `adapter.MAX_TAG_BYTES` of 16 MiB.

## 5. Checker and consumers

The checker is unchanged: no finding code, severity, schema version, locator kind, data field, or manifest, and
`validate`, `inspect`, `db-*`, and the workspace CLI cannot observe the route; consumers then run `init --tags`.

## 6. Adapter and CLI

### 6.1 Adapter method

TensorBoard adds a private `_tag_inventory(root)`, not declared on `Adapter`
(`src/runevidence/adapters/base.py:63-77`). It returns only builtins: a dict with `status` (`ok` or `refused`),
`rows` as `[tag_bytes, count]` pairs, and `totals` as the eight values above (`tags`, `entries`, `tag_bytes`,
`event_files`, `selectable_entries`, `selectable_tag_bytes`, `selected_results_ok`, `selected_tag_bytes_ok`); a
refusal adds `code` and an optional `summary` of `distinct`, `more`, and at most 20 `[tag_bytes, count]` rows.
`summary` appears only for cap refusals, carries at most 20 rows ordered by `(-count, tag)`, and reports `more` as
the exact further retained count when every seen tag was retained, else null; the adapter returns no message
text, because core owns all public text.

### 6.2 Feature detection and imports

The route resolves the adapter with `get_adapter` (`adapters/__init__.py:41-45`), then requires
`getattr(adapter, "_tag_inventory", None)` to be callable and `inspect.signature(method).bind(root)` to succeed
with no required keyword-only parameter left. Only then is the method called; a missing method or failed bind
returns `ADAPTER_UNSUPPORTED` before a walk, following the style of the `extract` signature check
(`cli.py:1008-1022`). The adapter imports the helper inside `_tag_inventory`, not at module import. No core
module imports `runevidence_tensorboard`; core reaches adapters only through the entry-point registry
(`adapters/__init__.py:27-38`). A method that exists but cannot import the helper instead returns
`ADAPTER_INCOMPATIBLE` (6.3), so core sees a well-formed refusal from a callable method.

### 6.3 Packaging and incompatible pairs

The adapter declares `runevidence>=0.1.1,<0.2.0` (`packages/runevidence-tensorboard/pyproject.toml:24`) and
version 0.1.1 (`:7`). No version, floor, or release change is part of this design. That floor admits a core
without `_read_scan_parts`, and the adapter already imports core internals at module import (`adapter.py:50-124`:
`checks.files`, `checks.results`, `models`, `tag_filter`, `tensorboard_events`), so the design makes no older-core
promise; a pair that lacks the helper is unsupported, whatever the metadata permits.

The mismatch fails closed. `_tag_inventory` performs the `from runevidence.checks.files import _read_scan_parts`
inside its own body and catches `ImportError` and `AttributeError` there, returning a refused builtin envelope
with `code: "ADAPTER_INCOMPATIBLE"`. Core maps that code to the fixed text
`the adapter and core versions are incompatible; nothing was written`, validates the envelope, and exits 2, so no
traceback escapes. An adapter with no `_tag_inventory` remains `ADAPTER_UNSUPPORTED` (6.2); neither pairing walks.

### 6.4 CLI entry points

- `sub.add_parser("adapter-tags", ...)` with `p.set_defaults(func=cmd_adapter_tags)`.
- `--json` is read from raw argv by `_adapter_tags_main(raw)`, mirroring `_migrate_main` (`cli.py:3485-3505`):
  build the parser, parse under `redirect_stderr`, and on a non-zero `SystemExit` emit exactly the
  `INVALID_ARGUMENTS` document or text. Parser diagnostics are discarded, so usage errors never print an argparse
  diagnostic, and `--json` is honoured even after the bad token; `--help` keeps stdout and exit 0.
- `_main` dispatches on `raw[0] == "adapter-tags"` beside the existing special commands (`cli.py:3567-3572`).
  `cmd_adapter_tags` never enters `cmd_init`, `_init_under_lock`, or `_writer_lock` (`cli.py:214-244`), never loads
  a manifest, and never opens a file for writing; `main` keeps its `BrokenPipeError` handling (`cli.py:3550-3560`).

A new module, `src/runevidence/adapter_tags.py`, validates the envelope, sorts and renders rows, and derives
patterns, importing only the tag-pattern constants and the adapter registry.

## 7. Migration, refusals, and fixed texts

There is no migration: the route reads no manifest, writes none, and changes no schema; nothing is backed up,
locked, cached, or refreshed. Exit 0 on success, including zero rows for files but no event files; every refusal
exits 2 with a text ending in `; nothing was written`.

| Condition | Code | Exit | Fixed text |
| --- | --- | --- | --- |
| Grammar or missing/extra argument | `INVALID_ARGUMENTS` | 2 | `the arguments are not valid; nothing was written` |
| `PATH` is not a directory | `NOT_A_DIRECTORY` | 2 | `the path is not a folder; nothing was written` |
| `--adapter` is not installed | `UNKNOWN_ADAPTER` | 2 | `the adapter is not installed; nothing was written` |
| No `_tag_inventory` or wrong signature | `ADAPTER_UNSUPPORTED` | 2 | `the adapter does not support tag inventory; nothing was written` |
| Adapter cannot import the core helper | `ADAPTER_INCOMPATIBLE` | 2 | `the adapter and core versions are incompatible; nothing was written` |
| Walker depth, folder, or file cap | `SCAN_LIMIT` | 2 | `the folder tree exceeds the 64-depth, 10000-folder or 1000000-file scan limit; nothing was written` |
| A yielded path is not UTF-8 encodable | `PATH_UNREPRESENTABLE` | 2 | `a path is not valid UTF-8; nothing was written` |
| More than 1,024 event files | `TOO_MANY_EVENT_FILES` | 2 | `more than 1,024 event files were found; nothing was written` |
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

The `SCAN_LIMIT` text is not hardcoded: it is formatted at import from the three `files.MAX_SCAN_*` constants
(`files.py:30-32`), and a test reads those constants and asserts the emitted sentence equals the formatted one.
Five other sentences are byte-identical to the delivered constants at `adapter.py:131-137` and
`adapter.py:170-171`, asserted by test. The walker keeps one code rather than reproducing its three messages,
because telling them apart would need exception-text parsing or a change to `ScanLimitError`.

Precedence, highest first:

1. `INVALID_ARGUMENTS`, `NOT_A_DIRECTORY`, `UNKNOWN_ADAPTER`, `ADAPTER_UNSUPPORTED`, `ADAPTER_INCOMPATIBLE`; the last two decide before any walk.
2. `SCAN_LIMIT`, `PATH_UNREPRESENTABLE`, `TOO_MANY_EVENT_FILES` in walk order; then `NO_FILES` if the walk saw no non-own file.
3. `EVENT_PATH_BACKSLASH`, after the walk and before any read.
4. `FILE_OVER_CAP` or `EVENT_PROFILE`, first in sorted event-path order; both are `init`'s single `_PROFILE` rank.
5. `TAG_UNREPRESENTABLE`, first in scan order; the scan continues so a later rank 4 outranks it.
6. `TOTAL_READ_OVER_CAP`, `ENTRY_LIMIT`, `TAG_BYTE_SCAN_LIMIT`: the first to trip stops the scan unless a rank 4 or 5 was observed.
7. `ROW_LIMIT` or `RETAINED_BYTE_LIMIT`, whichever the next distinct tag would exceed first.
8. `INVALID_ADAPTER_RESULT`, when no valid envelope exists.

A cap refusal prints the fixed text and at most 22 summary lines: a header of
`top tags by entries at the limit (N distinct):`, up to 20 rows of `  "tag": count`, then `  ... N more` or
`  ... more tags were not retained`. Header, order, two-space indent, and `json.dumps(..., ensure_ascii=True)`
match the delivered summary (`adapter.py:934-953`); the count appears only when every seen tag was retained.
No summary is attached to a path, profile, tag, or usage refusal.

## 8. Per-module admission checklist

| File | Change | Why admitted |
| --- | --- | --- |
| `src/runevidence/checks/files.py` | Add `_read_scan_parts` only | The protected walk lives in one module |
| `src/runevidence/adapter_tags.py` (new) | Envelope validation, sort, patterns, rendering, driver | Read-only policy stays out of the writer-bearing CLI |
| `src/runevidence/cli.py` | Subparser, `cmd_adapter_tags`, `_adapter_tags_main`, dispatch | One public route; no lock, load, or write |
| `packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py` | `_tag_inventory`, caps, lazy import, `ADAPTER_INCOMPATIBLE` catch | Profile knowledge stays in the optional package |
| `packages/runevidence-tensorboard/tests/test_tensorboard_adapter.py` | Inventory and `ADAPTER_INCOMPATIBLE` tests | No version or floor literal changes |
| `tests/test_cli_adapter_tags.py` (new) | Route, empty-folder split, caps, precedence, no-writes, zero-row text, JSON errors, constants-generated scan text | One focused module |
| `tests/test_experimental_cli_parser_contract.py` | Move the current CLI pair to a historical constant, refresh `CLI_HASH`, `READER_HASH` and its historical tuple, extend `ROUTES` (line 217) and the count (line 275), projections | The route and the pinned reader test both change; 38 to 39 |
| `tests/test_experimental_staged_reader.py`, `tests/test_experimental_versioned_manifest.py` | Add the route, 38 to 39 (line 500 and line 359) | Both public route-set pins |
| `tests/test_cli_writer_admission.py` | `len(sub.choices)` 38 to 39 (line 1526) | Subcommand count pin |
| `tests/test_docs_contract.py` | Add one assertion that the guide names the route; README satisfies lines 111-119, 133-150 | Docs cannot lag the route or its options |
| `README.md` | Route row beside `adapters` (line 370) | Names the route and both options |
| `docs/adapters.md` | TensorBoard section (lines 364-427) | Caps, text and JSON, no-manifest behaviour |
| `docs/tensorboard-guide.md` | Quick reference and caps (lines 11-25, 77-99) | Connects the at-the-limit diagnostic to the route |

No other file is admitted. The count 38 lives in four places: `ROUTES` and its assertion
(`tests/test_experimental_cli_parser_contract.py:217`, `:275`), the two route sets
(`tests/test_experimental_staged_reader.py:500`, `tests/test_experimental_versioned_manifest.py:359`), and
`len(sub.choices)` (`tests/test_cli_writer_admission.py:1526`); all five numbers move to 39.

## 9. Verification plan

1. **Rows, counts, and empty input.** Two event files, overlapping tags, a repeated step, and a tag only in the
   second: assert exact tags, counts, `kind`, both selectable totals, and order. A no-non-own-file directory
   refuses `NO_FILES`; a non-event-only directory exits 0 with `rows: []`, `event_files: 0`, and the text line.
   Build with `tests/tensorboard_builder.py:253` and `:257`.
2. **Pattern replay.** For every non-null row, `TagFilter([pattern]).matches(tag)` is true and a different tag
   does not match. Cover `\`, `*`, `?`, a newline, a NUL, a 4-byte code point, and 1,024- and 1,025-code-point
   tags (pattern present, then null).
3. **Discovery bounds and order.** Patch each walker cap small: depth, folders, and files return `SCAN_LIMIT`,
   with text formatted from the three `files.MAX_SCAN_*` constants (`files.py:30-32`). A surrogate filename
   returns `PATH_UNREPRESENTABLE`; a backslash event filename returns `EVENT_PATH_BACKSLASH`. A corrupt early
   event file plus a late surrogate returns the surrogate text with a read sentinel proving no open.
4. **File and cap edges.** 1,024 tiny event files succeed and 1,025 refuse with empty stdout; with a small
   per-file cap, a file at the cap parses, cap plus one refuses, and a sparse far-over file refuses with a no-read
   sentinel; with a small total cap, two files refuse before the second read. Patch entries, tag bytes, rows, and
   retained bytes: assert code, text, empty stdout, at most 20 summary rows plus one elision, and that the cap
   succeeds while cap plus one refuses.
5. **Tag refusals and precedence.** Empty, invalid UTF-8, and 4,097-byte tags return `TAG_UNREPRESENTABLE` with
   no header or rows. A tag failure in A plus a structural failure in B returns `EVENT_PROFILE`; a structural
   failure in A plus an over-cap B returns whichever sorts first; a tag failure plus an entry cap returns the tag
   text; discovery always beats read failures.
6. **No partial output and no writes.** A failure in the last file leaves stdout empty in both modes; AST
   assertions forbid write calls in `adapter_tags.py` and `cmd_adapter_tags` (`open` write mode, `Path.write_*`,
   `os.remove`, `os.replace`, `save_manifest`, `save_raw`), plus a sentinel (`test_experimental_staged_reader.py:116-133`).
7. **JSON errors and totals.** Every code returns `ok: false`, that code, the exact text, and exit 2, including
   `ADAPTER_INCOMPATIBLE` and `NO_FILES`; cover `--bogus --json`, missing `PATH`, missing `--adapter`, a file `PATH`,
   and an unknown adapter. Selection edges use selectable rows: 10,000 versus 10,001 entries and exactly 16 MiB
   versus one more byte of selectable tag bytes; a null-pattern row stays out of both selectable totals.
8. **Compatibility, pins, docs, and output.** Remove `_tag_inventory`: `ADAPTER_UNSUPPORTED`, exit 2, no walk.
   No module under `src/runevidence` imports `runevidence_tensorboard` (`tests/test_adapters.py:353-359`).
   Simulate a core without `_read_scan_parts`: `ADAPTER_INCOMPATIBLE`, its text, exit 2, no traceback, and the
   adapter still imports. Run the parser contract, both route sets, the subcommand count, the docs contract, and
   the five reused-text equality checks; check `runevidence adapters`, one tag list, zero-row text, and JSON.

## 10. Decisions requested

One decision is requested: **admit `adapter-tags` as a new public read-only CLI route.** It adds one route, two
options, one JSON identifier, and 19 error codes, and changes no schema, locator, result, writer, budget, lock,
cache, storage format, package version, or dependency floor.

## 11. Non-goals

- Non-scalar kinds: strings, histograms, images, audio, tensors, TF2 media and histograms.
- `--match` or any filter input, and filtered inventory generally; per-step or per-occurrence selection.
- Sampling, truncation, pagination, or partial listing; tag-to-result creation; `--tags` editing; `init`.
- Refresh, rehash, migration, any manifest read or write, and any schema, locator, result, budget, lock, or
  storage change; a new `Adapter` API.
- SQLite, the workspace CLI, or any derived cache.
