# `adapter-tags`: a bounded read-only scalar tag inventory (design RFC v1)

Status: **DESIGN PROPOSAL. NOTHING IMPLEMENTED AND NOTHING AUTHORIZED BY THIS DOCUMENT.**

One new read-only route lists the distinct supported scalar tags in a TensorBoard folder with their entry counts
and a literal `init --tags` pattern for each. It reads event files, prints a document, and writes nothing: no
manifest, backup, lock, cache, or result.

## 0. Changes in this version

- Adds `runevidence adapter-tags PATH --adapter NAME [--json]`. It requires no manifest.
- TensorBoard scalars are the first and only implementation, as a private, duck-typed adapter method rather than
  an `Adapter` base-class member, so `src/runevidence/adapters/base.py:63-77` is unchanged.
- There is no filter input and no `--match`; patterns are output only, so filtered inventory, the per-tag
  decision cache, pattern transport, and the shared `TagFilter` budget and cache leave this slice.
- One row per distinct scalar tag. JSON is authoritative; text prints only the JSON-escaped tag and count.
- Discovery streams the core walker, retains only event paths, and caps them at 1,024. The adapter's `discover`
  is not called. Reading uses one additive protected-read helper that does not hash and refuses from descriptor
  metadata before allocating.
- Caps, texts, and precedence are closed in section 7; the declared core floor cannot support an older-core
  claim, so this version drops it and requires a floor bump (6.3).

| Rejection theme | Design element that removes it |
| --- | --- |
| Discovery materialised and sorted a whole tree | `iter_files` is consumed as a generator; only event paths are retained, at most 1,024; `discover` is never called (`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:196-202`). |
| Unbounded filter cache and per-tag decisions | No filter input. One dict keyed by raw tag bytes, capped at 10,000 rows and 16 MiB. |
| Skipped-tag accounting with no byte bound | No skipping. An empty, invalid-UTF-8, or over-long scalar tag refuses the listing. |
| Old-core packaging claim the metadata does not support | The floor is stated, the claim dropped, and the floor raised in the change that ships the helper (6.3). |
| Incomplete error, precedence, and text contract | Closed 17-code set, an eight-stage order, one fixed text per code, each ending in `; nothing was written`. |
| Pattern input transport (`--match`) | Removed. No pattern is parsed from user input; patterns are derived from validated tags. |

## 1. Problem and scope

`init` already reports a bounded diagnostic when a default scalar scan exceeds its budget: up to 20 tags by
entry count, each JSON-escaped, documented as "a bounded diagnostic, not a complete inventory of every tag or
kind" (`docs/tensorboard-guide.md:96-99`; implementation at `adapter.py:934-953`). It appears only after a
failure, gives no exact patterns or selectable list, and leaves a user to hit the 10,000-result refusal or read
binary event files. This route answers that question and bounds every stage: one route, one adapter, one kind
(`scalar`), one directory; the rest is section 11.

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
            "selected_results_ok": true, "selected_tag_bytes_ok": true}, "exit_code": 0}
```

`tag_bytes` is the sum of distinct tag UTF-8 lengths. `selected_results_ok` is `entries <= 10000`;
`selected_tag_bytes_ok` is `sum(count * utf8_len(tag)) <= 16777216`, the per-entry charge at `adapter.py:772`
against `adapter.py:125-126`. A null pattern means no literal pattern for that tag exists, so the listed
patterns would not select it and the row is excluded from both booleans but kept in `rows`.

Text mode prints, per row only, the JSON-escaped tag and count with one space, for example `"eval/acc" 3`. There
is no header, no totals line, and no pattern column. Zero rows prints nothing in text mode and `"rows": []` in
JSON; both exit 0, and `event_files` distinguishes an empty answer from a wrong folder. Errors use a separate
shape with `format`, `version`, `ok: false`, `code`, `error`, and `exit_code`, plus `summary` only for cap
refusals, an array of the same lines text mode prints, at most 22 entries.

The value-to-locator matrix is not applicable: no value, locator, result, or manifest object is produced, so no
schema or checker field changes.

## 3. Reader profile

### 3.1 Discovery

`TensorboardAdapter.discover` builds `sorted(...)` over every non-own file (`adapter.py:196-202`); the route
never calls it. It consumes `iter_files(root)` (`src/runevidence/checks/files.py:97-156`), which walks lazily
and yields POSIX relative paths, bounded by `MAX_SCAN_DEPTH = 64`, `MAX_SCAN_DIRECTORIES = 10_000` and
`MAX_SCAN_FILES = 1_000_000` (`files.py:30-32`; enforcement at `files.py:114-120` and `files.py:148-151`).
Exceeding one raises `ScanLimitError`.

Each directory listing is sorted and fully materialised before its files are yielded (`files.py:122`), so that
cost is bounded by one directory's entry count, not by `MAX_SCAN_DIRECTORIES`; the file cap is checked after the
listing and sort. Files precede subdirectories (`files.py:148-154`), so walk order is deterministic but not
globally sorted, and the route sorts its retained paths itself.

For each yielded path, in walk order:

1. `encoded = path.encode("utf-8")`. A `UnicodeEncodeError` returns `PATH_UNREPRESENTABLE`, the condition and
   text of `_refuse_paths` (`adapter.py:543-550`, text at `adapter.py:171`). The encoded bytes are kept.
2. If the basename contains `.tfevents` case-insensitively, using the checker's predicate
   (`checks/results.py:103-105`, imported at `adapter.py:62`), retain the encoded path.
3. On the 1,025th retained event path, return `TOO_MANY_EVENT_FILES`.

The walk finishes, or refuses, before the first open, so a late surrogate cannot be masked by an earlier read.
The retained bytes are then sorted (UTF-8 byte order is code-point order), decoded, and passed to
`_refuse_paths(event_paths, event_paths)` (`adapter.py:543-554`). That keeps the delivered POSIX refusal for an
event path containing a backslash: a backslash is a literal filename byte, and `_parts_for` normalises it to `/`
(`files.py:208-216` and `files.py:284`), which would open a different file.

### 3.2 Pre-read and read

The delivered TensorBoard read always hashes and reads to EOF. `_read_tensorboard_snapshot` allocates only
inside the cap (`files.py:1443-1446`), hashes while streaming (`files.py:1452-1457`), and for a file already
over the cap keeps no buffer yet still reads it to EOF before refusing (`files.py:1443-1446`,
`files.py:1460-1466`, `files.py:1482-1493`). No non-hashing bounded read exists; the at-the-limit diagnostic is
a `Counter` summary with no read (`adapter.py:937-953`).

Add one helper to `src/runevidence/checks/files.py`: `_read_scan_parts(root, parts, *, cap, budget)`, returning
`(state, data, size)`. It opens through `_open_protected` (`files.py:484-534`), so containment is the descriptor
walk alone. Then:

1. `parts is None` returns `refused-path`; a non-`ok` open state is returned unchanged using the delivered state
   names (`files.py:1335`).
2. `os.fstat(fd)` must be regular with the same `(st_dev, st_ino)` as the pre-open `lstat`, else `changed`.
3. `st_size > cap` returns `("over-cap", None, st_size)` before allocating; `st_size > budget` returns
   `("over-total", None, st_size)` before allocating.
4. One `bytearray(st_size)` is read in `_READ_CHUNK` pieces, then one extra one-byte read. A short read or the
   extra byte means `changed`, matching the delivered race classification (`files.py:1475-1485`).
5. The leaf is re-stat'ed through the parent descriptor and identity compared (`files.py:580-589`), then
   `("ok", data, st_size)` is returned.

It does not hash, retains no value, and reads at most the cap plus one byte. Values are decoded per entry and
dropped; only tag bytes and counts survive, and one buffer exists at a time. On hosts without descriptor support
it inherits the weaker guarantee of the delivered reader (`files.py:443-448`, `files.py:548-551`): a parent swap
is not detectable, and no stronger claim is made.

### 3.3 Scan and retention

The entry point is `iter_supported_scalars(data)` (`tensorboard_events.py:802-821`). It yields every supported
scalar in file order with exact tag bytes and the step (`tensorboard_events.py:166-179`), builds no result, and
applies no budget; the adapter's budget objects (`adapter.py:439-470`) are unreachable, so the 10,000-result
budget is not enforced.

For each record: `entries += 1` and `scanned_tag_bytes += len(record.tag)` (the UTF-8 length, the quantity
`init` charges at `adapter.py:772`); validate with `_decoded_tag(record.tag)`, scalar branch
(`adapter.py:968-1019`), whose returned string is discarded; then increment the dict entry for the raw bytes, or
insert it if both retained caps admit it. `MAX_TENSORBOARD_TAG` enforces 4,096 code points and 4,096 UTF-8 bytes
(`models.py:73`, `models.py:832-838`, `models.py:859-875`). Values are unpacked by the reader while classifying
(`tensorboard_events.py:758-792`) and are not stored. Duplicate event files, including two paths reaching one
inode through an in-root link, count twice, as at `init`. Retention stops at the first cap a new distinct tag
would exceed, a 10,001st row or a distinct byte sum past 16 MiB; the scan still counts entries and scanned bytes
afterwards, because scan caps and observed content failures outrank retained caps. Insertion stops at the first
overflow, so at most one retained cap is recorded.

### 3.4 Failure policy

Only two content ranks from the adapter's order are kept (`adapter.py:173-179`): `_PROFILE = 1` (an over-cap
file and a profile refusal share it, `adapter.py:634-640`) and `_TAG = 2`. There is no id, name,
expensive-pattern, or budget rank.

- A rank 1 failure aborts immediately. As the first in sorted event-path order it is exactly what
  `_State.raise_first` would select (`adapter.py:536-540`).
- A rank 2 failure is recorded and the scan continues, so a later rank 1 outranks it; the first rank 2 is
  reported if none appears.
- A scan cap stops the scan; an observed rank 1 or 2 is reported instead, since both outrank every cap. No claim
  is made about unread files.
- Retained caps are evaluated only after a complete scan, so content and scan failures win.

Rendering starts only after the envelope is validated, so no header or partial row set escapes.

### 3.5 Caps

Every cap refuses the whole listing; nothing is truncated, sampled, or skipped. The fixed text for each code is
in section 7.

| Stage | Cap | Value | Code | Why this number |
| --- | --- | --- | --- | --- |
| Discovery | event files | 1,024 | `TOO_MANY_EVENT_FILES` | `init` has no event-file bound, only per-file and per-manifest budgets (`adapter.py:196-202`, `adapter.py:269-272`), so there is no number to match. A declared scope bound chosen so retained paths stay within the tag budget: 1,024 x 16,639 B ≈ 16.2 MiB at the 64-depth and 255-byte `NAME_MAX` ceiling. It is the only cap that can refuse a folder `init` accepts. |
| Pre-read | file size | 128 MiB | `FILE_OVER_CAP` | `TENSORBOARD_MAX_FILE_BYTES` (`files.py:191`), the cap `init` applies at `adapter.py:631-633`. |
| Scan | total read | 512 MiB | `TOTAL_READ_OVER_CAP` | Four times the per-file cap. `init` has no total cap. A scalar entry costs at least about 26 framing and payload bytes, so the tag or entry cap trips first; only payload-heavy files reach this. Declared work bound. |
| Scan | entries | 2,000,000 | `ENTRY_LIMIT` | 200 times `init`'s 10,000-result budget (`adapter.py:125`). 512 MiB admits about 20M entries at the densest framing, so this holds parse CPU to a tenth of the read worst case. Above it the result budget is already exceeded 200 times, so the refusal never hides a fitting answer. |
| Scan | tag bytes | 64 MiB | `TAG_BYTE_SCAN_LIMIT` | Four times `init`'s 16 MiB selected tag-byte budget (`adapter.py:126`). 2M entries of 4,096-byte tags would be 8 GB, so this bounds long-tag decode work. Above it the init budget is already exceeded four times. |
| Retained | distinct rows | 10,000 | `ROW_LIMIT` | Exactly `MAX_RESULTS`; more distinct tags cannot all be selected by one `init`. |
| Retained | distinct tag bytes | 16 MiB | `RETAINED_BYTE_LIMIT` | Exactly `MAX_TAG_BYTES`; the route holds one manifest tag budget. |

### 3.6 Retained memory and work

| Item | Bound |
| --- | --- |
| Rows | 10,000 dict entries |
| Tag payload | At most 16 MiB, because keys are raw UTF-8 bytes, not `str` objects |
| Per-row Python overhead | 33 B key header + 24 B dict entry + 2 B index + up to 28 B count, ≈ 87 B, 0.87 MB total |
| Pattern strings | Never retained; one is derived per rendered row, at most 8 KiB |
| Retained total | ≈ 17 MiB |
| One file buffer | at most 128 MiB, one file at a time, plus one 1 MiB chunk |
| One decoded tag string | at most 16 KiB; one serialized row at most 24 KiB |
| Peak transient | ≈ 130 MiB; peak process total ≈ 147 MiB |

Raw bytes keys make the 16 MiB claim exact: a CPython `str` can take four bytes per code point when widths are
mixed, which would multiply the budget by up to four. A row is decoded only while sorted and rendered; UTF-8
byte order is code-point order, so the sort needs no decode. Text and JSON are emitted one row at a time, so no
full document is retained. Work is bounded by the caps: at most 512 MiB read, 2,000,000 entries, 64 MiB of tag
bytes, 1,024 files; only the walker's per-directory listing (`files.py:122`) is not bounded here.

## 4. Identity and ordering

A tag's identity is its exact byte sequence, which is its exact `str` after UTF-8 decoding, because that
decoding is injective. There is no Unicode normalisation, case folding, trimming, or truncation; one differing
byte means a different row. `count` counts entries, not steps or results, so a repeated step, a repeated
occurrence, and a second event file each add one. Occurrences are not part of a row.

Rows sort by exact tag in code-point order; sorting the retained bytes gives that order, and event paths use the
same order for precedence. A pattern escapes every `\`, `*`, and `?` and emits every other code point literally.
Escaping consumes one unit per code point (`tag_filter.py:76-83`), so a tag of at most 1,024 code points always
compiles and a tag of 1,025 never does (`MAX_PATTERN_POINTS`, `src/runevidence/tag_filter.py:19`); null is only
that second case. A literal-only pattern compiles to one segment with no wildcards and matches only equal
strings (`tag_filter.py:142-146`), so for every non-null row `TagFilter([pattern]).matches(tag)` is true and no
other string matches.

## 5. Checker and consumers

The checker is unchanged: no finding code, severity, schema version, locator kind, data field, or manifest.
`validate`, `inspect`, `db-*`, and the workspace CLI cannot observe the route because it creates nothing they
read; consumers choose patterns, then run `init --tags PATTERN...`.

## 6. Adapter and CLI

### 6.1 Adapter method

TensorBoard adds a private `_tag_inventory(root)`, not declared on `Adapter`
(`src/runevidence/adapters/base.py:63-77`). It returns only builtins: a dict with `status` (`ok` or `refused`),
`rows` as `[tag_bytes, count]` pairs, and `totals` as the six values above; a refusal adds `code` and an
optional `summary` of `distinct`, `more`, and at most 20 `[tag_bytes, count]` rows.

`summary` appears only for cap refusals, carries at most 20 rows ordered by `(-count, tag)`, and reports `more`
as the exact further retained count when every seen tag was retained, else null. The adapter returns no message
text; core owns all public text, so an adapter cannot inject one.

### 6.2 Feature detection and imports

The route resolves the adapter with `get_adapter` (`adapters/__init__.py:41-45`), then requires
`getattr(adapter, "_tag_inventory", None)` to be callable and `inspect.signature(method).bind(root)` to succeed
with no required keyword-only parameter left. Only then is the method called; any failure returns
`ADAPTER_UNSUPPORTED` before a walk. This follows the style of the `extract` signature check
(`cli.py:1008-1022`). The adapter imports the helper inside `_tag_inventory`, not at module import. No core
module imports `runevidence_tensorboard`; core reaches adapters only through the entry-point registry
(`adapters/__init__.py:27-38`).

### 6.3 Packaging and the floor

The adapter declares `runevidence>=0.1.1,<0.2.0` (`packages/runevidence-tensorboard/pyproject.toml:24`), its
version is 0.1.1 (`packages/runevidence-tensorboard/pyproject.toml:7`), and core is 0.1.1. The test asserts both
literally (`packages/runevidence-tensorboard/tests/test_tensorboard_adapter.py:254-277`). That floor permits
installing this adapter with a core that lacks `_read_scan_parts`: import succeeds because the helper import is
lazy, but a call fails. An older-core claim is therefore not supported by the metadata, and this design makes
none. The change that ships the helper sets the adapter to 0.2.0 and raises the floor to the first core release
containing it (0.1.2 at the time of writing; the release process sets the final number), updating that test.
Core declares the route in the same release. The reverse pairing is real: a new core with adapter 0.1.1 is
allowed by the adapter's own `<0.2.0` floor, and feature detection returns `ADAPTER_UNSUPPORTED` and exit 2,
never a traceback.

### 6.4 CLI entry points

- `sub.add_parser("adapter-tags", ...)` with `p.set_defaults(func=cmd_adapter_tags)`.
- `--json` is read from raw argv by `_adapter_tags_main(raw)`, mirroring `_migrate_main` (`cli.py:3485-3505`):
  build the parser, parse under `redirect_stderr`, and on a non-zero `SystemExit` emit exactly the
  `INVALID_ARGUMENTS` document or text. Parser diagnostics are discarded, so usage errors never print an
  argparse diagnostic, and `--json` is honoured even after the bad token. `--help` keeps stdout and exit 0.
- `_main` dispatches on `raw[0] == "adapter-tags"` beside the existing special commands (`cli.py:3567-3573`).
  `cmd_adapter_tags` never enters `cmd_init`, `_init_under_lock`, or `_writer_lock` (`cli.py:214-244`), never
  loads a manifest, and never opens a file for writing. `main` keeps its `BrokenPipeError` handling
  (`cli.py:3550-3559`).

A new module, `src/runevidence/adapter_tags.py`, validates the envelope, sorts and renders rows, and derives
patterns. It imports only the tag-pattern constants and the adapter registry.

## 7. Migration, refusals, and fixed texts

There is no migration: the route reads no manifest, writes none, and changes no schema. Nothing is backed up,
locked, cached, or refreshed. Exit codes: 0 on success including zero rows; 2 for every refusal including usage
errors. Every text ends in `; nothing was written`.

| Condition | Code | Exit | Fixed text |
| --- | --- | --- | --- |
| Grammar or missing/extra argument | `INVALID_ARGUMENTS` | 2 | `the arguments are not valid; nothing was written` |
| `PATH` is not a directory | `NOT_A_DIRECTORY` | 2 | `the path is not a folder; nothing was written` |
| `--adapter` is not installed | `UNKNOWN_ADAPTER` | 2 | `the adapter is not installed; nothing was written` |
| No `_tag_inventory` or wrong signature | `ADAPTER_UNSUPPORTED` | 2 | `the adapter does not support tag inventory; nothing was written` |
| Walker depth, folder, or file cap | `SCAN_LIMIT` | 2 | `the folder tree exceeds the 64-depth, 10000-folder or 1000000-file scan limit; nothing was written` |
| A yielded path is not UTF-8 encodable | `PATH_UNREPRESENTABLE` | 2 | `a path is not valid UTF-8; nothing was written` |
| Backslash in an event path on POSIX | `EVENT_PATH_BACKSLASH` | 2 | `an event path contains a backslash; nothing was written` |
| More than 1,024 event files | `TOO_MANY_EVENT_FILES` | 2 | `more than 1,024 event files were found; nothing was written` |
| File over 128 MiB at the descriptor | `FILE_OVER_CAP` | 2 | `the event file exceeds the 128 MiB TensorBoard limit; nothing was written` |
| Open, profile, framing, or race refusal | `EVENT_PROFILE` | 2 | `the event file does not satisfy the strict TensorBoard profile; nothing was written` |
| Empty, invalid-UTF-8, or over-4,096-byte tag | `TAG_UNREPRESENTABLE` | 2 | `a scalar tag cannot be represented in schema 0.5; nothing was written` |
| Total read would exceed 512 MiB | `TOTAL_READ_OVER_CAP` | 2 | `the event files exceed the 512 MiB total read limit; nothing was written` |
| More than 2,000,000 entries | `ENTRY_LIMIT` | 2 | `the scalar scan exceeds the 2,000,000-entry limit; nothing was written` |
| More than 64 MiB of tag bytes | `TAG_BYTE_SCAN_LIMIT` | 2 | `the scalar scan exceeds the 64 MiB tag-byte limit; nothing was written` |
| A 10,001st distinct tag | `ROW_LIMIT` | 2 | `the scalar inventory exceeds the 10,000-tag limit; nothing was written` |
| Retained tags would exceed 16 MiB | `RETAINED_BYTE_LIMIT` | 2 | `the scalar inventory exceeds the 16 MiB distinct tag-byte limit; nothing was written` |
| Malformed or missing adapter envelope | `INVALID_ADAPTER_RESULT` | 2 | `the adapter did not return a valid tag inventory; nothing was written` |

Five sentences are byte-identical to the delivered constants at `adapter.py:131-136` and `adapter.py:170-171`; a
test asserts equality so they cannot drift. The walker keeps one code rather than reproducing its three
messages, because distinguishing them would need exception-text parsing or a change to `ScanLimitError`.

Precedence, highest first:

1. `INVALID_ARGUMENTS`, `NOT_A_DIRECTORY`, `UNKNOWN_ADAPTER`, `ADAPTER_UNSUPPORTED`.
2. `SCAN_LIMIT`, `PATH_UNREPRESENTABLE`, `TOO_MANY_EVENT_FILES`, in walk order.
3. `EVENT_PATH_BACKSLASH`, after the walk and before any read.
4. `FILE_OVER_CAP` or `EVENT_PROFILE`, whichever comes first in sorted event-path order. Both are `init`'s
   single `_PROFILE` rank, and this design keeps that rank rather than splitting it.
5. `TAG_UNREPRESENTABLE`, first in scan order. The scan continues so a later rank 4 outranks it, exactly as
   `_State.raise_first` decides.
6. `TOTAL_READ_OVER_CAP`, `ENTRY_LIMIT`, `TAG_BYTE_SCAN_LIMIT`: the first to trip stops the scan, and an
   observed rank 4 or 5 failure is reported instead.
7. `ROW_LIMIT` or `RETAINED_BYTE_LIMIT`, whichever the next distinct tag would exceed first.
8. `INVALID_ADAPTER_RESULT`, when no valid envelope exists.

A cap refusal prints the fixed text and at most 22 summary lines: a header of
`top tags by entries at the limit (N distinct):`, up to 20 rows of `  "tag": count`, and either
`  ... N more` or `  ... more tags were not retained`.

Header, ordering, two-space indent, and `json.dumps(..., ensure_ascii=True)` rendering match the delivered
summary (`adapter.py:934-953`). The count is printed when every seen tag was retained; otherwise the last line
is the fixed sentence, because the true distinct count was not retained and is not guessed. No summary is
attached to a path, profile, tag, or usage refusal.

## 8. Per-module admission checklist

| File | Change | Why admitted |
| --- | --- | --- |
| `src/runevidence/checks/files.py` | Add `_read_scan_parts` only | The protected walk lives in one module |
| `src/runevidence/adapter_tags.py` (new) | Envelope validation, sort, patterns, rendering, driver | Read-only policy stays out of the writer-bearing CLI |
| `src/runevidence/cli.py` | Subparser, `cmd_adapter_tags`, `_adapter_tags_main`, dispatch | One public route; no lock, load, or write |
| `packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py` | `_tag_inventory`, caps, lazy import | Profile knowledge stays in the optional package |
| `packages/runevidence-tensorboard/pyproject.toml` | Version 0.2.0, floor raised (6.3) | Metadata must not promise an older core |
| `packages/runevidence-tensorboard/tests/test_tensorboard_adapter.py` | Version, floor, inventory tests | Literals at lines 254-277 move with the package |
| `tests/test_cli_adapter_tags.py` (new) | Route, caps, precedence, no-writes, JSON errors | One focused module |
| `tests/test_experimental_cli_parser_contract.py` | Move the current CLI pair to a historical constant, refresh `CLI_HASH`, `READER_HASH` and its historical tuple, extend `ROUTES`, count, projections | The route and the pinned reader test both change |
| `tests/test_experimental_staged_reader.py`, `tests/test_experimental_versioned_manifest.py` | Add the route, 38 to 39 (lines 495-501 and 354-359) | Both public route-set pins |
| `tests/test_cli_writer_admission.py` | `len(sub.choices)` 38 to 39 (line 1526) | Subcommand count pin |
| `tests/test_docs_contract.py` | Add one assertion that the guide names the route; README satisfies lines 111-119, 133-150 | Docs cannot lag the route or its options |
| `README.md` | Route row beside `adapters` (line 370) | Names the route and both options |
| `docs/adapters.md` | TensorBoard section (lines 364-422) | Caps, text and JSON, no-manifest behaviour |
| `docs/tensorboard-guide.md` | Quick reference and caps (lines 11-25, 77-99) | Connects the at-the-limit diagnostic to the route |

No other file is admitted.

## 9. Verification plan

1. **Rows, counts, and empty input.** Two event files, overlapping tags, a repeated step, and a tag only in the
   second file. Assert exact tags, counts, `kind`, `totals`, and code-point order; an empty directory and a
   non-event-only directory exit 0 with `rows: []` and `event_files: 0`. Build with
   `tests/tensorboard_builder.py:253` and `tests/tensorboard_builder.py:257`.
2. **Pattern replay.** For every non-null row, `TagFilter([pattern]).matches(tag)` is true and a different tag
   does not match. Cover `\`, `*`, `?`, a newline, a NUL, a 4-byte code point, a 1,024-code-point tag (pattern
   present), and a 1,025-code-point tag (pattern null).
3. **Discovery bounds and order.** Patch each walker cap small: depth, folders, and files return `SCAN_LIMIT`. A
   surrogate filename returns `PATH_UNREPRESENTABLE`; an event filename with a backslash returns
   `EVENT_PATH_BACKSLASH`. A corrupt event file early in sort order plus a surrogate path late in walk order
   returns the surrogate text, and a read sentinel proves no open occurred.
4. **File edges.** Exactly 1,024 tiny event files succeed and 1,025 refuse with empty stdout. With the per-file
   cap patched small, a file at the cap parses, cap plus one refuses, and a sparse far-over file refuses with a
   sentinel proving no read. With the total cap patched small, two files refuse before the second read.
5. **Other caps.** Patch entries, tag bytes, rows, and retained bytes: assert code, text, empty stdout, at most
   20 summary rows plus one elision, and that the cap succeeds while cap plus one refuses.
6. **Tag refusals and precedence.** Empty, invalid UTF-8, and 4,097-byte tags return `TAG_UNREPRESENTABLE` with
   the exact sentence and no header or rows. A tag failure in file A plus a structural failure in file B returns
   `EVENT_PROFILE`; a structural failure in A plus an over-cap B returns whichever sorts first; a tag failure
   plus an entry cap returns the tag text; discovery always beats read failures.
7. **No partial output and no writes.** A failure in the last file leaves stdout empty in both modes. AST
   assertions that `adapter_tags.py` and `cmd_adapter_tags` contain no write call (`open` with a write mode,
   `Path.write_*`, `os.replace`, `os.remove`, `os.open` with a write flag, `save_manifest`, `save_raw`), plus a
   runtime sentinel in the style of `tests/test_experimental_staged_reader.py:116-133`.
8. **JSON errors and totals.** Every code returns `ok: false`, that code, the exact text, and exit 2; cover
   `--bogus --json`, missing `PATH`, missing `--adapter`, a file `PATH`, and an unknown adapter. 10,000 entries
   is true and 10,001 false; exactly 16 MiB of per-entry tag bytes is true and one more is false.
9. **Compatibility, pins, docs, and packaging.** Remove `_tag_inventory` and assert `ADAPTER_UNSUPPORTED`, exit
   2, no walk; no module under `src/runevidence` imports `runevidence_tensorboard`, extending
   `tests/test_adapters.py:353-359`; importing the adapter succeeds when the helper symbol is absent from a
   simulated old core. Run the parser contract, both route sets, the subcommand count, and the docs contract;
   assert the five reused texts equal the adapter constants. Build the adapter wheel against the new core and
   check `runevidence adapters`, one folder's tag list, and text output.

## 10. Decisions requested

One decision is requested: **admit `adapter-tags` as a new public read-only CLI route.** It adds public surface
(one route, two options, one JSON identifier, 17 error codes) and changes no schema, locator, result, writer,
budget, lock, cache, or storage format. The 6.3 floor bump is a packaging consequence.

## 11. Non-goals

- Non-scalar kinds: strings, histograms, images, audio, tensors, TF2 media and histograms.
- `--match` or any filter input, and filtered inventory generally; per-step or per-occurrence selection.
- Sampling, truncation, pagination, or partial listing; tag-to-result creation; `--tags` editing; `init`.
- Refresh, rehash, migration, any manifest read or write, and any schema, locator, result, budget, lock, or
  storage change; a new `Adapter` API.
- SQLite, the workspace CLI, or any derived cache.
